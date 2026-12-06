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
it linted; `fix` runs sqlfluff's non-interactive fixer on the fixer
contract (#2496): sqlfluff's 1, violations left once the fixable ones
are written, is 0, because what remains is lint:sql's to report; any
other status is the task's, a config it cannot use among them (none
there, or no dialect named: 2).

THE DELIVERED CONFIG IS THE ONLY ONE (#2415). sqlfluff is passed
--ignore-local-config, so a repository's own .sqlfluff, which could
exclude any rule, is not read; and the delivered file sets disable_noqa,
so no ignore comment is honoured. A column named for a keyword is repo
identity, the ORG_COMMIT_SCOPES class: a repository states its names
once as ORG_SQL_KEYWORD_COLUMNS in its mise.toml [env], and they are
composed onto the delivered file as RF04's ignore_words, in a
temporary directory and never the tree. Unset is the empty list, and
the delivered file is handed over as it is. A token that is not a bare
word fails the task: the value names words and nothing else.

Run in the repository's root, with sqlfluff on PATH; stdlib only.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path

from belt import findings, pg_snapshots, selections, typed_std
from belt.rust_task import belt

EXIT_RED = 1
# sqlfluff fix's status for violations it left; its fixes are written.
VIOLATIONS_LEFT = 1
# The tool's arguments, per mode, before the config and the files.
MODES = {"lint": ["lint"], "fix": ["fix"]}
# The repository's keyword-named columns, declared in its mise.toml.
INPUT = "ORG_SQL_KEYWORD_COLUMNS"
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class NotAWordError(ValueError):
    """ORG_SQL_KEYWORD_COLUMNS holds a token that is not a word."""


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


def keyword_columns(value: str) -> list[str]:
    """Read the repository's keyword-named columns from the input's value.

    Returns:
        Each comma-separated token, trimmed, blanks dropped; empty when
        the value is.

    Raises:
        NotAWordError: A token is not a bare word.

    """
    words = [token.strip() for token in value.split(",")]
    for word in words:
        if word and not WORD.fullmatch(word):
            raise NotAWordError(word)
    return [word for word in words if word]


def composed(rules: str, columns: list[str]) -> str:
    """Compose the delivered config with RF04's ignore_words.

    Returns:
        The config sqlfluff is handed: the delivered rules, then RF04's
        section naming the columns.

    """
    return (
        f"{rules}\n"
        f"# Composed from {INPUT}; declared in this repo's mise.toml.\n"
        "[sqlfluff:rules:references.keywords]\n"
        f"ignore_words = {','.join(columns)}\n"
    )


def sqlfluff(mode: str, linted: list[str], skipped: int, config: Path) -> int:
    """Run sqlfluff over the files under the one config it is handed.

    Returns:
        `fix`: 0 for violations left, else sqlfluff's status. `lint`: 0
        with the count said, or EXIT_RED with a finding. EXIT_RED when
        there is no sqlfluff.

    """
    argv = [
        typed_std.on_path("sqlfluff"),
        *MODES[mode],
        "--config",
        str(config),
        "--ignore-local-config",
    ]
    try:
        status = subprocess.run([*argv, *linted], check=False).returncode
    except FileNotFoundError:
        findings.finding("", "sqlfluff is not on PATH — run: mise install")
        return EXIT_RED
    if mode == "fix":
        return 0 if status == VIOLATIONS_LEFT else status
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
        0 on a skip or a pass, the derivation's status when it is red
        (a value of ORG_SQL_KEYWORD_COLUMNS that is not words said
        beside it), EXIT_RED on a lint finding or such a value,
        `fix`'s status from `sqlfluff`; argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt sql-lint", description="sqlfluff over the repository's own SQL"
    )
    parser.add_argument("mode", choices=("fix", "lint"))
    args = parser.parse_args(argv, namespace=Args())
    status, linted, skipped = selected(args.mode)
    if linted is None and status == 0:
        return status
    try:
        columns = keyword_columns(os.environ.get(INPUT, ""))
    except NotAWordError as err:
        findings.finding(
            "",
            f'{INPUT} holds "{err}", which is not a word',
            ['expected a comma-separated list of column names, e.g. "year,zone"'],
        )
        return status or EXIT_RED
    if linted is None:
        return status
    delivered = belt() / "sqlfluff.cfg"
    if not columns:
        return sqlfluff(args.mode, linted, skipped, delivered)
    with tempfile.TemporaryDirectory() as tmp:
        config = Path(tmp) / "sqlfluff.cfg"
        config.write_text(
            composed(delivered.read_text(encoding="utf-8"), columns), encoding="utf-8"
        )
        return sqlfluff(args.mode, linted, skipped, config)
