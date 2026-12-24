"""Table tests for lint:sql, fix:sql and the snapshots they leave out (#1240).

lint:sql and fix:sql leave the belt's pg-schema snapshots to
lint:pg-schema, and belt/pg_snapshots.py's `derive` is the one
derivation of which files those are (#2191 moved both from shell; its
rows are in test_pg_snapshots.py). Each row plants a git
repository and two shims first on PATH: cargo, which answers `metadata`
with the planted document (the canon pins no Rust) and fails anything
else, so a row that reaches for a build is red; and sqlfluff, which
records the paths it was handed and runs the belt's REAL sqlfluff on
them under the delivered config, so its status is sqlfluff's own. Every
row asserts the list sqlfluff was handed and the lines printed.

Every row calls `main` in this process (#2706): the skip when no SQL is
tracked, which the task file's guard held before, is the command's,
and a refusal is raised, ended as the launcher ends it.

Mutation-checked when the rows drove the shell, one mutant at a time:
the exclusion emptied reds 5 rows; a filename match
(`*schema.snapshot.sql`) in place of the derivation reds 4; the
derivation's refusal swallowed reds 1; a root crate's path left as
`./schema.snapshot.sql` reds 1.

GIT ENVIRONMENT IS SCRUBBED (#857): every git here runs in
`support.environment`, never the caller's.
"""

import functools
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, sql_lint
from belt.rust_task import NO_CARGO
from belt.tree import MISE
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

SNAPSHOT = "crates/ext/schema.snapshot.sql"
# A file size past what one read of the file takes, so a skip that read
# only its head would miss the rest.
PAST_THE_READ = 20000
CONFIG_REFUSED = 2  # sqlfluff's status for a config it refuses
# The belt's real sqlfluff, or None. Never a bare-name fallback (#1528):
# the rows put a shim NAMED sqlfluff first on PATH and exec this from
# it, so with no real one installed a bare name resolved to the shim,
# which exec'd itself until the job's timeout. Measured on the canon's
# own suite with only the badge job's five tools installed: 8,364
# self-execs in 1m33s on the first lint:sql row, and on main the
# coverage upload job sat in it for its whole 30 minutes on every push.
SQLFLUFF_MISSING = (
    "sqlfluff is not on PATH: these rows run the belt's real sqlfluff behind"
    " a shim named sqlfluff, and cannot run without it — run: mise install"
)
# release-lab's tracked `crates/lab-pg/schema.snapshot.sql` at its
# v1.66.0 bump (release-lab@f46c3e3), as `fix:pg-schema` wrote it: the
# file that reddened `lint:sql` with LT05 and RF06 (#1240). Real, so the
# rows plant the red that was measured, not one written to order.
LAB_SNAPSHOT = (
    'CREATE FUNCTION "lab_answer"() RETURNS INT STRICT LANGUAGE c AS '
    "'MODULE_PATHNAME', 'lab_answer_wrapper';\n"
    'CREATE FUNCTION "lab_version"() RETURNS TEXT STRICT LANGUAGE c AS '
    "'MODULE_PATHNAME', 'lab_version_wrapper';\n"
)
# SQL the delivered config passes: the file that must still be linted.
CLEAN_SQL = "SELECT 1;\n"

# Stands in for cargo: answers `metadata` with the planted document and
# fails anything else, so a row that reaches for a build is red.
CARGO_SHIM = """#!/usr/bin/env bash
[[ ${1:-} == metadata ]] || exit 99
[[ -f ${PLANT_METADATA} ]] || exit 101
cat "${PLANT_METADATA}"
"""
# Records the paths sqlfluff was handed, and its whole argv one argument
# a line, then runs the REAL sqlfluff on them under the delivered
# config, so its exit status is sqlfluff's own.
SQLFLUFF_SHIM = """#!/usr/bin/env bash
printf '%s\\n' "$@" > "${PLANT_SQLFLUFF_ARGV}"
for arg in "$@"; do
  [[ ${arg} == *.sql ]] && printf '%s\\n' "${arg}" >> "${PLANT_SQLFLUFF_LOG}"
done
exec "${PLANT_SQLFLUFF}" "$@"
"""
FINDINGS_ABOVE = (
    "lint:sql: findings above — run fix:sql for the fixable ones; the rest by hand"
)


