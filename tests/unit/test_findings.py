"""A refusal said as text: `findings.RefusedError.said` (#2706).

`said()` is the head line and the indented detail lines exactly as the
writer prints them, with a subject and without, and `write()` prints
exactly that. The writer's other rows are tests/test_findings.py's.
"""

from typing import TYPE_CHECKING

import pytest

from belt import findings

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.mark.parametrize(
    ("subject", "said"),
    [
        pytest.param(
            "REUSE.toml",
            "fix:badges: REUSE.toml: no licence\n  MIT\n  0BSD",
            id="a subject",
        ),
        pytest.param("", "fix:badges: no licence\n  MIT\n  0BSD", id="none"),
    ],
)
def test_said_is_what_write_prints(
    subject: str,
    said: str,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The head, then each detail line indented two spaces; write prints it."""
    as_task("fix:badges")
    refused = findings.RefusedError("no licence", ["MIT", "0BSD"], subject=subject)
    assert refused.said() == said
    refused.write()
    assert capfd.readouterr() == ("", f"{said}\n")


def test_said_escapes_as_the_writer_does(as_task: Callable[[str], None]) -> None:
    """A line break, a leading `::` and a surrogate, as the log line has them."""
    as_task("lint:x")
    refused = findings.RefusedError("a\nb", ["::x", "\udcff"])
    assert refused.said() == "lint:x: a\\nb\n  \\::x\n  \\udcff"


def test_said_records_and_counts_nothing(
    as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Saying is not writing: no record, and the launcher's count unchanged."""
    as_task("lint:x")
    record = tmp_path / "findings.jsonl"
    monkeypatch.setenv("ORG_FINDINGS", str(record))
    before = findings.written()
    findings.RefusedError("no licence").said()
    assert findings.written() == before
    assert not record.exists()
