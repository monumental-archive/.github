"""Measure a repository's PL/pgSQL statement and branch coverage.

Org canon (#1547). The `plpgsql` leg of `belt coverage-measure`: the belt
delivers this reader, the repository supplies the database. The figures
are counted from plpgsql_check's own profile, one row per statement
(`plpgsql_profiler_function_statements_tb`) and one per branch
(`plpgsql_profiler_function_branches_tb`, #2169), read from a test
database that preloads the extension and runs with its profiler on.
The extension is loaded only by a test stack, never by a published
image's own start.

The database lives only for the length of the suite, so the reading is
taken inside it: the repository's test teardown runs

    "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}" \
        plpgsql-coverage collect <conninfo>

before it stops the database, when ORG_PLPGSQL_COVERAGE names the
directory to write into. A suite may use any number of databases, each
torn down with its own call (#2163). Postgres is reached through the
client the repository names: `psql` on PATH unless the call names
another after `--` (#2114),

    collect <conninfo> -- <client> [<argument>...]

whose words are run as they are, an argument vector and never a shell
line, with the helper's own `psql` arguments after them. The belt pins
no client. Two subcommands:

  collect <conninfo> [-- <client> [<argument>...]]
                         the teardown's call. Writes this database's
                         report, a JSON record of the profiler's state
                         and of every PL/pgSQL function's reading, as a
                         file of its own in the directory
                         ORG_PLPGSQL_COVERAGE names: created exclusively
                         under a fresh name, so concurrent teardowns
                         never collide and none replaces another's. It
                         judges nothing: a teardown that failed here
                         would fail the suite and lose the reason, so
                         every refusal is `totals`'s, by name.
  totals <label> <report>
                         reads every report in the directory (or the
                         one report file) and merges them. Prints
                         `plpgsql <percent>` and `plpgsql-branches
                         <percent>` on stdout, the per-function figures
                         on stderr, or refuses by name. Reports with no
                         PL/pgSQL function print no totals and exit 0.

The same call asks plpgsql_check's static check about every listed
function (#1605): `plpgsql_check_function_tb` with every optional check
on and fatal errors reported rather than stopping at the first, a
trigger function once per table its triggers sit on. Each reading
carries its findings (line, level, message); `totals` reds every
finding, whatever its level, by function and line, before it judges the
floor, and the decoder refuses a reading with no findings answer: a
report from a helper that did not ask is not a clean result. The one
suppression is the extension's own per-function option,
`-- @plpgsql_check_options: <check> = false`: the helper reads each
function's source as the database holds it (`pg_proc.prosrc`) and
records every options line that turns a check off; `totals` names every
one on every run and reds one with no comment line directly above it
saying why.

Each database is read in one client session, as one JSON document
(#2665): the client starts once per `collect`, and a function whose
name holds a tab or a newline reads intact, since nothing is split on
either. A temporary function in the session (`pg_temp.org_reading`)
reads each function whole and answers one function's error as that
function's, so every other function still reads; it goes with the
session.

The run is not this helper's: the repository's `test` command runs
through `measured`, which sets ORG_PLPGSQL_COVERAGE; the leg then
calls `totals` on the reports the teardowns wrote.

The functions read are every PL/pgSQL function outside the system
schemas that no extension owns: postgis alone owns 22 PL/pgSQL
functions in a non-system schema (measured on the proving repository,
2026-11-19), and they are not the repository's code.

Three readings decide the refusals (measured at plpgsql_check 2.10.16,
and again at 2.12.1):

- Each figure is a count over a count, reported as a percentage,
  truncated to two places so a figure is never rounded up past a floor
  it did not reach.
- With the profiler off, every function reads 0 for statements, called
  or not. Off is indistinguishable from untested by the figures, so the
  setting itself is read and an off profiler is refused by name, never
  measured as 0%. The same holds for a profiler not in
  shared_preload_libraries: its profile is per session, and the
  teardown's session sees none of the suite's.
- A function the extension cannot read is listed with the error and
  reds the leg. It is never dropped from the total.

`plpgsql` is exact: executed statements over all statements, where
the statements are the denominator of plpgsql_check's own statement
figure, the visible ones, exactly the rows of
`plpgsql_profiler_function_statements_tb`.

`plpgsql-branches` is exact in the same way: taken branches over all
branches, where the branches are exactly the rows of
`plpgsql_profiler_function_branches_tb`, the ones
`plpgsql_coverage_branches` counts (2.12.1: an IF's then, each elsif
and its else, implicit or written; a CASE's whens and its else; a
loop's body; a block and each of its exception handlers). A function
with no branch has no row and adds nothing to either count.

Several databases merge exactly (#2163, #2169). Each report records,
per function, the ids of the statements that ran (`exec_stmts > 0`),
each branch's execution count by statement id and branch number, and a
digest of the function's source; `totals` merges the reports by the
function's signature (its oid differs per database), takes the union of
the statement ids, and sums each branch's count: a statement is
covered if any database ran it, and a branch if its sum is above zero.
One signature with two bodies cannot be merged by id and is refused by
name. After the merge, a function none of whose statements ran in any
database is red by name, whatever the total (the owner's ruling of
2026-11-27): the merged measurement names the untested function itself.
Rejected (#1547, #2169): parsing the function source for its branches,
which would be a second PL/pgSQL parser, and any figure made from the
per-database fractions, which say nothing about their overlap. The
report lists every function's figures beside the totals, so the totals
can be checked by hand.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from belt import findings
from belt.decoded import UndecodableError, as_array, as_object, load_json
from belt.typed_std import required

if TYPE_CHECKING:
    from collections.abc import Iterable

NAME = "plpgsql-coverage"
# The leg a report measures: the subject of its findings.
LEG = "plpgsql"
ENV = "ORG_PLPGSQL_COVERAGE"

CREATE_SQL = "CREATE EXTENSION IF NOT EXISTS plpgsql_check"

# One function's whole reading, as one JSON object (#2665). Over its
# visible statements (the statement fraction's own denominator) the
# count and the ids of those that ran, and every branch with its
# execution count, by statement id and branch number: what merges
# across databases (#2163, #2169). Its static check (#1605):
# plpgsql_check_function_tb with every optional check on, and fatal
# errors reported rather than ending the check at the first; a trigger
# function is checked against each table a trigger attaches it to,
# since its NEW and OLD are that table's rows, and relid 0 checks any
# other function. Then its source as the database holds it. A function
# whose read raises is that function's error, and every other function
# still reads. It lives in pg_temp, which the listing's `pg\_%` leaves
# out, so it never reads itself.
READER_SQL = """\
CREATE FUNCTION pg_temp.org_reading(f regprocedure, relids oid[])
  RETURNS json LANGUAGE plpgsql AS $reader$