def real_sqlfluff() -> str:
    """Find the belt's sqlfluff, or fail by name without it (#1528).

    Returns:
        Its absolute path.

    """
    found = support.optional_tool("sqlfluff")
    if found is None:
        pytest.fail(SQLFLUFF_MISSING)
    return found


class Planted:
    """A planted repository, its cargo metadata, and the two shims."""

    def __init__(
        self,
        tmp_path: Path,
        request: pytest.FixtureRequest,
        *,
        env: support.Env,
    ) -> None:
        """Make a repository, the shims, and an empty member list.

        The tool is asserted first, as the belt's tasks assert theirs: a
        row that needs sqlfluff fails by name without it (#1528).
        """
        self.root = tmp_path
        self.shims = Path(tempfile.mkdtemp()).resolve()
        request.addfinalizer(
            functools.partial(shutil.rmtree, self.shims, ignore_errors=True)
        )
        for name, text in (("cargo", CARGO_SHIM), ("sqlfluff", SQLFLUFF_SHIM)):
            shim = self.shims / name
            shim.write_text(text)
            shim.chmod(0o755)
        self.log = self.shims / "sqlfluff.log"
        self.argv = self.shims / "sqlfluff.argv"
        self.metadata = self.shims / "metadata.json"
        self.packages: list[dict[str, object]] = []
        base = env(
            PLANT_METADATA=str(self.metadata),
            PLANT_SQLFLUFF=real_sqlfluff(),
            PLANT_SQLFLUFF_LOG=str(self.log),
            PLANT_SQLFLUFF_ARGV=str(self.argv),
        )
        self.env = base | {"PATH": f"{self.shims}:{base.get('PATH', '')}"}
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the planted repository."""
        subprocess.run(
            ["git", *args], cwd=self.root, env=self.env, capture_output=True, check=True
        )

    def member(self, where: str, *, pgrx: bool, manifest: str | None = None) -> None:
        """Plant a tracked crate, an extension when `pgrx` is set.

        `manifest` is the path cargo reports for it; by default the
        crate's own Cargo.toml.
        """
        crate = self.root / where
        crate.mkdir(parents=True, exist_ok=True)
        (crate / "Cargo.toml").write_text("[package]\n")
        self.git("add", str(Path(where) / "Cargo.toml"))
        name = Path(where).name if where != "." else "rootext"
        features: dict[str, list[str]] = (
            {"pg17": [], "pg18": [], "pg_test": []} if pgrx else {}
        )
        self.packages.append({
            "id": f"path+file://{crate}#0.1.0",
            "name": name,
            "version": "0.1.0",
            "features": features,
            "dependencies": [{"name": "pgrx" if pgrx else "serde"}],
            "manifest_path": manifest or str(crate / "Cargo.toml"),
        })

    def sql(self, path: str, text: str) -> None:
        """Plant and track one SQL file."""
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text)
        self.git("add", path)

    def document(self) -> None:
        """Write cargo's metadata for the planted members, if any."""
        doc: dict[str, object] = {
            "workspace_root": str(self.root),
            "workspace_members": [pkg["id"] for pkg in self.packages],
            "packages": self.packages,
        }
        if self.packages:
            self.metadata.write_text(json.dumps(doc))

    def enter(self, monkeypatch: pytest.MonkeyPatch, task: str) -> None:
        """Stand in the planted repository as the task's `main` meets it."""
        self.document()
        monkeypatch.delenv(sql_lint.INPUT, raising=False)
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("MISE_TASK_NAME", task)
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.chdir(self.root)

    def handed(self) -> list[str]:
        """Read the paths sqlfluff was handed.

        Returns:
            Them sorted; empty when it never ran.

        """
        if not self.log.exists():
            return []
        return sorted(self.log.read_text().splitlines())


