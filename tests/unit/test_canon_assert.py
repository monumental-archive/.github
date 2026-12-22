"""Table tests for the canon's stele audits over the org (#2191).

Each row plants a git tree and a stub `stele` on PATH that logs its
arguments, says a line on stderr, prints the row's report and exits
with the row's status, then calls the command's `main` in this process
and asserts the exit status and every line printed: the skip off the
canon, an untracked identity (still a skip), each missing-input
message, the owner unset or empty, both said in one run, stele's pass
and its red, the advice a red adds, and a call with no target. The
rows that run the task files are tests/repo/test_canon_assert.py's.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

from typing import TYPE_CHECKING

import pytest

from belt import canon_assert, launcher
from belt.stele_findings import POLICY
from tests.support import shared as support
from tests.support.canon_assert import (
    EVIDENCE,
    FAIL,
    NEVER_SKIPS,
    ONE,
    OWNER,
    SEVERAL,
    SKIPPED,
    TASK,
    Planted,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

STELE_FAILED = 3  # the stub stele's status, which the task passes on
# A second input a call may name, beside the policy.
DEBT = "security/attestation-debt.txt"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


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


NO_STELE = f"{TASK}: stele assert evidence: stele missing from the belt\n"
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
    status = canon_assert.main(["--needs", POLICY, "evidence"])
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
            ([POLICY], [], f"{ONE} {POLICY}"),
            id="the one input",
        ),
        pytest.param(
            (
                [POLICY, DEBT],
                [POLICY],
                f"{SEVERAL} {DEBT}",
            ),
            id="one of two",
        ),
        pytest.param(
            (
                [POLICY, DEBT],
                [],
                f"{SEVERAL} {POLICY} {DEBT}",
            ),
            id="both of two",
        ),
        pytest.param(
            (
                [POLICY, "security/vex"],
                [POLICY],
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
    status = canon_assert.main(["--needs", POLICY, "evidence"])
    out, err = capfd.readouterr()
    assert status == canon_assert.EXIT_RED
    assert out == ""
    expected = [
        f"{TASK}: {ONE} {POLICY}",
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
    planted.plant(canon_assert.IDENTITY, POLICY, DEBT)
    planted.answer(FAIL, STELE_FAILED)
    planted.enter(monkeypatch)
    status = canon_assert.main([
        "--needs",
        POLICY,
        "--needs",
        DEBT,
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
    status = launcher.ended(lambda: canon_assert.main(["evidence"]))
    assert (status, *capfd.readouterr()) == (1, "", NO_STELE)


def test_no_stele_adds_no_advice(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--advice` names the fix for a verdict: a run with none says none."""
    planted.plant(canon_assert.IDENTITY)
    planted.enter(monkeypatch)
    monkeypatch.setenv(
        "PATH", support.git_only(planted.tree.with_name(f"{planted.tree.name}-bin"))
    )
    status = launcher.ended(
        lambda: canon_assert.main(["--advice", "fix it", "evidence"])
    )
    assert (status, *capfd.readouterr()) == (1, "", NO_STELE)


def test_no_target_is_a_usage_error(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No target: argparse's exit 2 and its error, nothing run."""
    planted.enter(monkeypatch)
    with pytest.raises(SystemExit) as ended:
        canon_assert.main(["--needs", POLICY])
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
