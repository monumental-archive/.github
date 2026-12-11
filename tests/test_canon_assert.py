"""Table tests for the canon's stele audits over the org (#2191).

Each row plants a git tree and a stub `stele` on PATH that logs its
arguments, says a line on stderr, prints the row's report and exits
with the row's status, then asserts the exit status and every line
printed: the skip off the canon, an untracked identity (still a skip),
each missing-input message, the owner unset or empty, both said in
one run, stele's pass and its red, the advice a red adds, and a call
with no target. Two rows each run the files of audit:attestations,
audit:blast-radius, audit:caller-permissions, audit:release-tags and
audit:source-vsa; the rest call the command's `main` in this process.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import functools
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import canon_assert, stele_findings
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

TASK = "audit:attestations"
OWNER = "planted-org"
STELE_FAILED = 3  # the stub stele's status, which the task passes on


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")

CANON = str(support.CANON)
STUB = """\
import os, sys
with open(os.environ["STUB_LOG"], "a") as log:
    log.write("\\t".join(sys.argv[1:]) + "\\n")
print("stub stele: walking", file=sys.stderr)
with open(os.environ["STUB_DOC"]) as doc:
    sys.stdout.write(doc.read())
sys.exit(int(os.environ["STUB_RC"]))
"""
PASS: dict[str, object] = {
    "schema": stele_findings.SCHEMA,
    "target": "assert evidence",
    "subject": OWNER,
    "verdict": "PASS",
    "findings": [],
}
FAIL: dict[str, object] = {
    "schema": stele_findings.SCHEMA,
    "target": "assert evidence",
    "subject": OWNER,
    "verdict": "FAIL",
    "findings": [
        {
            "subject": "planted-org/repo@v1.0.0",
            "assertion": "evidence-complete",
            "detail": "no provenance",
        }
    ],
}
ASSERT = "slsa/assert-policy.json"
VERIFY = "slsa/verify-policy.json"
# What audit:attestations' file hands stele, after `--json`.
EVIDENCE = [
    "assert",
    "evidence",
    "--json",
    "--org",
    OWNER,
    "--policy",
    ASSERT,
    "--depth",
    "full",
    "--verify-policy",
    VERIFY,
]
SKIPPED = [f"{TASK}: no tracked security/identity.toml, not the canon, skipped"]
ONE = "on the canon, and the input this leg reads is missing:"
SEVERAL = "on the canon, and input(s) this leg reads are missing:"
NEVER_SKIPS = "  a canon-only audit reds on a missing input, never skips (#738)."


class Planted:
    """A planted git tree, and a stub stele first on PATH."""

    def __init__(
        self,
        tmp_path: Path,
        request: pytest.FixtureRequest,
        *,
        env: support.Env,
        task_run: support.TaskRunner,
    ) -> None:
        """Plant an empty tree and the stub, which answers PASS."""
        self.task_run = task_run
        self.tree = tmp_path
        self.bin = Path(tempfile.mkdtemp())
        request.addfinalizer(functools.partial(shutil.rmtree, self.bin))
        stele = self.bin / "stele"
        stele.write_text(f"#!{sys.executable}\n{STUB}")
        stele.chmod(0o755)
        self.log = self.bin / "log"
        self.doc = self.bin / "doc.json"
        base = env(
            MISE_TASK_NAME=TASK,
            ORG_CANON_DIR=CANON,
            ORG_PYTHON=sys.executable,
            GITHUB_REPOSITORY_OWNER=OWNER,
            STUB_LOG=str(self.log),
            STUB_DOC=str(self.doc),
        )
        self.env = base | {"PATH": f"{self.bin}:{base.get('PATH', '')}"}
        self.answer(PASS, 0)
        self.git("init", "-q")

    def answer(self, doc: dict[str, object], status: int) -> None:
        """Set what the stub prints and exits with."""
        self.doc.write_text(json.dumps(doc))
        self.env["STUB_RC"] = str(status)

    def git(self, *args: str) -> None:
        """Run git in the planted tree."""
        subprocess.run(
            ["git", *args], cwd=self.tree, env=self.env, capture_output=True, check=True
        )

    def plant(self, *rels: str, track: bool = True) -> None:
        """Write each file, tracked unless asked otherwise."""
        for rel in rels:
            path = self.tree / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}\n")
            if track:
                self.git("add", "--", rel)

    def logged(self) -> list[str]:
        """Read the stub's argument log.

        Returns:
            One line per call, its arguments tab-joined.

        """
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()

    def enter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Stand in the planted tree as the command's main meets it."""
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)

    def task(self, name: str = TASK) -> subprocess.CompletedProcess[str]:
        """Run a task's file in the planted tree, audit:attestations' by default.

        Returns:
            The finished process.

        """
        as_mise = self.task_run(name)
        return subprocess.run(
            as_mise.argv,
            cwd=self.tree,
            env=self.env | as_mise.env,
            capture_output=True,
            text=True,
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


@pytest.mark.belt_child
def test_the_task_skips_off_the_canon(planted: Planted) -> None:
    """No tracked identity: the task says it skipped, stele never runs."""
    done = planted.task()
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == SKIPPED
    assert planted.logged() == []


@pytest.mark.belt_child
def test_the_task_asserts_the_evidence(planted: Planted) -> None:
    """The canon with both policies: the task's file calls stele, PASS."""
    planted.plant(canon_assert.IDENTITY, ASSERT, VERIFY)
    done = planted.task()
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [f"{TASK}: stele: PASS"]
    assert done.stderr.splitlines() == ["stub stele: walking"]
    assert planted.logged() == ["\t".join(EVIDENCE)]


@pytest.mark.belt_child
def test_the_task_asserts_the_blast_radius(planted: Planted) -> None:
    """audit:blast-radius' file: the policy and the VEX directory, PASS."""
    planted.plant(canon_assert.IDENTITY, ASSERT, "security/vex/one.json")
    done = planted.task("audit:blast-radius")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == ["audit:blast-radius: stele: PASS"]
    call = ["assert", "blast-radius", "--json", "--org", OWNER, "--policy", ASSERT]
    assert planted.logged() == ["\t".join([*call, "--vex", "security/vex"])]


@pytest.mark.belt_child
def test_the_blast_radius_reds_on_no_vex(planted: Planted) -> None:
    """audit:blast-radius' file with no VEX tracked: red, stele never runs."""
    planted.plant(canon_assert.IDENTITY, ASSERT)
    done = planted.task("audit:blast-radius")
    assert done.returncode == canon_assert.EXIT_RED
    expected = [f"audit:blast-radius: {SEVERAL} security/vex", NEVER_SKIPS]
    assert done.stderr.splitlines() == expected
    assert planted.logged() == []


PERMISSIONS = "audit:caller-permissions"
GRANTS = [
    "assert",
    "permissions",
    "--json",
    "--org",
    OWNER,
    "--policy",
    ASSERT,
    "--tree",
    ".",
]


@pytest.mark.belt_child
def test_the_task_asserts_the_grants(planted: Planted) -> None:
    """audit:caller-permissions' file: the policy and the tree, PASS."""
    planted.plant(canon_assert.IDENTITY, ASSERT)
    done = planted.task(PERMISSIONS)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [f"{PERMISSIONS}: stele: PASS"]
    assert planted.logged() == ["\t".join(GRANTS)]


@pytest.mark.belt_child
def test_a_short_grant_names_the_fix(planted: Planted) -> None:
    """audit:caller-permissions' file on a FAIL: stele's, then the fix."""
    planted.plant(canon_assert.IDENTITY, ASSERT)
    planted.answer(FAIL, 1)
    done = planted.task(PERMISSIONS)
    assert done.returncode == 1
    assert done.stdout.splitlines() == [f"{PERMISSIONS}: stele: FAIL"]
    expected = [
        "stub stele: walking",
        f"{PERMISSIONS}: planted-org/repo@v1.0.0: evidence-complete: no provenance",
        f"{PERMISSIONS}: a consumer's grant is below what canon",
        "  HEAD's callee asks for — its next pin bump dies as",
        "  startup_failure. Fix the stub before or with the bump (#358).",
    ]
    assert done.stderr.splitlines() == expected
    assert planted.logged() == ["\t".join(GRANTS)]


TAGS = "audit:release-tags"


@pytest.mark.belt_child
def test_the_task_asserts_the_tags(planted: Planted) -> None:
    """audit:release-tags' file: the policy alone, PASS."""
    planted.plant(canon_assert.IDENTITY, ASSERT)
    done = planted.task(TAGS)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [f"{TAGS}: stele: PASS"]
    call = ["assert", "tags", "--json", "--org", OWNER, "--policy", ASSERT]
    assert planted.logged() == ["\t".join(call)]


@pytest.mark.belt_child
def test_the_tags_red_on_no_policy(planted: Planted) -> None:
    """audit:release-tags' file with no policy tracked: red, stele never runs."""
    planted.plant(canon_assert.IDENTITY)
    done = planted.task(TAGS)
    assert done.returncode == canon_assert.EXIT_RED
    assert done.stderr.splitlines() == [f"{TAGS}: {ONE} {ASSERT}", NEVER_SKIPS]
    assert planted.logged() == []


CHAINS = "audit:source-vsa"


@pytest.mark.belt_child
def test_the_task_asserts_the_chains(planted: Planted) -> None:
    """audit:source-vsa's file: both policies, PASS."""
    planted.plant(canon_assert.IDENTITY, ASSERT, VERIFY)
    done = planted.task(CHAINS)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [f"{CHAINS}: stele: PASS"]
    call = ["assert", "chains", "--json", "--org", OWNER, "--policy", ASSERT]
    assert planted.logged() == ["\t".join([*call, "--verify-policy", VERIFY])]


@pytest.mark.belt_child
def test_the_chains_red_on_no_policy(planted: Planted) -> None:
    """audit:source-vsa's file with neither policy tracked: red, stele never runs."""
    planted.plant(canon_assert.IDENTITY)
    done = planted.task(CHAINS)
    assert done.returncode == canon_assert.EXIT_RED
    assert done.stderr.splitlines() == [
        f"{CHAINS}: {SEVERAL} {ASSERT} {VERIFY}",
        NEVER_SKIPS,
    ]
    assert planted.logged() == []


ADVISED = ["--advice", "fix it", "--advice", "like this", "evidence"]


def test_advice_follows_a_red(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--advice` lines on a red: one more finding, after stele's."""
    planted.plant(canon_assert.IDENTITY)
    planted.answer(FAIL, 1)
    planted.enter(monkeypatch)
    assert canon_assert.main(ADVISED) == 1
    _, err = capfd.readouterr()
    expected = [
        "stub stele: walking",
        f"{TASK}: planted-org/repo@v1.0.0: evidence-complete: no provenance",
        f"{TASK}: fix it",
        "  like this",
    ]
    assert err.splitlines() == expected


def test_advice_is_silent_on_a_pass(
    planted: Planted, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--advice` lines on a pass: nothing more said."""
    planted.plant(canon_assert.IDENTITY)
    planted.enter(monkeypatch)
    assert canon_assert.main(ADVISED) == 0
    assert capfd.readouterr().err.splitlines() == ["stub stele: walking"]


def test_an_untracked_identity_is_not_the_canon(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An identity on disk that git does not track: still a skip."""
    planted.plant(canon_assert.IDENTITY, track=False)
    planted.enter(monkeypatch)
    status = canon_assert.main(["--needs", ASSERT, "evidence"])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert (out.splitlines(), err) == (SKIPPED, "")
    assert planted.logged() == []


def test_the_skip_is_flushed_as_it_is_said(
    planted: Planted,
    monkeypatch: pytest.MonkeyPatch,
    flushed: Callable[[], support.Flushed],
) -> None:
    """Off the canon, the skip line is flushed before anything else runs."""
    planted.enter(monkeypatch)
    out = flushed()
    assert canon_assert.main(["evidence"]) == 0
    assert out.at == [f"{SKIPPED[0]}\n"]


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            ([ASSERT], [], f"{ONE} {ASSERT}"),
            id="the one input",
        ),
        pytest.param(
            (
                [ASSERT, VERIFY],
                [ASSERT],
                f"{SEVERAL} {VERIFY}",
            ),
            id="one of two",
        ),
        pytest.param(
            (
                [ASSERT, VERIFY],
                [],
                f"{SEVERAL} {ASSERT} {VERIFY}",
            ),
            id="both of two",
        ),
        pytest.param(
            (
                [ASSERT, "security/vex"],
                [ASSERT],
                f"{SEVERAL} security/vex",
            ),
            id="a directory tracking nothing",
        ),
    ],
)
def test_a_missing_input_is_red(
    row: tuple[list[str], list[str], str],
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An input the task reads is untracked: red by name, stele never runs."""
    needs, tracked, message = row
    planted.plant(canon_assert.IDENTITY, *tracked)
    planted.plant("security/vex/untracked.json", track=False)
    planted.enter(monkeypatch)
    argv = [arg for need in needs for arg in ("--needs", need)]
    status = canon_assert.main([*argv, "evidence"])
    out, err = capfd.readouterr()
    assert status == canon_assert.EXIT_RED
    assert out == ""
    assert err.splitlines() == [f"{TASK}: {message}", NEVER_SKIPS]
    assert planted.logged() == []


def test_a_directory_tracking_a_file_is_an_input(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A directory input git tracks a file under: read, stele runs."""
    planted.plant(canon_assert.IDENTITY, "security/vex/one.json")
    planted.enter(monkeypatch)
    status = canon_assert.main(["--needs", "security/vex", "blast-radius"])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == [f"{TASK}: stele: PASS"]
    assert planted.logged() == [f"assert\tblast-radius\t--json\t--org\t{OWNER}"]


@pytest.mark.parametrize("owner", [None, ""], ids=["unset", "empty"])
def test_no_owner_is_red(
    owner: str | None,
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No org named by the environment: red by name, stele never runs."""
    planted.plant(canon_assert.IDENTITY)
    planted.enter(monkeypatch)
    if owner is None:
        monkeypatch.delenv(canon_assert.OWNER)
    else:
        monkeypatch.setenv(canon_assert.OWNER, owner)
    status = canon_assert.main(["evidence"])
    out, err = capfd.readouterr()
    assert status == canon_assert.EXIT_RED
    assert out == ""
    expected = [
        (
            f"{TASK}: GITHUB_REPOSITORY_OWNER: this audit walks an org the"
            " environment names (#579) — Actions sets it; a local run exports it"
        )
    ]
    assert err.splitlines() == expected
    assert planted.logged() == []


def test_a_missing_input_and_no_owner_are_both_said(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An untracked input and no owner: both findings, one red (#2500)."""
    planted.plant(canon_assert.IDENTITY)
    planted.enter(monkeypatch)
    monkeypatch.delenv(canon_assert.OWNER)
    status = canon_assert.main(["--needs", ASSERT, "evidence"])
    out, err = capfd.readouterr()
    assert status == canon_assert.EXIT_RED
    assert out == ""
    expected = [
        f"{TASK}: {ONE} {ASSERT}",
        NEVER_SKIPS,
        (
            f"{TASK}: GITHUB_REPOSITORY_OWNER: this audit walks an org the"
            " environment names (#579) — Actions sets it; a local run exports it"
        ),
    ]
    assert err.splitlines() == expected
    assert planted.logged() == []


def test_stele_red_is_the_status(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A FAIL from stele: its findings, its verdict, and its status."""
    planted.plant(canon_assert.IDENTITY, ASSERT, VERIFY)
    planted.answer(FAIL, STELE_FAILED)
    planted.enter(monkeypatch)
    status = canon_assert.main([
        "--needs",
        ASSERT,
        "--needs",
        VERIFY,
        "evidence",
        "--",
        *EVIDENCE[5:],
    ])
    out, err = capfd.readouterr()
    assert status == STELE_FAILED
    assert out.splitlines() == [f"{TASK}: stele: FAIL"]
    expected = [
        "stub stele: walking",
        f"{TASK}: planted-org/repo@v1.0.0: evidence-complete: no provenance",
    ]
    assert err.splitlines() == expected
    assert planted.logged() == ["\t".join(EVIDENCE)]


def test_no_stele_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No stele to run: stele-findings' refusal is the finding."""
    planted.plant(canon_assert.IDENTITY)
    planted.enter(monkeypatch)
    monkeypatch.setenv(
        "PATH", support.git_only(planted.tree.with_name(f"{planted.tree.name}-bin"))
    )
    status = canon_assert.main(["evidence"])
    out, err = capfd.readouterr()
    assert status == stele_findings.EXIT_REFUSED
    assert out == ""
    assert err.splitlines() == [f"{TASK}: stele assert evidence: stele is not on PATH"]


def test_no_target_is_a_usage_error(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No target: argparse's exit 2 and its error, nothing run."""
    planted.enter(monkeypatch)
    with pytest.raises(SystemExit) as ended:
        canon_assert.main(["--needs", ASSERT])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt canon-assert "), err
    assert (
        err.splitlines()[-1]
        == "belt canon-assert: error: the following arguments are required: TARGET"
    )
    assert planted.logged() == []


HELP = [
    "usage: belt canon-assert [-h] [--needs PATH] [--advice LINE]",
    "                         TARGET [ARGUMENT ...]",
    "",
    "Run one of the canon's stele audits over the org",
    "",
    "positional arguments:",
    "  TARGET",
    "  ARGUMENT       after --: stele's own arguments",
    "",
    "options:",
    "  -h, --help     show this help message and exit",
    "  --needs PATH   a tracked input the assertion reads; repeat for each",
    "  --advice LINE  a line of the finding a red adds, naming the fix; repeat for",
    "                 each",
]


def test_help_names_every_argument(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` at 80 columns: the usage, what it does, each argument; exit 0."""
    monkeypatch.setenv("COLUMNS", "80")
    with pytest.raises(SystemExit) as ended:
        canon_assert.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines() == HELP