@pytest.fixture
def planted(
    tmp_path: Path,
    request: pytest.FixtureRequest,
    env: support.Env,
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, request, env=env)


type Run = Callable[[str], tuple[int, str, str]]


@pytest.fixture
def run(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> Run:
    """Give a row the in-process call of `belt sql-lint <mode>`, ended as launched.

    Returns:
        The runner: its status, stdout and stderr.

    """

    def called(mode: str) -> tuple[int, str, str]:
        planted.enter(monkeypatch, f"{mode}:sql")
        status = launcher.ended(lambda: sql_lint.main([mode]))
        out, err = capfd.readouterr()
        return status, out, err

    return called


def test_the_planted_snapshot_is_one_sqlfluff_reds(planted: Planted) -> None:
    """Precondition: without the skip, the snapshot row would be red."""
    path = planted.root / "snapshot.sql"
    path.write_text(LAB_SNAPSHOT)
    done = subprocess.run(
        [real_sqlfluff(), "lint", "--config", str(MISE / "sqlfluff.cfg"), str(path)],
        capture_output=True,
        text=True,
    )
    assert done.returncode == 1
    assert "LT05" in done.stdout
    assert "RF06" in done.stdout


def test_lint_leaves_the_snapshot_out(planted: Planted, run: Run) -> None:
    """Linting: the snapshot sqlfluff would red is not handed it."""
    planted.member("crates/ext", pgrx=True)
    planted.sql(SNAPSHOT, LAB_SNAPSHOT)
    planted.sql("crates/ext/sql/ext--0.1.0--0.2.0.sql", CLEAN_SQL)
    status, out, err = run("lint")
    assert (status, err) == (0, "")
    assert planted.handed() == ["crates/ext/sql/ext--0.1.0--0.2.0.sql"]
    assert (
        "lint:sql: 1 file(s) linted, 1 pg-schema snapshot(s) left to lint:pg-schema\n"
    ) in out


def test_fix_leaves_the_snapshot_byte_for_byte(planted: Planted, run: Run) -> None:
    """Fixing hands sqlfluff the same list and never rewrites the snapshot."""
    planted.member("crates/ext", pgrx=True)
    planted.sql(SNAPSHOT, LAB_SNAPSHOT)
    planted.sql("crates/plain/schema.snapshot.sql", LAB_SNAPSHOT)
    status, _, err = run("fix")
    assert status == 0, err
    assert planted.handed() == ["crates/plain/schema.snapshot.sql"]
    assert (planted.root / SNAPSHOT).read_text() == LAB_SNAPSHOT
    fixed = (planted.root / "crates/plain/schema.snapshot.sql").read_text()
    assert fixed != LAB_SNAPSHOT


@pytest.mark.parametrize("mode", ["lint", "fix"])
def test_no_sql_is_the_task_s_skip(mode: str, planted: Planted, run: Run) -> None:
    """No SQL tracked (vendor/ is not the repository's): skipped before cargo."""
    planted.member("crates/ext", pgrx=True)
    planted.sql("vendor/dep/up.sql", CLEAN_SQL)
    (planted.root / "untracked.sql").write_text(CLEAN_SQL)
    (planted.shims / "cargo").unlink()
    planted.env["PATH"] = support.git_only(planted.shims)
    assert run(mode) == (0, f"{mode}:sql: no SQL tracked, skipped\n", "")
    assert planted.handed() == []


def test_extension_at_the_workspace_root_is_left_out(
    planted: Planted, run: Run
) -> None:
    """A root crate's snapshot is spelled the way git ls-files spells it."""
    planted.member(".", pgrx=True)
    planted.sql("schema.snapshot.sql", LAB_SNAPSHOT)
    planted.sql("sql/up.sql", CLEAN_SQL)
    status, out, err = run("lint")
    assert (status, err) == (0, "")
    assert planted.handed() == ["sql/up.sql"]
    assert out.endswith(
        "lint:sql: 1 file(s) linted, 1 pg-schema snapshot(s) left to lint:pg-schema\n"
    ), out


def test_same_name_outside_an_extension_is_still_linted(
    planted: Planted, run: Run
) -> None:
    """Derived from the crates, never matched by filename."""
    planted.member("crates/ext", pgrx=True)
    planted.member("crates/plain", pgrx=False)
    planted.sql(SNAPSHOT, LAB_SNAPSHOT)
    planted.sql("crates/plain/schema.snapshot.sql", LAB_SNAPSHOT)
    planted.sql("db/schema.snapshot.sql", CLEAN_SQL)
    status, out, err = run("lint")
    assert status == 1
    want = ["crates/plain/schema.snapshot.sql", "db/schema.snapshot.sql"]
    assert planted.handed() == want
    assert "crates/plain/schema.snapshot.sql] FAIL" in out
    assert err.splitlines() == [FINDINGS_ABOVE]


def test_no_extension_excludes_nothing(planted: Planted, run: Run) -> None:
    """A Rust workspace with no pgrx member owns no SQL."""
    planted.member("crates/plain", pgrx=False)
    planted.sql("crates/plain/schema.snapshot.sql", LAB_SNAPSHOT)
    planted.sql("db/up.sql", CLEAN_SQL)
    status, _, err = run("lint")
    assert status == 1
    assert planted.handed() == ["crates/plain/schema.snapshot.sql", "db/up.sql"]
    assert err.splitlines() == [FINDINGS_ABOVE]


def test_no_cargo_manifest_excludes_nothing_and_asks_no_cargo(
    planted: Planted, run: Run
) -> None:
    """No Cargo.toml tracked: the shim would exit 101 if asked."""
    planted.sql("schema.snapshot.sql", CLEAN_SQL)
    planted.sql("db/up.sql", CLEAN_SQL)
    status, out, err = run("lint")
    assert (status, err) == (0, "")
    assert planted.handed() == ["db/up.sql", "schema.snapshot.sql"]
    assert out.endswith(
        "lint:sql: 2 file(s) linted, 0 pg-schema snapshot(s) left to lint:pg-schema\n"
    ), out


def test_sql_over_the_size_default_is_linted(planted: Planted, run: Run) -> None:
    """A file past sqlfluff's 20 000-byte default is linted (#2142).

    The default skips it with a WARNING and exit 0; the delivered
    config sets no limit, so its one finding, on the last line, reds.
    """
    planted.sql("db/big.sql", CLEAN_SQL.upper() * 2100 + "select 1;\n")
    assert (planted.root / "db/big.sql").stat().st_size > PAST_THE_READ
    status, out, err = run("lint")
    assert status == 1
    assert planted.handed() == ["db/big.sql"]
    assert "L:2101 | P:   1 | CP01 | Keywords must be consistently upper case." in out
    assert "Skipping to avoid parser lock" not in out + err
    assert err.splitlines() == [FINDINGS_ABOVE]


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        (
            "lint",
            (
                "lint:sql: only belt-owned SQL tracked"
                " (1 pg-schema snapshot(s)), skipped\n"
            ),
        ),
        ("fix", "fix:sql: only belt-owned SQL tracked, skipped\n"),
    ],
)
def test_only_belt_owned_sql_skips_without_sqlfluff(
    mode: str, message: str, planted: Planted, run: Run
) -> None:
    """Nothing left to lint is a skip, not sqlfluff with no paths."""
    planted.member("crates/ext", pgrx=True)
    planted.sql(SNAPSHOT, LAB_SNAPSHOT)
    assert run(mode) == (0, message, "")
    assert planted.handed() == []


