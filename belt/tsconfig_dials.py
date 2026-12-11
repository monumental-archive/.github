"""Hold a repository's tsconfig.json to the org's TypeScript level.

Org canon — the mechanism half of #699. `lint:types` passes every dial on
the COMMAND LINE, where a compiler flag beats the same key in a repo's
config even under `-p`, and the scaffold read that as licence to carry no
strictness settings at all: "a copy of those settings here would be
either duplication or a lie".

That is true of `tsc` and false of every other type-aware tool, because
those tools read `tsconfig.json` and never see the belt's command line.
Measured on monumental-archive, one variable changed and nothing else:
its own config gave `eslint --max-warnings 0` **1** error, and the same
tree stripped per the scaffold's instruction gave **936** — 935 new
findings from typescript-eslint reading a weaker program. biome's
`types` and `project` domains resolve the same program and move the same
way.

So the keys are neither duplication nor a lie. They are the only
statement of the level the second reader can see, and the belt's command
line is the redundant copy — for `tsc` alone. The org already accepts
exactly this arrangement and says so about `.editorconfig`: a cap stated
there never fights a belt formatter, it states the same fact where every
editor can read it.

This makes that advisory rather than aspirational. For every dial in
`mise/tsc-flags.txt` — the same file `lint:types` and `lint:tsc-flags`
read, never a second list — a repository's config must state it and must
not state it WEAKER. Absent fails, because absent is the defect. Stricter
stays legal and is never inspected: a repo may name dials the org does
not, and the hazard here is one-directional.

The config being judged is the one `tsc --showConfig` resolves, not the
file's own text. That is deliberate — it is TypeScript's own parser, so
comments, trailing commas and `extends` all behave exactly as they do for
the compiler, and a repository that states the dials once in a root
config and inherits them everywhere passes without stating them twice.
Measured: `--showConfig` does not materialise a default for a dial the
config never mentions, which is what makes "absent" detectable at all.

The projects and the resolving are belt/tsconfig.py's (#2133): every
tracked tsconfig.json outside vendor/ is judged, and one tsc cannot
parse is refused before it is judged, because `--showConfig` alone
prints the keys it could read from one and exits 0. A refused config
does not stop the others being judged: each config's refusals are
written as it is judged, and the run ends on one more refusal counting
the configs checked.

Usage: belt tsconfig-dials
"""

import argparse
import json
from typing import TYPE_CHECKING

from belt import findings, launcher, tsconfig
from belt.decoded import UndecodableError, is_object, load_json, load_text
from belt.skipped import skipped
from belt.tree import MISE

if TYPE_CHECKING:
    from pathlib import Path

NAME = "tsconfig-dials"

# A bare flag turns its dial on; `--flag false` is how tsc-flags.txt
# writes the dials whose permissive default is `undefined`. Those are the
# only two shapes the file uses, and a third one must stop the check
# rather than be guessed at — a dial nobody compared is a dial nobody
# enforced.
LITERALS = {"true": True, "false": False}


def dials(flags_file: Path) -> tuple[dict[str, bool], list[str]]:
    """Read the org's level out of the file that already defines it.

    Returns:
        Each dial mapped to the value a conforming config must state,
        and one line per flag whose shape this cannot compare.

    """
    required: dict[str, bool] = {}
    unreadable: list[str] = []
    for raw in load_text(flags_file.read_bytes()).splitlines():
        line = raw.partition("#")[0].strip()
        if not line:
            continue
        flag, *rest = line.split()
        if not flag.startswith("--"):
            unreadable.append(f"{line} — not a flag")
            continue
        key = flag.removeprefix("--")
        if not rest:
            required[key] = True
        elif len(rest) == 1 and rest[0] in LITERALS:
            required[key] = LITERALS[rest[0]]
        else:
            unreadable.append(
                f"{line} — a value this check cannot compare; teach it the "
                "shape rather than letting the dial go unenforced",
            )
    return required, unreadable


