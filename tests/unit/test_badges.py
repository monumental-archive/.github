"""Unit rows for fix:badges and lint:badges, `belt badges` (#2191, #2706).

Each row plants a git tree and calls the command's `main` in this
process, ended as the launcher ends it, or one of its readers, and
asserts the exit status and every line printed: each half's skips,
the refusals the derivation makes before it reads the canon's policy
and identity, and the readers of the tree's own files. A red row
asserts the message, not only the status (#650). The rows that read
the canon's templates, policy and identity are
tests/repo/test_badges.py's.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import subprocess
import sys
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import badges, findings, launcher, project_licence

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

FIX = "fix:badges"
LINT = "lint:badges"
DB = "monumental-archive-db"
ORG = "https://github.com/monumental-archive"
PUBLISH = ".github/workflows/publish.yml"
README = f"# {DB}\n\n{badges.BEGIN}\nstale\n{badges.END}\n\nProse.\n"
NO_LOCATION = 'version = 1\n[[annotations]]\npath = "**"\n'


def reuse_with(*expressions: str, repo: str = DB) -> str:
    """Return a REUSE.toml for a repository with these annotations.

    Returns:
        The file's text, one annotation per expression.

    """
    head = f'version = 1\nSPDX-PackageDownloadLocation = "{ORG}/{repo}"\n'
    return head + "".join(
        f'\n[[annotations]]\npath = "p{i}/**"\nSPDX-License-Identifier = "{e}"\n'
        for i, e in enumerate(expressions)
    )


class Planted:
    """A planted git tree the command stands in."""

    def __init__(self, tree: Path, env: support.Env) -> None:
        """Plant a repository holding a REUSE.toml and a marked README."""
        self.tree = tree
        self.env = env(ORG_PYTHON=sys.executable)
        self.git("init", "-q")
        self.write("REUSE.toml", reuse_with("0BSD"))
        self.write("README.md", README)

    def git(self, *args: str) -> None:
        """Run git in the planted tree."""
        subprocess.run(
            ["git", *args], cwd=self.tree, env=self.env, capture_output=True, check=True
        )

    def write(self, rel: str, text: str, *, track: bool = True) -> None:
        """Write one file, tracked unless asked otherwise."""
        path = self.tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        if track:
            self.git("add", "--", rel)

    def plant(self, files: dict[str, str], untracked: tuple[str, ...] = ()) -> None:
        """Write several files, those named in `untracked` untracked."""
        for rel, text in files.items():
            self.write(rel, text, track=rel not in untracked)

    def read(self, rel: str) -> str:
        """Read one planted file.

        Returns:
            Its text.

        """
        return (self.tree / rel).read_text()


@pytest.fixture
def planted(
    tmp_path: Path,
    env: support.Env,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Planted:
    """Give each row its own tree, stood in, as fix:badges.

    Returns:
        The row's Planted.

    """
    as_task(FIX)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)
    tree = tmp_path / "tree"
    tree.mkdir()
    monkeypatch.chdir(tree)
    return Planted(tree, env)


class Rendered:
    """A fix:badges run: its status, its output and the block it wrote."""

    def __init__(self, planted: Planted, capfd: pytest.CaptureFixture[str]) -> None:
        """Run fix:badges in the planted tree."""
        self.status = launcher.ended(lambda: badges.main(["fix"]))
        self.out, self.err = capfd.readouterr()
        text = planted.read("README.md")
        inside, _ = badges.regions(text)
        self.block = inside if text != README else []


class Render(Protocol):
    """Plant these files, run fix:badges, hand back the run."""

    def __call__(
        self, files: dict[str, str], untracked: tuple[str, ...] = ()
    ) -> Rendered:
        """Run the render."""
        ...


@pytest.fixture
def render(planted: Planted, capfd: pytest.CaptureFixture[str]) -> Render:
    """Give a row the renderer of its planted tree.

    Returns:
        A function: plant these files, run fix:badges, hand back the run.

    """

    def run(files: dict[str, str], untracked: tuple[str, ...] = ()) -> Rendered:
        planted.plant(files, untracked)
        return Rendered(planted, capfd)

    return run


def refused(done: Rendered, *lines: str) -> None:
    """Assert a refusal said in these stdout lines at 0, nothing written (#2496)."""
    assert (done.status, done.out.splitlines()) == (0, list(lines))
    assert (done.err, done.block) == ("", [])


@pytest.mark.parametrize("untrack", ["README.md", "REUSE.toml"])
def test_either_source_untracked_is_lint_s_skip(
    untrack: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """On disk and untracked: the skip lint says, README untouched (#2496)."""
    planted.git("rm", "-q", "--cached", untrack)
    assert badges.main(["fix"]) == 0
    assert capfd.readouterr() == (f"{FIX}: no README or REUSE.toml, skipped\n", "")
    assert planted.read("README.md") == README


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("# x\n", id="neither"),
        pytest.param(f"# x\n{badges.END}\n", id="end only"),
    ],
)
@pytest.mark.parametrize("half", ["fix", "lint"])
def test_a_readme_with_no_begin_marker_is_a_skip(
    half: str,
    text: str,
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> None:
    """Not adopted here yet: both halves skip with the one line, 0 (#2496)."""
    task = f"{half}:badges"
    as_task(task)
    planted.write("README.md", text)
    assert badges.main([half]) == 0
    want = f"{task}: no badges:begin marker, machinery not adopted here yet, skipped\n"
    assert capfd.readouterr() == (want, "")
    assert planted.read("README.md") == text


def test_a_begin_marker_with_no_end_is_said_and_left(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No end to splice to: said, nothing written, 0 (#2496)."""
    text = f"# x\n{badges.BEGIN}\n"
    planted.write("README.md", text)
    assert badges.main(["fix"]) == 0
    want = (
        f"{FIX}: README.md carries badges:begin and no badges:end — add it where"
        " the block ends; nothing written\n"
    )
    assert capfd.readouterr() == (want, "")
    assert planted.read("README.md") == text


def test_a_reuse_that_does_not_parse_is_refused(render: Render) -> None:
    """REUSE.toml that is not TOML: the reader's refusal."""
    done = render({"REUSE.toml": "version = \n"})
    assert done.status == 1
    assert done.err.startswith(f"{FIX}: REUSE.toml does not parse: "), done.err


def test_no_download_location_says_so(render: Render) -> None:
    """A read whose answer may be "none" reaches its sentence (#905)."""
    done = render({"REUSE.toml": 'version = 1\n[[annotations]]\npath = "**"\n'})
    refused(done, f"{FIX}: REUSE.toml carries no SPDX-PackageDownloadLocation")


def test_tracked_is_asked_of_the_working_tree(
    planted: Planted, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A GIT_DIR naming another repository does not hide the tree's files."""
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=other, env=planted.env, check=True)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert badges.has("REUSE.toml")


@pytest.mark.usefixtures("planted")
def test_a_tracked_file_gone_from_disk_reads_empty() -> None:
    """A file the working tree deleted reads as no text."""
    assert badges.read("deleted.md") == ""


@pytest.mark.usefixtures("planted")
def test_no_state_file_is_no_lines() -> None:
    """No tracked .badge-states: no line at all."""
    assert badges.States.load() == badges.States(())


def test_a_level_shield_names_everything_after_the_owner(planted: Planted) -> None:
    """The levels path is the download location less its owner."""
    planted.write("l.yml", "    uses: x/workflows/level.yml@v1\n      tracks: build\n")
    tree = badges.Tree("o/r/x", badges.States(()), ["l.yml"])
    raw = "https://raw.githubusercontent.com/o/r/x/levels"
    enc = f"{raw}/r/x/build.shield.json".replace(":", "%3A").replace("/", "%2F")
    assert badges.levels(tree) == [
        (
            f"[![SLSA build](https://img.shields.io/endpoint?url={enc})]"
            f"({raw}/r/x/build.report.json)"
        )
    ]


def test_each_stub_states_its_classes_unquoted(planted: Planted) -> None:
    """Both stubs' `classes:`, each without its quotes, space-joined."""
    planted.write(PUBLISH, '      classes: "rust-crate"\n')
    planted.write(".github/workflows/self-publish.yml", "      classes: 'oci-image'\n")
    assert badges.classes() == " rust-crate oci-image"


def test_a_crate_image_is_read_from_either_stub(planted: Planted) -> None:
    """Only self-publish.yml, single-quoted, nested: its basename, lowercased."""
    planted.write(
        ".github/workflows/self-publish.yml",
        "      extension-crate-dir: 'crates/pg/Edtf-Pg'  # the crate\n",
    )
    assert badges.crate_images() == ["edtf-pg"]


def test_the_help_names_the_command_its_halves_and_its_purpose(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` is argparse's, for `belt badges` and its two halves."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        badges.main(["--help"])
    out, _err = capfd.readouterr()
    assert ended.value.code == 0
    assert out == (
        "usage: belt badges [-h] {fix,lint}\n\n"
        "Render or check the README badge block\n\n"
        "positional arguments:\n  {fix,lint}\n\n"
        "options:\n  -h, --help  show this help message and exit\n"
    )


# The refusals, raised where found (#2706).
def test_no_download_location_is_a_derivation_refusal() -> None:
    """The kind a fixer says at 0: its words, no subject, status 1 (fails before)."""
    with pytest.raises(project_licence.UnderivedError) as refused:
        badges.org_path({})
    assert isinstance(refused.value, findings.RefusedError)
    assert (
        refused.value.subject,
        str(refused.value),
        refused.value.detail,
        refused.value.status,
    ) == ("", "REUSE.toml carries no SPDX-PackageDownloadLocation", (), 1)


def test_lint_says_a_refusal_and_a_stray_shield_in_one_run(
    planted: Planted, capfd: pytest.CaptureFixture[str], as_task: Callable[[str], None]
) -> None:
    """The derivation's refusal, then the stray shields, red once (#2500)."""
    as_task(LINT)
    planted.write("REUSE.toml", NO_LOCATION)
    planted.write("README.md", README + "![x](https://img.shields.io/badge/x-y-blue)\n")
    status = launcher.ended(lambda: badges.main(["lint"]))
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        (
            f"{LINT}: REUSE.toml carries no SPDX-PackageDownloadLocation\n"
            f"{LINT}: shield(s) outside the rendered block:\n"
            "  README.md:8: ![x](https://img.shields.io/badge/x-y-blue)\n"
            "  every badge is rendered by fix:badges — declare a claim of the"
            " repository's own in .badge-states\n"
            "  as 'static <path> <label>=<message>', where <path> is the tracked"
            " file that enforces it\n"
        ),
    )


def test_lint_raises_its_findings_as_one_group(
    planted: Planted, as_task: Callable[[str], None]
) -> None:
    """Each finding is a refusal of the one group (#2706, C item 4)."""
    as_task(LINT)
    planted.write("REUSE.toml", NO_LOCATION)
    planted.write("README.md", README + "![x](https://img.shields.io/badge/x-y-blue)\n")
    with pytest.RaisesGroup(
        pytest.RaisesExc(
            project_licence.UnderivedError,
            match=r"^REUSE\.toml carries no SPDX-PackageDownloadLocation$",
        ),
        pytest.RaisesExc(
            findings.RefusedError, match=r"^shield\(s\) outside the rendered block:$"
        ),
    ):
        badges.main(["lint"])
