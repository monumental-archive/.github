"""The bodies of lint:sql and fix:sql, run by their tasks (#2191).

Usage:
  belt sql-lint lint
  belt sql-lint fix

Both hand sqlfluff the tracked SQL (vendor/ left out) under the
delivered config, `${ORG_BELT_DIR}/sqlfluff.cfg`, and leave out the
pg-schema snapshots the belt owns (#1240): `fix:pg-schema` writes each
as pgrx emits it, so sqlfluff's findings there are a red no edit can
clear, and its fixes would make `lint:pg-schema` red. Which files those
are is belt/pg_snapshots.py's one derivation; a red derivation reds the
task before sqlfluff runs, never reading as "the belt owns nothing".

The task keeps its guard (tracked SQL) and its skip message, as
lint:rust does; only the belt's snapshots tracked is a skip that says
so here.
`lint` reds with a finding when sqlfluff does and otherwise counts what
it linted; `fix` runs sqlfluff's non-interactive fixer, whose status is
the task's.

Run in the repository's root, with sqlfluff on PATH; stdlib only.
"""

from __future__ import annotations

import argparse
import subprocess

from belt import findings, pg_snapshots, selections, typed_std
from belt.rust_task import belt

EXIT_RED = 1
# The tool's arguments, per mode, before the config and the files.
MODES = {"lint": ["lint"], "fix": ["fix"]}


class Args(argparse.Namespace):
    """The command's one argument, typed as parsed."""

    mode: str


def selected(mode: str) -> tuple[int, list[str] | None, int]:
    """Choose the tracked SQL sqlfluff is handed: the belt's snapshots left out.

    Only the snapshots tracked is a skip, said here.

    Returns:
        The status, the files (None on a skip or a red derivation), and
        how many snapshots were left out.

    """
    files = selections.selected("sql")
    status, owned = pg_snapshots.derive()
    if status != 0:
        return status, None, 0
    paths = {each.path for each in owned}
    linted = [file for file in files if file not in paths]
    skipped = len(files) - len(linted)
    if not linted:
        counted = f" ({skipped} pg-schema snapshot(s))" if mode == "lint" else ""
        print(f"{mode}:sql: only belt-owned SQL tracked{counted}, skipped", flush=True)
        return 0, None, skipped
    return 0, linted, skipped


def sqlfluff(mode: str, linted: list[str], skipped: int) -> int:
    """Run sqlfluff over the files under the delivered config.

    Returns:
        `fix`: sqlfluff's status. `lint`: 0 with the count said, or
        EXIT_RED with a finding. EXIT_RED when there is no sqlfluff.

    """
    config = str(belt() / "sqlfluff.cfg")
    argv = [
        typed_std.on_path("sqlfluff"),
        *MODES[mode],
        "--config",
        config,
        "--ignore-local-config",
    ]
    try:
        status = subprocess.run([*argv, *linted], check=False).returncode
    except FileNotFoundError:
        findings.finding("", "sqlfluff is not on PATH — run: mise install")
        return EXIT_RED
    if mode == "fix":
        return status
    if status != 0:
        findings.finding(
            "", "findings above — run fix:sql for the fixable ones; the rest by hand"
        )
        return EXIT_RED
    print(
        f"lint:sql: {len(linted)} file(s) linted,"
        f" {skipped} pg-schema snapshot(s) left to lint:pg-schema",
        flush=True,
    )
    return 0


def main(argv: list[str]) -> int:
    """Run sqlfluff over the tracked SQL the belt does not own.

    Returns:
        0 on a skip or a pass, the derivation's status when it is red,
        EXIT_RED on a lint finding, sqlfluff's status for `fix`;
        argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt sql-lint", description="sqlfluff over the repository's own SQL"
    )
    parser.add_argument("mode", choices=("fix", "lint"))
    args = parser.parse_args(argv, namespace=Args())
    status, linted, skipped = selected(args.mode)
    if linted is None:
        return status
    return sqlfluff(args.mode, linted, skipped)
