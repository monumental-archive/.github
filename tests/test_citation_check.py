"""Table tests for lint:citation and its helper (#1911).

Each row plants a tree and asserts the exit status and every line of
the message: with no CITATION.cff, a workflow requesting DOI minting
(red, each named) or none (a named skip, a request only in a comment
included); a CITATION.cff with no REUSE.toml; one that agrees with its
render; and a workflow that is not UTF-8. Three rows run the task's own
file, in a git tree: the skip with no
tracked workflow, a drift end to end (its diff on stdout), and a render
that fails (its own message and status); the rest call the helper's
`main` in this process.

The sources are this repository's own REUSE.toml, .badge-states and
CITATION.cff, so the agreeing row is the canon's real render.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import subprocess
import sys
import tempfile
from typing import TYPE_CHECKING

import pytest

from belt import citation_check, decoded, project_licence
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:citation"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


BELT = support.MISE
CANON = BELT.parent
MINT = "jobs:\n  r:\n    with:\n      mint-doi: true\n"
SKIPPED = ["lint:citation: no CITATION.cff and no mint-doi request, skipped"]


def source(name: str) -> str:
    """Read one of this repository's citation sources.

    Returns:
        Its text.

    """
    return (CANON / name).read_text()


class Citation:
    """Planted trees; the citation's verdict on them."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, task_run: support.TaskRunner
    ) -> None:
        """Plant an empty repository: the helper asks git (#2013)."""
        self.task_run = task_run
        self.make_env = env
        self.tree = tmp_path
        self.env = self.make_env(
            MISE_TASK_NAME=TASK,
            ORG_BELT_DIR=str(BELT),
            ORG_PYTHON=sys.executable,
        )
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the planted tree."""
        subprocess.run(["git", *args], cwd=self.tree, env=self.env, check=True)

    def plant(self, name: str, text: str | bytes) -> str:
        """Write one file into the tree.

        Returns:
            Its path from the tree's top.

        """
        path = self.tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)
        return name

    def sources(self, citation: str) -> None:
        """Plant the canon's sources beside a citation."""
        self.plant("REUSE.toml", source("REUSE.toml"))
        self.plant(".badge-states", source(".badge-states"))
        self.plant("CITATION.cff", citation)

    def enter(
        self, monkeypatch: pytest.MonkeyPatch, untracked: tuple[str, ...] = ()
    ) -> None:
        """Track what is planted, but `untracked`, and stand in the tree."""
        self.git("add", "-A")
        if untracked:
            self.git("rm", "-q", "--cached", "--", *untracked)
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)

    def task(self, *tracked: str) -> subprocess.CompletedProcess[str]:
        """Run the task body in the planted tree, git tracking some files.

        Returns:
            The finished process.

        """
        subprocess.run(["git", "init", "-q"], cwd=self.tree, env=self.env, check=True)
        if tracked:
            add = ["git", "add", "--", *tracked]
            subprocess.run(add, cwd=self.tree, env=self.env, check=True)
        as_mise = self.task_run(TASK)
        return subprocess.run(
            as_mise.argv,
            cwd=self.tree,
            env=self.env | as_mise.env,
            capture_output=True,
            text=True,
        )


@fixture
def citation_state(
    tmp_path: Path, env: support.Env, task_run: support.TaskRunner
) -> Citation:
    """Give each row its own Citation.

    Returns:
        The row's Citation.

    """
    return Citation(tmp_path, env=env, task_run=task_run)


@pytest.mark.belt_child
def test_no_tracked_workflow_is_skipped_by_name(citation_state: Citation) -> None:
    """No workflow tracked, a minting one untracked: the task skips."""
    citation_state.plant(".github/workflows/loose.yml", MINT)
    done = citation_state.task()
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == SKIPPED


@pytest.mark.belt_child
def test_drift_is_red_through_the_task(citation_state: Citation) -> None:
    """A derived field edited by hand: the diff, then the finding."""
    drifted = source("CITATION.cff").replace("license: 0BSD", "license: MIT")
    citation_state.sources(drifted)
    done = citation_state.task("REUSE.toml", ".badge-states", "CITATION.cff")
    assert done.returncode == citation_check.EXIT_RED
    diff = done.stdout.splitlines()
    assert diff[0].split("\t")[0] == "--- CITATION.cff"
    assert "-license: MIT" in diff
    assert "+license: 0BSD" in diff
    want = [
        (
            "lint:citation: CITATION.cff drifted from its sources — edit"
            " REUSE.toml (or the human fields) and run fix:citation"
        )
    ]
    assert done.stderr.splitlines() == want


