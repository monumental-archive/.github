r"""bash_portability.py's readers, on scripts nobody wrote down.

The properties of `test_bash_portability.py`'s fixed rows (#3658):

- Invariance (V): `expand` writes each escape of bash 5's `printf %b` as
  its character, whatever stands beside it, ends the text at a `\c`, and
  leaves any other backslash; `detail` is the lines of that text with
  something on them, up to a NUL.
- Round trip (T): `read` gives back any bytes a file holds; a path that
  is no file is a refusal naming it, ending 2.
- Invariance (V): over scripts and workflows drawn line by line, the
  command names exactly the lines that hold a bash 4 form outside a
  comment, each by its line in the file, and is red for them, and for an
  EXIT trap in a shell file without its guard.
- Refusal (R): a file that is not UTF-8 is refused by name, ending 2.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import bash_portability as bp
from belt import findings
from tests.support import trees
from tests.support.ended import ended

TASK = "lint:bash-portability"
WORKFLOW = ".github/workflows/w.yml"
# Text with no backslash in it.
PLAIN = st.text(st.characters(exclude_characters="\\", codec="utf-8"), max_size=5)
Piece = tuple[str, str]


def octal(value: int) -> Piece:
    r"""Spell a byte `\0ddd`.

    Returns:
        The escape, and what it says.

    """
    return f"\\0{value:03o}", bp.byte(value)


def hexed(value: int) -> Piece:
    r"""Spell a byte `\xhh`.

    Returns:
        The escape, and what it says.

    """
    return f"\\x{value:02x}", bp.byte(value)


def short(value: int) -> Piece:
    r"""Spell a character `\uhhhh`.

    Returns:
        The escape, and what it says.

    """
    return f"\\u{value:04X}", chr(value)


def long(value: int) -> Piece:
    r"""Spell a number `\Uhhhhhhhh`: a character, or past the last of them.

    Returns:
        The escape, and what it says: itself, where it is no character.

    """
    spelled = f"\\U{value:08x}"
    return spelled, chr(value) if value < 0x110000 else spelled


# Each a whole escape, so what follows it is never read into it.
PIECE: st.SearchStrategy[Piece] = st.one_of(
    PLAIN.map(lambda text: (text, text)),
    st.sampled_from(sorted(bp.SIMPLE.items())).map(
        lambda pair: (f"\\{pair[0]}", pair[1])
    ),
    st.integers(0, 0o777).map(octal),
    st.integers(0, 0xFF).map(hexed),
    st.integers(0, 0xFFFF).map(short),
    st.one_of(st.integers(0, 0x10FFFF), st.integers(0, 0xFFFFFFFF)).map(long),
    st.sampled_from(["\\q", "\\8", "\\xg", "\\ug", "\\U-", "\\ "]).map(
        lambda text: (text, text)
    ),
    st.sampled_from([("\\7g", "\x07g"), ("\\0-", "\x00-"), ("\\x4g", "\x04g")]),
)


@given(st.lists(PIECE, max_size=8), st.none() | st.lists(PIECE, max_size=3))
@example([("a\nb", "a\nb"), ("\\0-", "\x00-"), ("c", "c")], None)
@example([("\\r", "\r"), ("\\n", "\n")], None)
def test_each_escape_is_what_printf_writes(
    pieces: list[Piece], dropped: list[Piece] | None
) -> None:
    r"""The pieces' own characters, and nothing past a `\c`."""
    text = "".join(piece for piece, _ in pieces)
    if dropped is not None:
        text += "\\c" + "".join(piece for piece, _ in dropped)
    said = "".join(meant for _, meant in pieces)
    assert bp.expand(text) == said
    lines = said.partition("\0")[0].split("\n")
    assert bp.detail(text) == [line for line in lines if line]


@given(st.binary(max_size=60))
@example(b"\xff\r\n\x00")
def test_a_file_reads_as_its_bytes(data: bytes) -> None:
    """Every byte comes back, UTF-8 or not."""
    with trees.standing({"a.sh": data}):
        assert bp.read(Path("a.sh")).encode(errors="surrogateescape") == data


@given(st.sampled_from(["gone.sh", "."]))
def test_a_path_that_is_no_file_is_refused(name: str) -> None:
    """The refusal names it, and ends 2."""
    with (
        trees.standing({}),
        pytest.raises(findings.RefusedError, match="cannot be read") as refused,
    ):
        bp.read(Path(name))
    assert (refused.value.subject, refused.value.status) == (name, 2)


