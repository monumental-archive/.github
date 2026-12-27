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


REMOTE = "monumental-archive/.github/.github/workflows/publish.yml@" + "a" * 40


def workflow(tmp_path: Path, text: str) -> Path:
    """Write a workflow to read.

    Returns:
        Its path.

    """
    path = tmp_path / "publish.yml"
    path.write_text(text)
    return path


@pytest.mark.parametrize(
    "uses",
    [
        REMOTE,
        "./.github/workflows/publish.yml",
    ],
)
def test_a_call_gives_its_inputs_as_yaml_holds_them(tmp_path: Path, uses: str) -> None:
    """A number, a list and a string arrive as what they are."""
    stub = workflow(
        tmp_path,
        f"jobs:\n  publish:\n    uses: {uses}\n    with:\n"
        "      classes: >-\n        a,b\n      pg-majors: 18\n      extra: [c]\n",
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
    stub = workflow(
        tmp_path, f"jobs:\n  publish:\n    {job}\n    with:\n      classes: a\n"
    )
    assert publish_stub.publish_calls(stub) == []


@pytest.mark.parametrize("given", ["", "    with:\n", "    with: [a]\n"])
def test_a_call_with_no_mapping_of_inputs_has_none(tmp_path: Path, given: str) -> None:
    """The call is still one: it takes every default."""
    stub = workflow(
        tmp_path,
        f"jobs:\n  publish:\n    uses: ./.github/workflows/publish.yml\n{given}",
    )
    assert publish_stub.publish_calls(stub) == [{}]


def test_a_publish_call_after_another_job_is_read(tmp_path: Path) -> None:
    """Every job is read: one that calls something else ends nothing."""
    text = (
        "jobs:\n"
        "  lint:\n"
        "    runs-on: ubuntu-latest\n"
        "  build:\n"
        "    uses: ./.github/workflows/build.yml\n"
        "  publish:\n"
        f"    uses: '{REMOTE}'\n"
        "    with:\n"
        "      classes: rust-binary\n"
    )
    calls = publish_stub.publish_calls(workflow(tmp_path, text))
    assert calls == [{"classes": "rust-binary"}]


@pytest.mark.parametrize(
    "after",
    [
        pytest.param("    classes: rust-binary\n    secrets: inherit\n", id="two"),
        pytest.param("    secrets: inherit\n", id="the last"),
    ],
)
def test_an_empty_with_takes_none_of_its_siblings_keys(
    after: str, tmp_path: Path
) -> None:
    """A key's body ends at its next sibling, whatever follows."""
    text = (
        "jobs:\n"
        "  publish:\n"
        "    uses: ./.github/workflows/publish.yml\n"
        "    with:\n"
        f"{after}"
    )
    assert publish_stub.publish_calls(workflow(tmp_path, text)) == [{}]


def test_a_call_is_read_whole_inside_its_quotes(tmp_path: Path) -> None:
    """Spaces and quotes are stripped from the call, and nothing else.

    A ref of one letter is still a ref: stripping its letter too would
    leave a call pinned at nothing, which is no call of publish.yml.
    """
    text = (
        "jobs:\n"
        "  publish:\n"
        '    uses: "./.github/workflows/publish.yml@X" # the branch\n'
        "    with:\n"
        "      classes: rust-binary\n"
    )
    calls = publish_stub.publish_calls(workflow(tmp_path, text))
    assert calls == [{"classes": "rust-binary"}]


def test_a_workflow_with_crlf_lines_reads_as_lf(tmp_path: Path) -> None:
    """A workflow written with CRLF line ends is read the same."""
    text = (
        "jobs:\r\n"
        "  publish:\r\n"
        "    uses: ./.github/workflows/publish.yml\r\n"
        "    with:\r\n"
        "      classes: rust-binary\r\n"
    )
    path = tmp_path / "release.yml"
    path.write_bytes(text.encode())
    assert publish_stub.publish_calls(path) == [{"classes": "rust-binary"}]


def test_a_workflow_yq_cannot_parse_is_the_parsers_refusal(tmp_path: Path) -> None:
    """Never read as a workflow that calls nothing, and named."""
    path = workflow(tmp_path, "jobs: [\n")
    with pytest.raises(decoded.UndecodableError) as refused:
        publish_stub.publish_calls(path)
    assert refused.value.subject == str(path)


def test_a_comment_at_the_margin_closes_no_mapping(tmp_path: Path) -> None:
    """A comment is no content, wherever it starts."""
    text = (
        "jobs:\n"
        "# the release\n"
        "  publish:\n"
        "# its call\n"
        "    uses: ./.github/workflows/publish.yml\n"
        "    with:\n"
        "      classes: go-binary\n"
    )
    calls = publish_stub.publish_calls(workflow(tmp_path, text))
    assert calls == [{"classes": "go-binary"}]
