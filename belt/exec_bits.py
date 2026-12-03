"""lint:exec-bits: every tracked shell script is executable.

Workflows exec scripts by path, so a lost mode is exit 126 at run time:
the v1.5.0 publish died that way after its immutable tag, and the
version was burned. The task's comment in mise/config.toml has the
history; this is its logic (#2191).

The scripts are the tracked `*.sh` outside `vendor/`, read from the
index by `tracked`. Each one's mode is the index's, asked of those
exact names, so a file whose working-tree mode is right but whose
index mode is not is still red: the index is what the tag carries.

No script tracked is a skip, said by name.

Usage:
  belt exec-bits                      (in the repository, from its root)

Exit 0 with one line, 1 with the finding naming each script and its
mode.
"""

import argparse
import os
import shutil
import subprocess

from belt import findings, tracked

GIT = shutil.which("git") or "git"
NAME = "lint:exec-bits"
SCRIPTS = (":!vendor/**", "*.sh")
EXECUTABLE = "100755"


def modes(names: list[str]) -> dict[str, str]:
    """Read the index's mode of each named path.

    Returns:
        Each path's mode, as `git ls-files -s` prints it.

    """
    out = subprocess.run(
        [GIT, "--literal-pathspecs", "ls-files", "-s", "-z", "--", *names],
        capture_output=True,
        check=True,
    ).stdout
    found: dict[str, str] = {}
    for record in out.split(b"\0"):
        if not record:
            continue
        meta, _, path = record.partition(b"\t")
        found.setdefault(os.fsdecode(path), meta.split(b" ")[0].decode())
    return found


def main(argv: list[str]) -> int:
    """Judge every tracked script's mode.

    Returns:
        0: every one is executable, or skipped. 1: one or more are not.

    """
    argparse.ArgumentParser(
        prog="belt exec-bits", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    names = tracked.tracked(*SCRIPTS)
    if not names:
        print(f"{NAME}: no shell scripts tracked, skipped")
        return 0
    mode = modes(names)
    bad = [f"{name}({mode[name]})" for name in names if mode[name] != EXECUTABLE]
    if bad:
        findings.finding(
            "",
            f"tracked scripts missing the executable bit: {' '.join(bad)}",
            [
                "workflows exec these by path; a lost mode is exit 126 after the tag",
                "fix with: chmod +x <file> && git add <file>",
            ],
        )
        return 1
    print(f"{NAME}: {len(names)} scripts executable")
    return 0
