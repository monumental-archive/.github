"""Table tests for belt/spec_drift.py, audit:spec-drift (#349 S2, #2191).

A row per branch, each asserting its message: an input missing, the
mappings missing beside a moved page (both said), the page unreachable,
a page with no requirement rows, the matrix moved, a pinned id neither
mapped nor declined, a mapped id the pin lacks, both together, a
mapping that is not well formed, and agreement; and off the canon, a
tree with no identity, the skip. Each row ends the command as the
launcher ends it: every red is a refusal, those of one run together
(#2706). The task's file is tests/repo/test_spec_drift.py's.

The planted tree is a git repository (the `track` fixture), because the
command asks git whether its inputs are tracked. The page is served
from 127.0.0.1, standing in for slsa.dev; PAGE is the shape the live
page has, one `<tr id>` row per requirement with a `<td>✓` per level.
"""

import functools
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, override

import pytest

from belt import findings, launcher, spec_drift, typed_std
from tests.support import dropping_host
from tests.support import shared as support

if TYPE_CHECKING:
    import urllib.request
    from collections.abc import Callable
    from pathlib import Path

TASK = "audit:spec-drift"
PAGE = """\
<html><body><table>
<tr><th>Requirement</th><th>L1</th><th>L2</th></tr>
<tr id="choose-scs"><td>Choose</td>
<td>✓</td><td>✓</td></tr>
<tr id="history"><td>History</td><td></td><td>✓</td></tr>
</table></body></html>
"""
MATRIX = "# the pin\nchoose-scs 2\nhistory 1\n"
REQUIREMENTS = """\
[[source]]
requirement = "Choose"
spec_ids = ["choose-scs"]

[[source]]
requirement = "No ids"

[[declined]]
spec_id = "history"
reason = "x"
"""
MOVED = [
    f"{TASK}: the spec's requirement matrix moved:",
    "  --- slsa/spec-source-matrix.txt",
]
REPIN = [
    "  re-map slsa/requirements.toml against the spec, then re-pin",
    "  slsa/spec-source-matrix.txt (#349 S2, the #203 lesson)",
]
UNCOVERED = [
    "  add spec_ids to the discharging [[source]] row, or a [[declined]]",
    "  entry naming the decision — silence is the defect (#123 finding 3)",
]
STALE = ["  an anchor was renamed or removed; re-map against the live page"]


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


class Quiet(SimpleHTTPRequestHandler):
    """Serve the planted page, logging nothing a row's stderr would read."""

    @override
    def log_message(self, *_: object) -> None:
        """Log nothing."""


class Planted:
    """A canon tree, its two inputs, and the page served locally."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        request: pytest.FixtureRequest,
        track: support.Track,
    ) -> None:
        """Plant an agreeing tree and page; nothing is tracked until `run`."""
        self.track = track
        self.tree = tmp_path / "tree"
        self.site = tmp_path / "site"
        self.site.mkdir()
        self.write("security/identity.toml", "x = 1\n")
        self.write(spec_drift.MATRIX, MATRIX)
        self.write(spec_drift.REQUIREMENTS, REQUIREMENTS)
        self.serve(PAGE)
        handler = functools.partial(Quiet, directory=str(self.site))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(
            target=lambda: server.serve_forever(poll_interval=0.01), daemon=True
        ).start()
        request.addfinalizer(server.server_close)
        request.addfinalizer(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/page.html"
        monkeypatch.setattr(spec_drift, "PAGE", self.url)
        monkeypatch.chdir(self.tree)

    def write(self, path: str, text: str) -> None:
        """Write one file of the tree."""
        dest = self.tree / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)

    def serve(self, text: str) -> None:
        """Make the stand-in site serve this page."""
        (self.site / "page.html").write_text(text)

    def run(self, capfd: pytest.CaptureFixture[str]) -> tuple[int, list[str], str]:
        """Track the tree and run the command in process.

        Returns:
            The status, stderr's lines, and stdout.

        """
        self.track(self.tree)
        status = launcher.ended(lambda: spec_drift.main([]))
        out, err = capfd.readouterr()
        return status, err.splitlines(), out


@pytest.fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    track: support.Track,
) -> Planted:
    """Plant a canon tree whose pin, mappings and page agree.

    Returns:
        The planted tree.

    """
    return Planted(tmp_path, monkeypatch, request, track)


def test_agreement_is_green(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Pin, page and mappings agree: one line counting the requirements."""
    assert planted.run(capfd) == (
        0,
        [],
        f"{TASK}: 2 requirement(s), matrix unchanged, all covered\n",
    )


