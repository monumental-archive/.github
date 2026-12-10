"""Table tests for the PL/pgSQL coverage leg (#1547).

Two tables. The helper's rows run `belt/plpgsql_coverage.py collect`
against a stub `psql` that answers with planted figures, then `totals`
over the report it wrote, and assert the exact messages. The leg's rows
run `coverage:check`'s own file (#2189) in a planted git tree whose
`test` task calls the real helper in its teardown position, so a row
states the database's figures and asserts what the gate does with them.

The leg searches no file (#1666): which legs a floor holds is the
floor's own `legs:` record, and a report written by the suite's
teardown is the plpgsql leg's answer. So the clause is written whole
here, and the rows plant it where a search would have switched the leg
on.
"""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, Protocol

import pytest

from belt import coverage_floor as cf
from belt import launcher, pytest_env
from belt import plpgsql_coverage as pc
from belt.decoded import as_object, as_str, load_json, load_toml
from belt.testing.typed_pytest import fixture
from tests import support, test_coverage_tasks

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

# The reports two collects write, and the databases the real-server row
# tears down.
COLLECTS = 2
DATABASES = 2

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "leg"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


CANON = support.CANON
BELT = CANON / "mise"
CONFIG = load_toml((BELT / "config.toml").read_bytes())
TASKS = as_object(CONFIG["tasks"], "the belt's [tasks]")

CLAUSE = "LANGUAGE plpgsql"

PRELOAD = "pg_stat_statements,plpgsql,plpgsql_check"

# The repository's psql (#2665): each start logged, then the database's
# one answer the row planted in STUB_DIR, or the error it planted, on
# stderr with psql's non-zero exit.
PSQL = """\
#!/usr/bin/env bash
echo started >> "${STUB_DIR}/started"
if [[ -n ${STUB_FAIL:-} ]]; then
  echo "${STUB_FAIL}" >&2
  exit 2
fi
cat "${STUB_DIR}/answer"
"""

# `mise tasks ls --hidden --json`: the planted test task, or none.
MISE = """\
#!/usr/bin/env bash
[[ $* == "tasks ls --hidden --json" ]] || exit 1
if [[ -f ${STUB_TASK} ]]; then echo '[{"name": "test"}]'; else echo '[]'; fi
"""


# The body a planted function holds unless its row names another.
PLAIN = "BEGIN RETURN 1; END"


def answered(function: str, figures: str) -> dict[str, object]:
    """Write one function's reading as the database answers it (#2665).

    `figures` are its statements, the statements that ran, the branches
    taken, and its branches; the first <ran> statements ran, and the
    first <taken> branches, each once, all of them the first
    statement's.

    Returns:
        The function's object in the answer.

    """
    count, ran, taken, branches = (int(figure) for figure in figures.split())
    return {
        "function": function,
        "statement_count": count,
        "ran": list(range(1, ran + 1)),
        "branches": [
            {"stmtid": 1, "branch_num": number, "exec_count": int(number <= taken)}
            for number in range(1, branches + 1)
        ],
        "findings": [],
        "source": PLAIN,
    }


# Two functions: 4 of 5 statements and both branches of its IF, then 5
# of 10 statements and 2 of its 4 branches. Statements: 9 of 15, 60.00%.
# Branches: 4 of 6, 66.66%, truncated, never rounded up.
GUARD_READ = answered("public.guard()", "5 4 2 2")
STAMP_READ = answered("public.stamp(integer)", "10 5 2 4")
TWO = (GUARD_READ, STAMP_READ)

GUARD = (
    "{label}: plpgsql: public.guard(): statements 4 of 5 (80.00%),"
    " branches 2 of 2 (100.00%)\n"
)
STAMP = (
    "{label}: plpgsql: public.stamp(integer): statements 5 of 10 (50.00%),"
    " branches 2 of 4 (50.00%)\n"
)
TOTAL = (
    "{label}: plpgsql: total statements 9 of 15 (60.00%), branches 4 of 6 (66.66%)\n"
)
TWO_REPORT = GUARD + STAMP + TOTAL

# A source digest, as a report records one (#2163).
SOURCE = "0" * 64

# A function with no branch: no IF, CASE, loop or exception handler.
TOUCH = answered("public.touch()", "2 2 0 0")
TOUCH_LINE = (
    "{label}: plpgsql: public.touch(): statements 2 of 2 (100.00%), branches none\n"
)


@dataclass(frozen=True)
class Database:
    """What a row's stub database answers.

    `functions` are its readings, in the answer's order; `answer`
    replaces the whole answer, verbatim; `env` the stub's own knobs.
    """

    functions: tuple[dict[str, object], ...]
    profiler: str = "on"
    preload: str = PRELOAD
    answer: str | None = None
    env: dict[str, str] = field(default_factory=dict[str, str])

    def document(self) -> str:
        """Write the database's one answer.

        Returns:
            The JSON document, or the row's own answer.

        """
        if self.answer is not None:
            return self.answer
        answer = {
            "profiler": self.profiler,
            "preload": self.preload,
            "functions": list(self.functions),
        }
        return json.dumps(answer)


def plant_stubs(tmp: Path, database: Database) -> tuple[Path, Path]:
    """Write the stub tools and the database's planted answer.

    Returns:
        The stub directory and the answer directory.

    """
    stubs = tmp / "stubs"
    answers = tmp / "answers"
    stubs.mkdir()
    answers.mkdir()
    for name, text in (("psql", PSQL), ("mise", MISE)):
        (stubs / name).write_text(text)
        (stubs / name).chmod(0o755)
    (answers / "answer").write_text(database.document())
    return stubs, answers


def stub_env(
    stubs: Path, answers: Path, *, env: support.Env, **planted: str
) -> dict[str, str]:
    """Build a row's environment: the stubs first on PATH.

    Returns:
        The environment.

    """
    environ = env(MISE_TASK_NAME=TASK)
    return (
        environ
        | {
            "PATH": f"{stubs}{os.pathsep}{environ.get('PATH', '')}",
            "ORG_PYTHON": sys.executable,
            "ORG_BELT_DIR": str(BELT),
            "STUB_DIR": str(answers),
        }
        | planted
    )


