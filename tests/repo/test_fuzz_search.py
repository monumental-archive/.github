"""What the scheduled fuzz search's workflow holds to (#1897, #1899).

The rows read repo-deep-tests.yml, the deep-tests template and the
canon's own stub through belt/workflow_yaml.py, for the steps and jobs
the search's hand-over and the `propose` job hold to: the matrix, the
uploads, and the one job that mints a token. The hand-over rows run the
step's own command, `propose-fuzz-corpus handover`, in process over a
planted stage. The search itself is tests/unit/test_fuzz_search.py's.
"""

import re
import tempfile
from pathlib import Path

import pytest

from belt import decoded, workflow_yaml
from belt.release import propose_fuzz_corpus
from tests.repo import support as repo_support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "repo-deep-tests.yml"
STUBS = (
    repo_support.CANON / "workflow-templates" / "deep-tests.yml",
    repo_support.CANON / ".github" / "workflows" / "self-deep-tests.yml",
)


def fuzz_steps() -> list[dict[str, object]]:
    """Read the fuzz job's steps out of the workflow.

    Returns:
        The steps.

    """
    return workflow_yaml.steps(
        workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))["fuzz"]
    )


def step(name: str) -> dict[str, object]:
    """Find one of the fuzz job's steps by its name.

    Returns:
        The step.

    """
    return next(s for s in fuzz_steps() if s.get("name") == name)


KEPT = "Hand what the search kept to the propose job"
UPLOAD = "Upload what the search kept"
UPLOAD_SUMMARY = "Upload what the search says it kept"
FINDINGS = "Hand the findings to the report job"


