"""Table tests for lint:citation, belt/citation_check.py (#1911, #2706).

Each row plants a tracked tree, stands in it, and calls the command's
`main` in this process, ended as the launcher ends it, asserting the
exit status and every line of the message: with no CITATION.cff, a
tracked workflow requesting DOI minting (red, each named) or none (a
named skip, a request only in a comment, or to a workflow that is not
publish.yml, included); a CITATION.cff where nothing requests it (red,
#3886); where something does, one with no REUSE.toml; one that
agrees with its render or drifts from it; a render refused; and a
workflow that is not UTF-8, or not YAML. The workflows read
are the tracked ones the command selects itself, as the task once
handed them (#2706). The sources here are a small REUSE.toml of the
row's own, rendered by belt/citation.py; the canon's own render is
tests/repo/test_citation_check.py's.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import subprocess
import tempfile
from typing import TYPE_CHECKING

import pytest

from belt import citation, citation_check, findings, launcher
from tests.support.citation import MINT, PUBLISHING, WORKFLOW

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:citation"
SKIPPED = "lint:citation: no CITATION.cff and no mint-doi request, skipped\n"
REUSE = (
    "version = 1\n"
    'SPDX-PackageSupplier = "A Maintainer <a@example.invalid>"\n'
    'SPDX-PackageDownloadLocation = "https://github.com/monumental-archive/demo"\n'
    '[[annotations]]\npath = "**"\nSPDX-License-Identifier = "0BSD"\n'
)
NO_SOURCE = (
    "lint:citation: CITATION.cff exists but REUSE.toml (its source of truth) does not\n"
)
NOT_MINTED = (
    "lint:citation: CITATION.cff: no workflow of this tree mints a DOI"
    " (`mint-doi: true` to publish.yml), and a citation belongs only where one"
    " does: delete the file\n"
)
AGREES = "lint:citation: CITATION.cff agrees with REUSE.toml\n"
DRIFT = (
    "lint:citation: CITATION.cff drifted from its sources — edit"
    " REUSE.toml (or the human fields) and run fix:citation\n"
)


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


class Tree:
    """A planted repository the row stands in."""

    def __init__(
        self, root: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Make `root` a repository, and stand in it: the command asks git."""
        self.root = root
        self.env = env(root / ".home")
        self.git("init", "-q")
        monkeypatch.chdir(root)

    def git(self, *args: str) -> None:
        """Run git in the tree."""
        subprocess.run(["git", *args], cwd=self.root, env=self.env, check=True)

    def plant(self, files: dict[str, str | bytes], *, tracked: bool = True) -> None:
        """Write the files, and track them unless told not."""
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(text, bytes):
                path.write_bytes(text)
            else:
                path.write_text(text)
        if tracked:
            self.git("add", "--", *files)

    def rendered(self) -> str:
        """Plant the sources and a DOI to mint, and track the render.

        Returns:
            The render's text.

        """
        self.plant({"REUSE.toml": REUSE, WORKFLOW: MINT})
        text = citation.derive().text
        self.plant({"CITATION.cff": text})
        return text


@pytest.fixture
def tree(tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch) -> Tree:
    """Give each row its own repository.

    Returns:
        The row's tree.

    """
    return Tree(tmp_path, env, monkeypatch)


def run(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command as the launcher ends it.

    Returns:
        Its status, stdout and stderr.

    """
    status = launcher.ended(lambda: citation_check.main([]))
    out, err = capfd.readouterr()
    return status, out, err


@pytest.fixture
def _elsewhere(
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Name another repository in GIT_DIR, as a hook of that one does."""
    other = tmp_path_factory.mktemp("other")
    track(other)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))


