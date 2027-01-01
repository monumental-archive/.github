"""lychee's report, read into finding records (#1955).

Rows for `belt lychee-findings`, its `main` called in this process as
a task runs it, ORG_FINDINGS and MISE_TASK_NAME set, in a tracked tree,
over a stub `lychee` on PATH that logs its arguments, says a line on
stderr, prints the row's document and exits with the row's status. A
refusal is raised (#2706), and a row that asserts what the task prints
ends the call as the launcher does. No markdown tracked is the task's
skip; the tracked markdown, a vendored file left out, is what lychee is
handed, after the delivered config. The rows that run `audit:links`'
own file under the belt's pinned lychee are
tests/repo/test_lychee_findings.py's.
"""

import json
import os
from typing import TYPE_CHECKING, override

import pytest

from belt import findings, launcher, lychee_findings
from belt.skipped import Skip
from belt.tree import MISE
from tests.support import shared as support
from tests.support.findings_adapter import Adapter, records
from tests.support.lychee_findings import NOT_FOUND, TASK
from tests.support.stub_tool import StubTool

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins


def entry(url: str, text: str, line: int) -> dict[str, object]:
    """Write one `error_map` entry as lychee 0.24.2 prints it.

    Returns:
        The entry.

    """
    return {
        "url": url,
        "status": {"text": text, "details": text},
        "span": {"line": line, "column": 5},
        "duration": {"secs": 0, "nanos": 618750},
    }


def report(errors: dict[str, list[dict[str, object]]]) -> str:
    """Write a report document as lychee 0.24.2 prints it.

    Returns:
        The document.

    """
    count = sum(len(v) for v in errors.values())
    doc: dict[str, object] = {
        "total": count,
        "unique": count,
        "successful": 0,
        "errors": count,
        "success_map": {},
        "error_map": errors,
        "timeout_map": {},
        "excluded_map": {},
        "detailed_stats": False,
    }
    return json.dumps(doc, indent=2)


def refused(file: Path, stderr: str) -> None:
    """Hold a refusal to one record: its own, none of the report's (#1934)."""
    got = records(file)
    assert len(got) == 1
    assert got[0]["subject"] == ""
    assert f"{TASK}: {got[0]['message']}\n" in stderr


