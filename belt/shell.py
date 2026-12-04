"""Format and lint the tracked shell (#82, #696, #860, #2191).

`lint:shell` and `fix:shell`, moved from their task bodies with #2191.
They share one list: the tracked files outside `vendor/` that
`shfmt --find` keeps, which includes an extensionless script with a
shell shebang that an extension glob would miss. shfmt is handed the
list and never walks the directory itself.

- `lint`: a tracked `.shellcheckrc` refused, then shfmt at the org's
  flags, as a diff, then shellcheck at the delivered org config
  (`mise/shellcheckrc`). `lint:shell-embedded` reads both from here.
- `fix`: shfmt at the same flags, writing in place.

No shell tracked is a clean skip.

Usage: belt shell {lint,fix}
"""

from __future__ import annotations

import argparse
import subprocess
from typing import Literal

from belt import findings, tracked, typed_std
from belt.tree import MISE

SHFMT = ["shfmt", "-i", "2", "-bn", "-ci", "-sr", "-s"]

# The org's shellcheck settings, read from the belt directory this file is
# itself delivered in (#696) — one definition for every surface that can
# reach it, rather than a second copy of `--enable=all` drifting beside
# it. It also closes a smaller hole: lint:shell-embedded lints its blocks
# as temporary files, and until this file was passed, shellcheck was free
# to discover $HOME/.shellcheckrc and lower the level on a developer's
# machine while CI stayed strict.
ORG_RCFILE = MISE / "shellcheckrc"


class Args(argparse.Namespace):
    """The parsed command line, typed."""

    mode: Literal["lint", "fix"]


def shell_files() -> list[str]:
    """List the tracked shell outside `vendor/`.

    Returns:
        Each file `shfmt --find` keeps, in git's order; none when
        nothing is tracked.

    """
    files = tracked.tracked(":!vendor/**")
    if not files:
        return []
    found = subprocess.run(
        [typed_std.on_path("shfmt"), "--find", *files],
        capture_output=True,
        text=True,
        check=True,
    )
    return found.stdout.splitlines()


def lint(task: str, files: list[str]) -> int:
    """Hold the files to the org's format, then to shellcheck.

    A tracked `.shellcheckrc` is refused first. `--rcfile` beats
    discovery, so the gate ignores it, but an editor's shellcheck honours
    it, and the two would disagree.

    Returns:
        0 when every check passes; 1 on a finding.

    """
    own = tracked.tracked(".shellcheckrc", "*/.shellcheckrc")
    if own:
        findings.finding(
            "",
            "the belt delivers the org's shellcheck settings; a repo must not track"
            " its own",
            [
                *(f"tracked: {path}" for path in own),
                (
                    "git rm --cached it: --rcfile beats discovery, so it changes"
                    " nothing and reads as if it did"
                ),
                (
                    "a check genuinely wrong for one site takes a # shellcheck"
                    " disable=SCxxxx there, with a reason"
                ),
            ],
        )
        return 1
    if subprocess.run([*SHFMT, "-d", *files], check=False).returncode != 0:
        findings.finding("", "formatting differs from the org's — run fix:shell")
        return 1
    shellcheck = [
        typed_std.on_path("shellcheck"),
        f"--rcfile={ORG_RCFILE}",
    ]
    if subprocess.run([*shellcheck, *files], check=False).returncode != 0:
        return 1
    print(f"{task}: {len(files)} script(s) formatted and linted")
    return 0


def main(argv: list[str]) -> int:
    """Lint or format the tracked shell.

    Returns:
        The process exit status.

    """
    parser = argparse.ArgumentParser(
        prog="belt shell",
        description="the tracked shell is formatted and linted at the org's config",
    )
    parser.add_argument("mode", choices=("lint", "fix"))
    args = parser.parse_args(argv, namespace=Args())

    task = findings.task_name()
    files = shell_files()
    if not files:
        print(f"{task}: no shell tracked, skipped")
        return 0
    if args.mode == "lint":
        return lint(task, files)
    return subprocess.run([*SHFMT, "-w", *files], check=False).returncode
