"""cargo_workspace.py's one read of cargo, on any answer (#3652).

The property of `test_cargo_workspace.py`'s fixed rows, over every status
a process can end with and any bytes it prints:

- R: a cargo that failed is refused with its own status, whatever it
  printed; one that did not is read when it printed one JSON object, and
  refused otherwise. No answer reads as a workspace with no crates.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import subprocess

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import cargo_workspace, decoded, pinned
from tests.support.endings import ending
from tests.support.prop_cargo_metadata import WORKSPACES, Workspace
from tests.support.prop_json import JSON

# A status of its own, or the signal that ended it.
STATUS = st.just(0) | st.integers(-15, 255)
WHERE = st.lists(st.text(max_size=8), max_size=3)


def answered(
    status: int, printed: bytes, where: list[str]
) -> tuple[dict[str, object] | None, list[str], list[int]]:
    """Read the workspace from a cargo that ends so.

    Returns:
        What was read, the refusals' words, and their statuses.

    """

    def cargo(argv: list[str], **_: object) -> subprocess.CompletedProcess[bytes]:
        assert argv[-len(where) - 1 :] == ["--locked", *where]
        return subprocess.CompletedProcess(argv, status, printed)

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(subprocess, "run", cargo)
        patched.setattr(pinned, "toolchain", str)
        end = ending(lambda: cargo_workspace.workspace(where))
    return end.returned, end.said, [refusal.status for refusal in end.refusals]


@given(STATUS, WORKSPACES.map(Workspace.document) | JSON, WHERE)
@example(0, [], [])
@example(101, {}, [])
def test_a_document_is_read_from_a_cargo_that_ended_well(
    status: int, document: object, where: list[str]
) -> None:
    """An object is the answer; any other value, and any failure, is refused."""
    got = answered(status, json.dumps(document).encode(), where)
    if status != 0:
        spelled = " ".join([
            "cargo metadata --no-deps --format-version 1 --locked",
            *where,
        ])
        assert got == (None, [f"{spelled} exited {status}"], [status])
    elif isinstance(document, dict):
        assert got == (document, [], [])
    else:
        assert got == (None, ["cargo metadata is not a JSON object"], [1])


@given(st.binary() | st.text().map(str.encode))
@example(b'{"a": 1, "a": 2}')
def test_bytes_that_are_no_document_are_refused(printed: bytes) -> None:
    """What the belt's reader refuses, or reads as no object, is never read."""
    document = ending(lambda: decoded.load_json(printed))
    returned, said, statuses = answered(0, printed, [])
    if document.said:
        want = (None, ["cargo metadata did not give JSON"], [1])
        assert (returned, said, statuses) == want
    elif isinstance(document.returned, dict):
        assert (returned, said) == (document.returned, [])
    else:
        want = (None, ["cargo metadata is not a JSON object"], [1])
        assert (returned, said, statuses) == want
