"""Table tests for lint:sql, fix:sql and the snapshots they leave out (#1240).

lint:sql and fix:sql leave the belt's pg-schema snapshots to
lint:pg-schema, and `belt pg-snapshots` is the one derivation of which
files those are (#2191 moved both from shell). Each row plants a git
repository and two shims first on PATH: cargo, which answers `metadata`
with the planted document (the canon pins no Rust) and fails anything
else, so a row that reaches for a build is red; and sqlfluff, which
records the paths it was handed and runs the belt's REAL sqlfluff on
them under the delivered config, so its status is sqlfluff's own. Every
row asserts the list sqlfluff was handed and the lines printed.

Four rows run the tasks' own files (the guard, lint and fix); the
rest call `main` in this process.

Mutation-checked when the rows drove the shell, one mutant at a time:
the exclusion emptied reds 5 rows; a filename match
(`*schema.snapshot.sql`) in place of the derivation reds 4; the
derivation's status swallowed reds 1; a root crate's path left as
`./schema.snapshot.sql` reds 1.

GIT ENVIRONMENT IS SCRUBBED (#857): every git here runs in
`support.environment`, never the caller's.
"""

import functools
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import cargo_workspace, pg_snapshots, sql_lint
from belt.rust_task import NO_CARGO
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

GIT = support.tool("git")
BELT = support.MISE
SNAPSHOT = "crates/ext/schema.snapshot.sql"
# A file size past what one read of the file takes, so a skip that read
# only its head would miss the rest.
PAST_THE_READ = 20000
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


def same[T](got: T, want: T, msg: str = "") -> None:
    """Assert two values equal, `want` typed by `got` (mypy.ini: no Any)."""
    assert got == want, msg or None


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
        task_run: support.TaskRunner,
    ) -> None:
        """Make a repository, the shims, and an empty member list.

        The tool is asserted first, as the belt's tasks assert theirs: a
        row that needs sqlfluff fails by name without it (#1528).
        """
        self.task_run = task_run
        self.root = tmp_path
        self.shims = Path(tempfile.mkdtemp()).resolve()
        request.addfinalizer(
            functools.partial(shutil.rmtree, self.shims, ignore_errors=True)
        )
        for name, text in (("cargo", CARGO_SHIM), ("sqlfluff", SQLFLUFF_SHIM)):
            shim = self.shims / name
            shim.write_text(text, encoding="utf-8")
            shim.chmod(0o755)
        self.log = self.shims / "sqlfluff.log"
        self.argv = self.shims / "sqlfluff.argv"
        self.metadata = self.shims / "metadata.json"
        self.packages: list[dict[str, object]] = []
        base = env(
            ORG_BELT_DIR=str(BELT),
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
            [GIT, *args], cwd=self.root, env=self.env, capture_output=True, check=True
        )

    def member(self, where: str, *, pgrx: bool, manifest: str | None = None) -> None:
        """Plant a tracked crate, an extension when `pgrx` is set.

        `manifest` is the path cargo reports for it; by default the
        crate's own Cargo.toml.
        """
        crate = self.root / where
        crate.mkdir(parents=True, exist_ok=True)
        (crate / "Cargo.toml").write_text("[package]\n", encoding="utf-8")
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
        (self.root / path).write_text(text, encoding="utf-8")
        self.git("add", path)

    def document(self) -> None:
        """Write cargo's metadata for the planted members, if any."""
        doc: dict[str, object] = {
            "workspace_root": str(self.root),
            "workspace_members": [pkg["id"] for pkg in self.packages],
            "packages": self.packages,
        }
        if self.packages:
            self.metadata.write_text(json.dumps(doc), encoding="utf-8")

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
        return sorted(self.log.read_text(encoding="utf-8").splitlines())

    def task(self, task: str) -> subprocess.CompletedProcess[str]:
        """Run one task's own file in the planted repository.

        Returns:
            The finished process.

        """
        self.document()
        as_mise = self.task_run(task)
        return subprocess.run(
            as_mise.argv,
            cwd=self.root,
            env=self.env | {"ORG_FINDINGS": ""} | as_mise.env,
            capture_output=True,
            text=True,
            check=False,
        )


