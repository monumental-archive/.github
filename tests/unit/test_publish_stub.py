"""Table tests for the one reader of a publish stub's inputs (#3432).

One row per way a job is, or is not, a call of publish.yml, and per shape
its `with:` may have. What a value may be is each check's own to judge:
tests/unit/test_gate_surface.py and tests/unit/test_lock_platforms.py.
"""

from typing import TYPE_CHECKING

import pytest

from belt import decoded, publish_stub

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    "uses",
    [
        "monumental-archive/.github/.github/workflows/publish.yml@0123abc",
        "./.github/workflows/publish.yml",
    ],
)
def test_a_call_gives_its_inputs_as_yaml_holds_them(tmp_path: Path, uses: str) -> None:
    """A number, a list and a string arrive as what they are."""
    stub = tmp_path / "publish.yml"
    stub.write_text(
        f"jobs:\n  publish:\n    uses: {uses}\n    with:\n"
        "      classes: >-\n        a,b\n      pg-majors: 18\n      extra: [c]\n"
    )
    assert publish_stub.publish_calls(stub) == [
        {"classes": "a,b", "pg-majors": 18, "extra": ["c"]}
    ]


@pytest.mark.parametrize(
    "job",
    [
        "uses: monumental-archive/.github/.github/workflows/ci.yml@0",
        "uses: monumental-archive/other/.github/workflows/publish.yml@0",
        "uses: ./.github/workflows/publish.yml.bak",
        "runs-on: ubuntu-latest",
    ],
)
def test_a_job_that_calls_something_else_is_no_call(tmp_path: Path, job: str) -> None:
    """Its `with:` is another workflow's."""
    stub = tmp_path / "publish.yml"
    stub.write_text(f"jobs:\n  publish:\n    {job}\n    with:\n      classes: a\n")
    assert publish_stub.publish_calls(stub) == []


@pytest.mark.parametrize("given", ["", "    with:\n", "    with: [a]\n"])
def test_a_call_with_no_mapping_of_inputs_has_none(tmp_path: Path, given: str) -> None:
    """The call is still one: it takes every default."""
    stub = tmp_path / "publish.yml"
    stub.write_text(
        f"jobs:\n  publish:\n    uses: ./.github/workflows/publish.yml\n{given}"
    )
    assert publish_stub.publish_calls(stub) == [{}]


def test_a_file_that_is_not_yaml_is_refused_by_name(tmp_path: Path) -> None:
    """Never read as a stub that publishes nothing."""
    stub = tmp_path / "publish.yml"
    stub.write_text("jobs: [\n")
    with pytest.raises(decoded.UndecodableError) as refused:
        publish_stub.publish_calls(stub)
    assert refused.value.subject == str(stub)
