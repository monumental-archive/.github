"""Hold every EXIT trap to the completion guard (#1233).

The defect, measured on macOS's `/bin/bash` 3.2.57: a script that sets
an EXIT trap and then dies on an unset variable exits 0.

    set -eu; trap '<cleanup>' EXIT; echo "$nope"      -> exit 0
    set -eu; trap '<cleanup>' EXIT; : "${nope:?}"     -> exit 0
    set -eu; trap '<cleanup>' EXIT; false             -> exit 1
    set -eu; echo "$nope"                             -> exit 1

Inside the trap `$?` is already 0, so saving it first does not help.
Runners carry bash 5, where all four are non-zero: CI is right and the
local run is wrong, which is the direction that lets a script reach a
release untested. It bit the repository baseline check (then a script), which
reported success locally while dying half-way through.

The remedy is that a script with an EXIT trap marks its own completion
and the trap fails a run that never reached the mark — `SHAPE` below,
printed with every finding so the message hands over the lines to paste.
An explicit non-zero exit keeps its code; an early `exit 0` sets the
mark first, or it reads as the death it cannot be told apart from.

The printed guard is POSIX (#1251), so a `#!/bin/sh` script can carry
it: on Ubuntu `/bin/sh` is dash, which has no `[[`, and on macOS it is
bash 3.2, which has the defect. Measured on 3.2.57 and dash: an
unset-variable death exits 1 under bash and keeps dash's own 2, a clean
run exits 0, `exit 3` keeps 3. `rc=0` on the line before the trap is
what tells shellcheck `rc` is assigned (it reads the references inside
the trap string and not the assignment), so the shape needs no waiver.
The bash form, `[[ ... ]]`, stays accepted where the shell is bash — a
bash shebang, which every task file carries (#2189) — and is red
anywhere else: it does not run under the shell the script names.

Three rules, all facts about the text, read here because
`lint:bash-portability` is the lint that holds scripts to bash 3.2:

  - every `trap ... EXIT` carries the guard, verbatim around its
    cleanup;
  - the bash form of the guard appears only where the shell is bash;
  - a script with an EXIT trap ends on `org_done=1`.

Shell files are read whole, and a task file is one (#2189).
Workflow `run:` steps are not read: they run only on a runner's bash 5,
where the defect does not exist.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import TYPE_CHECKING

from belt import findings as writer

if TYPE_CHECKING:
    from collections.abc import Iterator


# Any trap that names EXIT among its signals. `trap - EXIT` resets the
# handler rather than setting one, and owes nothing.
TRAP_RE = re.compile(r"^\s*trap\s.*\bEXIT\b")
RESET_RE = re.compile(r"^\s*trap\s+-\s")
# The guard, verbatim around a cleanup of the script's own, in either
# form: POSIX, valid under any `sh`, and bash's `[[ ]]`.
POSIX_RE = re.compile(
    r"^\s*trap 'rc=\$\?; .+; "
    r'\[ -n "\$\{org_done:-\}" \] \|\| \[ "\$\{rc\}" -ne 0 \] \|\| rc=1; '
    r'exit "\$\{rc\}"'
    r"' EXIT\s*$",
)
BASH_RE = re.compile(
    r"^\s*trap 'rc=\$\?; .+; "
    r'\[\[ -n \$\{org_done:-\} \|\| \$\{rc\} -ne 0 \]\] \|\| rc=1; exit "\$\{rc\}"'
    r"' EXIT\s*$",
)
# The mark, at top level, optionally followed by a comment.
MARK_RE = re.compile(r"^org_done=1(?:\s+#.*)?\s*$")
COMMENT_RE = re.compile(r"^\s*#")
# A bash shebang: the interpreter, or `env`'s first argument, is `bash`.
BASH_SHEBANG_RE = re.compile(r"^#!\s*\S*/(?:env\s+(?:-\S+\s+)*)?bash(?:\s|$)")

# The guard as a script carries it, for the message and the table tests.
GUARD = (
    "trap 'rc=$?; {cleanup}; "
    '[ -n "${{org_done:-}}" ] || [ "${{rc}}" -ne 0 ] || rc=1; exit "${{rc}}"'
    "' EXIT"
)
# The bash form, accepted where the shell is bash and never printed.
BASH_GUARD = (
    "trap 'rc=$?; {cleanup}; "
    '[[ -n ${{org_done:-}} || ${{rc}} -ne 0 ]] || rc=1; exit "${{rc}}"'
    "' EXIT"
)
# shellcheck reads the references inside a trap string and not the
# assignment, so without an assignment it can see, the guard reports
# SC2154 on `rc` (measured on shellcheck 0.11.0 at the org's
# `enable=all`). A plain assignment before the trap is that, and asks
# no repository for a waiver.
PREASSIGN = "rc=0"
MARK = "org_done=1"
SHAPE = f"""\
  on bash 3.2 (macOS) a script with an EXIT trap that dies on an unset
  variable exits 0 (#1233). The trap fails a run that never reached
  its last statement, and an explicit non-zero exit keeps its code:

    {PREASSIGN}
    {GUARD.format(cleanup="<cleanup>")}
    ...
    {MARK}

  An early `exit 0` after the trap sets {MARK} first."""


def findings(path: str, source: str, *, bash: bool) -> Iterator[str]:
    """Judge one script: its EXIT traps, then its last statement.

    `bash` says whether the script runs under bash, where the `[[ ]]`
    form of the guard is valid.

    Yields:
        One message per finding, as `path:line: problem`.

    """
    statements = [
        (lineno, line)
        for lineno, line in enumerate(source.splitlines(), start=1)
        if line.strip() and not COMMENT_RE.match(line)
    ]
    traps = [
        (lineno, line)
        for lineno, line in statements
        if TRAP_RE.match(line) and not RESET_RE.match(line)
    ]
    for lineno, line in traps:
        if POSIX_RE.match(line):
            continue
        if BASH_RE.match(line):
            if not bash:
                yield (
                    f"{path}:{lineno}: EXIT trap guard uses [[ ]],"
                    " which the script's shell does not run: it has no bash shebang"
                )
            continue
        yield f"{path}:{lineno}: EXIT trap without the completion guard"
    if traps:
        last, line = statements[-1]
        if not MARK_RE.match(line):
            yield (
                f"{path}:{last}: has an EXIT trap and its last statement is not {MARK}"
            )


class Args(argparse.Namespace):
    """The arguments, typed as the parser declares them."""

    files: list[str]


def main(argv: list[str]) -> int:
    """Check every shell file named.

    Returns:
        A process exit status.

    """
    parser = argparse.ArgumentParser(
        prog="belt exit-trap", description="hold EXIT traps to the guard"
    )
    parser.add_argument("files", nargs="*")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )

    found: list[str] = []
    for name in args.files:
        source = Path(name).read_text(
            encoding="utf-8",  # pragma: no mutate -- UTF-8 is the default; case-blind
        )
        bash = bool(BASH_SHEBANG_RE.match(source.partition("\n")[0]))
        found.extend(findings(name, source, bash=bash))
    if found:
        shape = [line.removeprefix("  ") for line in SHAPE.splitlines()]
        for line in found:
            subject, _, message = line.partition(": ")
            writer.finding(subject, message, shape)
        return 1
    print(f"exit-trap: {len(args.files)} script(s), every EXIT trap guarded")
    return 0
