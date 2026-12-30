"""Format and lint the tracked shell (#82, #696, #860, #2191).

`lint:shell` and `fix:shell`, moved from their task bodies with #2191.
They share one list: the tracked files outside `vendor/` that
`shfmt --find` keeps, which includes an extensionless script with a
shell shebang that an extension glob would miss. shfmt is handed the
list and never walks the directory itself. `shell_files` is the one
reader of its answer, and `lint:bash-portability` asks it too. A tool
that cannot be started, or a `--find` that fails, is a refusal by name
(belt/tool_run.py).

- `lint`: a tracked `.shellcheckrc` refused, shfmt at the org's
  flags, as a diff, every shellcheck `disable=` directive refused
  (#2365), and shellcheck at the delivered org config
  (`mise/shellcheckrc`). None needs another's result, so all four run
  and every finding is said in one run (#2500).
  `lint:shell-embedded` reads the last three's settings from here.
- `fix`: shfmt at the same flags, writing in place.

No shell tracked is a clean skip.

Usage: belt shell {lint,fix}
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
from pathlib import Path
from typing import Literal

from belt import decoded, findings, shell_tree, tool_run, tracked, workflow_command
from belt.skipped import skipped
from belt.tree import MISE

# What names the shell files among a list of files, a NUL after each name:
# a name may hold a newline.
FIND = ["shfmt", "--find=0"]
SHFMT = ["shfmt", "-i", "2", "-bn", "-ci", "-sr", "-s"]

# The org's shellcheck settings, read from the belt directory this file is
# itself delivered in (#696) — one definition for every surface that can
# reach it, rather than a second copy of `--enable=all` drifting beside
# it. It also closes a smaller hole: lint:shell-embedded hands its blocks
# to shellcheck on standard input, and until this file was passed, it was free
# to discover $HOME/.shellcheckrc and lower the level on a developer's
# machine while CI stayed strict.
ORG_RCFILE = MISE / "shellcheckrc"

# A shellcheck directive that turns a check off (#2365): a comment whose
# text is `shellcheck` and its key=value pairs, one of them `disable=`.
# shellcheck honours one anywhere a comment is, trailing a command too,
# and says nothing of one that suppresses nothing, so a directive cannot
# go stale loudly. `source=` and `shell=` stay legal.
DISABLE_RE = re.compile(r"\s*shellcheck\s+(?:[a-z-]+=\S*\s+)*disable=")
DISABLE = (
    "a disable= directive to shellcheck cannot go stale loudly: rewrite the"
    " site so the check passes (#2365)"
)


class Args(argparse.Namespace):
    """The parsed command line, typed."""

    mode: Literal["lint", "fix"]


def shell_files(files: list[str]) -> list[str]:
    """Name the shell files among some files, as `shfmt --find` names them.

    The files are handed to shfmt as `xargs` hands them, in as many
    invocations as the argument limit needs; none is no invocation.

    Returns:
        The names it printed, in its order.

    Raises:
        findings.RefusedError: shfmt could not name them, in its own
            words and with its status.

    """
    names: list[str] = []
    for batch in tool_run.batches(FIND, files, tool_run.capacity()):
        try:
            done = subprocess.run([*FIND, *batch], capture_output=True)
        except OSError as err:
            tool_run.unstarted(err, FIND[0])
        if done.returncode != 0:
            raise findings.RefusedError(
                "could not name the shell files:",
                decoded.lines(decoded.shown_text(done.stderr)),
                subject=FIND[0],
                status=tool_run.status(done.returncode),
            )
        names += [os.fsdecode(name) for name in done.stdout.split(b"\0") if name]
    return names


def disables(text: bytes, name: str) -> list[int]:
    """Find the shellcheck `disable=` directives in one script (#2365).

    The comments are shfmt's, from its own parse, so a directive quoted
    in a string or written in a heredoc's body is not one. `name` picks
    the dialect, as shfmt picks it for a file. A script shfmt cannot
    parse is answered by the checks that read the same text: the format
    diff, and shellcheck's parse error.

    Returns:
        The 1-based line of each directive, in order.

    """
    try:
        comments = shell_tree.read(text, name).comments
    except shell_tree.UnparsedError:
        return []
    return sorted(
        line for line, said in comments.items() if DISABLE_RE.match(said.text)
    )


def lint(task: str, files: list[str]) -> int:
    """Hold the files to the org's format, then to shellcheck.

    A tracked `.shellcheckrc` is refused: `--rcfile` beats discovery,
    so the gate ignores it, but an editor's shellcheck honours it, and
    the two would disagree. Every check runs whatever an earlier one
    found, and the lint is red once, after the last (#2500).

    Returns:
        0 when every check passes; 1 on a finding.

    """
    red = False  # pragma: no mutate -- None is falsy as False is; every read is a truth test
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
            ],
        )
        red = True
    if tool_run.over([*SHFMT, "-d"], files) != 0:
        findings.finding("", "formatting differs from the org's — run fix:shell")
        red = True
    for path in files:
        for line in disables(Path(path).read_bytes(), path):
            findings.finding(f"{path}:{line}", DISABLE)
            red = True
    if tool_run.over(["shellcheck", f"--rcfile={ORG_RCFILE}"], files) != 0:
        red = True
    if red:
        return 1
    workflow_command.say(f"{task}: {len(files)} script(s) formatted and linted")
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
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )

    files = shell_files(tracked.tracked(":!vendor/**"))
    if not files:
        return skipped("no shell tracked")
    if args.mode == "lint":
        return lint(findings.task_name(), files)
    return tool_run.over([*SHFMT, "-w"], files)