@pytest.mark.parametrize("mode", ["lint", "fix"])
def test_a_red_derivation_reds_before_sqlfluff(
    mode: str, planted: Planted, run: Run
) -> None:
    """A broken cargo must not read as "the belt owns nothing"."""
    planted.member("crates/ext", pgrx=True)
    planted.sql(SNAPSHOT, LAB_SNAPSHOT)
    planted.sql("db/up.sql", CLEAN_SQL)
    # No metadata document: the shim exits 101.
    planted.packages.clear()
    assert run(mode) == (
        support.CARGO_FAILED,
        "",
        f"{mode}:sql: {support.METADATA} exited {support.CARGO_FAILED}\n",
    )
    assert planted.handed() == []


def test_a_violation_left_by_fix_is_status_0(planted: Planted, run: Run) -> None:
    """A violation sqlfluff fix leaves is 0, and the fixable is written (#2496).

    `SELECT *` is AM04, which sqlfluff reports and never rewrites; the
    lowercase `from` is CP01, which it does.
    """
    planted.sql("db/up.sql", "SELECT * from a;\n")
    status, _, err = run("fix")
    assert status == 0
    assert planted.handed() == ["db/up.sql"]
    assert (planted.root / "db/up.sql").read_text() == "SELECT * FROM a;\n"
    assert "findings above" not in err, err


