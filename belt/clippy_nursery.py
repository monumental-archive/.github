"""audit:clippy-nursery: every nursery lint clippy has is named by the ladder.

Nursery is clippy's unstable group, so belt/clippy_ladder.py names each
lint in it, on (`NURSERY`) or off with its reason (`NURSERY_OFF`),
where it denies the stable groups whole (#2931). Only the toolchain
knows what its clippy has in the group, so this asks it:
`clippy-driver -W help` prints each group with its lints.

  no clippy-driver, or one that fails or prints no nursery group:
  red, by name;
  a nursery lint the ladder does not name: red, each listed. It is off
  until a change reads its page, probes its remedy on a real tree and
  names it;
  a named lint that is not in the group: red, each listed. Clippy
  promoted, moved or removed it, so it leaves the list;
  otherwise the count of nursery lints, every one named.

Both findings are said in one run (#2500).

Usage:
  belt clippy-nursery

Exit 0 when all are named, 1 on a finding, 2 on a usage error.
Stdlib only, and clippy-driver on PATH.
"""

from __future__ import annotations

import argparse
import subprocess

from belt import clippy_ladder, findings

# How clippy writes a lint's name, and the group's own line in its help.
LINT = "clippy::"
GROUP = f"{LINT}nursery"
UNNAMED_ADVICE = (
    "read each one's page and probe its remedy on a real tree, then name it in"
    " belt/clippy_ladder.py: on in NURSERY, or off with its reason in NURSERY_OFF"
)
ABSENT_ADVICE = (
    "clippy promoted, moved or removed each: take it out of belt/clippy_ladder.py"
)


def asked(*words: str) -> str:
    """Ask clippy-driver one question.

    Returns:
        What it printed.

    Raises:
        findings.RefusedError: it cannot be started, or exits non-zero.

    """
    command = ["clippy-driver", *words]
    said = " ".join(command)
    try:
        ran = subprocess.run(command, capture_output=True, text=True)
    except OSError as err:
        raise findings.RefusedError(f"{said} cannot start: {err.strerror}") from err
    if ran.returncode:
        raise findings.RefusedError(
            f"{said} exited {ran.returncode}", ran.stderr.splitlines()
        )
    return ran.stdout


def nursery(described: str) -> set[str]:
    """Read the nursery group's lints from clippy's help.

    A group is one line: its name, then its lints, each written
    `clippy::as-ptr-cast-mut`.

    Returns:
        Each lint as source and the ladder spell it, `as_ptr_cast_mut`.

    Raises:
        findings.RefusedError: the help has no line for the group.

    """
    for line in described.splitlines():
        words = line.replace(",", " ").split()
        if words[:1] == [GROUP]:
            return {lint.removeprefix(LINT).replace("-", "_") for lint in words[1:]}
    raise findings.RefusedError(f"clippy-driver -W help lists no {GROUP} group")


def judge(version: str, lints: set[str]) -> int:
    """Hold the ladder's nursery names against the toolchain's.

    Returns:
        0 when they are the same lints, 1 when either has one more.

    """
    named = {*clippy_ladder.NURSERY, *clippy_ladder.NURSERY_OFF}
    if lints == named:
        print(
            f"{findings.task_name()}: every one of the {len(lints)} nursery lints"
            f" of {version} is named",
            flush=True,
        )
        return 0
    if unnamed := sorted(lints - named):
        findings.finding(
            "",
            f"{version} has nursery lints the ladder does not name:",
            [*unnamed, UNNAMED_ADVICE],
        )
    if absent := sorted(named - lints):
        findings.finding(
            "",
            f"the ladder names lints {version} does not have in nursery:",
            [*absent, ABSENT_ADVICE],
        )
    return 1


def main(argv: list[str]) -> int:
    """Hold the ladder's nursery list against the toolchain's clippy.

    Returns:
        `judge`'s status; argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt clippy-nursery",
        description="Hold the ladder's nursery lints against the toolchain's clippy",
    ).parse_args(argv)
    return judge(asked("--version").strip(), nursery(asked("-W", "help")))
