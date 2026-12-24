"""The bodies of lint:sql and fix:sql, run by their tasks (#2191).

Usage:
  belt sql-lint lint
  belt sql-lint fix

Both hand sqlfluff the tracked SQL (vendor/ left out) under the
delivered config, `mise/sqlfluff.cfg` in the package's own tree, and
leave out the pg-schema snapshots the belt owns (#1240):
`fix:pg-schema` writes each as pgrx emits it, so sqlfluff's findings
there are a red no edit can clear, and its fixes would make
`lint:pg-schema` red. Which files those are is belt/pg_snapshots.py's
one derivation; one that cannot be made is refused before sqlfluff
runs, never reading as "the belt owns nothing", and a value of
ORG_SQL_KEYWORD_COLUMNS that is not words is refused beside it (#2500).

No SQL tracked is a skip, said before the snapshots are derived;
only the belt's snapshots tracked is a skip that says so.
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
temporary file and never the tree. Unset is the empty list, and
the delivered file is handed over as it is. A token that is not a bare
word fails the task: the value names words and nothing else.

Run in the repository's root, with sqlfluff on PATH; stdlib only.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import tempfile
from pathlib import Path

from belt import decoded, findings, pg_snapshots, selections, tool_run
from belt.skipped import skipped
from belt.tree import MISE

# sqlfluff fix's status for violations it left; its fixes are written.
VIOLATIONS_LEFT = 1
# The tool's arguments, per mode, before the config and the files.
MODES = {"lint": ["lint"], "fix": ["fix"]}
# The repository's keyword-named columns, declared in its mise.toml.
INPUT = "ORG_SQL_KEYWORD_COLUMNS"
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class Args(argparse.Namespace):
    """The command's one argument, typed as parsed."""

    mode: str


def linted(files: list[str], owned: list[pg_snapshots.Snapshot]) -> list[str]:
    """Choose the tracked SQL sqlfluff is handed: the belt's snapshots left out.

    Returns:
        The files, in order.

    """
    paths = {each.path for each in owned}
    return [file for file in files if file not in paths]


def keyword_columns() -> list[str]:
    """Read the repository's keyword-named columns from ORG_SQL_KEYWORD_COLUMNS.

    Returns:
        Each comma-separated token, trimmed, blanks dropped (empty when
        the value is).

    Raises:
        findings.RefusedError: a token is not a bare word.

    """
    words = [token.strip() for token in os.environ.get(INPUT, "").split(",")]
    for word in words:
        if word and not WORD.fullmatch(word):
            raise findings.RefusedError(
                f'{INPUT} holds "{word}", which is not a word',
                ['expected a comma-separated list of column names, e.g. "year,zone"'],
            )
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


def sqlfluff(mode: str, files: list[str], left: int, config: Path) -> int:
    """Run sqlfluff over the files under the one config it is handed.

    Returns:
        `fix`: 0 for violations left, else sqlfluff's status. `lint`: 0
        with the count said.

    Raises:
        findings.RefusedError: there is no sqlfluff, or `lint` found.

    """
    argv = [
        "sqlfluff",
        *MODES[mode],
        "--config",
        str(config),
        "--ignore-local-config",
    ]
    if shutil.which("sqlfluff") is None:
        raise findings.RefusedError("sqlfluff is not on PATH — run: mise install")
    status = tool_run.over(argv, files)
    if mode == "fix":
        return 0 if status == VIOLATIONS_LEFT else status
    if status != 0:
        raise findings.RefusedError(
            "findings above — run fix:sql for the fixable ones; the rest by hand"
        )
    print(
        f"lint:sql: {len(files)} file(s) linted,"
        f" {left} pg-schema snapshot(s) left to lint:pg-schema"
    )
    return 0


def main(argv: list[str]) -> int:
    """Run sqlfluff over the tracked SQL the belt does not own.

    Returns:
        0 on a skip or a pass, `fix`'s status from `sqlfluff`;
        argparse's 2 on a usage error. A lint finding or no sqlfluff is
        `sqlfluff`'s refusal.

    Raises:
        ExceptionGroup: the snapshots cannot be derived, or
            ORG_SQL_KEYWORD_COLUMNS holds a token that is not a word,
            one `findings.RefusedError` for each.

    """
    parser = argparse.ArgumentParser(
        prog="belt sql-lint", description="sqlfluff over the repository's own SQL"
    )
    parser.add_argument("mode", choices=("fix", "lint"))
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    files = selections.selected("sql")
    if not files:
        return skipped("no SQL tracked")
    # Neither input needs the other, so each one refused is said (#2500).
    refused: list[findings.RefusedError] = []
    owned: list[pg_snapshots.Snapshot] | None = None
    columns: list[str] | None = None
    try:
        owned = pg_snapshots.derive()
    except findings.RefusedError as err:
        refused.append(err)
    try:
        columns = keyword_columns()
    except findings.RefusedError as err:
        refused.append(err)
    # Each input left unread added its refusal.
    if owned is None or columns is None:
        raise ExceptionGroup("lint:sql cannot read what it lints by", refused)
    chosen = linted(files, owned)
    left = len(files) - len(chosen)
    if not chosen:
        counted = f" ({left} pg-schema snapshot(s))" if args.mode == "lint" else ""
        return skipped(f"only belt-owned SQL tracked{counted}")
    delivered = MISE / "sqlfluff.cfg"
    if not columns:
        return sqlfluff(args.mode, chosen, left, delivered)
    rules = decoded.load_text(delivered.read_bytes())
    with tempfile.NamedTemporaryFile("w") as config:
        config.write(composed(rules, columns))
        config.flush()
        return sqlfluff(args.mode, chosen, left, Path(config.name))