class Lychee(Adapter):
    """The adapter over a stub lychee, in a tree tracking `a.md`."""

    def __init__(
        self, tmp_path: Path, track: support.Track, *, env: support.Env, tool: StubTool
    ) -> None:
        """Lay out the tree beside the stub."""
        super().__init__(tmp_path, TASK, env=env, tool=tool)
        self.track = track
        self.tree = tmp_path / "tree"
        self.tree.mkdir()
        (self.tree / "a.md").write_text("# a\n")

    @override
    def enter(self, monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
        """Track the tree first: the command reads the files git does."""
        self.track(self.tree)
        super().enter(monkeypatch, env)


@pytest.fixture
def adapter(
    tmp_path: Path, env: support.Env, track: support.Track, store: standins.Store
) -> Lychee:
    """Give each row its own Lychee.

    Returns:
        The row's Lychee.

    """
    tool = StubTool(tmp_path, "lychee", "stub lychee: checking", store)
    return Lychee(tmp_path, track, env=env, tool=tool)


def checked() -> int:
    """Run the command as the launcher ends it.

    Returns:
        Its status.

    """
    return launcher.ended(lambda: lychee_findings.main([]))


def test_one_broken_link_is_one_record(
    adapter: Lychee, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """One entry: one record, the line in the detail, lychee's 2."""
    doc = report({"a.md": [entry("file:///t/missing.md", NOT_FOUND, 3)]})
    adapter.answer(monkeypatch, doc, 2)
    status = checked()
    out, err = capfd.readouterr()
    assert status == 2, err
    assert records(adapter.file) == [
        {
            "v": 1,
            "task": TASK,
            "subject": "a.md",
            "message": f"file:///t/missing.md: {NOT_FOUND}",
            "detail": ["line 3"],
        }
    ]
    assert err.splitlines() == [
        "stub lychee: checking",
        f"{TASK}: a.md: file:///t/missing.md: {NOT_FOUND}",
        "  line 3",
    ]
    assert out == f"{TASK}: lychee: 1 broken link(s)\n"


def test_a_clean_report_records_nothing(
    adapter: Lychee, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """An empty `error_map`: no record, lychee's 0."""
    adapter.answer(monkeypatch, report({}), 0)
    status = checked()
    out, err = capfd.readouterr()
    assert status == 0, err
    assert records(adapter.file) == []
    assert out == f"{TASK}: lychee: 0 broken link(s)\n"


def test_every_entry_is_a_record_in_order(
    adapter: Lychee, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two files, three entries: three records in the report's order."""
    doc = report({
        "b.md": [
            entry("https://x.invalid/", "Network error", 9),
            entry("file:///t/b.md#gone", "Cannot find fragment", 2),
        ],
        "a.md": [entry("file:///t/c.md", NOT_FOUND, 1)],
    })
    adapter.answer(monkeypatch, doc, 2)
    status = checked()
    _out, err = capfd.readouterr()
    assert status == 2, err
    got = [(r["subject"], r["message"], r["detail"]) for r in records(adapter.file)]
    assert got == [
        ("b.md", "https://x.invalid/: Network error", ["line 9"]),
        ("b.md", "file:///t/b.md#gone: Cannot find fragment", ["line 2"]),
        ("a.md", f"file:///t/c.md: {NOT_FOUND}", ["line 1"]),
    ]


def test_an_unknown_shape_is_refused_by_name(
    adapter: Lychee, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A report with no `error_map`: refused by name, exit 1, its one record."""
    adapter.answer(monkeypatch, '{"fail_map": {}}', 2)
    status = checked()
    out, err = capfd.readouterr()
    assert status == 1, err
    assert (
        f"{TASK}: lychee exited 2: the output is not lychee's report:"
        " error_map is not an object"
    ) in err
    refused(adapter.file, err)
    assert out == ""


def test_output_that_is_not_json_is_refused_by_name(
    adapter: Lychee, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A human report: refused with lychee's status, exit 1."""
    adapter.answer(monkeypatch, "[a.md]:\n  [ERROR] missing.md\n", 2)
    status = checked()
    _out, err = capfd.readouterr()
    assert status == 1, err
    assert f"{TASK}: lychee exited 2: the output is not lychee's report" in err
    refused(adapter.file, err)


def test_a_malformed_entry_records_none(
    adapter: Lychee, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """One entry without a line: refused, none of the report's recorded."""
    bad = entry("file:///t/x.md", NOT_FOUND, 4)
    del bad["span"]
    doc = report({"a.md": [entry("file:///t/y.md", NOT_FOUND, 1), bad]})
    adapter.answer(monkeypatch, doc, 2)
    status = checked()
    _out, err = capfd.readouterr()
    assert status == 1, err
    assert "error_map[a.md][1]: span is not an object" in err
    refused(adapter.file, err)


def one(**fields: object) -> bytes:
    """Write a report whose `a.md` lists one entry of `fields`.

    Returns:
        The document's bytes.

    """
    entries: list[object] = [fields]
    report: dict[str, object] = {"error_map": {"a.md": entries}}
    return json.dumps(report).encode()


LINE = {"line": 3}
GONE = {"text": NOT_FOUND}


@pytest.mark.parametrize(
    ("output", "why"),
    [
        pytest.param(b"[]", "the report is not an object", id="report"),
        pytest.param(b'{"error_map": []}', "error_map is not an object", id="map"),
        pytest.param(
            b'{"error_map": {"a.md": {}}}', "error_map[a.md] is not a list", id="file"
        ),
        pytest.param(
            b'{"error_map": {"a.md": [1]}}',
            "error_map[a.md][0] is not an object",
            id="entry",
        ),
        pytest.param(
            one(status=GONE, span=LINE),
            "error_map[a.md][0]: url is not a string",
            id="url",
        ),
        pytest.param(
            one(url="x.md", span=LINE),
            "error_map[a.md][0]: status is not an object",
            id="status",
        ),
        pytest.param(
            one(url="x.md", status={}, span=LINE),
            "error_map[a.md][0]: status.text is not a string",
            id="status.text",
        ),
        pytest.param(
            one(url="x.md", status=GONE),
            "error_map[a.md][0]: span is not an object",
            id="span",
        ),
        pytest.param(
            one(url="x.md", status=GONE, span={}),
            "error_map[a.md][0]: span.line is not an integer",
            id="span.line",
        ),
    ],
)
def test_each_unread_field_is_named(output: bytes, why: str) -> None:
    """A report short of a field the reader reads: refused, the field named."""
    with pytest.raises(lychee_findings.NotAReportError) as refused_with:
        lychee_findings.read_report(output)
    got = refused_with.value
    assert isinstance(got, findings.RefusedError)
    assert (str(got), got.subject, got.status) == (
        f"the output is not lychee's report: {why}",
        "",
        1,
    )


def test_lychee_s_status_is_the_exit(
    adapter: Lychee, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A 3 from lychee with an empty report exits 3."""
    adapter.answer(monkeypatch, report({}), 3)
    status = checked()
    _out, err = capfd.readouterr()
    assert status == 3, err
    assert records(adapter.file) == []


def test_the_tracked_markdown_is_handed_after_the_delivered_config(
    adapter: Lychee, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`lychee --format json`, the task's options, then the files, once."""
    (adapter.tree / "b.markdown").write_text("# b\n")
    (adapter.tree / "vendor").mkdir()
    (adapter.tree / "vendor" / "c.md").write_text("# c\n")
    adapter.answer(monkeypatch, report({}), 0)
    status = checked()
    _out, err = capfd.readouterr()
    assert status == 0, err
    config = str(MISE / "lychee.toml")
    assert [line.split("\t") for line in adapter.tool.log.read_text().splitlines()] == [
        [
            "--format",
            "json",
            "--no-progress",
            "--include-fragments",
            "--config",
            config,
            "a.md",
            "b.markdown",
        ]
    ]


def test_no_markdown_tracked_is_the_task_s_skip(
    adapter: Lychee, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing to check: the task's own line, exit 0, lychee never started."""
    (adapter.tree / "a.md").unlink()
    (adapter.tree / "a.txt").write_text("a\n")
    adapter.answer(monkeypatch, report({}), 0)
    status = lychee_findings.main([])
    assert (status, capfd.readouterr()) == (
        0,
        (f"{TASK}: no markdown tracked, skipped\n", ""),
    )
    assert not adapter.tool.log.exists()


@pytest.mark.parametrize(
    ("directory", "refusal"),
    [
        pytest.param("empty", (127, "No such file or directory"), id="none"),
        pytest.param("lychee.log", (126, "Not a directory"), id="a file on PATH"),
    ],
)
def test_a_lychee_that_cannot_start_is_refused(
    directory: str,
    refusal: tuple[int, str],
    adapter: Lychee,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Refused by its name for the system's reason, its one record."""
    status, why = refusal
    git = support.git_only(adapter.dir / "git")
    adapter.tool.log.touch()
    path = f"{git}{os.pathsep}{adapter.dir / directory}"
    adapter.answer(monkeypatch, report({}), 0, path=path)
    got = checked()
    out, err = capfd.readouterr()
    assert (got, out, err) == (status, "", f"{TASK}: lychee: {why}\n")
    assert [(r["subject"], r["message"]) for r in records(adapter.file)] == [
        ("lychee", why)
    ]


def test_the_tracked_markdown_or_the_skip(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first step (#2885): what the command works on, or its skip."""
    monkeypatch.chdir(tmp_path)
    track(tmp_path)
    assert lychee_findings.markdown() == Skip("no markdown tracked")
    planted = tmp_path / "docs/x.md"
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_text("")
    track(tmp_path)
    assert lychee_findings.markdown() == ["docs/x.md"]
