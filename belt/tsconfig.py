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

`resolve(cfg)` is the one place a belt task asks tsc what a tsconfig
says. It is one run, `tsc -p <stand-in> --showConfig`: the stand-in is
a scratch tsconfig that `extends` the real one and states an empty
program, no `files` and no `include`. The run's exit status is the verdict and its
output the document, through every `extends` above the config. The
diagnostics tsc can raise there are the config's own, so what the
project's tree holds (a source that does not parse, an `include`
matching nothing, a type package that is not installed) never refuses
it: `lint:types` owns those.

`listing(cfg)` asks the second question, which files the project's own
tree gives it, of the config itself. Only a caller that needs the files
asks it, because there tsc's refusal is about the tree too: an
`include` matching nothing is TS18003.

A refused config is one `findings.RefusedError`, `<tsconfig> does not
resolve`, tsc's words its detail, written under the caller's task
(#2706). `require()` refuses a tree with no tsc on PATH, the same way.

`lint:types` does not resolve: `tsc -p` itself refuses each of those
configs with the same diagnostic (measured, tsc 7.1.2), so the program
it builds is the answer there.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from belt import decoded, findings, mise_config, tool_run, tracked

# The one selection's pathspecs, git's default meaning.
PATHSPECS = (":!vendor/**", "tsconfig.json", "*/tsconfig.json")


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


def shown(cfg: str, config: str) -> bytes:
    """Have tsc show what `config` resolves to, for the tsconfig `cfg`.

    A tsc that cannot be started is `tool_run.unstarted`'s refusal.

    Returns:
        `--showConfig`'s document, the bytes tsc printed, for the
        caller's loader.

    Raises:
        findings.RefusedError: `<cfg> does not resolve`, tsc's words its
            detail, shown and never parsed.

    """
    command = [
        "tsc",
        "-p",  # pragma: no mutate -- tsc reads its options in any case
        config,
        "--showConfig",  # pragma: no mutate -- tsc reads its options in any case
    ]
    try:
        run = subprocess.run(command, capture_output=True)
    except OSError as err:
        tool_run.unstarted(err, "tsc")
    if run.returncode != 0:
        said = decoded.shown_text(run.stdout + run.stderr)
        raise findings.RefusedError(
            f"{cfg} does not resolve", [line for line in said.split("\n") if line]
        )
    return run.stdout


def resolve(cfg: str) -> bytes:
    """Resolve one tsconfig with tsc, whatever its tree holds, or refuse it.

    Returns:
        The document, with no `files`: a project's are `listing`'s.

    """
    with tempfile.TemporaryDirectory() as work:
        scratch = Path(work)
        config = scratch / "tsconfig.json"  # pragma: no mutate -- tsc -p reads any name
        stand_in = {"extends": str(Path.cwd() / cfg), "files": [], "include": []}
        config.write_text(json.dumps(stand_in))
        return shown(cfg, str(config))


def listing(cfg: str) -> bytes:
    """Ask tsc for one project's own document, or refuse it.

    Returns:
        The document, its `files` the project's, each relative to the
        tsconfig's directory.

    """
    return shown(cfg, cfg)
