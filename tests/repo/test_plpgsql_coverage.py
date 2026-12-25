"""The PL/pgSQL coverage leg against a real Postgres (#1547, #2163, #2169).

These rows start the database image docker/plpgsql-coverage-image.toml
pins, with plpgsql_check, and run the helper's `collect` against it from
the canon's tree, then `totals` and the floor's `hold` over what it
wrote. The helper's rows on a stub `psql` are
tests/unit/test_plpgsql_coverage.py's.
"""

import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

import pytest

from belt import coverage_floor as cf
from belt import fetch_images, launcher
from belt import plpgsql_coverage as pc
from belt.decoded import as_object, as_str, load_toml
from tests.repo import support as repo_support
from tests.support.plpgsql_coverage import TASK, as_the_child, totals

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from tests.support import shared as support


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")

CANON = repo_support.CANON
# The database the real rows start (#2163): the org's image, digest-pinned.
IMAGE_PIN = CANON / "docker" / "plpgsql-coverage-image.toml"
# The image's own preloads, then the extension's, and the profiler on.
POSTGRES = (
    "postgres",
    "-c",
    "shared_preload_libraries=pg_stat_statements,pgaudit,plpgsql,plpgsql_check",
    "-c",
    "plpgsql_check.profiler=on",
)
# Seconds the database may take to start; its image is already fetched.
READY = 120

# The fixture schema every real database is built from: one function
# with two branches, clean under every static check plpgsql_check has.
FIXTURE = """\
CREATE FUNCTION public.sign(n integer) RETURNS integer
  LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
  IF n > 0 THEN
    RETURN 1;
  ELSE
    RETURN -1;
  END IF;
END
$$;
"""
# A function with every kind of branch plpgsql_check counts: an IF
# with an ELSIF and its implicit else, a CASE with its else, a FOR and
# a WHILE, and a block with its exception handler (#2169).
KIND = """\
CREATE FUNCTION public.kind(n integer) RETURNS text
  LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE
  r text := 'z';
BEGIN
  IF n > 0 THEN
    r := 'p';
  ELSIF n < 0 THEN
    r := 'n';
  END IF;
  CASE n
    WHEN 1 THEN r := r || '1';
    WHEN 2 THEN r := r || '2';
    ELSE NULL;
  END CASE;
  FOR i IN 1..n LOOP
    r := r || 'x';
  END LOOP;
  WHILE n > 5 LOOP
    r := r || 'w';
  END LOOP;
  BEGIN
    PERFORM 1 / (n - 3);
  EXCEPTION WHEN division_by_zero THEN
    r := r || 'd';
  END;
  RETURN r;
END
$$;
"""
# A second function, for the database set that never runs it.
IDLE = """\
CREATE FUNCTION public.idle() RETURNS integer
  LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
  RETURN 0;
END
$$;
"""


def pinned_image() -> str:
    """Read the image the real rows run on.

    Returns:
        The image reference, tag and digest.

    """
    pin = as_object(load_toml(IMAGE_PIN.read_bytes()), "the pin")
    return as_str(pin["image"], "the pin's image")


# The leg on a real Postgres with plpgsql_check (#2163).
#
# One container from the digest-pinned org image serves every row;
# each row makes databases of its own, so no row reads another's
# profile (plpgsql_check keys its profile by database).


