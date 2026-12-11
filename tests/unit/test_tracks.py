"""Table tests for fix:tracks and lint:tracks, `belt tracks` (#2191).

Each row plants a git tree with the two TOML sources and the four
documents, calls the command's `main` in this process, and asserts the
exit status and every line printed: each half's skip, each missing
input, each way the render fails, a drifted table with its diff, a
clean tree, and the rendered documents themselves. A red is a refusal
the launcher writes (#2706), so those rows end `main` through
`launcher.ended`. The tasks' own files are tests/repo/test_tracks.py's.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import datetime as dt
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, tracks

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

LINT = "lint:tracks"
FIX = "fix:tracks"

LEVELS = """\
[[track]]
name = "Build"
ceiling = "**L3**"
status = "Met"
enforced = "the split"
"""
REQUIREMENTS = """\
[[source]]
requirement = "History"
level = 3
enforcement = "rulesets"

[[build]]
requirement = "Provenance"
discharged_by = "the signer"

[[dependency]]
level = "L2"
demands = ["pins", "checksums"]
"""


def doc(marker: str, table: str = "| stale |\n") -> str:
    """Write a document with prose around one marked table.

    Returns:
        Its text.

    """
    return (
        f"# Title\n\n<!-- tracks:{marker}:begin -->\n\n{table}\n"
        f"<!-- tracks:{marker}:end -->\n\nAfter.\n"
    )


DOCS = {
    "docs/direction.md": "direction",
    "docs/source-track.md": "source",
    "docs/build-track.md": "build",
    "docs/dependency-track.md": "dependency",
}
RENDERED = {
    "docs/direction.md": doc(
        "direction",
        "| Track | Ceiling | Status | Enforced by |\n| --- | --- | --- | --- |\n"
        "| Build | **L3** | Met | the split |\n",
    ),
    "docs/source-track.md": doc(
        "source",
        "| Requirement | Level | Enforcement |\n| --- | --- | --- |\n"
        "| History | 3 | rulesets |\n",
    ),
    "docs/build-track.md": doc(
        "build",
        "| Requirement | Discharged by |\n| --- | --- |\n| Provenance | the signer |\n",
    ),
    "docs/dependency-track.md": doc(
        "dependency",
        "| Level | Demands | Standing |\n| --- | --- | --- |\n"
        '| L2 | ["pins","checksums"] | null |\n',
    ),
}
LINT_SKIPPED = [f"{LINT}: no tracked security/identity.toml, not the canon, skipped"]
FIX_SKIPPED = [f"{FIX}: no track data, skipped"]
MISSING = f"{LINT}: on the canon, and input(s) this render reads are missing:"
NEVER_SKIPS = "  a canon-only check reds on a missing input, never skips (#738)."
FAILED = "the render failed, nothing written"
RENDER_FAILED = [f"{LINT}: the render itself failed — run fix:tracks for the error"]
DRIFTED = [
    f"{LINT}: a rendered table drifted from slsa/*.toml — edit the",
    "  data and run fix:tracks; the table cells are render output (#349 S2)",
]


class Planted:
    """A planted git tree the command stands in."""

    def __init__(self, tree: Path, env: support.Env) -> None:
        """Plant an empty repository."""
        self.tree = tree
        self.env = env()
        self.git("init", "-q")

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

    def canon(self, *, identity: bool = True) -> None:
        """Plant the sources, the stale documents and, unless not, the identity."""
        if identity:
            self.write(tracks.IDENTITY, "")
        self.write(tracks.LEVELS, LEVELS)
        self.write(tracks.REQUIREMENTS, REQUIREMENTS)
        for rel, marker in DOCS.items():
            self.write(rel, doc(marker))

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
    """Give each row its own tree, stood in, as lint:tracks.

    Returns:
        The row's Planted.

    """
    as_task(LINT)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    return Planted(tmp_path, env)


def test_an_untracked_identity_is_not_the_canon(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """An identity on disk that git does not track: lint skips."""
    planted.write(tracks.IDENTITY, "", track=False)
    status = tracks.main(["lint"])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert (out.splitlines(), err) == (LINT_SKIPPED, "")


@pytest.mark.parametrize(
    ("untracked", "listed"),
    [
        pytest.param([tracks.LEVELS], f" {tracks.LEVELS}", id="a source"),
        pytest.param(
            ["docs/build-track.md", "docs/direction.md"],
            " docs/direction.md docs/build-track.md",
            id="two documents, in render order",
        ),
        pytest.param(
            list(tracks.INPUTS), "".join(f" {i}" for i in tracks.INPUTS), id="all"
        ),
    ],
)
def test_a_missing_input_is_red(
    untracked: list[str],
    listed: str,
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An input the render reads is untracked: red by name, no render."""
    planted.canon()
    planted.git("rm", "-q", "--cached", "--", *untracked)
    status = launcher.ended(lambda: tracks.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1
    assert (out, err.splitlines()) == ("", [f"{MISSING}{listed}", NEVER_SKIPS])


@pytest.mark.parametrize(
    ("rel", "text"),
    [
        pytest.param(tracks.LEVELS, "[[track]\n", id="not TOML"),
        pytest.param(tracks.LEVELS, 'track = "Build"\n', id="not an array"),
        pytest.param(tracks.REQUIREMENTS, "build = [1]\n", id="an entry not a table"),
        pytest.param(tracks.REQUIREMENTS, "", id="a table missing"),
        pytest.param(tracks.LEVELS, "\udcff", id="not UTF-8"),
    ],
)
def test_a_failed_render_is_red_in_lint(
    rel: str, text: str, planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A source the render cannot read: red, sent to fix:tracks for why."""
    planted.canon()
    (planted.tree / rel).write_bytes(text.encode(errors="surrogateescape"))
    status = launcher.ended(lambda: tracks.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1
    assert (out, err.splitlines()) == ("", RENDER_FAILED)


def test_a_drifted_table_is_red_with_its_diff(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A hand-edited table: its unified diff, then red."""
    planted.canon()
    for rel, text in RENDERED.items():
        planted.write(rel, text)
    planted.write("docs/build-track.md", doc("build"))
    status = launcher.ended(lambda: tracks.main(["lint"]))
    out, err = capfd.readouterr()
    assert status == 1
    assert out.splitlines() == [
        "--- docs/build-track.md",
        "+++ docs/build-track.md (rendered)",
        "@@ -2,7 +2,9 @@",
        " ",
        " <!-- tracks:build:begin -->",
        " ",
        "-| stale |",
        "+| Requirement | Discharged by |",
        "+| --- | --- |",
        "+| Provenance | the signer |",
        " ",
        " <!-- tracks:build:end -->",
        " ",
    ]
    assert err.splitlines() == DRIFTED


def test_rendered_tables_are_ok(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every document equals its render: ok, nothing written."""
    planted.canon()
    for rel, text in RENDERED.items():
        planted.write(rel, text)
    status = tracks.main(["lint"])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert (out.splitlines(), err) == ([f"{LINT}: ok"], "")


@pytest.mark.parametrize("tracked", [[], [tracks.LEVELS], [tracks.REQUIREMENTS]])
def test_fix_skips_without_both_sources(
    tracked: list[str],
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> None:
    """The fixer guards on the data it renders, both sources tracked."""
    as_task(FIX)
    planted.canon(identity=False)
    for rel in tracks.INPUTS[:2]:
        if rel not in tracked:
            planted.git("rm", "-q", "--cached", "--", rel)
    status = tracks.main(["fix"])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert (out.splitlines(), err) == (FIX_SKIPPED, "")
    assert planted.read("docs/direction.md") == doc("direction")


def test_fix_renders_every_table(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The fixer writes each table between its markers, prose untouched."""
    planted.canon(identity=False)
    status = tracks.main(["fix"])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert (out.splitlines(), err) == ([f"{FIX}: four tables rendered"], "")
    for rel, text in RENDERED.items():
        assert planted.read(rel) == text, rel


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(
            (
                tracks.LEVELS,
                'track = "Build"\n',
                "slsa/levels.toml: [[track]] is not an array of tables",
            ),
            id="not an array",
        ),
        pytest.param(
            (
                tracks.REQUIREMENTS,
                "source = [1]\n",
                "slsa/requirements.toml: a source entry is not a table",
            ),
            id="an entry not a table",
        ),
        pytest.param(
            (
                tracks.LEVELS,
                "[[track]\n",
                (
                    "slsa/levels.toml: Expected ']]' at the end of an array"
                    " declaration (at line 1, column 8)"
                ),
            ),
            id="not TOML",
        ),
    ],
)
def test_a_failed_render_is_said_in_fix_and_red_in_lint(
    row: tuple[str, str, str],
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> None:
    """The fixer says why the render failed, writes nothing, and is 0 (#2496).

    The lint on the same tree is the red.
    """
    rel, text, why = row
    as_task(FIX)
    planted.canon()
    planted.write(rel, text)
    status = tracks.main(["fix"])
    out, err = capfd.readouterr()
    assert status == 0
    assert (out, err) == (f"{FIX}: {FAILED}: {why}\n", "")
    assert planted.read("docs/direction.md") == doc("direction")
    as_task(LINT)
    assert launcher.ended(lambda: tracks.main(["lint"])) == 1


def test_a_source_that_is_not_utf8_is_said_by_the_loader(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> None:
    """Bytes that are not UTF-8: the loader's refusal, named, at 0."""
    as_task(FIX)
    planted.canon(identity=False)
    (planted.tree / tracks.LEVELS).write_bytes(b"\xff")
    status = tracks.main(["fix"])
    out, err = capfd.readouterr()
    assert status == 0
    assert (out, err) == (
        f"{FIX}: {FAILED}: {tracks.LEVELS}: not UTF-8: byte 0 cannot be decoded\n",
        "",
    )


def test_a_document_that_is_not_utf8_is_said_by_the_loader(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> None:
    """A document's bytes that are not UTF-8: the loader's refusal, named, at 0."""
    as_task(FIX)
    planted.canon(identity=False)
    (planted.tree / "docs/build-track.md").write_bytes(b"\xff")
    status = tracks.main(["fix"])
    out, err = capfd.readouterr()
    assert status == 0
    assert (out, err) == (
        f"{FIX}: {FAILED}: docs/build-track.md: not UTF-8: byte 0 cannot be decoded\n",
        "",
    )


def test_a_document_gone_from_disk_is_a_failed_render(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> None:
    """Tracked but deleted from the tree: fix names the file, at 0."""
    as_task(FIX)
    planted.canon(identity=False)
    (planted.tree / "docs/build-track.md").unlink()
    status = tracks.main(["fix"])
    out, err = capfd.readouterr()
    assert status == 0
    assert err == ""
    want = f"{FIX}: {FAILED}: docs/build-track.md: [Errno 2] "
    assert out.startswith(want), out


@pytest.mark.parametrize(
    ("value", "want"),
    [
        pytest.param("a | b", "a | b", id="a string as written"),
        pytest.param(3, "3", id="an integer"),
        pytest.param(True, "true", id="a boolean"),
        pytest.param(None, "null", id="missing"),
        pytest.param({"a": [1, "x"]}, '{"a":[1,"x"]}', id="compact JSON"),
        pytest.param(dt.date(2026, 12, 7), '"2026-12-07"', id="a TOML date"),
    ],
)
def test_a_cell(value: object, want: str) -> None:
    """A field as its cell."""
    assert tracks.cell(value) == want


@pytest.mark.parametrize(
    ("text", "want"),
    [
        pytest.param("a\nb", "a\nb\n", id="no markers: a final newline"),
        pytest.param("", "", id="empty"),
        pytest.param(
            "a\n<!-- tracks:m:begin -->\nold\n",
            "a\n<!-- tracks:m:begin -->\n\n| t |\n",
            id="no end: the rest dropped",
        ),
        pytest.param(
            "<!-- tracks:m:begin -->\r\nold\n<!-- tracks:m:end -->\n",
            "<!-- tracks:m:begin -->\r\nold\n\n<!-- tracks:m:end -->\n",
            id="a marker matches its whole line only",
        ),
    ],
)
def test_spliced(text: str, want: str) -> None:
    """The splice is line by line, between whole-line markers."""
    assert tracks.spliced(text, "m", ["| t |"]) == want


@pytest.mark.parametrize(
    ("data", "message"),
    [
        pytest.param(
            {"build": "x"}, "[[build]] is not an array of tables", id="not an array"
        ),
        pytest.param({"build": [1]}, "a build entry is not a table", id="not a table"),
    ],
)
def test_a_misshapen_table_is_a_refusal_of_its_source(
    data: dict[str, object], message: str
) -> None:
    """A table the render cannot read: a refusal, its source the subject."""
    with pytest.raises(tracks.RenderError) as caught:
        tracks.rows(tracks.TABLES[2], data)
    refused = caught.value
    assert isinstance(refused, findings.RefusedError)
    assert (str(refused), refused.subject, refused.status, refused.detail) == (
        message,
        "slsa/requirements.toml",
        1,
        (),
    )


def test_an_input_that_cannot_be_read_is_a_refusal_of_its_path(
    planted: Planted,
) -> None:
    """No such file: a refusal in the system's words, the path its subject."""
    del planted
    with pytest.raises(tracks.RenderError) as caught:
        tracks.read("docs/gone.md")
    refused = caught.value
    assert (str(refused), refused.subject, refused.status) == (
        "[Errno 2] No such file or directory: 'docs/gone.md'",
        "docs/gone.md",
        1,
    )


def test_a_document_that_is_not_utf8_is_a_refusal_of_its_path(
    planted: Planted,
) -> None:
    """A document's bytes that are not UTF-8: the loader's words, the path."""
    planted.write("docs/x.md", "")
    (planted.tree / "docs/x.md").write_bytes(b"\xff")
    with pytest.raises(tracks.RenderError) as caught:
        tracks.document("docs/x.md")
    refused = caught.value
    assert (str(refused), refused.subject, refused.status) == (
        "not UTF-8: byte 0 cannot be decoded",
        "docs/x.md",
        1,
    )


def test_no_half_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """No half named: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        tracks.main([])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert (
        err.splitlines()[-1]
        == "belt tracks: error: the following arguments are required: {fix,lint}"
    )


def test_another_half_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """A half that is neither: argparse's exit 2, the choices named."""
    with pytest.raises(SystemExit) as ended:
        tracks.main(["check"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines()[-1] == (
        "belt tracks: error: argument {fix,lint}: invalid choice: 'check'"
        " (choose from 'fix', 'lint')"
    )


def test_the_help_names_both_halves(capfd: pytest.CaptureFixture[str]) -> None:
    """`--help`: the usage line and what the command does."""
    with pytest.raises(SystemExit) as ended:
        tracks.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[:3] == [
        "usage: belt tracks [-h] {fix,lint}",
        "",
        "Render the four SLSA track tables, or check them",
    ]
