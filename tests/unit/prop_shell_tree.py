"""shell_tree.py, on scripts and syntax trees nobody wrote (#3681).

- Read (R): each command, name exported and comment of a script is read as
  it was written, on its own line, and a comment is alone where nothing but
  space stands in front of it.
- Refusal (F): any bytes, whatever the script is named, are read or refused
  by that name; and so is any tree, whatever shfmt printed and however it
  ended.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import re
from typing import NamedTuple

from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, shell_tree
from belt.shell_tree import Command, Comment, Word
from tests.support.answering import Answer, answering
from tests.support.prop_json import JSON

# What a line of a script can hold: shfmt drops a NUL, and a carriage return
# before a newline is of the line's end.
TEXT = st.text(st.characters(codec="utf-8", exclude_characters="\0\r\n'"), max_size=6)
NAME = st.from_regex(r"x[a-z0-9_]{0,4}", fullmatch=True)


# A declaration that exports, and one that does not.
DECLARES = ("export", "readonly")


class Line(NamedTuple):
    """One line of a script: a command or none, and a comment or none."""

    indent: str
    assigned: list[str]
    words: list[str]  # of the command, a declaration and its names included
    comment: str | None

    def written(self) -> str:
        """Write the line, each word but a program's or a declared name in quotes.

        Returns:
            The line, without its end.

        """
        code = [f"{name}=1" for name in self.assigned]
        code += [
            word if at == 0 or self.words[0] in DECLARES else f"'{word}'"
            for at, word in enumerate(self.words)
        ]
        said = [] if self.comment is None else [f"#{self.comment}"]
        return self.indent + " ".join([*code, *said])


LINE = st.builds(
    Line,
    st.text(alphabet=" \t", max_size=3),
    st.lists(NAME, max_size=2),
    st.lists(NAME, max_size=1).flatmap(
        lambda program: st.lists(TEXT, max_size=3).map(
            lambda words: [*program, *words] if program else []
        )
    ),
    st.none() | TEXT,
) | st.builds(
    Line,
    st.just(""),
    st.just([]),
    st.builds(
        lambda declares, names: [declares, *names],
        st.sampled_from(DECLARES),
        st.lists(NAME | NAME.map("'{}'".format), max_size=3),
    ),
    st.none() | TEXT,
)


@given(st.lists(LINE, max_size=6))
@example([Line(" " * 20000, [], [], " c")])
def test_a_script_is_read_as_it_was_written(lines: list[Line]) -> None:
    """R."""
    text = "".join(f"{line.written()}\n" for line in lines)
    commands: list[Command] = []
    exports: list[str] = []
    comments: dict[int, Comment] = {}
    for at, line in enumerate(lines, 1):
        if line.words[:1] == ["export"]:
            exports += [word.strip("'") for word in line.words[1:]]
        elif line.words[:1] == ["readonly"]:
            pass
        elif line.assigned or line.words:
            words = [Word(at, word) for word in line.words]
            commands.append(Command(at, line.assigned, words))
        if line.comment is not None:
            alone = not (line.assigned or line.words)
            comments[at] = Comment(line.comment, alone=alone)
    want = shell_tree.Script(commands, exports, comments)
    assert shell_tree.read(text.encode(), "x") == want


# A path as git gives it: a byte that is not UTF-8 is a lone surrogate.
FILE = st.binary(min_size=1, max_size=8).map(
    lambda name: name.replace(b"\0", b"x").decode(errors="surrogateescape")
)
SHELL = st.lists(
    st.sampled_from([*"ab $=#'\"`\\\n\r\t;&|(){}<>!", "$(", "${", "export ", "if "])
).map(lambda parts: "".join(parts).encode())


def reading(source: bytes, name: str) -> shell_tree.Script | findings.RefusedError:
    """Read a script, or keep its refusal.

    Returns:
        What the reading ends in.

    """
    try:
        return shell_tree.read(source, name)
    except findings.RefusedError as refused:
        return refused


@given(SHELL | st.binary(max_size=30), FILE)
@example(b"if", "a\udcff")
@example(b"\x80", "1")
@example(b"$(" * 300 + b"x" + b")" * 300, "x")
def test_any_bytes_are_read_or_refused_by_name(source: bytes, name: str) -> None:
    """F."""
    got = reading(source, name)
    if isinstance(got, findings.RefusedError):
        assert got.subject == name
        # shfmt's words start at the line and column, its `<name>:` taken off.
        if isinstance(got, shell_tree.UnparsedError):
            assert re.match(r"\d+:\d+: ", str(got))
        return
    said = {c.line for c in got.commands} | got.comments.keys()
    assert said <= set(range(1, source.count(b"\n") + 2))


TYPES = st.sampled_from(["CallExpr", "DeclClause", "Lit", "DblQuoted", "ParamExp"])
PLACE = st.fixed_dictionaries({
    "Line": st.integers(-1, 9) | JSON,
    "Offset": st.integers(-9, 99) | JSON,
})


def node(inner: st.SearchStrategy[object]) -> st.SearchStrategy[object]:
    """Draw a node near the shapes shfmt prints, one level deeper.

    Returns:
        The strategy.

    """
    several = st.lists(inner, max_size=3) | inner
    held: st.SearchStrategy[object] = st.fixed_dictionaries(
        {},
        optional={
            "Args": several,
            "Assigns": several,
            "Hash": PLACE | inner,
            "Name": inner,
            "Parts": several,
            "Pos": PLACE | inner,
            "Text": st.text() | inner,
            "Type": TYPES | inner,
            "Value": st.text() | inner,
            "Variant": st.just({"Value": "export"}) | inner,
        },
    )
    return held | several


TREE: st.SearchStrategy[object] = st.recursive(JSON, node, max_leaves=12)


@given(
    st.binary(max_size=20),
    TREE.map(lambda tree: json.dumps(tree).encode()) | st.binary(max_size=20),
    st.sampled_from([0, 1]) | st.integers(-64, 255),
    st.binary(max_size=12),
    FILE,
)
@example(b"", b'{"Type": "CallExpr", "Args": [{"Type": []}]}', 0, b"", "x")
@example(b"", b'{"Hash": {"Line": 0, "Offset": 0}}', 0, b"", "x")
def test_any_tree_is_read_or_refused_by_name(
    source: bytes, printed: bytes, status: int, words: bytes, name: str
) -> None:
    """F, where shfmt is not the one that is pinned."""
    with answering(lambda _: Answer(status, printed, words)) as tools:
        got = reading(source, name)
    if isinstance(got, findings.RefusedError):
        assert got.subject == name
    assert isinstance(got, shell_tree.UnparsedError) is (status != 0)
    assert [call.stdin for call in tools.calls] == [source]