def test_a_config_sqlfluff_refuses_is_its_status(
    planted: Planted, run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A config naming no dialect is sqlfluff's 2, never read as a finding (#2496)."""
    belt = planted.shims / "belt"
    belt.mkdir()
    (belt / "sqlfluff.cfg").write_text("[sqlfluff]\ntemplater = raw\n")
    monkeypatch.setattr(sql_lint, "MISE", belt)
    planted.sql("db/up.sql", "SELECT 1 FROM a;\n")
    status, _, _ = run("fix")
    assert status == CONFIG_REFUSED


@pytest.mark.parametrize("mode", ["lint", "fix"])
def test_sqlfluff_is_handed_the_mode_the_config_and_the_files(
    mode: str, planted: Planted, run: Run
) -> None:
    """The argv sqlfluff is handed, whole: no deprecated --force (#2284).

    sqlfluff 4.5.0 warns that -f/--force is deprecated on every fix, as
    fixing without asking has been its default since 3.0.
    """
    planted.sql("db/up.sql", CLEAN_SQL)
    status, _, err = run(mode)
    assert (status, err) == (0, "")
    assert planted.argv.read_text().splitlines() == [
        mode,
        "--config",
        str(MISE / "sqlfluff.cfg"),
        "--ignore-local-config",
        "db/up.sql",
    ]


def test_the_variable_is_not_read(
    planted: Planted, run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both belt variables name an empty directory: the planted belt answers.

    The delivered config is the package's own tree's, never a tree the
    environment names (#2638, section F).
    """
    belt, empty = planted.shims / "belt", planted.shims / "empty"
    belt.mkdir()
    empty.mkdir()
    (belt / "sqlfluff.cfg").write_text("[sqlfluff]\ntemplater = raw\n")
    monkeypatch.setattr(sql_lint, "MISE", belt)
    planted.env["ORG_BELT_DIR"] = str(empty)
    planted.env["ORG_CANON_DIR"] = str(empty)
    planted.sql("db/up.sql", CLEAN_SQL)
    status, _, _ = run("fix")
    assert status == CONFIG_REFUSED
    assert planted.argv.read_text().splitlines()[2] == str(belt / "sqlfluff.cfg")


# A column named for a keyword: RF04's finding and no other (measured
# on sqlfluff 4.5.0 under the delivered config).
KEYWORD_COLUMN = "CREATE TABLE t (\n    year INT\n);\n"
RF04 = "L:   2 | P:   5 | RF04 | Keywords should not be used as identifiers."


@pytest.mark.parametrize(
    ("escape", "sql"),
    [
        # A repository's own config: read by sqlfluff over the one it
        # was handed, until --ignore-local-config.
        ({".sqlfluff": "[sqlfluff]\nexclude_rules = RF04\n"}, KEYWORD_COLUMN),
        # An ignore comment, coded and bare: honoured until disable_noqa.
        ({}, KEYWORD_COLUMN.replace("INT", "INT  -- noqa: RF04")),
        ({}, KEYWORD_COLUMN.replace("INT", "INT  -- noqa")),
    ],
)
def test_a_repository_escape_is_not_honoured(
    escape: dict[str, str], sql: str, planted: Planted, run: Run
) -> None:
    """Each escape over RF04's finding (#2415): the finding is read."""
    for name, text in escape.items():
        planted.sql(name, text)
    planted.sql("db/up.sql", sql)
    status, out, err = run("lint")
    assert status == 1
    assert RF04 in out, out
    assert err.splitlines() == [FINDINGS_ABOVE]


# Two keyword-named columns: RF04 reads both until the input names one.
TWO_KEYWORD_COLUMNS = "CREATE TABLE t (\n    year INT,\n    zone TEXT\n);\n"
ZONE = "L:   3 | P:   5 | RF04 | Keywords should not be used as identifiers."


@pytest.mark.parametrize(
    ("value", "reads_year"),
    [
        # Unset: the empty list, the delivered config handed over as is.
        (None, True),
        ("", True),
        ("year", False),
        # Blanks between commas, and around a word, are dropped.
        (" ,year,, ", False),
    ],
)
def test_the_input_names_the_keyword_columns(
    value: str | None, *, reads_year: bool, planted: Planted, run: Run
) -> None:
    """ORG_SQL_KEYWORD_COLUMNS reaches RF04 and no other column (#2415)."""
    if value is not None:
        planted.env[sql_lint.INPUT] = value
    planted.sql("db/up.sql", TWO_KEYWORD_COLUMNS)
    status, out, err = run("lint")
    assert status == 1
    assert err.splitlines() == [FINDINGS_ABOVE]
    assert (RF04 in out) == reads_year, out
    assert ZONE in out, out
    config = planted.argv.read_text().splitlines()[2]
    assert (config == str(MISE / "sqlfluff.cfg")) == reads_year, config
    assert not config.startswith(str(planted.root)), config


def test_every_column_the_input_names_is_ignored(planted: Planted, run: Run) -> None:
    """Two names, comma-joined into RF04's ignore_words: neither is read."""
    planted.env[sql_lint.INPUT] = "year,zone"
    planted.sql("db/up.sql", TWO_KEYWORD_COLUMNS)
    status, out, err = run("lint")
    assert (status, err) == (0, "")
    assert out.splitlines()[-1] == (
        "lint:sql: 1 file(s) linted, 0 pg-schema snapshot(s) left to lint:pg-schema"
    )


@pytest.mark.parametrize("token", ['year"', "year zone", "year]", "1year", "a;b"])
def test_a_token_that_is_not_a_word_is_refused(
    token: str, planted: Planted, run: Run
) -> None:
    """A quote, space, bracket or digit first fails the task, never sqlfluff."""
    planted.env[sql_lint.INPUT] = f"zone,{token}"
    planted.sql("db/up.sql", CLEAN_SQL)
    status, out, err = run("lint")
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        f'lint:sql: ORG_SQL_KEYWORD_COLUMNS holds "{token}", which is not a word',
        '  expected a comma-separated list of column names, e.g. "year,zone"',
    ]
    assert planted.handed() == []


def test_no_cargo_and_a_bad_input_are_both_said(planted: Planted, run: Run) -> None:
    """A red derivation does not hide a value that is not words (#2500)."""
    planted.member("crates/ext", pgrx=True)
    planted.sql("db/up.sql", CLEAN_SQL)
    (planted.shims / "cargo").unlink()
    planted.env["PATH"] = support.git_only(planted.shims)
    planted.env[sql_lint.INPUT] = 'zone,year"'
    status, out, err = run("lint")
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        f"lint:sql: {NO_CARGO}",
        'lint:sql: ORG_SQL_KEYWORD_COLUMNS holds "year"", which is not a word',
        '  expected a comma-separated list of column names, e.g. "year,zone"',
    ]
    assert planted.handed() == []


@pytest.mark.parametrize("unread", ["snapshots", "columns"])
def test_either_input_unread_stops_the_lint(
    unread: str, planted: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One alone is enough, raised under what it stops."""
    planted.sql("db/up.sql", CLEAN_SQL)
    if unread == "snapshots":
        planted.member("crates/ext", pgrx=True)
        (planted.shims / "cargo").unlink()
        planted.env["PATH"] = support.git_only(planted.shims)
    else:
        planted.env[sql_lint.INPUT] = 'year"'
    planted.enter(monkeypatch, "lint:sql")
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        sql_lint.main(["lint"])
    assert raised.value.message == "lint:sql cannot read what it lints by"


@pytest.mark.parametrize("mode", ["lint", "fix"])
def test_a_bad_input_is_red_where_only_belt_sql_is_tracked(
    mode: str, planted: Planted, run: Run
) -> None:
    """The value is read wherever SQL is tracked, before the belt-owned skip."""
    planted.member("crates/ext", pgrx=True)
    planted.sql(SNAPSHOT, LAB_SNAPSHOT)
    planted.env[sql_lint.INPUT] = 'year"'
    status, out, err = run(mode)
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        f'{mode}:sql: ORG_SQL_KEYWORD_COLUMNS holds "year"", which is not a word',
        '  expected a comma-separated list of column names, e.g. "year,zone"',
    ]
    assert planted.handed() == []


def test_postgres_icu_locale_is_no_finding(planted: Planted, run: Run) -> None:
    """`und-x-icu` is PostgreSQL's own locale name, not RF05's (#2415)."""
    planted.sql(
        "db/up.sql", 'CREATE TABLE t (\n    body TEXT COLLATE "und-x-icu"\n);\n'
    )
    status, out, err = run("lint")
    assert (status, err) == (0, "")
    assert "RF05" not in out, out


def test_a_token_that_is_not_a_word_raises_the_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reader raises it, for the launcher to write: no subject, status 1."""
    monkeypatch.setenv("MISE_TASK_NAME", "lint:sql")
    monkeypatch.setenv(sql_lint.INPUT, "year zone")
    with pytest.raises(findings.RefusedError) as refused:
        sql_lint.keyword_columns()
    got = refused.value
    assert (str(got), got.detail, got.subject, got.status, got.task) == (
        f'{sql_lint.INPUT} holds "year zone", which is not a word',
        ('expected a comma-separated list of column names, e.g. "year,zone"',),
        "",
        1,
        "lint:sql",
    )


def test_no_sqlfluff_is_red_by_name(planted: Planted, run: Run) -> None:
    """No sqlfluff on PATH: one finding naming the remedy, nothing run."""
    planted.sql("db/up.sql", CLEAN_SQL)
    (planted.shims / "sqlfluff").unlink()
    planted.env["PATH"] = support.git_only(planted.shims)
    status, out, err = run("lint")
    assert (status, out) == (1, "")
    assert err.splitlines() == ["lint:sql: sqlfluff is not on PATH — run: mise install"]


def test_wrong_mode_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The task passes lint or fix: anything else is argparse's exit 2."""
    with pytest.raises(SystemExit) as ended:
        sql_lint.main(["check"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines()[-1] == (
        "belt sql-lint: error: argument mode: invalid choice: 'check'"
        " (choose from 'fix', 'lint')"
    )


def test_usage_names_the_command(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        sql_lint.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt sql-lint [-h] {fix,lint}\n"
            "\n"
            "sqlfluff over the repository's own SQL\n"
            "\n"
            "positional arguments:\n"
            "  {fix,lint}\n"
            "\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )


def without_sqlfluff() -> str:
    """PATH with every directory that holds a sqlfluff left out.

    Returns:
        The current PATH less those entries, mise's shims among them.

    """
    return os.pathsep.join(
        entry
        for entry in os.environ.get("PATH", "").split(os.pathsep)
        if entry and not (Path(entry) / "sqlfluff").exists()
    )


def test_an_absent_sqlfluff_fails_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """With sqlfluff off PATH, the rows' guard fails naming it (#1528).

    The guard runs before any shim named sqlfluff is planted, so the
    shim cannot exec itself: the hang the badge job sat in is a named
    failure instead.
    """
    monkeypatch.setenv("PATH", without_sqlfluff())
    with pytest.raises(pytest.fail.Exception, match="sqlfluff is not on PATH"):
        real_sqlfluff()