@dataclass(frozen=True)
class Server:
    """The container a module's real-database rows share."""

    container: str
    make_env: support.Env

    def environment(self) -> dict[str, str]:
        """Build the environment the container's clients run in.

        Returns:
            The `env` fixture's, with docker reachable.

        """
        return self.make_env(tools=("docker",), MISE_TASK_NAME=TASK)

    def client(self) -> list[str]:
        """Name the client a container-hosted suite's teardown names (#2114).

        Returns:
            The client's words.

        """
        return [
            "docker",
            *("exec", "-i", self.container, "psql"),
            *("-h", "127.0.0.1", "-U", "postgres"),
        ]

    def sql(self, database: str, text: str) -> str:
        """Run SQL in one database, as the suite does.

        Returns:
            What psql printed.

        """
        done = subprocess.run(
            [
                *self.client(),
                *("-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1"),
                *("-d", database),
            ],
            input=text,
            env=self.environment(),
            capture_output=True,
            text=True,
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    def database(self, *schema: str) -> str:
        """Make a database of the row's from the fixture schema.

        Returns:
            Its name.

        """
        name = f"row_{os.urandom(6).hex()}"
        self.sql("postgres", f"CREATE DATABASE {name};")
        self.sql(name, "".join(schema or (FIXTURE,)))
        return name

    def ready(self) -> None:
        """Wait until the database takes connections over TCP.

        Raises:
            AssertionError: it took no connection in time.

        """
        # Over TCP: the image's first start serves its socket only while
        # it initialises, then restarts; the TCP listener is the last one.
        for _ in range(READY * 2):
            ready = subprocess.run(
                [
                    "docker",
                    "exec",
                    self.container,
                    "pg_isready",
                    "-q",
                    *("-h", "127.0.0.1", "-U", "postgres"),
                ],
                env=self.environment(),
                capture_output=True,
            )
            if ready.returncode == 0:
                return
            time.sleep(0.5)
        msg = f"the database took no connection within {READY} s"
        raise AssertionError(msg)

    def remove(self) -> None:
        """Remove the container and its databases with it."""
        subprocess.run(
            ["docker", "rm", "--force", self.container],
            env=self.environment(),
            capture_output=True,
        )


@pytest.fixture(scope="module")
def server(env: support.Env) -> Iterator[Server]:
    """Fetch the image, start the database, remove it after.

    The start never pulls, so one that fails is never a fetch (#3227):
    an image the registry does not give is `fetch`'s refusal, by name.

    Yields:
        The server, once it takes connections.

    Raises:
        AssertionError: it did not start, or took no connection in
            time; docker's own words are the message.

    """
    up = Server(f"plpgsql-coverage-{os.getpid()}-{os.urandom(4).hex()}", env)
    image = pinned_image()
    fetch_images.fetch([image], up.environment())
    started = subprocess.run(
        [
            "docker",
            "run",
            *("--pull", "never"),
            "--detach",
            "--rm",
            "--name",
            up.container,
            "--env",
            "POSTGRES_HOST_AUTH_METHOD=trust",
            image,
            *POSTGRES,
        ],
        env=up.environment(),
        capture_output=True,
        text=True,
    )
    if started.returncode != 0:
        msg = f"the database did not start: {started.stderr}"
        raise AssertionError(msg)
    try:
        up.ready()
        yield up
    finally:
        up.remove()


@pytest.fixture
def served(server: Server, monkeypatch: pytest.MonkeyPatch) -> Server:
    """Run the row as the teardown does, against the real database.

    Returns:
        The server.

    """
    as_the_child(monkeypatch, server.environment(), CANON)
    return server


def teardown(server: Server, database: str) -> list[str]:
    """Name the teardown's collect from one real database.

    Returns:
        The argv.

    """
    return ["collect", f"dbname={database}", "--", *server.client()]


def two_databases(server: Server) -> tuple[str, str]:
    """Run a different branch of sign in each of two databases.

    Returns:
        The two databases.

    """
    ahead, behind = server.database(), server.database()
    server.sql(ahead, "SELECT public.sign(1);")
    server.sql(behind, "SELECT public.sign(-1);")
    return ahead, behind


def test_two_databases_merge_to_one_database_running_both(
    served: Server,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each branch in its own database reads as one database running both."""
    both = served.database()
    served.sql(both, "SELECT public.sign(1); SELECT public.sign(-1);")
    alone, two = tmp_path / "alone", tmp_path / "two"
    monkeypatch.setenv("ORG_PLPGSQL_COVERAGE", str(alone))
    assert pc.main(teardown(served, both)) == 0
    monkeypatch.setenv("ORG_PLPGSQL_COVERAGE", str(two))
    for database in two_databases(served):
        assert pc.main(teardown(served, database)) == 0
    capfd.readouterr()
    single = pc.main(["totals", "leg", str(alone)])
    single_out, single_err = capfd.readouterr()
    merged = pc.main(["totals", "leg", str(two)])
    out, err = capfd.readouterr()
    assert (single, merged) == (0, 0), single_err + err
    assert single_out == out == "plpgsql 100.00\nplpgsql-branches 100.00\n"
    assert (
        "leg: plpgsql: sign(integer): statements 4 of 4 (100.00%),"
        " branches 2 of 2 (100.00%)\n"
    ) in err


def test_coverage_check_holds_the_branch_floor_over_two_databases(
    served: Server,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """coverage:check holds each leg, the branch one too (#2169)."""
    reports = tmp_path / "reports"
    monkeypatch.setenv("ORG_PLPGSQL_COVERAGE", str(reports))
    for database in two_databases(served):
        assert pc.main(teardown(served, database)) == 0
    status = pc.main(["totals", "leg", str(reports)])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out == "plpgsql 100.00\nplpgsql-branches 100.00\n"
    floor = tmp_path / ".coverage-floor"
    # Each leg on its own line (#2143): the branch line apart from the
    # statement one, so the row shows which line stands.
    text = cf.render(
        {
            "plpgsql": cf.fresh(Decimal("82.0")),
            "plpgsql-branches": cf.fresh(Decimal("60.0")),
        },
        "v1.0.0",
    )
    floor.write_text(text)
    status = launcher.ended(
        lambda: cf.hold(floor, "coverage:check", out, frozenset({cf.GATE_JOB}))
    )
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == (
        "coverage:check: plpgsql leg holds its floor 80.0 (100.00%)\n"
        "coverage:check: plpgsql-branches leg holds its floor 58.0 (100.00%)\n"
    )


def test_the_branches_counted_are_the_extensions_own(
    served: Server,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """KIND's branches taken over its branches: plpgsql_check's own figure."""
    one = served.database(KIND)
    served.sql(one, "SELECT public.kind(1), public.kind(-1);")
    own = served.sql(
        one,
        "CREATE EXTENSION IF NOT EXISTS plpgsql_check;"
        " SELECT plpgsql_coverage_branches('public.kind(integer)');",
    )
    reports = tmp_path / "reports"
    monkeypatch.setenv("ORG_PLPGSQL_COVERAGE", str(reports))
    assert pc.main(teardown(served, one)) == 0
    status = pc.main(["totals", "leg", str(reports)])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert own == "0.5\n"
    assert out == "plpgsql 80.00\nplpgsql-branches 50.00\n"


def test_two_concurrent_collects_leave_two_reports(
    served: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Teardowns at the same moment write a report each."""
    ahead, behind = served.database(), served.database()
    reports = tmp_path / "reports"
    monkeypatch.setenv("ORG_PLPGSQL_COVERAGE", str(reports))
    client = tuple(served.client())
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(
            pool.map(lambda name: pc.collect(f"dbname={name}", client), (ahead, behind))
        )
    assert len(list(reports.glob("database-*.json"))) == 2


def test_a_function_no_database_runs_is_red_by_name(
    served: Server,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Idle is in both databases and run in neither.

    regprocedure names a function on the search path without its
    schema, as the listing prints it.
    """
    ahead = served.database(FIXTURE, IDLE)
    behind = served.database(FIXTURE, IDLE)
    served.sql(ahead, "SELECT public.sign(1);")
    served.sql(behind, "SELECT public.sign(-1);")
    reports = tmp_path / "reports"
    monkeypatch.setenv("ORG_PLPGSQL_COVERAGE", str(reports))
    for database in (ahead, behind):
        assert pc.main(teardown(served, database)) == 0
    status = totals(reports)
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        1,
        "",
        (
            "leg: plpgsql: idle(): none of its 2 statements ran in any"
            " of the 2 databases measured — a function no test runs is red,"
            " whatever the total\n"
        ),
    )


# Two functions whose names hold a tab and a newline (#2665): psql's
# text rows split on either, so the listing read them as other fields
# and other rows.
NAMED = """\
CREATE FUNCTION public."a\tb"(n integer) RETURNS integer
  LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
  RETURN n;
END
$$;
CREATE FUNCTION public."c\nd"(n integer) RETURNS integer
  LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
  RETURN n;
END
$$;
"""

# A trigger function on two tables, its one warning the same on each,
# and a trigger function on none, whose static check (relid 0) raises.
TRIGGERS = """\
CREATE TABLE public.one (n integer);
CREATE TABLE public.two (n integer);
CREATE FUNCTION public.stamp() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  unused integer;
BEGIN
  NEW.n := 1;
  RETURN NEW;
END
$$;
CREATE TRIGGER one_stamp BEFORE INSERT ON public.one
  FOR EACH ROW EXECUTE FUNCTION public.stamp();
CREATE TRIGGER two_stamp BEFORE INSERT ON public.two
  FOR EACH ROW EXECUTE FUNCTION public.stamp();
CREATE FUNCTION public.loose() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RETURN NEW;
END
$$;
"""


def collected(served: Server, database: str, reports: Path) -> pc.Report:
    """Collect one real database and read the report it wrote.

    Returns:
        The report.

    """
    assert pc.main(teardown(served, database)) == 0
    (written,) = reports.glob("*.json")
    report = pc.read_report(written)
    assert isinstance(report, pc.Report), report
    return report


def test_a_name_with_a_tab_or_a_newline_reads_intact(
    served: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each is a reading under its exact signature, never a failed listing."""
    reports = tmp_path / "reports"
    monkeypatch.setenv("ORG_PLPGSQL_COVERAGE", str(reports))
    report = collected(served, served.database(NAMED), reports)
    assert [(type(f), f.function) for f in report.functions] == [
        (pc.Reading, '"a\tb"(integer)'),
        (pc.Reading, '"c\nd"(integer)'),
    ]


def test_one_function_whose_check_raises_leaves_the_others_read(
    served: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The raising function is unreadable by the extension's words alone.

    The trigger function is checked against each of its two tables, and
    the warning both checks give is one finding.
    """
    reports = tmp_path / "reports"
    monkeypatch.setenv("ORG_PLPGSQL_COVERAGE", str(reports))
    report = collected(served, served.database(FIXTURE, TRIGGERS), reports)
    read = {f.function: f for f in report.functions}
    assert read.pop("loose()") == pc.Unreadable("loose()", "missing trigger relation")
    stamp = read.pop("stamp()")
    assert isinstance(stamp, pc.Reading), stamp
    said = [(g.level, g.message) for g in stamp.findings]
    assert said == [("warning", 'unused variable "unused"')]
    sign = read.pop("sign(integer)")
    assert isinstance(sign, pc.Reading), sign
    assert (sign.findings, read) == ((), {})
