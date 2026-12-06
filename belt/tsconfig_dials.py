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
does not stop the others being judged; the run is red at the end, with
one more finding counting the configs checked.

Usage: belt tsconfig-dials --flags <tsc-flags.txt>
"""

import argparse
import json
from pathlib import Path

from belt import findings as writer
from belt import tsconfig
from belt.decoded import UndecodableError, is_object, load_json

NAME = "tsconfig-dials"
TASK = "lint:tsconfig-dials"

# A bare flag turns its dial on; `--flag false` is how tsc-flags.txt
# writes the dials whose permissive default is `undefined`. Those are the
# only two shapes the file uses, and a third one must stop the check
# rather than be guessed at — a dial nobody compared is a dial nobody
# enforced.
LITERALS = {"true": True, "false": False}


class Args(argparse.Namespace):
    """The parsed command line, typed."""

    flags: Path


def dials(flags_file: Path) -> tuple[dict[str, bool], list[str]]:
    """Read the org's level out of the file that already defines it.

    Returns:
        Each dial mapped to the value a conforming config must state,
        and one line per flag whose shape this cannot compare.

    """
    required: dict[str, bool] = {}
    unreadable: list[str] = []
    for raw in flags_file.read_text().splitlines():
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
    findings = []
    for key, want in required.items():
        if key not in stated:
            findings.append(
                f'"{key}" is absent — the belt forces it for tsc, but every '
                "other type-aware tool reads this file and would not",
            )
        elif stated[key] != want:
            findings.append(
                f'"{key}": {json.dumps(stated[key])} is weaker than the org\'s '
                f"{json.dumps(want)}",
            )
    return findings


def check(flags: Path, name: str, document: bytes) -> int:
    """Judge one resolved tsconfig against the org's level.

    Returns:
        A process exit status: 0 at the level, 1 with every finding.

    """
    # The level and the config are two inputs, each said when it is
    # wrong; the dials are compared only when both are whole.
    required, unreadable = dials(flags)
    if unreadable:
        writer.finding("", f"{flags} has a flag this check cannot read", unreadable)
    elif not required:
        writer.finding("", f"{flags} names no dial at all")

    stated: object = None
    try:
        resolved = load_json(document)
    except UndecodableError as bad:
        writer.finding(name, "tsc did not resolve to JSON", [str(bad)])
    else:
        # tsc --showConfig prints an object; anything else is not a config
        # this can judge (#1555: an array raised AttributeError).
        whole = is_object(resolved)
        stated = resolved.get("compilerOptions", {}) if is_object(resolved) else None
        if not is_object(stated):
            what = "compilerOptions is not" if whole else "tsc did not resolve to"
            writer.finding(name, f"{what} an object")

    if unreadable or not required or not is_object(stated):
        return 1
    findings = judge(stated, required)
    if findings:
        writer.finding(
            "",
            f"{name} does not state the org's level",
            [
                *findings,
                (
                    "copy the dials from scaffold/tsconfig.json, or extend a config "
                    "that has them —"
                ),
                "stricter than the org is always allowed and is never inspected",
            ],
        )
        return 1
    print(f"{NAME}: {name}: {len(required)} dial(s) at the org's level")
    return 0


def main(argv: list[str]) -> int:
    """Judge every tracked tsconfig.json against the org's level.

    Returns:
        0 when every config is at the level, or none is tracked; 1 when
        tsc is missing, or any config is refused or below the level.

    """
    parser = argparse.ArgumentParser(
        prog="belt tsconfig-dials", description="the org's TypeScript level"
    )
    parser.add_argument("--flags", type=Path, required=True)
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )

    configs = tsconfig.projects()
    if not configs:
        print(f"{TASK}: no tsconfig.json tracked, skipped")
        return 0
    tsc = tsconfig.compiler()
    if tsc is None:
        return 1
    status = 0
    for cfg in configs:
        document = tsconfig.resolve(tsc, cfg)
        if document is None or check(args.flags, cfg, document):
            status = 1
    if status:
        writer.finding(
            "", f"{len(configs)} config(s) checked, at least one below the org's level"
        )
    return status