BEGIN
  RETURN (
    SELECT json_build_object(
      'function', f::text,
      'statement_count', s.statements,
      'ran', s.ran,
      'branches', (
        SELECT coalesce(
          json_agg(
            json_build_object('stmtid', b.stmtid, 'branch_num', b.branch_num,
                              'exec_count', b.exec_count)
            ORDER BY b.stmtid, b.branch_num),
          '[]')
          FROM plpgsql_profiler_function_branches_tb(f) b),
      'findings', (
        SELECT coalesce(
          json_agg(
            json_build_object('line', c.lineno, 'level', c.level,
                              'message', c.message)
            ORDER BY c.lineno NULLS FIRST, c.level, c.message),
          '[]')
          FROM (SELECT DISTINCT t.lineno, t.level, t.message
                  FROM unnest(CASE WHEN cardinality(relids) = 0
                                   THEN ARRAY[0::oid] ELSE relids END) r(relid),
                       plpgsql_check_function_tb(
                         f, r.relid::regclass,
                         fatal_errors => false,
                         other_warnings => true,
                         performance_warnings => true,
                         extra_warnings => true,
                         security_warnings => true,
                         compatibility_warnings => true) t) c),
      'source', (SELECT p.prosrc FROM pg_proc p WHERE p.oid = f))
      FROM (SELECT count(*) AS statements,
                   coalesce(json_agg(stmtid ORDER BY stmtid)
                              FILTER (WHERE exec_stmts > 0), '[]') AS ran
              FROM plpgsql_profiler_function_statements_tb(f)) s);
EXCEPTION WHEN OTHERS THEN
  RETURN json_build_object('function', f::text, 'error', SQLERRM);