FORMS = (
    "echo ${v,,}",
    "echo ${v^}",
    "echo ${a[0]^^}",
    "declare -A m",
    "typeset -gA m",
    "mapfile -t x",
    "cmd &>> log",
)
PASSED = (
    "echo ok",
    "",
    "echo ${v:-a,b}",
    "declare -a m",
    "my_mapfile x",
    "# mapfile x",
    "  # echo ${v,,}",
)
TRAP = "trap 'rm -f x' EXIT"
LINES = st.lists(st.sampled_from([*FORMS, *PASSED, TRAP]), max_size=6)
# Characters that end a line for Python's own split, and none for git. A
# workflow that holds one is refused before it is read (#3566).
UNENDED = "echo '\f\x85\u2028\r'"
SCRIPT = st.lists(st.sampled_from([*FORMS, *PASSED, TRAP, UNENDED]), max_size=6)


def hits(name: str, first: int, lines: list[str], *, one: bool = False) -> list[str]:
    """Say a file's hits as the finding prints them.

    `first` is the line its first line stands on, and `one` says they all
    stand on it.

    Returns:
        The first with the file's name, the rest by number.

    """
    found = [
        f"  {first if one else first + at}:{line}"
        for at, line in enumerate(lines)
        if line in FORMS
    ]
    return [f"    {name}: {found[0].strip()}", *found[1:]] if found else []


def workflow(lines: list[str], *, literal: bool) -> tuple[bytes, list[str]]:
    """Write a workflow whose one step runs these lines.

    Returns:
        The file, and its hits: a literal block's on their own lines, a
        quoted value's all on the value's.

    """
    head = "jobs:\n  a:\n    steps:\n      - run: "
    if literal:
        body = "".join(f"\n          {line}".rstrip(" ") for line in lines)
        # The indent is stated: a first line indented further would set it.
        return f"{head}|2{body}\n".encode(), hits(WORKFLOW, 5, lines)
    text = json.dumps("\n".join(lines))
    return f"{head}{text}\n".encode(), hits(WORKFLOW, 4, lines, one=True)


@given(
    scripts=st.dictionaries(st.sampled_from(["a.sh", "b.sh"]), SCRIPT, max_size=2),
    steps=st.none() | st.tuples(LINES, st.booleans()),
    broken=st.sampled_from([None, "a.sh", WORKFLOW]),
    gone=st.booleans(),
)
@example(
    scripts={"a.sh": [UNENDED, "mapfile -t x"]}, steps=None, broken=None, gone=False
)
@example(scripts={"a.sh": [TRAP]}, steps=None, broken=None, gone=False)
@example(scripts={}, steps=None, broken=None, gone=True)
@example(
    scripts={},
    steps=(["  # echo ${v,,}", "echo ${v,,}"], True),
    broken=None,
    gone=False,
)
@example(scripts={"a.sh": []}, steps=None, broken="a.sh", gone=False)
@example(scripts={"a.sh": []}, steps=(["mapfile x"], True), broken=WORKFLOW, gone=False)
def test_exactly_the_lines_bash_3_cannot_run(
    *,
    scripts: dict[str, list[str]],
    steps: tuple[list[str], bool] | None,
    broken: str | None,
    gone: bool,
) -> None:
    """Each by its file and line; a file that is not UTF-8 ends 2."""
    files = {
        name: "\n".join(["#!/bin/bash", *lines, ""]).encode()
        for name, lines in sorted(scripts.items())
    }
    expected: list[str] = []
    if steps is not None:
        lines, literal = steps
        files[WORKFLOW], expected = workflow(lines, literal=literal)
    expected += [
        line for name in sorted(scripts) for line in hits(name, 2, scripts[name])
    ]
    if broken in files:
        files[broken] += b"# \xff\n"
    planted = {**files, **dict.fromkeys(["gone.sh"] * gone)}
    with trees.standing(planted, submodules=["sub.sh"]):
        ran = ended(TASK, lambda: bp.main([]))
    said = ran.err.splitlines()
    if broken in files:
        assert (ran.status, len(said)) == (2, 1)
        assert said[0].startswith(f"{TASK}: {broken}: not UTF-8")
    elif not files:
        assert ran == (0, f"{TASK}: nothing to check, skipped\n", "")
    else:
        trapped = any(TRAP in lines for lines in scripts.values())
        assert ran.status == int(bool(expected) or trapped)
        assert [line for line in said if line in expected] == expected
        assert (f"{TASK}: bash 4+ syntax found (macOS ships 3.2):" in said) == bool(
            expected
        )
        assert (f"{len(files)} files clean" in ran.out) == (ran.status == 0)
