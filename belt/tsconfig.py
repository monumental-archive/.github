"""A repository's TypeScript projects, and what tsc says each one states.

Org canon (#2133, moved from shell with #2191). `lint:types`,
`lint:tsconfig-dials` and the biome generator (`lint:biome`,
`fix:biome`) all read this module, so they cannot disagree about which
projects a repository has: a config one checks and another does not is
a program checked at a level nobody stated.

`projects()` is the one selection. A project is a tracked file named
`tsconfig.json`, wherever it lives. Tracked files only (#1986), never a
walker, and vendor/ is not ours to check. The pathspecs are git's
default meaning, where `*` crosses `/`: `tsconfig.json` is the root's
and `*/tsconfig.json` every other, at any depth, which no
`xtsconfig.json` matches.

`resolve(cfg)` is the one place a belt task asks tsc what a
tsconfig says. `--showConfig`'s exit status says nothing. Measured on
tsc 7.0.2: `tsc -p <config> --showConfig` exits 0 on a tsconfig it
cannot parse (`{`, an unknown option, a bad enum value, a value of the
wrong type), prints whatever keys it could read and no diagnostic. A
config with `"strict": true` beside an unknown option resolves to
`strict` alone, so a reader of the document sees a valid project. Two
causes, measured side by side with typescript@6.0.3 on 2026-11-26:

- An option error (an unknown option, a bad enum value, a wrong type,
  a missing `extends` target) is new in 7: 6.0.3 prints the error and
  exits 1, while tsgo returns success after printing without looking
  at the parse's errors (microsoft/typescript-go
  internal/execute/tsc.go, at 7.0.2 and at main).
- A JSON syntax error (`{`) exits 0 in both, so the second run below
  is needed whatever tsc a future pin brings.

So the config is asked twice:

1. `--showConfig` prints the resolved document. Its one refusal,
   TS5058 (the path does not exist), is printed on STDOUT, so both
   streams go into the finding.
2. A second run asks whether the config PARSES, and nothing else. It
   loads a scratch tsconfig that `extends` the real one over a program
   of one empty declaration file, so the diagnostics tsc can raise are
   the config's own, through every `extends` above it. What is left
   out on purpose, because `lint:types` owns it and each is a fact
   about the tree rather than the config:
     - the project's sources (a syntax error in one is not a bad
       config, and `include` matching nothing is TS18003);
     - its type packages (`--types ''`: a project naming `node` with
       no node_modules installed is TS2688, and a fixer run before an
       install must still resolve);
     - its imports (`--noResolve`).
   `--listFilesOnly` stops before checking, so the run costs the
   parse: 40ms a config measured, against 10ms for `--showConfig`.

The verdict is that run's exit status, never a reading of its text.
The text is only shown: its `error TS` lines, without the file list
the flag prints beside them. A refused config is one
`findings.RefusedError`, `<tsconfig> does not resolve`, written under
the caller's task (#2706).

`require()` refuses a tree with no tsc on PATH, the same way.

`lint:types` does not resolve: `tsc -p` itself refuses each of those
configs with the same diagnostic (measured, tsc 7.0.2), so the program
it builds is the answer there.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import NoReturn

from belt import findings, mise_config, tracked

# The one selection's pathspecs, git's default meaning.
PATHSPECS = (":!vendor/**", "tsconfig.json", "*/tsconfig.json")

# A line of tsc's that is a diagnostic, not the file list beside it.
DIAGNOSTIC = re.compile(r"error TS[0-9]+:")


def projects() -> list[str]:
    """List the repository's TypeScript projects.

    Returns:
        Every tracked `tsconfig.json` outside vendor/, in git's order.

    """
    return tracked.tracked(*PATHSPECS)


def require() -> None:
    """Refuse a run with no tsc on PATH.

    Raises:
        findings.RefusedError: the belt's tsc is not on PATH.

    """
    if shutil.which("tsc") is None:
        raise findings.RefusedError(
            "tsc missing from the belt", mise_config.untracked("typescript")
        )


def said(text: str) -> list[str]:
    """Pick what to show of tsc's output.

    Returns:
        Its `error TS` lines; where it printed none, every line. Blank
        lines are dropped.

    """
    lines = text.split("\n")
    errors = [line for line in lines if DIAGNOSTIC.search(line)]
    return [line for line in errors or lines if line]


def refuse(cfg: str, output: bytes) -> NoReturn:
    """Refuse a tsconfig tsc refuses, with the compiler's own message.

    The output is shown, never parsed, so a byte that is not UTF-8 is
    shown replaced.

    Raises:
        findings.RefusedError: `<tsconfig> does not resolve`, tsc's
            words its detail.

    """
    raise findings.RefusedError(
        f"{cfg} does not resolve", said(output.decode(errors="replace"))
    )


def resolve(cfg: str) -> bytes:
    """Resolve one tsconfig with tsc, or refuse it.

    A config tsc cannot read or cannot parse is `refuse`d.

    Returns:
        `--showConfig`'s document, the bytes tsc printed, for the
        caller's loader.

    """
    shown = subprocess.run(
        [
            "tsc",
            "-p",  # pragma: no mutate -- tsc reads its options in any case
            cfg,
            "--showConfig",  # pragma: no mutate -- tsc reads its options in any case
        ],
        capture_output=True,
    )
    if shown.returncode != 0:
        refuse(cfg, shown.stdout + shown.stderr)
    with tempfile.TemporaryDirectory() as work:
        scratch = Path(work)
        (scratch / "stub.d.ts").touch()
        stub = {
            "extends": str(Path.cwd() / cfg),
            "files": ["./stub.d.ts"],
            "include": [],
        }
        config = scratch / "tsconfig.json"  # pragma: no mutate -- tsc -p reads any name
        config.write_text(json.dumps(stub))
        parsed = subprocess.run(
            [
                "tsc",
                "-p",  # pragma: no mutate -- tsc reads its options in any case
                str(config),
                "--listFilesOnly",  # pragma: no mutate -- tsc reads its options in any case
                "--noResolve",  # pragma: no mutate -- tsc reads its options in any case
                "--types",  # pragma: no mutate -- tsc reads its options in any case
                "",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    if parsed.returncode != 0:
        refuse(cfg, parsed.stdout)
    return shown.stdout