END
$reader$"""

# The database's whole answer, one JSON document: the settings, read in
# the teardown's own session, and the reading of every PL/pgSQL function
# the repository wrote, by signature: outside the system schemas, and
# owned by no extension (pg_depend deptype 'e').
REPORT_SQL = """\
SELECT json_build_object(
  'profiler', coalesce(current_setting('plpgsql_check.profiler', true), ''),
  'preload', current_setting('shared_preload_libraries'),
  'functions', coalesce(
    json_agg(
      pg_temp.org_reading(
        p.oid::regprocedure,
        ARRAY(SELECT DISTINCT t.tgrelid
                FROM pg_trigger t
               WHERE t.tgfoid = p.oid AND NOT t.tgisinternal))
      ORDER BY p.oid::regprocedure::text),
    '[]'))
  FROM pg_proc p
  JOIN pg_language l ON l.oid = p.prolang
  JOIN pg_namespace n ON n.oid = p.pronamespace
 WHERE l.lanname = 'plpgsql'
   AND n.nspname NOT IN ('pg_catalog', 'information_schema')
   AND n.nspname NOT LIKE 'pg\\_%'
   AND NOT EXISTS (
     SELECT FROM pg_depend d
      WHERE d.classid = 'pg_proc'::regclass
        AND d.objid = p.oid
        AND d.deptype = 'e')"""

# The extension's own per-function option (#1605): the one suppression
# allowed, read from the function's source as the database holds it.
OPTIONS = re.compile(r"--\s*@plpgsql_check_options:\s*(?P<options>.*)")
SETTING = re.compile(r"(?P<name>\w+)\s*=\s*(?P<value>\w+)")

PLACES = Decimal("0.01")
HUNDRED = Decimal(100)
# A report file's name, created exclusively in the reports directory.
REPORT_PREFIX = "database-"
REPORT_SUFFIX = ".json"


@dataclass(frozen=True)
class Finding:
    """One static-check finding: where, how severe, and what."""

    line: int | None
    level: str
    message: str


@dataclass(frozen=True)
class Suppression:
    """One `@plpgsql_check_options` line that turns a check off.

    `reason` is the comment line directly above it, or None when there
    is none: a suppression without its reason is red.
    """

    line: int
    options: str
    reason: str | None


@dataclass(frozen=True)
class Branch:
    """One branch of one statement, and how often it ran (#2169)."""

    stmtid: int
    branch_num: int
    exec_count: int


@dataclass(frozen=True)
class Reading:
    """One function the extension read."""

    function: str
    statement_count: int
    # The ids of the statements that ran, every branch with its count,
    # and the sha256 of the source they number (#2163, #2169): what
    # merges across databases.
    ran: tuple[int, ...]
    branches: tuple[Branch, ...]
    source: str
    # What plpgsql_check's static check reported (#1605); empty is clean.
    findings: tuple[Finding, ...] = ()
    # The function's own options that turn a check off (#1605).
    suppressions: tuple[Suppression, ...] = ()


@dataclass(frozen=True)
class Unreadable:
    """One function the extension could not read, with the reason."""

    function: str
    error: str


@dataclass(frozen=True)
class Report:
    """A collection that reached the database."""

    profiler: str
    preload: str
    functions: tuple[Reading | Unreadable, ...]


@dataclass(frozen=True)
class Failed:
    """A collection that could not read the database at all."""

    error: str


class ReadError(Exception):
    """psql exited non-zero; the message is its stderr."""


# The client when the call names none: the repository's psql on PATH.
PSQL = ("psql",)


class NotAReportError(findings.RefusedError):
    """The report file does not decode to a coverage report.

    A kind of the refusal (#2706): `read_reports` and `gather` tell it
    apart, and one nobody catches is a finding, never a traceback.
    """


def psql(client: tuple[str, ...], conninfo: str) -> bytes:
    """Start the client once and read the database's whole answer (#2665).

    `client` is the command line the call named, or PSQL; psql's own
    arguments are appended to it as words, never joined into a string.
    The statements go as repeated `-c`, not on stdin, so a named client
    run without `-i` still reads them.

    Returns:
        What the client printed: the answer's one JSON document.

    Raises:
        ReadError: psql exited non-zero.

    """
    # The repository's own client: the belt pins none.
    done = subprocess.run(
        [
            *client,
            "-X",
            "-q",
            "-A",
            "-t",
            "-v",
            "ON_ERROR_STOP=1",
            "-d",
            conninfo,
            "-c",
            CREATE_SQL,
            "-c",
            READER_SQL,
            "-c",
            REPORT_SQL,
        ],
        capture_output=True,
    )
    if done.returncode != 0:
        said = done.stderr.decode(errors="replace").strip()
        raise ReadError(said or f"psql exited {done.returncode}")
    return done.stdout


def suppresses(options: str) -> bool:
    """Say whether an options line turns any check off.

    Returns:
        True when it sets a check false, or `without_warnings` true; a
        line that only turns checks on suppresses nothing.

    """
    for setting in SETTING.finditer(options):
        name, value = required(setting, "name"), required(setting, "value")
        on = value.lower() in {"true", "on", "yes", "1"}
        if on == (name.lower() == "without_warnings"):
            return True
    return False


def suppressions_in(source: str) -> tuple[Suppression, ...]:
    """Find every options line in a function's source that suppresses.

    Returns:
        Each with its line (as plpgsql_check numbers the source) and the
        reason the comment line directly above it gives, if any.

    """
    lines = source.splitlines()
    found: list[Suppression] = []
    for index, raw in enumerate(lines):
        found_options = OPTIONS.search(raw)
        options = required(found_options, "options") if found_options else None
        if options is None or not suppresses(options):
            continue
        reason = comment(lines[index - 1]) if index else None
        found.append(Suppression(index + 1, options.strip(), reason))
    return tuple(found)


def comment(line: str) -> str | None:
    """Read the reason a comment line gives for the suppression below it.

    Returns:
        The comment's text, or None when the line is no comment, says
        nothing, or is an options line itself.

    """
    said = line.strip()
    if not said.startswith("--") or OPTIONS.search(said):
        return None
    return said.removeprefix("--").strip() or None


def answered_function(value: object, where: str) -> Reading | Unreadable:
    """Build one function's reading from the database's answer for it.

    Returns:
        The reading, or the function the extension could not read, with
        the error its read raised.

    """
    entry = as_object(value, where)
    function = text_field(entry, "function", where)
    if "error" in entry:
        return Unreadable(function, text_field(entry, "error", where))
    source = text_field(entry, "source", where)
    return Reading(
        function=function,
        statement_count=count_field(entry, "statement_count", where),
        ran=ran_field(entry, where),
        branches=branches_field(entry, where),
        source=hashlib.sha256(source.encode()).hexdigest(),
        findings=findings_field(entry, where),
        suppressions=suppressions_in(source),
    )


def gather(client: tuple[str, ...], conninfo: str) -> Report | Failed:
    """Read the settings and every function from the database, in one session.

    Returns:
        The report, or the failure that stopped the collection.

    """
    try:
        answer = psql(client, conninfo)
    except FileNotFoundError:
        # One line: a finding escapes a newline, so the remedy follows a `;`.
        return Failed(
            f"{client[0]} is not on PATH (the repository's own client); "
            "pass the client after --, for example:"
            " collect <conninfo> -- docker exec -i <container> psql"
        )
    except ReadError as exc:
        return Failed(str(exc))
    try:
        document = as_object(load_json(answer), "the document")
        listed = as_array(document.get("functions"), "the document: 'functions'")
        return Report(
            profiler=text_field(document, "profiler", "the document"),
            preload=text_field(document, "preload", "the document"),
            functions=tuple(
                answered_function(item, f"function {index}")
                for index, item in enumerate(listed)
            ),
        )
    except (UndecodableError, NotAReportError) as exc:
        return Failed(f"unreadable answer from the database: {exc}")


def encode(report: Report | Failed) -> str:
    """Write a report in the helper's own wire format.

    Returns:
        The JSON text; fractions as the decimal text the database answered.

    """
    if isinstance(report, Failed):
        document: dict[str, object] = {"error": report.error}
    else:
        entries: list[dict[str, object]] = []
        for f in report.functions:
            if isinstance(f, Unreadable):
                entries.append({"function": f.function, "error": f.error})
            else:
                entries.append({
                    "function": f.function,
                    "statement_count": f.statement_count,
                    "ran": list(f.ran),
                    "branches": [
                        {
                            "stmtid": b.stmtid,
                            "branch_num": b.branch_num,
                            "exec_count": b.exec_count,
                        }
                        for b in f.branches
                    ],
                    "source": f.source,
                    "findings": [
                        {"line": g.line, "level": g.level, "message": g.message}
                        for g in f.findings
                    ],
                    "suppressions": [
                        {"line": u.line, "options": u.options, "reason": u.reason}
                        for u in f.suppressions
                    ],
                })
        document = {
            "profiler": report.profiler,
            "preload": report.preload,
            "functions": entries,
        }
    return json.dumps(document, indent=2) + "\n"


def collect(conninfo: str, client: tuple[str, ...]) -> None:
    """Write the report the teardown owes, beside every other database's.

    The file is created exclusively under a fresh name in the directory
    ORG_PLPGSQL_COVERAGE names, so two teardowns running at once write
    two reports and neither replaces the other (#2163).

    Raises:
        findings.RefusedError: there is nowhere to write it.

    """
    target = os.environ.get(ENV)
    if not target:
        raise findings.RefusedError(
            f"{ENV} is not set — the leg sets it; call collect only then"
        )
    text = encode(gather(client, conninfo))
    directory = Path(target)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except FileExistsError as err:
        raise findings.RefusedError(
            f"{ENV} names {target}, which is not a directory of reports"
        ) from err
    handle, _ = tempfile.mkstemp(
        prefix=REPORT_PREFIX, suffix=REPORT_SUFFIX, dir=directory
    )
    with os.fdopen(handle, "w") as report:
        report.write(text)


def text_field(document: dict[str, object], key: str, where: str) -> str:
    """Read one string field.

    Returns:
        The field.

    Raises:
        NotAReportError: the field is absent or not a string.

    """
    value = document.get(key)
    if not isinstance(value, str):
        raise NotAReportError(f"{where}: '{key}' is not a string")
    return value


def count_field(document: dict[str, object], key: str, where: str) -> int:
    """Read one non-negative integer field (never a boolean).

    Returns:
        The field.

    Raises:
        NotAReportError: the field is absent, not an integer, or negative.

    """
    value = document.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise NotAReportError(f"{where}: '{key}' is not a count")
    return value


def decode_suppression(value: object, where: str) -> Suppression:
    """Decode one recorded suppression.

    Returns:
        The suppression.

    Raises:
        NotAReportError: the entry is not one.

    """
    entry = as_object(value, where)
    line = entry.get("line")
    if isinstance(line, bool) or not isinstance(line, int) or line < 1:
        raise NotAReportError(f"{where}: 'line' is not a line number")
    reason = entry.get("reason")
    if reason is not None and not isinstance(reason, str):
        raise NotAReportError(f"{where}: 'reason' is not a string")
    return Suppression(line, text_field(entry, "options", where), reason)


def decode_finding(value: object, where: str) -> Finding:
    """Decode one static-check finding.

    Returns:
        The finding.

    Raises:
        NotAReportError: the entry is not a finding.

    """
    entry = as_object(value, where)
    line = entry.get("line")
    if line is not None and (isinstance(line, bool) or not isinstance(line, int)):
        raise NotAReportError(f"{where}: 'line' is not a line number")
    return Finding(
        line, text_field(entry, "level", where), text_field(entry, "message", where)
    )


def findings_field(entry: dict[str, object], where: str) -> tuple[Finding, ...]:
    """Read a function's static-check findings (#1605).

    A reading without the static check's answer is not a clean result:
    the helper that wrote it did not ask.

    Returns:
        The findings; empty is clean.

    """
    listed = as_array(entry.get("findings"), f"{where}: 'findings'")
    return tuple(
        decode_finding(item, f"{where} finding {index}")
        for index, item in enumerate(listed)
    )


def decode_function(value: object, where: str) -> Reading | Unreadable:
    """Decode one function entry, in one of its two shapes.

    Returns:
        The reading, or the unreadable function.

    Raises:
        NotAReportError: the entry is neither shape.

    """
    entry = as_object(value, where)
    function = text_field(entry, "function", where)
    if "error" in entry:
        return Unreadable(function, text_field(entry, "error", where))
    suppressed = as_array(entry.get("suppressions"), f"{where}: 'suppressions'")
    reading = Reading(
        function=function,
        statement_count=count_field(entry, "statement_count", where),
        ran=ran_field(entry, where),
        branches=branches_field(entry, where),
        source=text_field(entry, "source", where),
        findings=findings_field(entry, where),
        suppressions=tuple(
            decode_suppression(item, f"{where} suppression {index}")
            for index, item in enumerate(suppressed)
        ),
    )
    # Every id the reading names is one of the statements it counted.
    named = [*reading.ran, *(b.stmtid for b in reading.branches)]
    if any(i > reading.statement_count for i in named):
        raise NotAReportError(
            f"{where}: 'ran' or 'branches' names a statement past 'statement_count'"
        )
    return reading


def ran_field(document: dict[str, object], where: str) -> tuple[int, ...]:
    """Read the ids of the statements that ran: distinct, ascending, from 1.

    Returns:
        The ids.

    Raises:
        NotAReportError: the field is not such a list.

    """
    value = document.get("ran")
    ids = value if isinstance(value, list) else None
    if ids is None or any(
        isinstance(i, bool) or not isinstance(i, int) or i < 1 for i in ids
    ):
        raise NotAReportError(f"{where}: 'ran' is not a list of statement ids")
    found = tuple(i for i in ids if isinstance(i, int))
    if list(found) != sorted(set(found)):
        raise NotAReportError(f"{where}: 'ran' is not a list of statement ids")
    return found


def decode_branch(value: object, where: str) -> Branch:
    """Decode one branch: its statement, its number, its count.

    Returns:
        The branch.

    Raises:
        NotAReportError: the entry is not one.

    """
    entry = as_object(value, where)
    branch = Branch(
        stmtid=count_field(entry, "stmtid", where),
        branch_num=count_field(entry, "branch_num", where),
        exec_count=count_field(entry, "exec_count", where),
    )
    if not branch.stmtid or not branch.branch_num:
        raise NotAReportError(f"{where}: 'stmtid' and 'branch_num' count from 1")
    return branch


def branches_field(entry: dict[str, object], where: str) -> tuple[Branch, ...]:
    """Read a function's branches (#2169): distinct, by statement then number.

    Returns:
        The branches; empty for a function with none.

    Raises:
        NotAReportError: the field is not such a list.

    """
    listed = as_array(entry.get("branches"), f"{where}: 'branches'")
    found = tuple(
        decode_branch(item, f"{where} branch {index}")
        for index, item in enumerate(listed)
    )
    keys = [(b.stmtid, b.branch_num) for b in found]
    if keys != sorted(set(keys)):
        raise NotAReportError(f"{where}: 'branches' is not a list of distinct branches")
    return found


def decode(source: bytes) -> Report | Failed:
    """Decode a report file: the one place its JSON is read.

    Returns:
        The typed report.

    Raises:
        NotAReportError: what about the file is not a coverage report.

    """
    try:
        decoded = load_json(source)
    except UndecodableError as exc:
        raise NotAReportError(f"not JSON ({exc})") from exc
    # A wrong shape the shared readers refuse is this report's refusal.
    try:
        document = as_object(decoded, "the document")
        if "error" in document:
            return Failed(text_field(document, "error", "the document"))
        listed = as_array(document.get("functions"), "the document: 'functions'")
        functions = tuple(
            decode_function(item, f"function {index}")
            for index, item in enumerate(listed)
        )
    except UndecodableError as exc:
        raise NotAReportError(str(exc)) from exc
    return Report(
        profiler=text_field(document, "profiler", "the document"),
        preload=text_field(document, "preload", "the document"),
        functions=functions,
    )


def percent(part: int, whole: int) -> str:
    """Format a count over a count as a percentage, truncated to two places.

    Returns:
        The percentage without a sign.

    """
    share = Decimal(part) * HUNDRED / Decimal(whole)
    return str(share.quantize(PLACES, rounding=ROUND_DOWN))


def counted(part: int, whole: int) -> str:
    """Write a count over a count, with its percentage.

    Returns:
        `<part> of <whole> (<percent>%)`.

    """
    return f"{part} of {whole} ({percent(part, whole)}%)"


def unmeasured(report: Report | Failed) -> list[str]:
    """Name every reason the report's figures are not a measurement.

    Returns:
        The refusal lines: a failed collection, a profiler off or not
        preloaded, and every function the extension could not read.

    """
    if isinstance(report, Failed):
        return [f"the teardown's collection failed: {report.error}"]
    lines = []
    if report.profiler != "on":
        lines.append(
            f"plpgsql_check.profiler is '{report.profiler}' —"
            " with the profiler off every function reads 0%, which is not a"
            " measurement; start the test database with"
            " -c plpgsql_check.profiler=on"
        )
    if "plpgsql_check" not in [p.strip() for p in report.preload.split(",")]:
        lines.append(
            f"plpgsql_check is not in shared_preload_libraries"
            f" ('{report.preload}') — the profile is per session and"
            " the teardown sees none of the suite's; preload plpgsql,plpgsql_check"
        )
    unread = [f for f in report.functions if isinstance(f, Unreadable)]
    lines.extend(f"plpgsql_check cannot read {f.function}: {f.error}" for f in unread)
    if unread:
        lines.append(
            f"{len(unread)} function(s) unreadable — a function the"
            " extension cannot read is never dropped from the total"
        )
    return lines


def unclean(report: Report) -> list[str]:
    """Name every static-check finding and unexplained suppression (#1605).

    Returns:
        The refusal lines, each a finding about the plpgsql leg.

    """
    # Judged before the floor: every optional check is on so that what it
    # reports is held, so every finding is red, whatever its level.
    found = [
        (f.function, g)
        for f in report.functions
        if isinstance(f, Reading)
        for g in f.findings
    ]
    lines = [
        f"{function}: line {'-' if g.line is None else g.line}: {g.level}: {g.message}"
        for function, g in found
    ]
    if found:
        lines.append(
            f"{len(found)} static-check finding(s) — plpgsql_check"
            " reads each as a body that cannot do what it says"
        )
    # A suppression is allowed only with its reason (#1605): the comment
    # line directly above it.
    lines.extend(
        f"{f.function}: line {u.line}: suppression `{u.options}` has no"
        " reason — the comment line directly above it says why"
        for f in report.functions
        if isinstance(f, Reading)
        for u in f.suppressions
        if u.reason is None
    )
    return lines


def suppressed_lines(label: str, report: Report) -> list[str]:
    """Name every suppression that carries its reason, on every run.

    Returns:
        One line per suppression, so none is invisible.

    """
    return [
        f"{label}: plpgsql: {f.function}: line {u.line}: suppresses"
        f" `{u.options}` — {u.reason}"
        for f in report.functions
        if isinstance(f, Reading)
        for u in f.suppressions
        if u.reason is not None
    ]


@dataclass(frozen=True)
class Merged:
    """One function across every database that holds it (#2163)."""

    function: str
    statement_count: int
    # The union of the statement ids any database ran.
    ran: frozenset[int]
    # Each branch's executions, summed over every database, by statement
    # id and branch number (#2169).
    branches: Counter[tuple[int, int]]

    @property
    def executed(self) -> int:
        """Count the statements any database ran."""
        return len(self.ran)

    @property
    def taken(self) -> int:
        """Count the branches any database took."""
        return sum(1 for runs in self.branches.values() if runs)


def merge(reports: list[Report]) -> tuple[list[Merged], list[str]]:
    """Merge the readings by signature: statements by id, branches by place.

    Returns:
        Every function in first-seen order, and the refusal for each
        signature whose body differs between databases (its statement
        ids number different statements, so they cannot be merged).

    """
    grouped: dict[str, list[Reading]] = {}
    for report in reports:
        for f in report.functions:
            if isinstance(f, Reading):
                grouped.setdefault(f.function, []).append(f)
    merged: list[Merged] = []
    lines: list[str] = []
    for function, readings in grouped.items():
        first = readings[0]
        if any(
            (r.source, r.statement_count) != (first.source, first.statement_count)
            for r in readings
        ):
            lines.append(
                f"{function}: its body differs between the databases merged —"
                " statement ids are merged over one body only; build every"
                " test database from the same schema"
            )
            continue
        ran = frozenset(i for r in readings for i in r.ran)
        branches: Counter[tuple[int, int]] = Counter()
        for r in readings:
            for b in r.branches:
                branches[b.stmtid, b.branch_num] += b.exec_count
        merged.append(Merged(function, first.statement_count, ran, branches))
    return merged, lines


def unrun(merged: list[Merged], databases: int) -> list[str]:
    """Name every function no database ran (the owner's ruling, 2026-11-27).

    Returns:
        One refusal per function none of whose statements ran.

    """
    where = "the database" if databases == 1 else f"any of the {databases} databases"
    return [
        f"{m.function}: none of its {m.statement_count} statements ran in"
        f" {where} measured — a function no test runs is red, whatever"
        " the total"
        for m in merged
        if not m.ran
    ]


def reports_at(path: Path) -> list[Path]:
    """List the reports a path holds: a directory's, or the one file.

    Returns:
        The report files, sorted by name; empty when there is none.

    """
    if path.is_dir():
        return sorted(
            p for p in path.iterdir() if p.suffix == REPORT_SUFFIX and p.is_file()
        )
    return [path] if path.is_file() else []


def read_reports(paths: list[Path]) -> list[Report | Failed]:
    """Decode every report, naming each that is not one.

    Returns:
        The decoded reports.

    Raises:
        findings.RefusedError: a file is not a report, every such file
            named.

    """
    decoded: list[Report | Failed] = []
    bad: list[str] = []
    for path in paths:
        which = "the report" if len(paths) == 1 else f"the report {path.name}"
        try:
            decoded.append(decode(path.read_bytes()))
        except NotAReportError as exc:
            bad.append(f"{which} is not a coverage report: {exc}")
    if len(bad) == 1:
        raise findings.RefusedError(bad[0], subject=LEG)
    if bad:
        raise findings.RefusedError(
            f"{len(bad)} reports are not coverage reports", bad, subject=LEG
        )
    return decoded


def once(lines: Iterable[str]) -> list[str]:
    """Keep each line once, in the order first given.

    Returns:
        The lines: what every database repeats is named once.

    """
    seen: set[str] = set()
    kept: list[str] = []
    for line in lines:
        if line not in seen:
            seen.add(line)
            kept.append(line)
    return kept


def judged(decoded: list[Report | Failed]) -> tuple[list[Merged], list[str]]:
    """Merge the reports, after every reason they cannot be merged.

    Returns:
        The merged functions, and every refusal, each named once however
        many databases repeat it. The functions are a measurement only
        when there is no refusal.

    """
    reports = [r for r in decoded if isinstance(r, Report)]
    unread = [x for r in decoded for x in unmeasured(r)]
    unread.extend(x for r in reports for x in unclean(r))
    if unread:
        return [], once(unread)
    merged, differ = merge(reports)
    if differ:
        return merged, differ
    return merged, unrun(merged, len(reports))


def totalled(label: str, databases: int, merged: list[Merged]) -> list[str]:
    """Print the per-function figures and the totals; take the two legs.

    Returns:
        The leg lines.

    """
    for m in merged:
        said = counted(m.taken, len(m.branches)) if m.branches else "none"
        print(
            f"{label}: plpgsql: {m.function}:"
            f" statements {counted(m.executed, m.statement_count)},"
            f" branches {said}",
            file=sys.stderr,
        )
    executed = sum(m.executed for m in merged)
    # Never 0: leg_lines returns before this when no function was
    # merged, and every merged function ran a statement, or unrun
    # refused it.
    statements = sum(m.statement_count for m in merged)
    taken = sum(m.taken for m in merged)
    branches = sum(len(m.branches) for m in merged)
    across = "" if databases == 1 else f" across {databases} databases"
    branched = (
        counted(taken, branches) if branches else "none: no function has a branch"
    )
    print(
        f"{label}: plpgsql: total statements {counted(executed, statements)}"
        f"{across}, branches {branched}",
        file=sys.stderr,
    )
    legs = [f"plpgsql {percent(executed, statements)}"]
    if branches:
        legs.append(f"plpgsql-branches {percent(taken, branches)}")
    return legs


def leg_lines(label: str, report_path: str) -> list[str]:
    """Take the two legs from every report, merged, or refuse by name (#2444).

    Returns:
        The leg lines; none with no PL/pgSQL function.

    Raises:
        findings.RefusedError: no report was written, or one is refused,
            with every reason.

    """
    paths = reports_at(Path(report_path))
    if not paths:
        raise findings.RefusedError(
            (
                "the test task wrote no report — its teardown"
                f" must call belt plpgsql-coverage collect while {ENV} is set"
            ),
            subject=LEG,
        )
    decoded = read_reports(paths)
    reports = [r for r in decoded if isinstance(r, Report)]
    for line in once(x for r in reports for x in suppressed_lines(label, r)):
        print(line, file=sys.stderr)
    merged, lines = judged(decoded)
    if len(lines) == 1:
        raise findings.RefusedError(lines[0], subject=LEG)
    if lines:
        raise findings.RefusedError(
            f"the reports are not a measurement, for {len(lines)} reasons",
            lines,
            subject=LEG,
        )
    if not merged:
        print(
            f"{label}: plpgsql: the database holds no PL/pgSQL function",
            file=sys.stderr,
        )
        return []
    return totalled(label, len(reports), merged)


def totals(label: str, report_path: str) -> None:
    """Print the two legs from every report, merged (none, with no function)."""
    for line in leg_lines(label, report_path):
        print(line)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str
    conninfo: str
    client: list[str]
    label: str
    report: str


def main(argv: list[str]) -> int:
    """Dispatch a subcommand.

    Returns:
        0 once collect has written or totals has printed (a refusal is
        raised to the launcher); argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog=f"belt {NAME}", description="Collect a database's PL/pgSQL coverage"
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    collecting = modes.add_parser("collect", help="write the teardown's report")
    collecting.add_argument("conninfo", metavar="CONNINFO")
    collecting.add_argument(
        "client", nargs="*", metavar="CLIENT", help="after --: the client to run"
    )
    totalling = modes.add_parser("totals", help="total the reports")
    totalling.add_argument("label", metavar="LABEL")
    totalling.add_argument("report", metavar="REPORT")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    if args.mode == "totals":
        totals(args.label, args.report)
        return 0
    collect(args.conninfo, tuple(args.client) or PSQL)
    return 0