# With no CITATION.cff.
def test_an_untracked_minting_workflow_is_skipped_by_name(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """No workflow tracked, a minting one untracked: skipped (fails before)."""
    tree.plant({".github/workflows/loose.yml": MINT}, tracked=False)
    assert run(capfd) == (0, SKIPPED, "")


@pytest.mark.parametrize("name", ["workflow-templates/a.yml", ".github/a.yml", "a.yml"])
def test_a_minting_file_that_is_no_workflow_is_skipped(
    name: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Only `.github/workflows/*.y*ml` is a workflow (fails before)."""
    tree.plant({name: MINT})
    assert run(capfd) == (0, SKIPPED, "")


@pytest.mark.parametrize(
    "text",
    [
        "on: push\n",
        "# mint-doi: true\non: push\n",
        "x: 1 # mint-doi: true\n",
        f"{PUBLISHING}    with:\n      # mint-doi: true\n      classes: rust-crate\n",
        f"{PUBLISHING}    with:\n      mint-doi: false\n",
        PUBLISHING,
    ],
)
def test_no_minting_request_is_skipped(
    text: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """No request, or one only in a comment: skipped by name."""
    tree.plant({".github/workflows/wf.yml": text})
    assert run(capfd) == (0, SKIPPED, "")


def test_an_input_of_another_call_asks_for_no_citation(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Only publish.yml mints: another workflow's `mint-doi` asks for none."""
    tree.plant({".github/workflows/wf.yml": MINT.replace("publish.yml", "ci.yml")})
    assert run(capfd) == (0, SKIPPED, "")


@pytest.mark.parametrize(
    "inputs",
    [
        pytest.param('      "mint-doi": true\n', id="quoted"),
        pytest.param("      mint-doi:\n        true\n", id="wrapped"),
    ],
)
def test_a_quoted_or_wrapped_mint_doi_still_asks_for_a_citation(
    inputs: str, tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The value is YAML's, however it is typed (#3486)."""
    tree.plant({".github/workflows/a.yml": f"{PUBLISHING}    with:\n{inputs}"})
    status, out, err = run(capfd)
    assert (status, out) == (1, "")
    assert err.splitlines()[1] == "  .github/workflows/a.yml"


def test_minting_without_a_citation_is_red(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each workflow requesting a DOI named, in order, then the remedy."""
    tree.plant({
        ".github/workflows/a.yml": MINT,
        ".github/workflows/b.yml": "on: push\n",
        ".github/workflows/c.yaml": f"{PUBLISHING}    with:\n      mint-doi:\ttrue",
    })
    assert run(capfd) == (
        1,
        "",
        (
            "lint:citation: mint-doi: true with no CITATION.cff — a citable repo"
            " carries its citation (#316 finding 6):\n"
            "  .github/workflows/a.yml\n"
            "  .github/workflows/c.yaml\n"
            "  run fix:citation (REUSE.toml is the source), commit the render\n"
        ),
    )


@pytest.mark.usefixtures("_elsewhere")
def test_a_git_dir_naming_another_repository_hides_no_workflow(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The workflows read are the working tree's, whatever GIT_DIR says."""
    tree.plant({".github/workflows/a.yml": MINT})
    status, out, err = run(capfd)
    assert (status, out) == (1, "")
    assert err.splitlines()[1] == "  .github/workflows/a.yml"


def test_a_request_after_a_comment_line_is_named(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A comment above the request hides nothing."""
    tree.plant({".github/workflows/a.yml": "# release\n" + MINT})
    status, out, err = run(capfd)
    assert (status, out) == (1, "")
    assert err.splitlines()[1] == "  .github/workflows/a.yml"


def test_not_utf8_is_an_error(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A workflow that is not UTF-8 is refused by name, exit 2."""
    tree.plant({".github/workflows/bad.yml": b"on: \xff\n"})
    assert run(capfd) == (
        2,
        "",
        f"{TASK}: .github/workflows/bad.yml: not UTF-8: byte 4 cannot be decoded\n",
    )


def test_a_workflow_that_is_not_yaml_is_an_error(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow yq cannot parse is refused by name, exit 2, never skipped."""
    tree.plant({".github/workflows/bad.yml": "jobs: [\n"})
    status, out, err = run(capfd)
    assert (status, out) == (2, "")
    assert err.startswith(f"{TASK}: .github/workflows/bad.yml: "), err


def test_a_workflow_that_cannot_be_opened_is_an_error(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tracked workflow gone from disk is refused by name, exit 2."""
    gone = ".github/workflows/gone.yml"
    tree.plant({gone: MINT})
    (tree.root / gone).unlink()
    assert run(capfd) == (
        2,
        "",
        f"{TASK}: {gone}: [Errno 2] No such file or directory: '{gone}'\n",
    )


# With a CITATION.cff nothing mints for (#3886).
@pytest.mark.parametrize("workflow", [{}, {WORKFLOW: PUBLISHING}], ids=["none", "no"])
def test_a_citation_nothing_mints_for_is_red(
    workflow: dict[str, str | bytes], tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The file named, though it is its sources' own render (fails before)."""
    tree.rendered()
    tree.git("rm", "-q", "-f", "--", WORKFLOW)
    tree.plant({"README.md": "x\n"} | workflow)
    assert run(capfd) == (1, "", NOT_MINTED)


def test_a_workflow_that_does_not_read_is_an_error_with_a_citation_too(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Whether the citation belongs cannot be said: exit 2, no verdict."""
    tree.rendered()
    tree.plant({".github/workflows/bad.yml": b"\xff"})
    assert run(capfd) == (
        2,
        "",
        f"{TASK}: .github/workflows/bad.yml: not UTF-8: byte 0 cannot be decoded\n",
    )


# With a CITATION.cff and a DOI to mint: its sources, and its render.
def test_an_untracked_citation_is_no_citation(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """CITATION.cff on disk and not in git: the tree has none (#2013)."""
    tree.plant({"CITATION.cff": "x\n"}, tracked=False)
    tree.plant({".github/workflows/wf.yml": "on: push\n"})
    assert run(capfd) == (0, SKIPPED, "")


@pytest.mark.parametrize(
    "untracked", [{}, {"REUSE.toml": REUSE}], ids=["none", "untracked"]
)
def test_no_reuse_is_red(
    untracked: dict[str, str | bytes], tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A citation with no source, or one git does not track: red, by name."""
    tree.plant({"CITATION.cff": "x\n", WORKFLOW: MINT})
    tree.plant(untracked, tracked=False)
    assert run(capfd) == (1, "", NO_SOURCE)


def test_agreeing_citation_is_ok(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A citation that is its sources' render: ok."""
    tree.rendered()
    assert run(capfd) == (0, AGREES, "")


@pytest.mark.usefixtures("_elsewhere")
def test_a_git_dir_naming_another_repository_hides_no_source(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The citation and its source are the working tree's (#2013)."""
    tree.rendered()
    assert run(capfd) == (0, AGREES, "")


def test_drift_is_red_with_its_diff(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """The diff on stdout, the finding on stderr, no render left behind."""
    scratch = tmp_path_factory.mktemp("scratch")
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    text = tree.rendered()
    tree.plant({"CITATION.cff": text.replace("license: 0BSD", "license: MIT")})
    status, out, err = run(capfd)
    diff = out.splitlines()
    assert (status, err) == (1, DRIFT)
    assert diff[0].split("\t")[0] == "--- CITATION.cff"
    assert "-license: MIT" in diff
    assert "+license: 0BSD" in diff
    assert list(scratch.iterdir()) == []


def test_a_failed_render_is_its_own_refusal(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The render refuses: its message, its status, no verdict, no diff."""
    tree.plant({"REUSE.toml": "x = 1\n", "CITATION.cff": "x\n", WORKFLOW: MINT})
    assert run(capfd) == (
        1,
        "",
        (
            "lint:citation: REUSE.toml declares no licence expression — fill"
            " it first (lint:licence)\n"
        ),
    )


def test_a_reuse_that_does_not_parse_is_red(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """REUSE.toml that is not TOML: the reader's refusal, red."""
    broken = "[[annotations]\n"
    tree.plant({"REUSE.toml": broken, "CITATION.cff": "x\n", WORKFLOW: MINT})
    status, out, err = run(capfd)
    assert (status, out) == (1, "")
    assert err.startswith("lint:citation: REUSE.toml: Expected ']]' "), err


def test_the_absence_of_a_source_is_a_refusal(tree: Tree) -> None:
    """Its words, no subject, status 1 (fails before)."""
    tree.plant({"CITATION.cff": "x\n", WORKFLOW: MINT})
    with pytest.raises(findings.RefusedError) as refused:
        citation_check.main([])
    assert (refused.value.subject, str(refused.value), refused.value.status) == (
        "",
        NO_SOURCE.removeprefix("lint:citation: ").removesuffix("\n"),
        1,
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command reads its own workflows: a file named is argparse's error."""
    with pytest.raises(SystemExit) as ended:
        citation_check.main(["a.yml"])
    assert ended.value.code == 2
    assert capfd.readouterr().err.splitlines()[-1] == (
        "belt citation-check: error: unrecognized arguments: a.yml"
    )