@pytest.mark.parametrize(
    ("gone", "named"),
    [
        ([spec_drift.MATRIX], f" {spec_drift.MATRIX}"),
        ([spec_drift.REQUIREMENTS], f" {spec_drift.REQUIREMENTS}"),
        (
            [spec_drift.MATRIX, spec_drift.REQUIREMENTS],
            f" {spec_drift.MATRIX} {spec_drift.REQUIREMENTS}",
        ),
    ],
)
def test_a_missing_input_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], gone: list[str], named: str
) -> None:
    """An input the leg reads is not tracked: red naming each, never a skip."""
    for path in gone:
        (planted.tree / path).unlink()
    assert planted.run(capfd) == (
        1,
        [
            f"{TASK}: on the canon, and input(s) this leg reads are missing:" + named,
            "  a canon-only audit reds on a missing input, never skips (#738).",
        ],
        "",
    )


def test_a_missing_mapping_still_compares_the_page(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The mappings gone and the page moved: both said, red once."""
    (planted.tree / spec_drift.REQUIREMENTS).unlink()
    planted.serve(PAGE.replace("</table>", '<tr id="zeta"><td>✓</td></tr></table>'))
    assert planted.run(capfd) == (
        1,
        [
            (
                f"{TASK}: on the canon, and input(s) this leg reads are missing:"
                f" {spec_drift.REQUIREMENTS}"
            ),
            "  a canon-only audit reds on a missing input, never skips (#738).",
            *MOVED,
            f"  +++ {planted.url}",
            "  @@ -2,0 +3 @@",
            "  +zeta 1",
            *REPIN,
        ],
        "",
    )


def test_an_unreachable_page_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The page answers 404: red, and nothing was compared."""
    (planted.site / "page.html").unlink()
    assert planted.run(capfd) == (
        1,
        [f"{TASK}: {spec_drift.UNFETCHED}"],
        "",
    )


def test_a_refused_connection_is_red(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No server answers at all: the same red as a refusal."""
    monkeypatch.setattr(spec_drift, "PAGE", "http://127.0.0.1:9/page.html")
    assert planted.run(capfd) == (
        1,
        [f"{TASK}: {spec_drift.UNFETCHED}"],
        "",
    )


def test_a_matrix_that_is_not_utf8_is_refused_by_its_file(planted: Planted) -> None:
    """The pin's refusal carries the matrix, never a UnicodeDecodeError (#3116)."""
    (planted.tree / spec_drift.MATRIX).write_bytes(b"\xff\n")
    with pytest.raises(findings.RefusedError) as refused:
        spec_drift.compared()
    assert (refused.value.subject, str(refused.value)) == (
        spec_drift.MATRIX,
        "not UTF-8: byte 0 cannot be decoded",
    )


def test_a_page_with_no_rows_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No `<tr id>` on the page: the shape moved, and that is drift."""
    planted.serve("<html><tr class=x><td>✓</td></tr></html>\n")
    assert planted.run(capfd) == (
        1,
        [
            f"{TASK}: extracted zero requirement rows — the page shape changed;",
            "  that is itself drift: re-derive the extraction and re-map (#349 S2)",
        ],
        "",
    )


def test_a_moved_level_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tick lost: the diff shows the pin's line and the page's."""
    planted.serve(PAGE.replace("<td>✓</td><td>✓</td>", "<td></td><td>✓</td>"))
    assert planted.run(capfd) == (
        1,
        [
            *MOVED,
            f"  +++ {planted.url}",
            "  @@ -1 +1 @@",
            "  -choose-scs 2",
            "  +choose-scs 1",
            *REPIN,
        ],
        "",
    )


def test_a_new_requirement_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A row the pin lacks: the diff adds it."""
    planted.serve(PAGE.replace("</table>", '<tr id="zeta"><td>✓</td></tr></table>'))
    assert planted.run(capfd) == (
        1,
        [*MOVED, f"  +++ {planted.url}", "  @@ -2,0 +3 @@", "  +zeta 1", *REPIN],
        "",
    )


def test_an_unmapped_id_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A pinned id no row maps and none declines: silence is the defect."""
    planted.write(
        spec_drift.REQUIREMENTS,
        REQUIREMENTS.removesuffix('[[declined]]\nspec_id = "history"\nreason = "x"\n'),
    )
    assert planted.run(capfd) == (
        1,
        [
            f"{TASK}: spec requirement(s) neither mapped nor declined: history",
            *UNCOVERED,
        ],
        "",
    )


def test_a_stale_mapping_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A mapping names an id the pin does not have: a renamed anchor."""
    planted.write(
        spec_drift.REQUIREMENTS,
        REQUIREMENTS.replace('["choose-scs"]', '["choose-scs", "gone", "also"]'),
    )
    assert planted.run(capfd) == (
        1,
        [f"{TASK}: mapping names id(s) the spec does not have: also gone", *STALE],
        "",
    )


def test_both_coverage_defects_are_reported(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """An unmapped id and a stale one: both findings before the exit."""
    planted.write(
        spec_drift.REQUIREMENTS,
        REQUIREMENTS.replace('"history"', '"historic"'),
    )
    assert planted.run(capfd) == (
        1,
        [
            f"{TASK}: spec requirement(s) neither mapped nor declined: history",
            *UNCOVERED,
            f"{TASK}: mapping names id(s) the spec does not have: historic",
            *STALE,
        ],
        "",
    )


# A mapping out of shape, whole, and decoded's refusal naming the place.
MALFORMED_MAPPING_ROWS = [
    pytest.param("source = 1\n", "source is not a list", id="source"),
    pytest.param("source = [1]\n", "source[0] is not an object", id="source-row"),
    pytest.param(
        '[[source]]\nspec_ids = "x"\n', "source[0].spec_ids is not a list", id="ids"
    ),
    pytest.param(
        "[[source]]\nspec_ids = [1]\n", "source[0].spec_ids[0] is not a string", id="id"
    ),
    pytest.param("declined = 1\n", "declined is not a list", id="declined"),
    pytest.param("declined = [1]\n", "declined[0] is not an object", id="declined-row"),
    pytest.param(
        "[[source",
        f"{spec_drift.REQUIREMENTS}: Expected ']]' at the end of an array"
        " declaration (at end of document)",
        id="not-toml",
    ),
    pytest.param(
        '[[declined]]\nreason = "x"\n',
        "declined[0].spec_id is not a string",
        id="declined-id",
    ),
]


@pytest.mark.parametrize(("text", "message"), MALFORMED_MAPPING_ROWS)
def test_a_malformed_mapping_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], text: str, message: str
) -> None:
    """A mapping that is not rows of spec ids: decoded's refusal, naming it."""
    planted.write(spec_drift.REQUIREMENTS, text)
    assert planted.run(capfd) == (1, [f"{TASK}: {message}"], "")


def test_mappings_with_no_source_rows_can_cover_the_pin(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every id declined and no `[[source]]` at all: covered."""
    planted.write(
        spec_drift.REQUIREMENTS,
        '[[declined]]\nspec_id = "choose-scs"\n\n[[declined]]\nspec_id = "history"\n',
    )
    assert planted.run(capfd) == (
        0,
        [],
        f"{TASK}: 2 requirement(s), matrix unchanged, all covered\n",
    )


def test_every_unmapped_id_is_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No mapping at all: each pinned id named, in the pin's order."""
    planted.write(spec_drift.REQUIREMENTS, "")
    assert planted.run(capfd) == (
        1,
        [
            (
                f"{TASK}: spec requirement(s) neither mapped nor declined:"
                " choose-scs history"
            ),
            *UNCOVERED,
        ],
        "",
    )


def test_a_row_with_more_attributes_is_read_by_its_id(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The anchor ends at the id's closing quote, whatever follows it."""
    planted.serve(PAGE.replace('<tr id="history">', '<tr id="history" class="x">'))
    assert planted.run(capfd) == (
        0,
        [],
        f"{TASK}: 2 requirement(s), matrix unchanged, all covered\n",
    )


def test_a_page_that_is_not_utf8_is_still_read(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A byte that is not UTF-8 is replaced, never the end of the audit."""
    (planted.site / "page.html").write_bytes(
        PAGE.encode().replace(b"<td>History", b"<td>\xff")
    )
    assert planted.run(capfd) == (
        0,
        [],
        f"{TASK}: 2 requirement(s), matrix unchanged, all covered\n",
    )


def test_the_fetch_gives_up_after_its_seconds(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fetch is bounded: a page that never answers ends it at FETCH_SECONDS."""
    asked: list[float] = []

    def timed(request: urllib.request.Request, *, timeout: float) -> typed_std.Answer:
        asked.append(timeout)
        return answered(request, timeout=timeout)

    answered = typed_std.answered
    monkeypatch.setattr(typed_std, "answered", timed)
    assert planted.run(capfd)[0] == 0
    assert asked == [spec_drift.FETCH_SECONDS]


@pytest.mark.parametrize("path", ["hangup", "cut", "refused/cut"])
def test_a_connection_that_drops_is_an_unfetched_page(path: str) -> None:
    """Closed unanswered, or partway through the page: red by name (#2803)."""
    with (
        dropping_host.serving() as origin,
        pytest.raises(findings.RefusedError) as refused,
    ):
        spec_drift.fetch(f"{origin}/{path}")
    assert str(refused.value) == spec_drift.UNFETCHED


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes no argument: argparse's usage error."""
    with pytest.raises(SystemExit) as cm:
        spec_drift.main(["x"])
    assert cm.value.code == support.USAGE
    assert "unrecognized arguments: x" in capfd.readouterr().err


def test_a_tree_with_no_identity_is_skipped(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Off the canon the command skips clean, and fetches nothing."""
    (tmp_path / "README.md").write_text("x\n")
    track(tmp_path)
    monkeypatch.setattr(spec_drift, "PAGE", "http://127.0.0.1:9/page.html")
    monkeypatch.chdir(tmp_path)
    status = launcher.ended(lambda: spec_drift.main([]))
    assert (status, *capfd.readouterr()) == (
        0,
        f"{TASK}: no tracked security/identity.toml, not the canon, skipped\n",
        "",
    )


def test_a_page_with_no_rows_is_a_refusal(planted: Planted) -> None:
    """The comparison itself: a refusal of no subject, status 1."""
    planted.serve("<html></html>\n")
    with pytest.raises(findings.RefusedError) as caught:
        spec_drift.compared()
    refused = caught.value
    assert (str(refused), refused.subject, refused.status, refused.detail) == (
        "extracted zero requirement rows — the page shape changed;",
        "",
        1,
        ("that is itself drift: re-derive the extraction and re-map (#349 S2)",),
    )


def test_the_reds_of_one_run_are_one_group(planted: Planted) -> None:
    """The refusals are raised together, the group saying what they are."""
    planted.write(spec_drift.REQUIREMENTS, "")
    planted.track(planted.tree)
    with pytest.RaisesGroup(findings.RefusedError) as red:
        spec_drift.judge()
    assert red.value.message == "the matrix or its mappings disagree"


def test_each_coverage_defect_is_a_refusal_of_its_own() -> None:
    """An unmapped id and a stale one: two refusals, in that order."""
    refused = list(spec_drift.coverage(["a 1", "b 2"], ["b", "c"]))
    assert [(str(r), r.subject, r.status) for r in refused] == [
        ("spec requirement(s) neither mapped nor declined: a", "", 1),
        ("mapping names id(s) the spec does not have: c", "", 1),
    ]


def test_an_id_that_holds_a_space_is_read_whole() -> None:
    """The count is after the last space: the id is mapped as it is written."""
    assert not list(spec_drift.coverage(["a b 2"], ["a b"]))