@pytest.mark.belt_child
def test_a_failed_render_is_its_own_status(citation_state: Citation) -> None:
    """The render refuses: its message, its status, no verdict."""
    citation_state.plant("REUSE.toml", "x = 1\n")
    citation_state.plant("CITATION.cff", source("CITATION.cff"))
    done = citation_state.task("REUSE.toml", "CITATION.cff")
    assert done.returncode == 1
    want = [
        (
            "lint:citation: REUSE.toml declares no licence expression — fill"
            " it first (lint:licence)"
        )
    ]
    assert done.stderr.splitlines() == want
    assert done.stdout == ""


def test_an_undecided_licence_is_red_with_the_refusal(
    citation_state: Citation,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Several expressions and no `.badge-states` line: the refusal is red (#2496)."""
    citation_state.plant("REUSE.toml", source("REUSE.toml"))
    citation_state.plant("CITATION.cff", source("CITATION.cff"))
    citation_state.enter(monkeypatch)
    status = citation_check.main([])
    names = project_licence.expressions(
        decoded.load_toml((CANON / "REUSE.toml").read_bytes())
    )
    assert status == citation_check.EXIT_RED
    assert capfd.readouterr() == (
        "",
        "".join([
            "lint:citation: REUSE.toml names several licence expressions:\n",
            *(f"  {name}\n" for name in names),
            f"  {project_licence.DECLARE}\n",
        ]),
    )


def test_agreeing_citation_is_ok(
    citation_state: Citation,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The canon's own citation against its own sources: ok."""
    citation_state.sources(source("CITATION.cff"))
    citation_state.enter(monkeypatch)
    status = citation_check.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    want = ["lint:citation: CITATION.cff agrees with REUSE.toml"]
    assert out.splitlines() == want


def test_no_reuse_is_red(
    citation_state: Citation,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A citation with no source: red, by name."""
    citation_state.plant("CITATION.cff", source("CITATION.cff"))
    citation_state.enter(monkeypatch)
    status = citation_check.main([])
    err = capfd.readouterr().err
    assert status == citation_check.EXIT_RED
    want = [
        (
            "lint:citation: CITATION.cff exists but REUSE.toml (its source of"
            " truth) does not"
        )
    ]
    assert err.splitlines() == want


def test_an_untracked_citation_is_no_citation(
    citation_state: Citation,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CITATION.cff on disk and not in git: the tree has none (#2013)."""
    citation_state.sources(source("CITATION.cff"))
    rel = citation_state.plant(".github/workflows/wf.yml", "on: push\n")
    citation_state.enter(monkeypatch, untracked=("CITATION.cff",))
    status = citation_check.main([rel])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == SKIPPED


def test_an_untracked_reuse_is_no_source(
    citation_state: Citation,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """REUSE.toml on disk and not in git: the citation has no source."""
    citation_state.sources(source("CITATION.cff"))
    citation_state.enter(monkeypatch, untracked=("REUSE.toml",))
    status = citation_check.main([])
    err = capfd.readouterr().err
    assert status == citation_check.EXIT_RED
    want = [
        (
            "lint:citation: CITATION.cff exists but REUSE.toml (its source of"
            " truth) does not"
        )
    ]
    assert err.splitlines() == want


def test_no_minting_request_is_skipped(
    citation_state: Citation,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No request, or one only in a comment: skipped by name."""
    rows = {
        "none": "on: push\n",
        "a comment": "# mint-doi: true\n",
        "after a hash": "x: 1 # mint-doi: true\n",
    }
    for text in rows.values():
        rel = citation_state.plant(".github/workflows/wf.yml", text)
        citation_state.enter(monkeypatch)
        status = citation_check.main([rel])
        out, err = capfd.readouterr()
        assert status == 0, err
        assert out.splitlines() == SKIPPED
        assert err == ""


def test_minting_without_a_citation_is_red(
    citation_state: Citation,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each workflow requesting a DOI named, in order, then the remedy."""
    one = citation_state.plant(".github/workflows/a.yml", MINT)
    clean = citation_state.plant(".github/workflows/b.yml", "on: push\n")
    two = citation_state.plant(".github/workflows/c.yaml", "mint-doi:\ttrue")
    citation_state.enter(monkeypatch)
    status = citation_check.main([one, clean, two])
    out, err = capfd.readouterr()
    assert status == citation_check.EXIT_RED
    want = [
        (
            "lint:citation: mint-doi: true with no CITATION.cff — a citable repo"
            " carries its citation (#316 finding 6):"
        ),
        f"  {one}",
        f"  {two}",
        "  run fix:citation (REUSE.toml is the source), commit the render",
    ]
    assert err.splitlines() == want
    assert out == ""


def test_not_utf8_is_an_error(
    citation_state: Citation,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A workflow that is not UTF-8 is refused by name, exit 2."""
    rel = citation_state.plant(".github/workflows/bad.yml", b"on: \xff\n")
    citation_state.enter(monkeypatch)
    status = citation_check.main([rel])
    err = capfd.readouterr().err
    assert status == citation_check.EXIT_ERROR
    assert err == f"{TASK}: {rel}: not UTF-8: byte 4 cannot be decoded\n"


def test_a_workflow_that_cannot_be_opened_is_an_error(
    citation_state: Citation,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A named workflow gone from disk is refused by name, exit 2."""
    citation_state.enter(monkeypatch)
    status = citation_check.main(["gone.yml"])
    assert status == citation_check.EXIT_ERROR
    assert capfd.readouterr() == (
        "",
        f"{TASK}: gone.yml: [Errno 2] No such file or directory: 'gone.yml'\n",
    )


# The leg's survivors, killed in this process (#1872).
DRIFT = (
    "lint:citation: CITATION.cff drifted from its sources — edit"
    " REUSE.toml (or the human fields) and run fix:citation"
)


def test_drift_is_red_in_process(
    citation_state: Citation,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """The diff on stdout, the finding on stderr, no render left behind."""
    scratch = tmp_path_factory.mktemp("scratch")
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    drifted = source("CITATION.cff").replace("license: 0BSD", "license: MIT")
    citation_state.sources(drifted)
    citation_state.enter(monkeypatch)
    status = citation_check.main([])
    out, err = capfd.readouterr()
    assert status == citation_check.EXIT_RED
    diff = out.splitlines()
    assert diff[0].split("\t")[0] == "--- CITATION.cff"
    assert "-license: MIT" in diff
    assert "+license: 0BSD" in diff
    assert err.splitlines() == [DRIFT]
    assert list(scratch.iterdir()) == []


def test_a_request_after_a_comment_line_is_named(
    citation_state: Citation,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each line is judged alone, so a comment above hides nothing."""
    rel = citation_state.plant(".github/workflows/a.yml", "# release\n" + MINT)
    citation_state.enter(monkeypatch)
    status = citation_check.main([rel])
    out, err = capfd.readouterr()
    assert (status, out) == (citation_check.EXIT_RED, "")
    assert err.splitlines()[1] == f"  {rel}"


def test_a_git_dir_naming_another_repository_moves_nothing(
    citation_state: Citation,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """A hook's GIT_DIR naming another repository moves nothing (#2013)."""
    citation_state.sources(source("CITATION.cff"))
    other = tmp_path_factory.mktemp("other")
    init = ["git", "init", "-q"]
    subprocess.run(init, cwd=other, env=citation_state.env, check=True)
    citation_state.enter(monkeypatch)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    status = citation_check.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == ["lint:citation: CITATION.cff agrees with REUSE.toml"]


def test_help_names_the_command_and_its_argument(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Its prog, its description, and its argument's metavar and help."""
    with pytest.raises(SystemExit) as ended:
        citation_check.main(["--help"])
    assert ended.value.code == 0
    said = " ".join(capfd.readouterr().out.split())
    assert said.startswith(
        "usage: belt citation-check [-h] [FILE ...]"
        " Check the tree's citation against its sources "
    ), said
    assert " FILE the tracked files, to find what requests minting " in said, said