class Handover:
    """What a fuzz runner hands the propose job, and when (items 3, 4; #1899)."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path
        self.monkeypatch = monkeypatch
        self.capfd = capfd

    def handover(self, files: dict[str, str]) -> tuple[str, str, str]:
        """Run the hand-over step's own command over a planted stage.

        Returns:
            What it wrote to GITHUB_OUTPUT, to the step summary, and to
            its standard output.

        """
        tmp = Path(tempfile.mkdtemp(dir=self.tmp))
        stage = tmp / "stage"
        stage.mkdir()
        for name, text in files.items():
            (stage / name).parent.mkdir(parents=True, exist_ok=True)
            (stage / name).write_text(text)
        (tmp / "summary.md").write_text("- `t`: kept 1\n")
        output = tmp / "output"
        page = tmp / "step-summary"
        command = decoded.as_str(step(KEPT)["run"], "run")
        assert command.strip() == (
            '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" propose-fuzz-corpus handover'
        )
        for name, value in {
            "CANDIDATES": str(stage),
            "SUMMARY": str(tmp / "summary.md"),
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(page),
        }.items():
            self.monkeypatch.setenv(name, value)
        self.capfd.readouterr()
        assert propose_fuzz_corpus.main(["handover"]) == 0
        return (
            output.read_text(),
            page.read_text(),
            self.capfd.readouterr().out,
        )


@pytest.fixture
def handover_state(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Handover:
    """Give each row its own Handover.

    Returns:
        The row's Handover.

    """
    return Handover(tmp_path, monkeypatch, capfd)


@pytest.mark.usefixtures("handover_state")
def test_the_hand_over_runs_however_the_search_ended() -> None:
    """All four hand-over steps run, after a cut-off job too (#3161).

    A crash is staged on the runner when it is found, so a leg that ends
    before it is done still has one to hand on.
    """
    assert step(KEPT)["if"] == "${{ always() }}"
    assert step(FINDINGS)["if"] == "${{ always() }}"
    uploads = [s for s in fuzz_steps() if "upload-artifact" in str(s.get("uses", ""))]
    assert [decoded.as_str(s.get("name"), "name") for s in uploads] == [
        UPLOAD,
        UPLOAD_SUMMARY,
    ]
    kept, summary = uploads
    assert kept["if"] == "${{ always() && steps.kept.outputs.staged == 'true' }}"
    # The summary says the target judged its old proposal again, so it goes
    # up kept or not, and never where what was kept did not (#3257).
    assert kept["id"] == "candidates"
    assert " ".join(decoded.as_str(summary["if"], "if").split()) == (
        "${{ always() && steps.kept.outputs.reported == 'true'"
        " && (steps.kept.outputs.staged == 'false'"
        " || steps.candidates.outcome == 'success') }}"
    )


@pytest.mark.usefixtures("handover_state")
def test_the_fuzz_job_hands_nothing_on_through_job_outputs() -> None:
    """A matrix's job outputs are last-writer-wins, so the job has none."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    assert "outputs" not in jobs["fuzz"]
    assert "needs.fuzz.outputs" not in WORKFLOW.read_text()


def test_a_run_that_keeps_nothing_hands_on_its_summary(
    handover_state: Handover,
) -> None:
    """An empty stage skips the inputs' upload; the summary still goes up."""
    output, page, said = handover_state.handover({})
    assert output == "staged=false\nreported=true\n"
    assert page == "- `t`: kept 1\n"
    assert said == "the search staged nothing\n"


def test_a_staged_file_says_so_and_keeps_its_summary_on_the_page(
    handover_state: Handover,
) -> None:
    """Two outputs, true or false alone; the summary goes to the page, not them."""
    output, page, said = handover_state.handover({"fuzz/corpus/t/abc": "x"})
    assert output == "staged=true\nreported=true\n"
    assert page == "- `t`: kept 1\n"
    assert said == "the search staged inputs; the propose job proposes them\n"


# The fuzz job is a matrix over the applies job's list, run nightly (#1899).
def test_the_fuzz_matrix_is_the_applies_output() -> None:
    """One leg per listed target, none cancelled by another."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    fuzz = jobs["fuzz"]
    strategy = decoded.as_object(fuzz["strategy"], "strategy")
    assert isinstance(strategy["fail-fast"], bool)
    assert not strategy["fail-fast"]
    matrix = decoded.as_object(strategy["matrix"], "matrix")
    keys: list[str] = list(matrix)
    assert keys == ["include"]
    assert matrix["include"] == "${{ fromJSON(needs.applies.outputs.fuzz-targets) }}"
    outputs = decoded.as_object(jobs["applies"]["outputs"], "outputs")
    assert outputs["fuzz-targets"] == "${{ steps.applies.outputs.fuzz-targets }}"
    env = decoded.as_object(fuzz["env"], "env")
    assert env["FUZZ_TARGET"] == "${{ matrix.target }}"
    assert env["FUZZ_PACKAGE"] == "${{ matrix.package }}"
    # Each leg runs its own language's task alone.
    tasks: list[tuple[str, str]] = [
        (decoded.as_str(s["run"], "run"), decoded.as_str(s.get("if"), "if"))
        for s in workflow_yaml.steps(fuzz)
        if "mise run audit:" in str(s.get("run", ""))
    ]
    assert tasks == [
        ("mise run audit:fuzz", "${{ matrix.kind == 'rust' }}"),
        ("mise run audit:go-fuzz", "${{ matrix.kind == 'go' }}"),
    ]


def test_the_stubs_run_every_night() -> None:
    """The template and the canon's own stub carry a daily cron, no other."""
    for path in STUBS:
        on = decoded.as_object(workflow_yaml.document(path)["on"], "on")
        crons = [
            decoded.as_str(decoded.as_object(e, "schedule")["cron"], "cron")
            for e in decoded.as_array(on["schedule"], "schedule")
        ]
        assert len(crons) == 1, crons
        assert re.search(r"^[0-9]+ [0-9]+ \* \* \*$", crons[0])


def test_each_target_uploads_its_own_artifact_and_propose_takes_all() -> None:
    """Upload by kind and target; propose downloads every one into one tree."""
    names: list[str] = [
        decoded.as_str(decoded.as_object(step(n)["with"], "with")["name"], "name")
        for n in (UPLOAD, UPLOAD_SUMMARY)
    ]
    assert names == [
        "fuzz-corpus-candidates-${{ matrix.leg }}",
        "fuzz-corpus-summary-${{ matrix.leg }}",
    ]
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    downloads = [
        decoded.as_object(s["with"], "with")
        for s in workflow_yaml.steps(jobs["propose"])
        if "download-artifact" in str(s.get("uses", ""))
    ]
    got: list[str] = [
        f"{d.get('pattern')} {d.get('path')} {d.get('merge-multiple')}"
        for d in downloads
    ]
    temp = "${{ runner.temp }}"
    assert [
        f"fuzz-corpus-candidates-* {temp}/fuzz-corpus-candidates True",
        f"fuzz-corpus-summary-* {temp}/fuzz-corpus-summaries True",
    ] == got
    for download in downloads:
        assert "name" not in download
    # propose is one job, never a matrix.
    assert "strategy" not in jobs["propose"]


PLAN = "Work out what the proposal holds"
MINT = "Mint the proposal token"
PROPOSE = "Rebuild fuzz-corpus and its pull request, or close it"

# The propose job is the token's only holder and runs nothing of the repo.
ALLOWED_USES = (
    "$/.github/actions/canon",
    "actions/download-artifact@",
    "actions/create-github-app-token@",
    # The job's findings records, handed to the report job (#1934).
    "$/.github/actions/findings",
)


def test_propose_runs_only_the_canon_and_never_repository_code() -> None:
    """No checkout, no mise, cargo or go, no file of the repository."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    steps = workflow_yaml.steps(jobs["propose"])
    assert steps
    for s in steps:
        uses = str(s.get("uses", ""))
        if uses:
            assert uses.startswith(ALLOWED_USES), uses
            continue
        run = decoded.as_str(s["run"], "run")
        assert re.search(r"\b(mise|cargo|go)\b", run) is None, run
        assert run.startswith(
            '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" propose-fuzz-corpus '
        ), "a propose step runs the canon's belt command, nothing else"
    # The token is minted only after the paths are checked.
    names = [s.get("name") for s in steps]
    assert names.index(PLAN) < names.index(MINT) < names.index(PROPOSE)


def test_with_nothing_to_write_there_is_no_mint_and_no_proposal() -> None:
    """It runs whenever fuzz ran, on the default branch; the rest waits on its plan."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    job = jobs["propose"]
    assert " ".join(decoded.as_str(job["if"], "if").split()) == (
        "${{ !cancelled() && needs.fuzz.result != 'skipped'"
        " && github.ref_name == github.event.repository.default_branch }}"
    )
    assert job["needs"] == ["applies", "fuzz"]
    assert decoded.as_object(job["permissions"], "permissions") == {"contents": "read"}
    steps = workflow_yaml.steps(job)
    names = [decoded.as_str(s.get("name"), "name") for s in steps]
    plan = steps[names.index(PLAN)]
    assert plan["id"] == "plan"
    assert decoded.as_str(plan["run"], "run").endswith(" propose-fuzz-corpus plan")
    # Each step's whole environment: the plan's token is the job's own.
    temp = "${{ runner.temp }}"
    both = {
        "BODY": f"{temp}/fuzz-corpus-body.md",
        "CANDIDATES": f"{temp}/fuzz-corpus-candidates",
        "DEFAULT_BRANCH": "${{ github.event.repository.default_branch }}",
    }
    assert plan["env"] == both | {
        "FUZZ_TARGETS": "${{ needs.applies.outputs.fuzz-targets }}",
        "GH_TOKEN": "${{ github.token }}",
        "SUMMARIES": f"{temp}/fuzz-corpus-summaries",
    }
    assert steps[names.index(PROPOSE)]["env"] == both | {
        "GH_TOKEN": "${{ steps.token.outputs.token }}",
        "APP_SLUG": "${{ steps.token.outputs.app-slug }}",
    }
    gated: list[str] = [
        n
        for n, s in zip(names, steps, strict=True)
        if s.get("if") == "${{ steps.plan.outputs.writes == 'true' }}"
    ]
    assert gated == [MINT, PROPOSE]


def test_only_propose_mints_a_token() -> None:
    """No other job of the workflow mints a token or writes with one."""
    jobs = workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))
    minting = sorted(
        name
        for name, job in jobs.items()
        for s in workflow_yaml.steps(job)
        if "create-github-app-token" in str(s.get("uses", ""))
    )
    assert minting == ["propose"]
    text = WORKFLOW.read_text()
    assert text.count("secrets.app-private-key") == 1
    assert "id-token" not in text
