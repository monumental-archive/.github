"""`belt repo-baseline`'s own helpers, called in process (#1360, #2706).

The queue's rules compared in type order, `gh` run with the token it is
given against a stand-in `gh` on PATH, the difference of two documents
listed hunk by hunk, and a document and a value written as jq prints
them. The rows that run the command against a stand-in forge, from the
canon's tracked tree, are tests/repo/test_repo_baseline.py's.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from belt import repo_baseline as rb

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def test_the_queue_rules_are_ordered_by_type() -> None:
    """Rules compare in type order, whatever order either side lists them in."""
    shaped = rb.queue_shape({"rules": [{"type": "b"}, {"type": "a"}]}, "x")
    assert shaped["rules"] == [{"type": "a"}, {"type": "b"}]


def test_gh_runs_the_cli_with_the_token_it_is_given(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The call's status, output and first complaint; the token replaced."""
    stub = tmp_path / "gh"
    stub.write_text(
        "#!/bin/sh\n"
        'printf "%s|%s|" "${GH_TOKEN-unset}" "$*"\n'
        "cat\n"
        "echo first >&2\n"
        "echo second >&2\n"
        "exit 3\n"
    )
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GH_TOKEN", "audit-token")
    other = "other"
    assert rb.gh(["api", "x"], stdin=b"in") == rb.Answer(
        3, b"audit-token|api x|in", "first"
    )
    assert rb.gh(["api", "y"], stdin=b"", token=other) == rb.Answer(
        3, b"other|api y|", "first"
    )


def test_gh_says_nothing_when_nothing_complained(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A silent success has no complaint."""
    stub = tmp_path / "gh"
    stub.write_text("#!/bin/sh\nprintf ok\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    assert rb.gh(["api", "x"]) == rb.Answer(0, b"ok", "")


def test_a_difference_lists_both_sides_hunk_by_hunk() -> None:
    """As `diff` marks them: the baseline's `<` lines, then the forge's `>`."""
    assert rb.differences(["a", "b", "c", "d"], ["a", "B", "c", "D", "e"]) == [
        "       < b",
        "       > B",
        "       < d",
        "       > D",
        "       > e",
    ]


def test_a_difference_is_exact_however_long_the_documents() -> None:
    """No line is junk: a line common in a long document is still matched."""
    common = ["  same,"] * 250
    assert rb.differences(["  a,", *common], [*common, "  a,"]) == [
        "       <   a,",
        "       >   a,",
    ]


def test_a_document_is_written_as_jq_s_prints_it() -> None:
    """Keys sorted, two-space indent, UTF-8 left as it is."""
    assert rb.pretty({"b": "é", "a": [1]}) == [
        "{",
        '  "a": [',
        "    1",
        "  ],",
        '  "b": "é"',
        "}",
    ]


def test_a_value_is_written_as_jq_prints_it() -> None:
    """Strings bare, everything else as compact JSON."""
    assert [rb.raw(v) for v in ("x", True, None, 3, ["é"])] == [
        "x",
        "true",
        "null",
        "3",
        '["é"]',
    ]
