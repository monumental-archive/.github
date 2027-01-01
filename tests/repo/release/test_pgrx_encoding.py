"""The block that heads an extension's scripts, on a real Postgres (#3959).

A scratch extension of SQL alone is installed in the server of
tests/repo/conftest.py, its scripts headed by release/pgrx/floor.sh as
the build heads a release's. 1.1.0 is the release; 1.0.0 is one from
before the block, so a database of any encoding takes it.
"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

EXT = "encoding_demo"
SCRIPTS = {
    f"{EXT}.control": "default_version = '1.1.0'\n",
    f"{EXT}--1.0.0.sql": "CREATE FUNCTION one() RETURNS int LANGUAGE sql\n"
    "  AS 'SELECT 1';\n",
    f"{EXT}--1.0.0--1.1.0.sql": "CREATE FUNCTION two() RETURNS int LANGUAGE sql\n"
    "  AS 'SELECT 2';\n",
    f"{EXT}--1.1.0.sql": "CREATE FUNCTION one() RETURNS int LANGUAGE sql\n"
    "  AS 'SELECT 1';\n"
    "CREATE FUNCTION two() RETURNS int LANGUAGE sql\n"
    "  AS 'SELECT 2';\n",
}
# The oldest server the org builds for, so the floor says nothing here.
FLOOR = ("15.0", "150000")
VERSION = "SELECT extversion FROM pg_extension WHERE extname = 'encoding_demo';"


@pytest.fixture(scope="module")
def installed(
    server: repo_support.Server,
    env: support.Env,
    tmp_path_factory: pytest.TempPathFactory,
) -> repo_support.Server:
    """Head the scratch extension's scripts, and copy it into the server.

    Returns:
        The server, which offers the extension.

    """
    extdir: Path = tmp_path_factory.mktemp("extension")
    for name, text in SCRIPTS.items():
        (extdir / name).write_text(text)
    floor = repo_support.RELEASE / "pgrx" / "floor.sh"
    subprocess.run(
        [support.tool("bash"), str(floor), str(extdir), "1.1.0", *FLOOR],
        env=env(),
        check=True,
    )
    shared = server.sql(
        "postgres", "SELECT setting FROM pg_config WHERE name = 'SHAREDIR';"
    ).strip()
    for name in SCRIPTS:
        subprocess.run(
            [
                *("docker", "cp", str(extdir / name)),
                f"{server.container}:{shared}/extension/{name}",
            ],
            env=server.environment(),
            check=True,
        )
    return server


def encoded(server: repo_support.Server, encoding: str) -> str:
    """Make a database of an encoding, in the locale every encoding takes.

    Returns:
        Its name.

    """
    return server.database(
        options=f"ENCODING '{encoding}' LOCALE_PROVIDER libc LOCALE 'C'"
        " TEMPLATE template0"
    )


def refusal(encoding: str) -> str:
    """Spell what a script says in a database of an encoding but UTF8.

    Returns:
        The first line psql prints.

    """
    return (
        f"ERROR:  {EXT} 1.1.0 needs a database whose encoding is UTF8;"
        f" the encoding of this one is {encoding}."
    )


@pytest.mark.parametrize("encoding", ["LATIN1", "SQL_ASCII"])
def test_an_install_outside_utf8_is_refused(
    installed: repo_support.Server, encoding: str
) -> None:
    """CREATE EXTENSION fails in words that name both encodings."""
    database = encoded(installed, encoding)
    result = installed.psql(database, f"CREATE EXTENSION {EXT};")
    assert result.returncode != 0
    assert result.stderr.splitlines()[0] == refusal(encoding)
    assert not installed.sql(database, VERSION)


def test_an_install_in_utf8_succeeds(installed: repo_support.Server) -> None:
    """The block is silent there, and the script after it runs."""
    database = encoded(installed, "UTF8")
    result = installed.psql(database, f"CREATE EXTENSION {EXT}; SELECT one(), two();")
    assert (result.returncode, result.stdout, result.stderr) == (0, "1|2\n", "")


def test_an_update_outside_utf8_is_refused(installed: repo_support.Server) -> None:
    """A database that took the release before the block keeps it."""
    database = encoded(installed, "LATIN1")
    installed.sql(database, f"CREATE EXTENSION {EXT} VERSION '1.0.0';")
    result = installed.psql(database, f"ALTER EXTENSION {EXT} UPDATE TO '1.1.0';")
    assert result.returncode != 0
    assert result.stderr.splitlines()[0] == refusal("LATIN1")
    assert installed.sql(database, VERSION) == "1.0.0\n"