@fixture
def planted(
    tmp_path: Path,
    request: pytest.FixtureRequest,
    env: support.Env,
    task_run: support.TaskRunner,
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, request, env=env, task_run=task_run)


type Run = Callable[[str], tuple[int, str, str]]


@fixture
def run(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> Run:
    """Give a row the in-process call of `belt sql-lint <mode>`.

    Returns:
        The runner: its status, stdout and stderr.

    """

    def called(mode: str) -> tuple[int, str, str]:
        planted.enter(monkeypatch, f"{mode}:sql")
        status = sql_lint.main([mode])
        out, err = capfd.readouterr()
        return status, out, err

    return called


def test_the_planted_snapshot_is_one_sqlfluff_reds(planted: Planted) -> None:
    """Precondition: without the skip, the snapshot row would be red."""
    path = planted.root / "snapshot.sql"
    path.write_text(LAB_SNAPSHOT, encoding="utf-8")
    done = subprocess.run(
        [real_sqlfluff(), "lint", "--config", str(BELT / "sqlfluff.cfg"), str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    same(done.returncode, 1)
    assert "LT05" in done.stdout
    assert "RF06" in done.stdout


def test_the_lint_task_leaves_the_snapshot_out(planted: Planted) -> None:
    """lint:sql's own file: the snapshot sqlfluff would red is not handed it."""
    planted.member("crates/ext", pgrx=True)
    planted.sql(SNAPSHOT, LAB_SNAPSHOT)
    planted.sql("crates/ext/sql/ext--0.1.0--0.2.0.sql", CLEAN_SQL)
    done = planted.task("lint:sql")
    same((done.returncode, done.stderr), (0, ""))
    same(planted.handed(), ["crates/ext/sql/ext--0.1.0--0.2.0.sql"])
    assert (
        "lint:sql: 1 file(s) linted, 1 pg-schema snapshot(s) left to lint:pg-schema\n"
    ) in done.stdout


def test_the_fix_task_leaves_the_snapshot_byte_for_byte(planted: Planted) -> None:
    """fix:sql's own file hands sqlfluff the same list and never rewrites it."""
    planted.member("crates/ext", pgrx=True)
    planted.sql(SNAPSHOT, LAB_SNAPSHOT)
    planted.sql("crates/plain/schema.snapshot.sql", LAB_SNAPSHOT)
    done = planted.task("fix:sql")
    same(done.returncode, 0, done.stderr)
    same(planted.handed(), ["crates/plain/schema.snapshot.sql"])
    same((planted.root / SNAPSHOT).read_text(encoding="utf-8"), LAB_SNAPSHOT)
    fixed = (planted.root / "crates/plain/schema.snapshot.sql").read_text(
        encoding="utf-8"
    )
    assert fixed != LAB_SNAPSHOT


@pytest.mark.parametrize("mode", ["lint", "fix"])
def test_no_sql_is_a_skip(mode: str, planted: Planted) -> None:
    """The task's guard: no SQL tracked (vendor/ is not the repository's)."""
    planted.member("crates/ext", pgrx=True)
    planted.sql("vendor/dep/up.sql", CLEAN_SQL)
    (planted.root / "untracked.sql").write_text(CLEAN_SQL, encoding="utf-8")
    done = planted.task(f"{mode}:sql")
    same(
        (done.returncode, done.stdout, done.stderr),
        (0, f"{mode}:sql: no SQL tracked, skipped\n", ""),
    )
    same(planted.handed(), [])


def test_extension_at_the_workspace_root_is_left_out(
    planted: Planted, run: Run
) -> None:
    """A root crate's snapshot is spelled the way git ls-files spells it."""
    planted.member(".", pgrx=True)
    planted.sql("schema.snapshot.sql", LAB_SNAPSHOT)
    planted.sql("sql/up.sql", CLEAN_SQL)
    status, out, err = run("lint")
    same((status, err), (0, ""))
    same(planted.handed(), ["sql/up.sql"])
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
    same(status, sql_lint.EXIT_RED)
    want = ["crates/plain/schema.snapshot.sql", "db/schema.snapshot.sql"]
    same(planted.handed(), want)
    assert "crates/plain/schema.snapshot.sql] FAIL" in out
    same(err.splitlines(), [FINDINGS_ABOVE])


def test_no_extension_excludes_nothing(planted: Planted, run: Run) -> None:
    """A Rust workspace with no pgrx member owns no SQL."""
    planted.member("crates/plain", pgrx=False)
    planted.sql("crates/plain/schema.snapshot.sql", LAB_SNAPSHOT)
    planted.sql("db/up.sql", CLEAN_SQL)
    status, _, err = run("lint")
    same(status, sql_lint.EXIT_RED)
    same(planted.handed(), ["crates/plain/schema.snapshot.sql", "db/up.sql"])
    same(err.splitlines(), [FINDINGS_ABOVE])


def test_no_cargo_manifest_excludes_nothing_and_asks_no_cargo(
    planted: Planted, run: Run
) -> None:
    """No Cargo.toml tracked: the shim would exit 101 if asked."""
    planted.sql("schema.snapshot.sql", CLEAN_SQL)
    planted.sql("db/up.sql", CLEAN_SQL)
    status, out, err = run("lint")
    same((status, err), (0, ""))
    same(planted.handed(), ["db/up.sql", "schema.snapshot.sql"])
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
    same(status, sql_lint.EXIT_RED)
    same(planted.handed(), ["db/big.sql"])
    assert "L:2101 | P:   1 | CP01 | Keywords must be consistently upper case." in out
    assert "Skipping to avoid parser lock" not in out + err
    same(err.splitlines(), [FINDINGS_ABOVE])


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
    same(run(mode), (0, message, ""))
    same(planted.handed(), [])


@pytest.mark.parametrize("mode", ["lint", "fix"])
def test_a_red_derivation_reds_before_sqlfluff(
    mode: str, planted: Planted, run: Run, capfd: pytest.CaptureFixture[str]
) -> None:
    """A broken cargo must not read as "the belt owns nothing"."""
    planted.member("crates/ext", pgrx=True)
    planted.sql(SNAPSHOT, LAB_SNAPSHOT)
    planted.sql("db/up.sql", CLEAN_SQL)
    # No metadata document: the shim exits 101.
    planted.packages.clear()
    with pytest.raises(cargo_workspace.WorkspaceError) as failed:
        run(mode)
    same((failed.value.status, capfd.readouterr().out), (support.CARGO_FAILED, ""))
    same(planted.handed(), [])


def test_a_violation_left_by_fix_is_status_0(planted: Planted, run: Run) -> None:
    """A violation sqlfluff fix leaves is 0, and the fixable is written (#2496).

    `SELECT *` is AM04, which sqlfluff reports and never rewrites; the
    lowercase `from` is CP01, which it does.
    """
    planted.sql("db/up.sql", "SELECT * from a;\n")
    status, _, err = run("fix")
    same(status, 0)
    same(planted.handed(), ["db/up.sql"])
    same((planted.root / "db/up.sql").read_text(encoding="utf-8"), "SELECT * FROM a;\n")
    assert "findings above" not in err, err


def test_a_config_sqlfluff_refuses_is_its_status(planted: Planted, run: Run) -> None:
    """A config naming no dialect is sqlfluff's 2, never read as a finding (#2496)."""
    belt = planted.shims / "belt"
    belt.mkdir()
    (belt / "sqlfluff.cfg").write_text(
        "[sqlfluff]\ntemplater = raw\n", encoding="utf-8"
    )
    planted.env["ORG_BELT_DIR"] = str(belt)
    planted.sql("db/up.sql", "SELECT 1 FROM a;\n")
    status, _, _ = run("fix")
    same(status, 2)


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
    same((status, err), (0, ""))
    same(
        planted.argv.read_text(encoding="utf-8").splitlines(),
        [
            mode,
            "--config",
            str(BELT / "sqlfluff.cfg"),
            "--ignore-local-config",
            "db/up.sql",
        ],
    )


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
    same(status, sql_lint.EXIT_RED)
    assert RF04 in out, out
    same(err.splitlines(), [FINDINGS_ABOVE])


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
    same(status, sql_lint.EXIT_RED)
    same(err.splitlines(), [FINDINGS_ABOVE])
    same(RF04 in out, reads_year, out)
    assert ZONE in out, out
    config = planted.argv.read_text(encoding="utf-8").splitlines()[2]
    same(config == str(BELT / "sqlfluff.cfg"), reads_year, config)
    assert not config.startswith(str(planted.root)), config


@pytest.mark.parametrize("token", ['year"', "year zone", "year]", "1year", "a;b"])
def test_a_token_that_is_not_a_word_is_refused(
    token: str, planted: Planted, run: Run
) -> None:
    """A quote, space, bracket or digit first fails the task, never sqlfluff."""
    planted.env[sql_lint.INPUT] = f"zone,{token}"
    planted.sql("db/up.sql", CLEAN_SQL)
    status, out, err = run("lint")
    same((status, out), (sql_lint.EXIT_RED, ""))
    same(
        err.splitlines(),
        [
            f'lint:sql: ORG_SQL_KEYWORD_COLUMNS holds "{token}", which is not a word',
            '  expected a comma-separated list of column names, e.g. "year,zone"',
        ],
    )
    same(planted.handed(), [])


def test_no_cargo_and_a_bad_input_are_both_said(planted: Planted, run: Run) -> None:
    """A red derivation does not hide a value that is not words (#2500)."""
    planted.member("crates/ext", pgrx=True)
    planted.sql("db/up.sql", CLEAN_SQL)
    (planted.shims / "cargo").unlink()
    planted.env["PATH"] = str(planted.shims)
    planted.env[sql_lint.INPUT] = 'zone,year"'
    status, out, err = run("lint")
    same((status, out), (pg_snapshots.EXIT_RED, ""))
    same(
        err.splitlines(),
        [
            f"lint:sql: {NO_CARGO}",
            'lint:sql: ORG_SQL_KEYWORD_COLUMNS holds "year"", which is not a word',
            '  expected a comma-separated list of column names, e.g. "year,zone"',
        ],
    )
    same(planted.handed(), [])


def test_postgres_icu_locale_is_no_finding(planted: Planted, run: Run) -> None:
    """`und-x-icu` is PostgreSQL's own locale name, not RF05's (#2415)."""
    planted.sql(
        "db/up.sql", 'CREATE TABLE t (\n    body TEXT COLLATE "und-x-icu"\n);\n'
    )
    status, out, err = run("lint")
    same((status, err), (0, ""))
    assert "RF05" not in out, out


def test_no_sqlfluff_is_red_by_name(planted: Planted, run: Run) -> None:
    """No sqlfluff on PATH: one finding naming the remedy, nothing run."""
    planted.sql("db/up.sql", CLEAN_SQL)
    (planted.shims / "sqlfluff").unlink()
    planted.env["PATH"] = str(planted.shims)
    status, out, err = run("lint")
    same((status, out), (sql_lint.EXIT_RED, ""))
    same(err.splitlines(), ["lint:sql: sqlfluff is not on PATH — run: mise install"])


def test_wrong_mode_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The task passes lint or fix: anything else is argparse's exit 2."""
    with pytest.raises(SystemExit) as ended:
        sql_lint.main(["check"])
    out, err = capfd.readouterr()
    same((ended.value.code, out), (2, ""))
    same(
        err.splitlines()[-1],
        "belt sql-lint: error: argument mode: invalid choice: 'check'"
        " (choose from 'fix', 'lint')",
    )


# `belt pg-snapshots`, the derivation belt/pg_schema.py calls in process.
type Snapshots = Callable[[list[str]], tuple[int, str, str]]


@fixture
def snapshots(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> Snapshots:
    """Give a row the in-process call of `belt pg-snapshots`.

    Returns:
        The runner: its status, stdout and stderr.

    """

    def called(argv: list[str]) -> tuple[int, str, str]:
        planted.enter(monkeypatch, "lint:pg-schema")
        status = pg_snapshots.main(argv)
        out, err = capfd.readouterr()
        return status, out, err

    return called


def test_one_record_per_extension(planted: Planted, snapshots: Snapshots) -> None:
    """Path, package name, highest major, directory; plain crates none."""
    planted.member(".", pgrx=True)
    planted.member("crates/ext", pgrx=True)
    planted.member("crates/plain", pgrx=False)
    status, out, err = snapshots([])
    same((status, err), (0, ""))
    same(
        out.splitlines(),
        [
            "schema.snapshot.sql\trootext\t18\t.",
            f"{SNAPSHOT}\text\t18\tcrates/ext",
        ],
    )


def test_no_manifest_is_no_record(planted: Planted, snapshots: Snapshots) -> None:
    """No Cargo.toml tracked (vendor/ is not): nothing, and no cargo asked."""
    planted.sql("vendor/dep/Cargo.toml", "[package]\n")
    same(snapshots([]), (0, "", ""))


def test_no_cargo_is_red(planted: Planted, snapshots: Snapshots) -> None:
    """A tracked Cargo.toml and no cargo: the pin is the remedy."""
    planted.member("crates/ext", pgrx=True)
    (planted.shims / "cargo").unlink()
    planted.env["PATH"] = str(planted.shims)
    status, out, err = snapshots([])
    same((status, out), (pg_snapshots.EXIT_RED, ""))
    same(err.splitlines(), [f"lint:pg-schema: {NO_CARGO}"])


def test_a_failed_cargo_is_its_status(
    planted: Planted, snapshots: Snapshots, capfd: pytest.CaptureFixture[str]
) -> None:
    """Cargo metadata fails: its status, never an empty answer."""
    planted.member("crates/ext", pgrx=True)
    planted.packages.clear()
    with pytest.raises(cargo_workspace.WorkspaceError) as failed:
        snapshots([])
    same((failed.value.status, *capfd.readouterr()), (support.CARGO_FAILED, "", ""))


def test_unreadable_metadata_is_the_reads_red(
    planted: Planted, snapshots: Snapshots, capfd: pytest.CaptureFixture[str]
) -> None:
    """A document that is not JSON: cargo_workspace.py's finding, status 1."""
    planted.member("crates/ext", pgrx=True)
    planted.packages.clear()
    planted.metadata.write_text("not json\n", encoding="utf-8")
    with pytest.raises(cargo_workspace.WorkspaceError) as failed:
        snapshots([])
    out, err = capfd.readouterr()
    same((failed.value.status, out), (1, ""))
    same(err.splitlines()[0], "lint:pg-schema: cargo metadata did not give JSON")


def test_an_extension_with_no_directory_is_red(
    planted: Planted, snapshots: Snapshots
) -> None:
    """Cargo reports a manifest outside the workspace: no snapshot to name."""
    planted.member("crates/ext", pgrx=True, manifest="/elsewhere/Cargo.toml")
    status, out, err = snapshots([])
    same((status, out), (pg_snapshots.EXIT_RED, ""))
    same(
        err.splitlines(),
        [
            (
                "lint:pg-schema: ext@0.1.0 is a pgrx extension"
                " cargo reports no directory for"
            )
        ],
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes none: argparse's exit 2."""
    with pytest.raises(SystemExit) as ended:
        pg_snapshots.main(["extra"])
    out, err = capfd.readouterr()
    same((ended.value.code, out), (2, ""))
    same(
        err.splitlines()[-1],
        "belt pg-snapshots: error: unrecognized arguments: extra",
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
