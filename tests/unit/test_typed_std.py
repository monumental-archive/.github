"""typed_std.py's readers, row by row (#1676, #2706).

`group`: a matched group, an optional group that did not take part, a
named group and group 0. `required` (#2431): a guaranteed group's text,
and an optional group that did not take part, refused by name.
`stdin_bytes`: a descriptor's bytes as given, the descriptor left
open, a text stream's text encoded, and a process started with none.
"""

import io
import os
import re
from typing import TYPE_CHECKING

import pytest

from belt import findings, typed_std

if TYPE_CHECKING:
    from pathlib import Path

VERSION = re.compile(r"v(?P<major>\d+)\.(\d+)(-(?P<pre>\w+))?")


class Group:
    """The group's text by its span, or None, never Any."""

    def __init__(self) -> None:
        """Match one version with no pre-release part."""
        found = VERSION.fullmatch("v1.70")
        if found is None:
            pytest.fail("the row's pattern did not match its text")
        self.match = found


@pytest.fixture
def group_state() -> Group:
    """Give each row its own Group.

    Returns:
        The row's Group.

    """
    return Group()


def test_a_matched_group(group_state: Group) -> None:
    """A numbered group that took part: its text."""
    assert typed_std.group(group_state.match, 2) == "70"


def test_an_unmatched_optional_group(group_state: Group) -> None:
    """An optional group that did not take part: None."""
    assert typed_std.group(group_state.match, 3) is None
    assert typed_std.group(group_state.match, "pre") is None


def test_a_named_group(group_state: Group) -> None:
    """A group by its name."""
    assert typed_std.group(group_state.match, "major") == "1"


def test_group_zero(group_state: Group) -> None:
    """The whole match, by default and by number."""
    assert typed_std.group(group_state.match) == "v1.70"
    assert typed_std.group(group_state.match, 0) == "v1.70"


@pytest.mark.usefixtures("group_state")
def test_an_empty_group_is_text() -> None:
    """A group that took part and matched nothing is "", not None."""
    found = re.match(r"(a*)b", "b")
    if found is None:
        pytest.fail("the row's pattern did not match its text")
    group = typed_std.group(found, 1)
    assert group is not None
    assert not group


def test_a_required_group(group_state: Group) -> None:
    """A group the pattern guarantees: its text, by number or name."""
    assert typed_std.required(group_state.match, 2) == "70"
    assert typed_std.required(group_state.match, "major") == "1"
    assert typed_std.required(group_state.match) == "v1.70"


def test_a_required_group_absent(group_state: Group) -> None:
    """An optional group read as required: refused, naming the group."""
    with pytest.raises(typed_std.AbsentGroupError) as caught:
        typed_std.required(group_state.match, "pre")
    assert str(caught.value) == (
        f"group 'pre' of {VERSION.pattern!r} did not take part:"
        " the pattern does not guarantee it"
    )


# All of standard input, or the one refusal.
def test_absent_in_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """No standard input (sys.stdin is None): the belt's refusal, by name."""
    monkeypatch.setattr("sys.stdin", None)
    with pytest.raises(findings.RefusedError) as caught:
        typed_std.stdin_bytes()
    assert str(caught.value) == "no standard input: the process was started without one"


# All of standard input as bytes: a real descriptor's, or a text stream's.
def test_the_descriptor_s_bytes_as_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bytes that are not UTF-8 come back as given; stdin stays open."""
    given = tmp_path / "stdin"
    given.write_bytes(b"\xff\0a b\n")
    with given.open("rb") as raw, io.TextIOWrapper(raw) as stream:
        monkeypatch.setattr("sys.stdin", stream)
        read = typed_std.stdin_bytes()
        size = os.fstat(stream.fileno()).st_size
    assert (read, size) == (b"\xff\0a b\n", 6)


def test_a_text_stream_is_its_text_encoded(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stream that carries text only (io.StringIO): its text, as UTF-8."""
    monkeypatch.setattr("sys.stdin", io.StringIO("é\0x"))
    assert typed_std.stdin_bytes() == "é\0x".encode()