def judge(stated: dict[str, object], required: dict[str, bool]) -> list[str]:
    """Compare one resolved config against the org's level.

    Returns:
        One line per dial that is absent or weaker, in the file's order.

    """
    found = []
    for key, want in required.items():
        if key not in stated:
            found.append(
                f'"{key}" is absent — the belt forces it for tsc, but every '
                "other type-aware tool reads this file and would not",
            )
        elif stated[key] != want:
            found.append(
                f'"{key}": {json.dumps(stated[key])} is weaker than the org\'s '
                f"{json.dumps(want)}",
            )
    return found


def compiler_options(name: str, document: bytes) -> dict[str, object]:
    """Read the dials a resolved tsconfig states.

    Returns:
        Its `compilerOptions`, empty when it states none.

    Raises:
        findings.RefusedError: the document is not a JSON object, or its
            `compilerOptions` is not one; the config named.

    """
    try:
        resolved = load_json(document)
    except UndecodableError as bad:
        raise findings.RefusedError(
            "tsc did not resolve to JSON", [str(bad)], subject=name
        ) from bad
    # tsc --showConfig prints an object; anything else is not a config
    # this can judge (#1555: an array raised AttributeError).
    if not is_object(resolved):
        raise findings.RefusedError("tsc did not resolve to an object", subject=name)
    stated = resolved.get("compilerOptions", {})
    if not is_object(stated):
        raise findings.RefusedError("compilerOptions is not an object", subject=name)
    return stated


def check(flags: Path, name: str, document: bytes) -> None:
    """Judge one resolved tsconfig against the org's level.

    The level and the config are two inputs, each refused when it is
    wrong; the dials are compared only when both are whole.

    Raises:
        ExceptionGroup: the level, then the config, each a
            `findings.RefusedError`; or the dials absent or weaker.

    """
    refused: list[findings.RefusedError] = []
    required, unreadable = dials(flags)
    if unreadable:
        refused.append(
            findings.RefusedError(
                f"{flags} has a flag this check cannot read", unreadable
            )
        )
    elif not required:
        refused.append(findings.RefusedError(f"{flags} names no dial at all"))
    try:
        stated = compiler_options(name, document)
    except findings.RefusedError as refusal:
        refused.append(refusal)
    else:
        found = [] if refused else judge(stated, required)
        if found:
            refused.append(
                findings.RefusedError(
                    f"{name} does not state the org's level",
                    [
                        *found,
                        (
                            "copy the dials from scaffold/tsconfig.json, or extend a"
                            " config that has them —"
                        ),
                        (
                            "stricter than the org is always allowed and is never"
                            " inspected"
                        ),
                    ],
                )
            )
    if refused:
        raise ExceptionGroup(name, refused)
    print(f"{NAME}: {name}: {len(required)} dial(s) at the org's level")


def main(argv: list[str]) -> int:
    """Judge every tracked tsconfig.json against the org's level.

    Each config is judged whatever the last one found: its refusals are
    written as they are found, and the run goes on (#2706).

    Returns:
        0 when every config is at the level, or none is tracked; 1 when
        tsc is missing.

    Raises:
        findings.RefusedError: any config refused or below the level,
            counting the configs checked.

    """
    parser = argparse.ArgumentParser(
        prog="belt tsconfig-dials", description="the org's TypeScript level"
    )
    parser.parse_args(argv)

    configs = tsconfig.projects()
    if not configs:
        return skipped("no tsconfig.json tracked")
    if not tsconfig.installed():
        return 1
    below: list[str] = []
    for cfg in configs:
        document = tsconfig.resolve(cfg)
        if document is None:
            below.append(cfg)
            continue
        try:
            check(MISE / "tsc-flags.txt", cfg, document)
        except* findings.RefusedError as group:
            for refusal in launcher.leaves(group):
                refusal.write()
            below.append(cfg)
    if below:
        raise findings.RefusedError(
            f"{len(configs)} config(s) checked, at least one below the org's level"
        )
    return 0