def run(
    argv: list[str], env: dict[str, str], cwd: Path, stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a command and capture its output as text.

    Returns:
        The finished process.

    """
    return subprocess.run(
        argv,
        cwd=cwd,
        env=env,
        input=stdin,
        capture_output=True,
        text=True,
    )


def as_the_child(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], cwd: Path
) -> None:
    """Give the helper's in-process call the environment a child had (#1711).

    The environment a script row handed the child is this process's for
    the call, cleared and set, so the helper starts the stub psql it
    finds on that PATH, as the child did.
    """
    for name in list(os.environ):
        monkeypatch.delenv(name)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(cwd)


class Teardown(NamedTuple):
    """Whether the suite's teardown collects, and over how many databases."""

    collects: bool = True
    databases: int = 1


# The suite every row has unless it names another: it collects once.
COLLECTS_ONCE = Teardown()


def measured_run(
    tmp: Path,
    env: dict[str, str],
    *,
    python: bool,
    teardown: Teardown,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Leave `tmp`'s run directory as a suite run through `measured` does (#1667).

    `python` plants the rc file and coverage.py's data the stub
    `coverage` reads; `teardown.collects` runs the suite's teardown in
    `tmp`'s tree, the helper called in-process (#1711), with the
    ORG_PLPGSQL_COVERAGE `measured` names in the run, once for each of
    `teardown.databases` (#2163).

    """
    run_dir, tree = tmp / "run", tmp / "tree"
    run_dir.mkdir(parents=True)
    if python:
        (run_dir / "python").mkdir()
        (run_dir / "coverage.rc").write_text("[run]\n")
        (run_dir / "python" / ".coverage.stub").write_text("")
    for _ in range(teardown.databases if teardown.collects else 0):
        report = {"ORG_PLPGSQL_COVERAGE": str(run_dir / "plpgsql-coverage")}
        as_the_child(monkeypatch, env | report, tree)
        assert pc.main(COLLECT) == 0


# The teardown's call, naming no client.
COLLECT = ["collect", "postgres://stub"]


@dataclass(frozen=True)
class Planted:
    """A planted stub database: its answers and where reports go."""

    answers: Path
    reports: Path

    def report(self) -> Path:
        """Name the one report a collection wrote.

        Returns:
            The report's path.

        """
        (written,) = self.reports.glob("*.json")
        return written


@fixture
def plant(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> Callable[[Database], Planted]:
    """Plant a stub database and set the teardown's environment.

    Returns:
        A function that plants one database, in a directory of its own,
        and makes this process's environment and directory the child's.

    """

    def planting(database: Database) -> Planted:
        tmp = Path(tempfile.mkdtemp(dir=tmp_path))
        stubs, answers = plant_stubs(tmp, database)
        reports = tmp / "reports"
        environ = stub_env(
            stubs,
            answers,
            **({"ORG_PLPGSQL_COVERAGE": str(reports)} | database.env),
            env=env,
        )
        as_the_child(monkeypatch, environ, tmp)
        return Planted(answers, reports)

    return planting


def finding(line: int | None, level: str, message: str) -> dict[str, object]:
    """Write one static-check finding as the database answers it.

    Returns:
        The finding's object.

    """
    return {"line": line, "level": level, "message": message}


# A refusal with several reasons: one line saying how many, then each.
TWO_REASONS = "leg: plpgsql: the reports are not a measurement, for 2 reasons\n"

LINT_RED = (
    TWO_REASONS + "  {function}: line {line}: {level}: {message}\n"
    "  {count} static-check finding(s) — plpgsql_check reads each"
    " as a body that cannot do what it says\n"
)

REASON = "-- the RAISE ends the guard, so the RETURN after it never runs"
OPTIONS_OFF = "-- @plpgsql_check_options: extra_warnings = false"
BODY = "\nBEGIN\n  RAISE EXCEPTION 'no';\n  RETURN NULL;\nEND\n"

OWN = "(the repository's own client)"
REMEDY = (
    "pass the client after --, for example:"
    " collect <conninfo> -- docker exec -i <container> psql"
)

UNREADABLE = (
    TWO_REASONS + "  plpgsql_check cannot read public.stamp(integer):"
    " cache lookup failed\n"
    "  1 function(s) unreadable — a function the extension"
    " cannot read is never dropped from the total\n"
)
FAILED = "leg: plpgsql: the teardown's collection failed: {why}\n"
ANSWERED = "unreadable answer from the database: {what}"
NO_REPORT = (
    "leg: plpgsql: the test task wrote no report — its teardown must"
    " call belt plpgsql-coverage collect while ORG_PLPGSQL_COVERAGE is set\n"
)
TOTALLED = "plpgsql 60.00\nplpgsql-branches 66.66\n"
NO_REASON = (
    "leg: plpgsql: public.guard(): line {line}: suppression"
    " `extra_warnings = false` has no reason — the comment line"
    " directly above it says why\n"
)
EXTENSION_ABSENT = 'ERROR:  extension "plpgsql_check" is not available'
UNREACHED = 'FATAL:  database "stub" does not exist'
MISSING_CLIENT = "/nonexistent/client"


def as_json(document: object) -> str:
    """Write a planted report's text.

    Returns:
        The document as JSON.

    """
    return json.dumps(document)


class Collected(NamedTuple):
    """A row: the database, the teardown's argv, then what `totals` says."""

    name: str
    database: Database
    collect: list[str]
    status: int
    stdout: str
    stderr: str


class Merged(NamedTuple):
    """A row: the database, the teardowns, then what `totals` says."""

    name: str
    database: Database
    collects: int
    status: int
    stdout: str
    stderr: str


# Each row: the database, the teardown's argv, then what `totals` over
# the report it wrote returns, prints and says.
COLLECTED = [
    Collected(
        "two functions weighted",
        Database(TWO),
        COLLECT,
        0,
        TOTALLED,
        TWO_REPORT.format(label="leg"),
    ),
    Collected(
        "a function with no branch adds none to the branch total",
        Database((*TWO, TOUCH)),
        COLLECT,
        0,
        "plpgsql 64.70\nplpgsql-branches 66.66\n",
        (
            GUARD
            + STAMP
            + TOUCH_LINE
            + "{label}: plpgsql: total statements 11 of 17 (64.70%),"
            " branches 4 of 6 (66.66%)\n"
        ).format(label="leg"),
    ),
    Collected(
        "no branch anywhere prints no branch leg",
        Database((TOUCH,)),
        COLLECT,
        0,
        "plpgsql 100.00\n",
        TOUCH_LINE.format(label="leg")
        + "leg: plpgsql: total statements 2 of 2 (100.00%), branches none:"
        " no function has a branch\n",
    ),
    Collected(
        "an unreadable function is listed and red",
        Database((
            GUARD_READ,
            {
                "function": "public.stamp(integer)",
                "error": "cache lookup failed",
            },
        )),
        COLLECT,
        1,
        "",
        UNREADABLE,
    ),
    Collected(
        "a branch that names no branch fails the collection",
        Database((
            GUARD_READ
            | {"branches": [{"stmtid": 1, "branch_num": 0, "exec_count": 1}]},
        )),
        COLLECT,
        1,
        "",
        FAILED.format(
            why=ANSWERED.format(
                what="function 0 branch 0: 'stmtid' and 'branch_num' count from 1"
            )
        ),
    ),
    Collected(
        "a count that is not one fails the collection",
        Database((GUARD_READ | {"statement_count": -1},)),
        COLLECT,
        1,
        "",
        FAILED.format(
            why=ANSWERED.format(what="function 0: 'statement_count' is not a count")
        ),
    ),
    Collected(
        "statement ids that are not ids fail the collection",
        Database((GUARD_READ | {"ran": [1, "x"]},)),
        COLLECT,
        1,
        "",
        FAILED.format(
            why=ANSWERED.format(what="function 0: 'ran' is not a list of statement ids")
        ),
    ),
    Collected(
        "no PL/pgSQL function prints no totals",
        Database(()),
        COLLECT,
        0,
        "",
        "leg: plpgsql: the database holds no PL/pgSQL function\n",
    ),
    Collected(
        "the profiler off is red by name, never zero",
        Database((answered("public.guard()", "5 0 0 2"),), profiler="off"),
        COLLECT,
        1,
        "",
        "leg: plpgsql: plpgsql_check.profiler is 'off' — with the profiler"
        " off every function reads 0%, which is not a measurement; start"
        " the test database with -c plpgsql_check.profiler=on\n",
    ),
    Collected(
        "a profiler not preloaded is red by name",
        Database(TWO, preload="pg_stat_statements"),
        COLLECT,
        1,
        "",
        "leg: plpgsql: plpgsql_check is not in shared_preload_libraries"
        " ('pg_stat_statements') — the profile is per session and the"
        " teardown sees none of the suite's; preload plpgsql,plpgsql_check\n",
    ),
    Collected(
        "an error is red by function and line",
        Database((
            GUARD_READ,
            STAMP_READ
            | {
                "findings": [
                    finding(2, "error", 'column "no_such_column" does not exist')
                ]
            },
        )),
        COLLECT,
        1,
        "",
        LINT_RED.format(
            function="public.stamp(integer)",
            line=2,
            level="error",
            message='column "no_such_column" does not exist',
            count=1,
        ),
    ),
    Collected(
        "a warning is red",
        Database((
            GUARD_READ
            | {"findings": [finding(14, "warning extra", "unreachable code")]},
            STAMP_READ,
        )),
        COLLECT,
        1,
        "",
        LINT_RED.format(
            function="public.guard()",
            line=14,
            level="warning extra",
            message="unreachable code",
            count=1,
        ),
    ),
    Collected(
        "a routine-wide finding is named without a line",
        Database((
            GUARD_READ
            | {
                "findings": [
                    finding(
                        None,
                        "performance",
                        "routine is marked as VOLATILE, should be IMMUTABLE",
                    )
                ]
            },
            STAMP_READ,
        )),
        COLLECT,
        1,
        "",
        LINT_RED.format(
            function="public.guard()",
            line="-",
            level="performance",
            message="routine is marked as VOLATILE, should be IMMUTABLE",
            count=1,
        ),
    ),
    Collected(
        "a finding of the wrong shape fails the collection",
        Database((GUARD_READ | {"findings": [{"line": 14, "level": "warning"}]},)),
        COLLECT,
        1,
        "",
        FAILED.format(
            why=ANSWERED.format(what="function 0 finding 0: 'message' is not a string")
        ),
    ),
    Collected(
        "the extension absent is refused by name",
        Database(TWO, env={"STUB_FAIL": EXTENSION_ABSENT}),
        COLLECT,
        1,
        "",
        FAILED.format(why=EXTENSION_ABSENT),
    ),
    Collected(
        "a suppression with its reason is green and printed",
        Database((
            GUARD_READ | {"source": f"\n{REASON}\n{OPTIONS_OFF}{BODY}"},
            STAMP_READ,
        )),
        COLLECT,
        0,
        TOTALLED,
        "leg: plpgsql: public.guard(): line 3: suppresses"
        " `extra_warnings = false` — the RAISE ends the guard, so the"
        " RETURN after it never runs\n" + TWO_REPORT.format(label="leg"),
    ),
    Collected(
        "a suppression with nothing above has no reason",
        Database((GUARD_READ | {"source": OPTIONS_OFF + BODY}, STAMP_READ)),
        COLLECT,
        1,
        "",
        NO_REASON.format(line=1),
    ),
    Collected(
        "a suppression under an empty comment has no reason",
        Database((GUARD_READ | {"source": f"--\n{OPTIONS_OFF}{BODY}"}, STAMP_READ)),
        COLLECT,
        1,
        "",
        NO_REASON.format(line=2),
    ),
    Collected(
        "a suppression under another options line has no reason",
        Database((
            GUARD_READ
            | {
                "source": "-- @plpgsql_check_options: fatal_errors = true\n"
                + OPTIONS_OFF
                + BODY
            },
            STAMP_READ,
        )),
        COLLECT,
        1,
        "",
        NO_REASON.format(line=2),
    ),
    Collected(
        "an options line that only turns checks on is no suppression",
        Database((
            GUARD_READ
            | {
                "source": "\n-- @plpgsql_check_options: performance_warnings"
                " = true" + BODY
            },
            STAMP_READ,
        )),
        COLLECT,
        0,
        TOTALLED,
        TWO_REPORT.format(label="leg"),
    ),
    Collected(
        "without_warnings is a suppression",
        Database((
            GUARD_READ
            | {"source": "\n-- @plpgsql_check_options: without_warnings = true" + BODY},
            STAMP_READ,
        )),
        COLLECT,
        1,
        "",
        "leg: plpgsql: public.guard(): line 2: suppression"
        " `without_warnings = true` has no reason — the comment line"
        " directly above it says why\n",
    ),
    Collected(
        "a source that is not text fails the collection",
        Database((GUARD_READ | {"source": None},)),
        COLLECT,
        1,
        "",
        FAILED.format(why=ANSWERED.format(what="function 0: 'source' is not a string")),
    ),
    Collected(
        "a client that cannot start names the remedy",
        Database(TWO),
        [*COLLECT, "--", MISSING_CLIENT, "exec"],
        1,
        "",
        FAILED.format(why=f"{MISSING_CLIENT} is not on PATH {OWN}; {REMEDY}"),
    ),
    Collected(
        "a database psql cannot reach fails by its error",
        Database(TWO, env={"STUB_FAIL": UNREACHED}),
        COLLECT,
        1,
        "",
        FAILED.format(why=UNREACHED),
    ),
    Collected(
        "an answer that is not JSON fails the collection",
        Database(TWO, answer="16384\tpublic.guard()\t\n"),
        COLLECT,
        1,
        "",
        FAILED.format(why=ANSWERED.format(what="Extra data: line 1 column 7 (char 6)")),
    ),
    Collected(
        "unreadable settings fail the collection",
        Database(TWO, answer=as_json({"preload": PRELOAD, "functions": []})),
        COLLECT,
        1,
        "",
        FAILED.format(
            why=ANSWERED.format(what="the document: 'profiler' is not a string")
        ),
    ),
    Collected(
        "an unreadable listing fails the collection",
        Database(
            TWO,
            answer=as_json({"profiler": "on", "preload": PRELOAD, "functions": {}}),
        ),
        COLLECT,
        1,
        "",
        FAILED.format(
            why=ANSWERED.format(what="the document: 'functions' is not a list")
        ),
    ),
]


def totals(reports: Path) -> int:
    """Total the reports as the leg does, ended as the launcher ends it.

    Returns:
        The command's status; a refusal's words written (#2675).

    """
    return launcher.ended(lambda: pc.main(["totals", "leg", str(reports)]))


@pytest.mark.parametrize("row", COLLECTED, ids=[row.name for row in COLLECTED])
def test_collect_then_totals(
    plant: Callable[[Database], Planted],
    capfd: pytest.CaptureFixture[str],
    row: Collected,
) -> None:
    """The teardown collects; `totals` over its report says exactly this."""
    planted = plant(row.database)
    collected = pc.main(row.collect)
    assert (collected, *capfd.readouterr()) == (0, "", "")
    status = totals(planted.reports)
    out, err = capfd.readouterr()
    assert (status, out, err) == (row.status, row.stdout, row.stderr)


def test_no_psql_on_path_fails_the_collection_by_name(
    plant: Callable[[Database], Planted],
    capfd: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """The client is the repository's; without it nothing is read."""
    empty = tmp_path / "empty"
    empty.mkdir()
    planted = plant(Database(TWO, env={"PATH": str(empty)}))
    assert pc.main(COLLECT) == 0
    status = totals(planted.reports)
    out, err = capfd.readouterr()
    why = f"psql is not on PATH {OWN}; {REMEDY}"
    assert (status, out, err) == (1, "", FAILED.format(why=why))


def test_one_collect_starts_the_client_once(
    plant: Callable[[Database], Planted],
) -> None:
    """One session per database, however many functions it holds (#2665)."""
    planted = plant(Database((*TWO, TOUCH)))
    assert pc.main(COLLECT) == 0
    assert (planted.answers / "started").read_text() == "started\n"


# A client the call names (#2114): logs the two words it was handed
# before the helper's own, and the helper's own up to the first
# statement, then runs the stub psql with the rest.
CLIENT = """\
#!/usr/bin/env bash
printf '[%s]' "${@:1:11}" >> "${STUB_DIR}/client"
echo >> "${STUB_DIR}/client"
shift 2
exec "${STUB_PSQL}" "$@"
"""


@pytest.mark.parametrize("named", [COLLECT, [*COLLECT, "--"]])
def test_no_client_named_runs_psql_on_path(
    plant: Callable[[Database], Planted],
    capfd: pytest.CaptureFixture[str],
    named: list[str],
) -> None:
    """`collect <conninfo>`, with or without a bare `--`, runs psql."""
    planted = plant(Database(TWO))
    collected = pc.main(named)
    assert (collected, *capfd.readouterr()) == (0, "", "")
    status = totals(planted.reports)
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, TOTALLED, TWO_REPORT.format(label="leg"))
    assert (planted.answers / "started").is_file()


def test_a_named_client_is_run_with_its_words_first(
    plant: Callable[[Database], Planted],
    capfd: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """The words run as an argv, unjoined, then the helper's own.

    The client and the stub psql are planted outside PATH.
    """
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    for name, text in (("client", CLIENT), ("psql", PSQL)):
        (elsewhere / name).write_text(text)
        (elsewhere / name).chmod(0o755)
    planted = plant(
        Database(
            TWO,
            env={
                "PATH": f"{elsewhere / 'empty'}{os.pathsep}/usr/bin{os.pathsep}/bin",
                "STUB_PSQL": str(elsewhere / "psql"),
            },
        )
    )
    collected = pc.main([*COLLECT, "--", str(elsewhere / "client"), "a b", "c"])
    assert (collected, *capfd.readouterr()) == (0, "", "")
    assert planted.report().is_file()
    calls = (planted.answers / "client").read_text()
    own = "[-X][-q][-A][-t][-v][ON_ERROR_STOP=1][-d][postgres://stub][-c]"
    assert calls == f"[a b][c]{own}\n"


def test_collect_without_a_report_path_is_refused(
    plant: Callable[[Database], Planted],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The teardown calls collect only when the leg set the path."""
    plant(Database(TWO, env={"ORG_PLPGSQL_COVERAGE": ""}))
    status = pc.main(COLLECT)
    out, err = capfd.readouterr()
    refused = (
        f"{TASK}: ORG_PLPGSQL_COVERAGE is not set — the leg sets"
        " it; call collect only then\n"
    )
    assert (status, out, err) == (1, "", refused)


@fixture
def in_the_task(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run the row as the task, in its scratch directory."""
    as_the_child(monkeypatch, env(MISE_TASK_NAME=TASK), tmp_path)


# Two branches of one statement, as a report records them (#2169).
THEN = {"stmtid": 2, "branch_num": 1, "exec_count": 1}
ELSE = {"stmtid": 2, "branch_num": 2, "exec_count": 0}

GOOD = {
    "function": "public.guard()",
    "statement_count": 5,
    "ran": [1, 2, 3, 4],
    "branches": [THEN, ELSE],
    "source": SOURCE,
    "findings": [],
    "suppressions": [],
}


def report(*entries: object) -> dict[str, object]:
    """Wrap function entries in a report document.

    Returns:
        The document.

    """
    return {"profiler": "on", "preload": PRELOAD, "functions": list(entries)}


def without(key: str) -> dict[str, object]:
    """Copy GOOD without one key.

    Returns:
        The entry.

    """
    return {k: v for k, v in GOOD.items() if k != key}


NOT_A_REPORT = "leg: plpgsql: the report is not a coverage report: {what}\n"
UNNAMED = "function 0: 'ran' or 'branches' names a statement past 'statement_count'"
UNBRANCHED = "function 0: 'branches' is not a list of distinct branches"


# Each row: the report file's text, then what `totals` says of it.
PLANTED: list[tuple[str, str]] = [
    (as_json({"error": "boom"}), FAILED.format(why="boom")),
    (
        "[",
        NOT_A_REPORT.format(
            what="not JSON (Expecting value: line 1 column 2 (char 1))"
        ),
    ),
    ("[]", NOT_A_REPORT.format(what="the document is not an object")),
    (
        as_json({"error": 3}),
        NOT_A_REPORT.format(what="the document: 'error' is not a string"),
    ),
    (
        as_json({"profiler": "on", "preload": PRELOAD, "functions": {}}),
        NOT_A_REPORT.format(what="the document: 'functions' is not a list"),
    ),
    (
        as_json({"preload": PRELOAD, "functions": []}),
        NOT_A_REPORT.format(what="the document: 'profiler' is not a string"),
    ),
    (as_json(report(1)), NOT_A_REPORT.format(what="function 0 is not an object")),
    (
        as_json(report(without("branches"))),
        NOT_A_REPORT.format(what="function 0: 'branches' is not a list"),
    ),
    (
        as_json(report(without("findings"))),
        NOT_A_REPORT.format(what="function 0: 'findings' is not a list"),
    ),
    (
        as_json(report(GOOD | {"branches": [ELSE | {"exec_count": -1}]})),
        NOT_A_REPORT.format(what="function 0 branch 0: 'exec_count' is not a count"),
    ),
    (
        as_json(report(GOOD | {"statement_count": -1})),
        NOT_A_REPORT.format(what="function 0: 'statement_count' is not a count"),
    ),
    (
        as_json(report(GOOD | {"branches": [1]})),
        NOT_A_REPORT.format(what="function 0 branch 0 is not an object"),
    ),
    (
        as_json(report(GOOD | {"branches": [ELSE, THEN]})),
        NOT_A_REPORT.format(what=UNBRANCHED),
    ),
    (
        as_json(report(GOOD | {"branches": [THEN, THEN]})),
        NOT_A_REPORT.format(what=UNBRANCHED),
    ),
    (
        as_json(report(GOOD, GOOD | {"branches": [THEN | {"stmtid": 0}]})),
        NOT_A_REPORT.format(
            what="function 1 branch 0: 'stmtid' and 'branch_num' count from 1"
        ),
    ),
    (
        as_json(report({"function": "public.guard()", "error": 7})),
        NOT_A_REPORT.format(what="function 0: 'error' is not a string"),
    ),
    *(
        (
            as_json(report(entry)),
            NOT_A_REPORT.format(
                what="function 0: 'ran' is not a list of statement ids"
            ),
        )
        for entry in (
            without("ran"),
            GOOD | {"ran": [1, True, 3, 4]},
            GOOD | {"ran": [2, 1, 3, 4]},
            GOOD | {"ran": [0, 1, 2, 3]},
        )
    ),
    (
        as_json(report(GOOD | {"branches": [THEN | {"stmtid": 6}]})),
        NOT_A_REPORT.format(what=UNNAMED),
    ),
    (
        as_json(report(GOOD | {"ran": [1, 2, 3, 6]})),
        NOT_A_REPORT.format(what=UNNAMED),
    ),
    (
        as_json(report(without("source"))),
        NOT_A_REPORT.format(what="function 0: 'source' is not a string"),
    ),
    (
        as_json({"profiler": "on", "functions": []}),
        NOT_A_REPORT.format(what="the document: 'preload' is not a string"),
    ),
    (
        as_json(report(without("function"))),
        NOT_A_REPORT.format(what="function 0: 'function' is not a string"),
    ),
    (
        as_json(report(without("suppressions"))),
        NOT_A_REPORT.format(what="function 0: 'suppressions' is not a list"),
    ),
    *(
        (
            as_json(report(entry)),
            NOT_A_REPORT.format(
                what="function 0: 'ran' is not a list of statement ids"
            ),
        )
        for entry in (
            GOOD | {"ran": 4},
            GOOD | {"ran": [True]},
        )
    ),
    *(
        (as_json(report(GOOD | {"findings": [entry]})), NOT_A_REPORT.format(what=what))
        for entry, what in (
            (1, "function 0 finding 0 is not an object"),
            (
                {"line": "3", "level": "error", "message": "m"},
                "function 0 finding 0: 'line' is not a line number",
            ),
            (
                {"line": 3, "message": "m"},
                "function 0 finding 0: 'level' is not a string",
            ),
            (
                {"line": 3, "level": "error"},
                "function 0 finding 0: 'message' is not a string",
            ),
        )
    ),
    *(
        (
            as_json(report(GOOD | {"suppressions": [entry]})),
            NOT_A_REPORT.format(what=what),
        )
        for entry, what in (
            (1, "function 0 suppression 0 is not an object"),
            (
                {"line": 0, "options": "o", "reason": None},
                "function 0 suppression 0: 'line' is not a line number",
            ),
            (
                {"line": "3", "options": "o", "reason": None},
                "function 0 suppression 0: 'line' is not a line number",
            ),
            (
                {"line": 3, "options": "o", "reason": 5},
                "function 0 suppression 0: 'reason' is not a string",
            ),
            (
                {"line": 3, "reason": None},
                "function 0 suppression 0: 'options' is not a string",
            ),
        )
    ),
]


@pytest.mark.usefixtures("in_the_task")
@pytest.mark.parametrize(("text", "stderr"), PLANTED)
def test_totals_refuses_a_report_by_what_is_wrong(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], text: str, stderr: str
) -> None:
    """A failed collection, or a file the one decoder refuses, by name."""
    planted = tmp_path / "report.json"
    planted.write_text(text)
    status = totals(planted)
    out, err = capfd.readouterr()
    assert (status, out, err) == (1, "", stderr)


@pytest.mark.usefixtures("in_the_task")
def test_a_missing_report_names_the_teardown(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A suite whose teardown never called collect is refused."""
    status = totals(tmp_path / "none.json")
    out, err = capfd.readouterr()
    assert (status, out, err) == (1, "", NO_REPORT)


@pytest.mark.usefixtures("in_the_task")
@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param([], "the following arguments are required: mode", id="none"),
        pytest.param(
            ["measure", "leg"],
            "argument mode: invalid choice: 'measure'"
            " (choose from 'collect', 'totals')",
            id="unknown",
        ),
    ],
)
def test_a_usage_error_names_both_subcommands(
    argv: list[str], error: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """No subcommand, or an unknown one: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        pc.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt plpgsql-coverage "), err
    assert err.splitlines()[-1] == f"belt plpgsql-coverage: error: {error}"


# The clause, whole, in three tracked files of three kinds.
MENTIONS = {
    "README.md": f"Functions are declared with `{CLAUSE}`.\n",
    "helper.py": f"# {CLAUSE}\nprint('hi')\n",
    "schema.sql": f"CREATE FUNCTION f() RETURNS trigger {CLAUSE} AS $$ $$;\n",
}

# 19 of 20 statements, 9 of 10 branches.
HELD = (
    answered("public.guard()", "10 9 2 2"),
    answered("public.stamp(integer)", "10 10 7 8"),
)

# One function: 19 of 20 statements, 22 of its 25 branches (#2143).
STRONG = (answered("public.guard()", "20 19 22 25"),)

PYTHON_HELD = (
    "coverage:check: python leg holds its floor 80.0 (90.0%)\n"
    "coverage:check: python-branches leg holds its floor 80.0 (85.0%)\n"
)


@dataclass(frozen=True)
class Leg:
    """coverage:check's body run in a planted tree, and the floor it read."""

    done: test_coverage_tasks.Measured
    floor: Path
    planted: str


class RunsLeg(Protocol):
    """Lay out and run one `coverage:check`; `run_leg` says how."""

    def __call__(
        self,
        functions: tuple[dict[str, object], ...],
        *,
        legs: str,
        files: dict[str, str],
        measured: dict[str, str] | None = None,
        teardown: Teardown = COLLECTS_ONCE,
    ) -> Leg:
        """Plant the tree, the floor and the run the suite left, then check."""
        ...


@fixture
def run_leg(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> RunsLeg:
    """Lay out `coverage:check` over the plpgsql leg, decided by the floor's record.

    The body past its guard runs in this process
    (test_coverage_tasks.check_in), so the planted pytest environment
    is the belt's (`pytest_env.MISE`) and the stub coverage.py answers
    (#2638).

    Returns:
        A function that plants one tree and its run, and returns the leg.

    """

    def laying_out(
        functions: tuple[dict[str, object], ...],
        *,
        legs: str,
        files: dict[str, str],
        measured: dict[str, str] | None = None,
        teardown: Teardown = COLLECTS_ONCE,
    ) -> Leg:
        """Plant the tree, the floor and the run the suite left.

        `legs` is the floor's `legs:` record, each leg at 80.0 unless
        `measured` names the figure its floor was derived from (#2143),
        `files` the tracked files beside it, and `teardown` whether the
        suite's teardown calls the helper, and over how many databases
        (#2163). A tracked `*.py` brings the python leg in,
        measured by the stub coverage.py.

        Returns:
            The finished check and the floor it read.

        """
        tmp = Path(tempfile.mkdtemp(dir=tmp_path))
        stubs, answers = plant_stubs(tmp, Database(functions))
        (stubs / "coverage").write_text(COVERAGE)
        (stubs / "coverage").chmod(0o755)
        (stubs / "python3").symlink_to(sys.executable)
        test_coverage_tasks.plant_pytest_environment(tmp / "belt", stubs)
        monkeypatch.setattr(pytest_env, "MISE", tmp / "belt")
        tree = tmp / "tree"
        tree.mkdir()
        for name, text in files.items():
            (tree / name).write_text(text)
        figures = dict.fromkeys(legs.split(), "82.0") | (measured or {})
        floor = cf.render(
            {leg: cf.fresh(Decimal(figure)) for leg, figure in figures.items()},
            "v1.0.0",
        )
        (tree / ".coverage-floor").write_text(floor)
        # The test task, for the read of it the python leg makes; the
        # check never runs it.
        task = tmp / "task.json"
        suite: dict[str, object] = {"dir": str(tree), "run": ["echo suite ran >&2"]}
        task.write_text(json.dumps(suite))
        environ = stub_env(
            stubs,
            answers,
            STUB_TASK=str(task),
            STUB_PYTHON=sys.executable,
            STUB_PY="90.0",
            STUB_BR="85.0",
            ORG_COVERAGE_RUN=str(tmp / "run"),
            env=env,
        )
        run(["git", "init", "-q"], environ, tree)
        run(["git", "add", *files, ".coverage-floor"], environ, tree)
        measured_run(
            tmp,
            environ,
            python=any(name.endswith(".py") for name in files),
            teardown=teardown,
            monkeypatch=monkeypatch,
        )
        done = test_coverage_tasks.check_in(
            tree, environ, monkeypatch=monkeypatch, capfd=capfd
        )
        return Leg(done, tree / ".coverage-floor", floor)

    return laying_out


def python_remedy(leg: str) -> str:
    """Name the remedy coverage:check prints for a Python leg it lost.

    Returns:
        The remedy's line.

    """
    return (
        "  the python leg needs tracked *.py and a `test` task whose test"
        ' command runs through "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I'
        ' "${ORG_CANON_DIR:?}/belt" measured; or record'
        f" the leg's removal on purpose: `# dropped: {leg} <reason>` in"
        " .coverage-floor\n"
    )


def plpgsql_remedy(leg: str) -> str:
    """Name the remedy coverage:check prints for a PL/pgSQL leg it lost.

    Returns:
        The remedy's line.

    """
    return (
        "  the plpgsql leg needs a test command run through"
        ' "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I'
        ' "${ORG_CANON_DIR:?}/belt" measured and its teardown to call'
        " belt plpgsql-coverage collect while ORG_PLPGSQL_COVERAGE is set;"
        " or record the leg's removal on purpose:"
        f" `# dropped: {leg} <reason>` in .coverage-floor\n"
    )


def assert_held(held: str, stdout: str) -> None:
    """Assert the hold lines, then the one upload: the Python report (#1628).

    The reports are written outside the tree, so the path is the
    measurement's scratch directory; its file name is the leg's.
    """
    head, _, upload = stdout.rstrip("\n").rpartition("\n")
    assert held == head + "\n"
    assert re.search(r"^coverage:check: upload /\S+/coverage\.xml$", upload)


def test_the_clause_in_files_switches_nothing_on(
    run_leg: RunsLeg,
) -> None:
    """No search: a README, a .py and a .sql naming the clause (#1666)."""
    leg = run_leg(
        TWO,
        legs="python python-branches",
        files=MENTIONS,
        teardown=Teardown(collects=False),
    )
    done = leg.done
    assert done.returncode == 0, done.stderr
    assert_held(PYTHON_HELD, done.stdout)
    assert "plpgsql" not in done.stdout + done.stderr


def test_a_recorded_leg_is_held_with_no_sql_tracked(
    run_leg: RunsLeg,
) -> None:
    """The report is the answer: no .sql file is needed to find it."""
    leg = run_leg(
        HELD,
        legs="python python-branches plpgsql plpgsql-branches",
        files={"helper.py": "print('hi')\n"},
    )
    done = leg.done
    assert done.returncode == 0, done.stderr
    assert_held(
        PYTHON_HELD + "coverage:check: plpgsql leg holds its floor 80.0 (95.00%)\n"
        "coverage:check: plpgsql-branches leg holds its floor 80.0 (90.00%)\n",
        done.stdout,
    )


def test_below_the_floor_is_red_by_name(run_leg: RunsLeg) -> None:
    """Statements at 60% red the plpgsql leg by its name."""
    leg = run_leg(
        TWO, legs="plpgsql plpgsql-branches", files={"schema.sql": "-- sql\n"}
    )
    done = leg.done
    assert done.returncode == 1
    assert (
        "coverage:check: plpgsql: 60.00% is below its derived floor 80.0%\n"
        in done.stderr
    )


def test_a_leg_below_its_own_floor_above_a_weaker_leg_is_red(
    run_leg: RunsLeg,
) -> None:
    """plpgsql-branches at 88%: above python-branches, below its own 90.

    Every leg is held to a floor of its own (#2143). Held to the
    weakest leg's floor, the shape this replaced, the branch figure
    stood eight points above it and the gate was green.
    """
    leg = run_leg(
        STRONG,
        legs="python python-branches plpgsql plpgsql-branches",
        files={"helper.py": "print('hi')\n"},
        measured={"plpgsql": "95.0", "plpgsql-branches": "95.0"},
    )
    done = leg.done
    assert done.returncode == 1, done.stderr
    assert (
        done.stderr.splitlines()[-1]
        == "coverage:check: plpgsql-branches: 88.00% is below its derived floor 90%"
    )
    assert "python" not in done.stderr
    assert done.stdout == (
        PYTHON_HELD + "coverage:check: plpgsql leg holds its floor 90 (95.00%)\n"
    )


def test_a_record_whose_every_leg_reports_nothing_names_them(
    run_leg: RunsLeg,
) -> None:
    """Every recorded leg lost: each named, never the generic refusal."""
    leg = run_leg(
        TWO,
        legs="python python-branches",
        files={"README.md": "no python left\n"},
        teardown=Teardown(collects=False),
    )
    done = leg.done
    assert done.returncode == 1
    assert (
        "coverage:check: the floor was derived with python and this run"
        " measured none\n"
        + python_remedy("python")
        + "  the floor was derived with python-branches and"
        " this run measured none\n" + python_remedy("python-branches")
    ) == done.stderr.removeprefix("suite ran\n")
    assert "no leg was measured" not in done.stderr
    assert not done.stdout


def test_a_recorded_leg_that_reports_nothing_is_red_by_name(
    run_leg: RunsLeg,
) -> None:
    """The teardown stopped collecting: the leg is named, never dropped."""
    leg = run_leg(
        TWO,
        legs="python python-branches plpgsql plpgsql-branches",
        files={"helper.py": "print('hi')\n"},
        teardown=Teardown(collects=False),
    )
    done = leg.done
    assert done.returncode == 1
    assert (
        "coverage:check: the floor was derived with plpgsql and this run"
        " measured none\n" + plpgsql_remedy("plpgsql")
    ) in done.stderr
    assert (
        "  the floor was derived with plpgsql-branches and"
        " this run measured none\n" + plpgsql_remedy("plpgsql-branches")
    ) in done.stderr


def test_two_databases_hold_the_branch_floor(
    run_leg: RunsLeg,
) -> None:
    """Over two databases both legs are held to their floors (#2169)."""
    leg = run_leg(
        HELD,
        legs="python python-branches plpgsql plpgsql-branches",
        files={"helper.py": "print('hi')\n"},
        teardown=Teardown(databases=2),
    )
    done = leg.done
    assert done.returncode == 0, done.stderr
    assert_held(
        PYTHON_HELD + "coverage:check: plpgsql leg holds its floor 80.0 (95.00%)\n"
        "coverage:check: plpgsql-branches leg holds its floor 80.0 (90.00%)\n",
        done.stdout,
    )


# The coverage.py stub the python leg's rows use, read from its suite.
COVERAGE = str(test_coverage_tasks.COVERAGE)

# `mise tasks ls --hidden --json`: each task planted in STUB_TASKS, by
# its file's name.
MISE_TASKS = """\
#!/usr/bin/env bash
[[ $* == "tasks ls --hidden --json" ]] || exit 1
sep=""
printf "["
for f in "${STUB_TASKS}"/*.json; do
  [[ -f ${f} ]] || continue
  name=$(basename "${f}" .json)
  printf '%s{"name": "%s"}' "${sep}" "${name}"
  sep=", "
done
echo "]"
"""


def counter(tree: Path) -> int:
    """Read how many times the counting script ran.

    Returns:
        The number of lines the script appended.

    """
    return len((tree.parent / "counter").read_text().splitlines())


class RunsMeasure(Protocol):
    """Lay out and run one `belt coverage-measure`; `run_measure` says how."""

    def __call__(
        self, selector: str = "all", *, python: bool = True, no_xml: bool = False
    ) -> test_coverage_tasks.Measured:
        """Plant the run, python and PL/pgSQL, then measure."""
        ...


@fixture
def run_measure(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> RunsMeasure:
    """Both legs read the one run `measured` left, and run no suite (#1667).

    Returns:
        A function that plants one run and returns the script that read it.

    """

    def laying_out(
        selector: str = "all",
        *,
        python: bool = True,
        no_xml: bool = False,
    ) -> test_coverage_tasks.Measured:
        """Lay out `belt coverage-measure` over a planted run, python and PL/pgSQL.

        One run per row, in the row's own tmp_path: reports go to
        `reports` there, beside the tree (#1628); `no_xml` has the python
        leg write none.

        Returns:
            The measurement, called in this process.

        """
        tmp = tmp_path
        stubs, answers = plant_stubs(tmp, Database(TWO))
        for name, text in (("coverage", COVERAGE), ("mise", MISE_TASKS)):
            (stubs / name).write_text(text)
            (stubs / name).chmod(0o755)
        (stubs / "python3").symlink_to(sys.executable)
        test_coverage_tasks.plant_pytest_environment(tmp / "belt", stubs)
        monkeypatch.setattr(pytest_env, "MISE", tmp / "belt")
        tree = tmp / "tree"
        tree.mkdir()
        defs = tmp / "tasks"
        defs.mkdir()
        suite: dict[str, object] = {"dir": str(tree), "run": ["echo suite ran >&2"]}
        (defs / "test.json").write_text(json.dumps(suite))
        tracked = ["schema.sql"]
        (tree / "schema.sql").write_text(f"CREATE FUNCTION f() {CLAUSE};\n")
        if python:
            (tree / "helper.py").write_text("print('hi')\n")
            tracked.append("helper.py")
        environ = stub_env(
            stubs,
            answers,
            STUB_TASKS=str(defs),
            ORG_COVERAGE_DISCOVER="1",
            STUB_PYTHON=sys.executable,
            STUB_PY="90.0",
            STUB_BR="85.0",
            STUB_NO_XML="1" if no_xml else "",
            ORG_COVERAGE_REPORTS=str(tmp / "reports"),
            ORG_COVERAGE_RUN=str(tmp / "run"),
            env=env,
        )
        run(["git", "init", "-q"], environ, tree)
        run(["git", "add", *tracked], environ, tree)
        measured_run(
            tmp,
            environ,
            python=python,
            teardown=COLLECTS_ONCE,
            monkeypatch=monkeypatch,
        )
        return test_coverage_tasks.measure_in(
            tree,
            environ,
            ["leg", selector],
            monkeypatch=monkeypatch,
            capfd=capfd,
        )

    return laying_out


def test_both_legs_read_one_run_under_all(
    run_measure: RunsMeasure,
) -> None:
    """Python and PL/pgSQL print their figures, and no suite runs."""
    done = run_measure()
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        "python 90.0\npython-branches 85.0\nplpgsql 60.00\nplpgsql-branches 66.66\n"
    )
    assert "suite ran" not in done.stderr


def test_plpgsql_alone_reads_only_its_report(
    run_measure: RunsMeasure,
) -> None:
    """A tree with no python leg prints the plpgsql figures alone."""
    done = run_measure(python=False)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "plpgsql 60.00\nplpgsql-branches 66.66\n"


def test_only_formatless_legs_pass_by_name(
    run_measure: RunsMeasure,
) -> None:
    """No report is owed where no leg measured has a format."""
    done = run_measure("reports", python=False)
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        "plpgsql 60.00\nplpgsql-branches 66.66\n"
        "leg: upload none — every leg measured has no upload format"
        " (plpgsql, plpgsql-branches)\n"
    )
    assert (
        "leg: plpgsql, plpgsql-branches: no upload format,"
        " not counted as a report writer\n"
    ) in done.stderr


def test_a_leg_with_a_format_that_wrote_nothing_is_refused(
    run_measure: RunsMeasure,
) -> None:
    """A formatless leg beside it does not excuse the missing report."""
    done = run_measure("reports", no_xml=True)
    assert done.returncode == 1
    assert not done.stdout
    assert (
        "leg: the legs measured wrote no report — nothing for the badge to upload\n"
    ) in done.stderr


def test_a_formatless_leg_beside_a_written_report(
    run_measure: RunsMeasure, tmp_path: Path
) -> None:
    """The written report uploads; the formatless legs are named."""
    done = run_measure("reports")
    assert done.returncode == 0, done.stderr
    assert done.stdout.endswith(
        f"leg: upload {tmp_path / 'reports' / 'coverage.xml'}\n"
    ), done.stdout
    assert (
        "leg: plpgsql, plpgsql-branches: no upload format,"
        " not counted as a report writer\n"
    ) in done.stderr


def replant(planted: Planted, database: Database) -> None:
    """Change what the stub database answers, for the next teardown."""
    (planted.answers / "answer").write_text(database.document())


@fixture
def merging(plant: Callable[[Database], Planted]) -> Planted:
    """Plant the stub database each of several teardowns collects from (#2163).

    Returns:
        The planted database; no report is written yet.

    """
    return plant(Database(TWO))


def test_each_collect_writes_a_report_of_its_own(merging: Planted) -> None:
    """Two teardowns, two files: neither replaces the other."""
    assert pc.main(COLLECT) == 0
    assert pc.main(COLLECT) == 0
    written = sorted(p.name for p in merging.reports.iterdir())
    assert len(written) == COLLECTS, written
    for name in written:
        assert re.search(r"^database-.+\.json$", name)


def test_statements_merge_as_the_union_of_what_ran(
    merging: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Half of stamp's statements in each database: all ten, merged."""
    replant(merging, Database((GUARD_READ, STAMP_READ | {"ran": [1, 2, 3, 4, 5]})))
    assert pc.main(COLLECT) == 0
    replant(merging, Database((GUARD_READ, STAMP_READ | {"ran": [6, 7, 8, 9, 10]})))
    assert pc.main(COLLECT) == 0
    status = totals(merging.reports)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out == "plpgsql 93.33\nplpgsql-branches 66.66\n"
    assert (
        GUARD.format(label="leg")
        + "leg: plpgsql: public.stamp(integer): statements 10 of 10"
        " (100.00%), branches 2 of 4 (50.00%)\n"
        "leg: plpgsql: total statements 14 of 15 (93.33%) across 2"
        " databases, branches 4 of 6 (66.66%)\n"
    ) == err


# Databases plpgsql_check 2.12.1 answered, recorded on the image
# docker/plpgsql-coverage-image.toml pins (#2169): FIXTURE's sign run
# with 1 in one database (then.json) and with -1 in another
# (else.json), and KIND run with 1 and with -1 (kind.json).
RECORDED = CANON / "tests" / "testdata" / "plpgsql-coverage"


def recorded(name: str) -> Database:
    """Answer as a real database did.

    Returns:
        The stub database answering the recorded document.

    """
    return Database((), answer=(RECORDED / f"{name}.json").read_text())


def test_branches_merge_as_the_sum_of_what_ran(
    merging: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The then of sign in one database, its else in another: both taken."""
    for name in ("then", "else"):
        replant(merging, recorded(name))
        assert pc.main(COLLECT) == 0
    status = totals(merging.reports)
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        0,
        "plpgsql 100.00\nplpgsql-branches 100.00\n",
        (
            "leg: plpgsql: sign(integer): statements 4 of 4 (100.00%),"
            " branches 2 of 2 (100.00%)\n"
            "leg: plpgsql: total statements 4 of 4 (100.00%) across 2"
            " databases, branches 2 of 2 (100.00%)\n"
        ),
    )


def test_every_kind_of_branch_is_counted_as_the_extension_counts(
    merging: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """KIND's ten branches, five taken: the 0.5 plpgsql_check reads.

    An IF with an ELSIF and its implicit else, a CASE with its else, a
    FOR and a WHILE, and a block with its exception handler.
    """
    replant(merging, recorded("kind"))
    assert pc.main(COLLECT) == 0
    status = totals(merging.reports)
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        0,
        "plpgsql 80.00\nplpgsql-branches 50.00\n",
        (
            "leg: plpgsql: kind(integer): statements 12 of 15 (80.00%),"
            " branches 5 of 10 (50.00%)\n"
            "leg: plpgsql: total statements 12 of 15 (80.00%),"
            " branches 5 of 10 (50.00%)\n"
        ),
    )


# Each row: the database, how many teardowns collect from it, then what
# `totals` over their reports says.
MERGED = [
    Merged(
        "no branch anywhere prints no branch leg over two",
        Database((TOUCH,)),
        2,
        0,
        "plpgsql 100.00\n",
        TOUCH_LINE.format(label="leg")
        + "leg: plpgsql: total statements 2 of 2 (100.00%) across 2"
        " databases, branches none: no function has a branch\n",
    ),
    Merged(
        "a function no database ran is red by name",
        Database((GUARD_READ, answered("public.idle()", "3 0 0 0"))),
        2,
        1,
        "",
        "leg: plpgsql: public.idle(): none of its 3 statements ran in any"
        " of the 2 databases measured — a function no test runs is red,"
        " whatever the total\n",
    ),
    Merged(
        "one database names a function it never ran",
        Database((GUARD_READ, answered("public.stamp(integer)", "10 0 0 4"))),
        1,
        1,
        "",
        "leg: plpgsql: public.stamp(integer): none of its 10 statements ran"
        " in the database measured — a function no test runs is red,"
        " whatever the total\n",
    ),
    Merged(
        "refusals every database repeats are named once",
        Database(TWO, profiler="off"),
        2,
        1,
        "",
        "leg: plpgsql: plpgsql_check.profiler is 'off' — with the profiler"
        " off every function reads 0%, which is not a measurement; start"
        " the test database with -c plpgsql_check.profiler=on\n",
    ),
]


@pytest.mark.parametrize("row", MERGED, ids=[row.name for row in MERGED])
def test_collects_then_totals(
    plant: Callable[[Database], Planted],
    capfd: pytest.CaptureFixture[str],
    row: Merged,
) -> None:
    """Each teardown collects; `totals` over every report says exactly this."""
    planted = plant(row.database)
    for _ in range(row.collects):
        collected = pc.main(COLLECT)
        assert (collected, *capfd.readouterr()) == (0, "", "")
    status = totals(planted.reports)
    out, err = capfd.readouterr()
    assert (status, out, err) == (row.status, row.stdout, row.stderr)


def test_one_signature_with_two_bodies_is_red_by_name(
    merging: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Statement ids number one body; two cannot be merged by id."""
    assert pc.main(COLLECT) == 0
    replant(
        merging, Database((GUARD_READ | {"source": "BEGIN RETURN 2; END"}, STAMP_READ))
    )
    assert pc.main(COLLECT) == 0
    status = totals(merging.reports)
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        1,
        "",
        (
            "leg: plpgsql: public.guard(): its body differs between the"
            " databases merged — statement ids are merged over one body only;"
            " build every test database from the same schema\n"
        ),
    )


def test_a_function_one_database_ran_is_covered(
    merging: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Run in one database and absent from the other: merged, green."""
    assert pc.main(COLLECT) == 0
    replant(merging, Database((GUARD_READ,)))
    assert pc.main(COLLECT) == 0
    status = totals(merging.reports)
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out == TOTALLED


def test_a_report_that_is_not_one_is_named_by_its_file(
    merging: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Among several, the bad file is named."""
    assert pc.main(COLLECT) == 0
    (merging.reports / "database-planted.json").write_text("[")
    status = totals(merging.reports)
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        1,
        "",
        (
            "leg: plpgsql: the report database-planted.json is not a coverage"
            " report: not JSON (Expecting value: line 1 column 2 (char 1))\n"
        ),
    )


def test_several_reports_that_are_not_ones_are_one_refusal(
    merging: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each bad file named, under one line saying how many (#2675)."""
    assert pc.main(COLLECT) == 0
    (merging.reports / "database-a.json").write_text("[")
    (merging.reports / "database-b.json").write_text("{}")
    status = totals(merging.reports)
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        1,
        "",
        (
            "leg: plpgsql: 2 reports are not coverage reports\n"
            "  the report database-a.json is not a coverage report: not JSON"
            " (Expecting value: line 1 column 2 (char 1))\n"
            "  the report database-b.json is not a coverage report: the"
            " document: 'functions' is not a list\n"
        ),
    )


def test_an_empty_directory_is_no_report(
    merging: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A directory no teardown wrote into holds no measurement."""
    merging.reports.mkdir()
    status = totals(merging.reports)
    out, err = capfd.readouterr()
    assert (status, out, err) == (1, "", NO_REPORT)


def test_a_report_path_that_is_a_file_is_refused_at_collect(
    merging: Planted,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The variable names a directory; a file there is not replaced."""
    merging.reports.write_text("kept\n")
    status = pc.main(COLLECT)
    out, err = capfd.readouterr()
    refused = (
        f"{TASK}: ORG_PLPGSQL_COVERAGE names {merging.reports}, which is not a"
        " directory of reports\n"
    )
    assert (status, out, err) == (1, "", refused)
    assert merging.reports.read_text() == "kept\n"


def test_collect_makes_the_directory_it_writes_into(
    merging: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The variable may name a directory no step made yet, at any depth."""
    nested = merging.reports / "a" / "b"
    monkeypatch.setenv("ORG_PLPGSQL_COVERAGE", str(nested))
    assert pc.main(COLLECT) == 0
    assert [p.suffix for p in nested.iterdir()] == [".json"]


def test_a_report_is_indented_json_ending_in_a_newline(merging: Planted) -> None:
    """One field to a line, two spaces deep, so a report reads by hand."""
    assert pc.main(COLLECT) == 0
    written = merging.report().read_bytes()
    assert written.decode() == json.dumps(load_json(written), indent=2) + "\n"


def test_only_the_reports_in_a_directory_are_read(
    merging: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A file that is no `.json`, and a directory that is, are not reports."""
    assert pc.main(COLLECT) == 0
    (merging.reports / "notes.txt").write_text("[")
    (merging.reports / "kept.json").mkdir()
    status = totals(merging.reports)
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, TOTALLED, TWO_REPORT.format(label="leg"))


@pytest.mark.parametrize(
    ("options", "suppressed"),
    [
        *((f"extra_warnings = {value}", False) for value in ("on", "Yes", "1", "TRUE")),
        *((f"extra_warnings = {value}", True) for value in ("off", "false", "0")),
        ("without_warnings = on", True),
        ("without_warnings = off", False),
        ("other_warnings = true, extra_warnings = false", True),
    ],
)
def test_an_options_line_suppresses_when_it_turns_a_check_off(
    options: str, *, suppressed: bool
) -> None:
    """Each spelling of on; `without_warnings` on is the one that turns off."""
    assert pc.suppresses(options) is suppressed


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        pytest.param(f"{OPTIONS_OFF}\n-- said last", None, id="first line"),
        pytest.param(f"RETURN 1;\n{OPTIONS_OFF}", None, id="under code"),
        pytest.param(f"  --  why  \n{OPTIONS_OFF}", "why", id="under a comment"),
    ],
)
def test_a_reason_is_the_comment_line_directly_above(
    source: str, reason: str | None
) -> None:
    """Only a comment line above, and none for the first line."""
    (found,) = pc.suppressions_in(source)
    assert found.reason == reason


def reading(function: str, source: str) -> pc.Reading:
    """Read one function as a database would, its body named by `source`.

    Returns:
        The reading: two statements, the first ran.

    """
    return pc.Reading(
        function=function, statement_count=2, ran=(1,), branches=(), source=source
    )


def test_every_signature_whose_body_differs_is_named() -> None:
    """Two functions that differ between the databases, each by name."""
    one = pc.Report("on", PRELOAD, (reading("f()", "a"), reading("g()", "a")))
    two = pc.Report("on", PRELOAD, (reading("f()", "b"), reading("g()", "b")))
    merged, lines = pc.merge([one, two])
    differ = (
        " its body differs between the databases merged — statement ids are"
        " merged over one body only; build every test database from the same"
        " schema"
    )
    assert (merged, lines) == ([], [f"f():{differ}", f"g():{differ}"])


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        pytest.param(
            ["--help"],
            [
                "usage: belt plpgsql-coverage [-h] {collect,totals} ...",
                "",
                "Collect a database's PL/pgSQL coverage",
                "",
                "positional arguments:",
                "  {collect,totals}",
                "    collect         write the teardown's report",
                "    totals          total the reports",
            ],
            id="the command",
        ),
        pytest.param(
            ["collect", "--help"],
            [
                "usage: belt plpgsql-coverage collect [-h] CONNINFO [CLIENT ...]",
                "",
                "positional arguments:",
                "  CONNINFO",
                "  CLIENT      after --: the client to run",
            ],
            id="collect",
        ),
        pytest.param(
            ["totals", "--help"],
            [
                "usage: belt plpgsql-coverage totals [-h] LABEL REPORT",
                "",
                "positional arguments:",
                "  LABEL",
                "  REPORT",
            ],
            id="totals",
        ),
    ],
)
def test_the_help_names_each_subcommand_and_argument(
    argv: list[str],
    said: list[str],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--help, at each level: the usage, what it does, its arguments."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        pc.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[: len(said)] == said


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
# Seconds the database may take to start, once the image is pulled.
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


@fixture(scope="module")
def server(env: support.Env) -> Iterator[Server]:
    """Start the database, wait until it takes connections, remove it after.

    Yields:
        The server, once it takes connections.

    Raises:
        AssertionError: it did not start, or took no connection in
            time; docker's own words are the message.

    """
    container = f"plpgsql-coverage-{os.getpid()}-{os.urandom(4).hex()}"
    environ = env(tools=("docker",), MISE_TASK_NAME=TASK)
    started = subprocess.run(
        [
            "docker",
            "run",
            "--detach",
            "--rm",
            "--name",
            container,
            "--env",
            "POSTGRES_HOST_AUTH_METHOD=trust",
            pinned_image(),
            *POSTGRES,
        ],
        env=environ,
        capture_output=True,
        text=True,
    )
    if started.returncode != 0:
        msg = f"the database did not start: {started.stderr}"
        raise AssertionError(msg)
    up = Server(container, env)
    try:
        up.ready()
        yield up
    finally:
        up.remove()


@fixture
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
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "stdin", io.StringIO(out))
    status = cf.main(["hold", "--label", "coverage:check", "--job", "gate"])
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
        statuses = list(
            pool.map(
                lambda name: pc.collect(f"dbname={name}", client),
                (ahead, behind),
            )
        )
    assert statuses == [0, 0]
    assert len(list(reports.glob("database-*.json"))) == DATABASES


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
    report = pc.decode(written.read_bytes())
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
