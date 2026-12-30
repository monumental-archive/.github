"""Table tests for `belt/shell_tree.py`: what a script runs, exports and says.

The first rows read a recorded task file, with the belt's own shfmt; the
last hand the reader a tree out of shape, which no shfmt prints, and each
is refused by what is wrong in it.
"""

import json
from pathlib import Path

import pytest

from belt import decoded, shell_tree
from belt.shell_tree import Command, Comment, Word

# The task file of run 52401400231, recorded (tests/testdata/SOURCE.md).
SHAPES = Path(__file__).resolve().parents[1] / "testdata" / "task-shell" / "shapes.txt"


@pytest.fixture
def shapes() -> shell_tree.Script:
    """Read the recorded task file.

    Returns:
        Its Script.

    """
    return shell_tree.read(SHAPES.read_bytes(), "mise-tasks/probe")


def test_every_mise_run_of_the_recorded_file_is_a_command(
    shapes: shell_tree.Script,
) -> None:
    """Quoted, plain, in backticks, in a function, continued, in a pipeline."""
    mise = [
        (c.line, c.assigned, [w.text for w in c.words[1:3]])
        for c in shapes.commands
        if c.words and c.words[0].text == "mise"
    ]
    assert mise == [
        (5, ["A"], ["run", "belt"]),
        (6, [], ["run", "two"]),
        (7, [], ["run", "three"]),
        (11, ["C"], ["run", "four"]),
        (16, ["D"], ["run", "five"]),
        (19, [], ["run", "six"]),
    ]


def test_what_only_says_mise_run_is_no_command(shapes: shell_tree.Script) -> None:
    """A string is a word of `echo`'s; a here-document and a comment are none."""
    rest = [
        [w.text for w in c.words]
        for c in shapes.commands
        if c.words and c.words[0].text != "mise"
    ]
    assert rest == [
        ["set", "-euo", "pipefail"],
        ["echo", "mise run is only text here"],
        ["echo", "and mise run here"],
        ["cat"],
        ["grep", "-q", "x"],
        [":"],
    ]


def test_the_recorded_files_exports_and_comments(shapes: shell_tree.Script) -> None:
    """The one `export`, and every comment by its line."""
    assert shapes.exports == ["B"]
    assert shapes.comments == {
        1: Comment("!/usr/bin/env bash", alone=True),
        2: Comment('MISE env={ PROBE = "task" }', alone=True),
        4: Comment(" a comment that says mise run inner", alone=True),
        17: Comment(" belt: nested-run excused", alone=False),
    }


@pytest.mark.parametrize(
    ("source", "command"),
    [
        pytest.param("A=1 B= x", Command(1, ["A", "B"], [Word(1, "x")]), id="assigned"),
        pytest.param("A=1", Command(1, ["A"], []), id="an assignment alone"),
        pytest.param(
            "A=1 \\\n x \\\n  y",
            Command(1, ["A"], [Word(2, "x"), Word(3, "y")]),
            id="continued",
        ),
        pytest.param(
            "x a'b c'\"d e\"",
            Command(1, [], [Word(1, "x"), Word(1, "ab cd e")]),
            id="quotes in a word",
        ),
        pytest.param(
            "x '' \"\"",
            Command(1, [], [Word(1, "x"), Word(1, ""), Word(1, "")]),
            id="empty words",
        ),
        pytest.param(
            'x a${b}c "d$((1))e"',
            Command(1, [], [Word(1, "x"), Word(1, "a$c"), Word(1, "d$e")]),
            id="expansions",
        ),
    ],
)
def test_a_command_is_read_whole(source: str, command: Command) -> None:
    """Where it starts, what is assigned in front, and each word unquoted."""
    assert shell_tree.read(source.encode(), "x").commands == [command]


def test_a_here_documents_substitution_is_run() -> None:
    """Bash expands a here-document whose delimiter is not quoted."""
    script = shell_tree.read(b"cat << E\na $(b) c\nE\n", "x")
    assert [c.words for c in script.commands] == [[Word(1, "cat")], [Word(2, "b")]]


@pytest.mark.parametrize(
    ("source", "exports"),
    [
        pytest.param("export A B=1\nexport C", ["A", "B", "C"], id="each, in order"),
        pytest.param("export", [], id="none given"),
        pytest.param("export 'A=1=2' \"B\"", ["A", "B"], id="in quotes"),
        pytest.param("export -n A", ["-n", "A"], id="an option"),
        pytest.param("export A${b}=1", ["A$"], id="a built name"),
        pytest.param("local A=1\ndeclare B\nreadonly C", [], id="not exported"),
    ],
)
def test_what_export_is_given_is_read(source: str, exports: list[str]) -> None:
    """Each word of an `export`, up to its `=`, and no other declaration's."""
    assert shell_tree.read(source.encode(), "x").exports == exports


def test_a_comment_after_code_is_not_alone() -> None:
    """An indented comment is; a `#` that opens the line in a string is not one."""
    script = shell_tree.read(b"  # a\nx # b\nx '\n#' # c\n#\n", "x")
    assert script.comments == {
        1: Comment(" a", alone=True),
        2: Comment(" b", alone=False),
        4: Comment(" c", alone=False),
        5: Comment("", alone=True),
    }


def test_a_carriage_return_ends_no_line() -> None:
    """Lines are counted as shfmt counts them, by the newline alone."""
    script = shell_tree.read(b"x '\r\r'\nx # b\n", "x")
    assert script.comments == {2: Comment(" b", alone=False)}


def test_a_comment_past_the_columns_shfmt_counts_is_placed() -> None:
    """Shfmt gives column 0 past 16383: what stands in front is read all the same."""
    far = b" " * 20000
    script = shell_tree.read(far + b"# a\nx" + far + b"# b\n", "x")
    assert script.comments == {
        1: Comment(" a", alone=True),
        2: Comment(" b", alone=False),
    }


def test_a_line_past_those_shfmt_counts_is_refused() -> None:
    """Shfmt gives line 0 past 262143, which would name another line."""
    with pytest.raises(decoded.UndecodableError) as refused:
        shell_tree.read(b"\n" * 262143 + b"x\n", "a/b")
    assert (refused.value.subject, str(refused.value)) == (
        "a/b",
        "a command is on no line shfmt counts",
    )


def test_a_script_nested_too_deep_is_refused_by_its_name() -> None:
    """The bound is the JSON reader's, and the file is said."""
    with pytest.raises(decoded.UndecodableError) as refused:
        shell_tree.read(b"$(" * 200 + b"x" + b")" * 200, "a/b")
    assert (refused.value.subject, str(refused.value)) == (
        "a/b",
        f"nested deeper than {decoded.MAX_DEPTH} levels",
    )


def test_the_name_picks_the_dialect() -> None:
    """A `.bats` file is read as bats, which bash does not parse."""
    source = b'@test "x" {\n  # y\n  true\n}\n'
    assert shell_tree.read(source, "x.bats").comments == {2: Comment(" y", alone=True)}
    with pytest.raises(shell_tree.UnparsedError):
        shell_tree.read(source, "x.sh")


def test_an_editorconfig_has_no_say(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tree's `shell_variant` picks no dialect: bash is read as bash."""
    (tmp_path / ".editorconfig").write_text("root=true\n[*]\nshell_variant = posix\n")
    monkeypatch.chdir(tmp_path)
    [command] = shell_tree.read(b"x=(1)\n", "x").commands
    assert command == Command(1, ["x"], [])
    assert shell_tree.read(b'@test "x" {\n  true\n}\n', "x.bats").commands


def test_a_script_shfmt_cannot_parse_is_refused_in_its_words() -> None:
    """The file is the subject, so the words do not repeat it."""
    with pytest.raises(shell_tree.UnparsedError) as refused:
        shell_tree.read(b"true\nif\n", "a/b")
    assert (refused.value.subject, str(refused.value)) == (
        "a/b",
        "2:1: `if` must be followed by a statement list",
    )


def test_a_name_that_is_not_utf8_is_not_repeated() -> None:
    """Shfmt prints the name's own bytes, and the words after it are its finding."""
    with pytest.raises(shell_tree.UnparsedError) as refused:
        shell_tree.read(b"if\n", "a\udcff")
    assert (refused.value.subject, str(refused.value)) == (
        "a\udcff",
        "1:1: `if` must be followed by a statement list",
    )


AT = {"Line": 1, "Offset": 0}
CALL = {"Type": "CallExpr", "Pos": AT}
OUT_OF_SHAPE = [
    ({"Hash": None, "Text": "x"}, "a comment's Hash is not an object"),
    ({"Hash": {"Line": "1"}, "Text": "x"}, "a comment's Line is not an integer"),
    ({"Hash": {"Line": 1}, "Text": "x"}, "a comment's Offset is not an integer"),
    ({"Hash": {"Line": 0, "Offset": 0}}, "a comment is on no line shfmt counts"),
    ({"Hash": AT, "Text": 1}, "a comment's Text is not a string"),
    ({"Type": "CallExpr"}, "a command's Pos is not an object"),
    (CALL | {"Assigns": 1}, "a command's Assigns is not a list"),
    (CALL | {"Args": 1}, "a command's Args is not a list"),
    (CALL | {"Assigns": [1]}, "an assignment is not an object"),
    (CALL | {"Assigns": [{"Name": 1}]}, "an assignment's Name is not an object"),
    (CALL | {"Assigns": [{"Name": {}}]}, "a name's Value is not a string"),
    (CALL | {"Args": [1]}, "a word is not an object"),
    (CALL | {"Args": [{"Pos": 1}]}, "a word's Pos is not an object"),
    (CALL | {"Args": [{"Pos": AT, "Parts": 1}]}, "a word's Parts is not a list"),
    (CALL | {"Args": [{"Pos": AT, "Parts": [1]}]}, "a word is not an object"),
    (CALL | {"Args": [{"Pos": AT, "Parts": [{}]}]}, "a word's Type is not a string"),
    (
        CALL | {"Args": [{"Pos": AT, "Parts": [{"Type": []}]}]},
        "a word's Type is not a string",
    ),
    (
        CALL | {"Args": [{"Pos": AT, "Parts": [{"Type": "Lit", "Value": 1}]}]},
        "a word's Value is not a string",
    ),
    ({"Type": "DeclClause"}, "a declaration's Variant is not an object"),
    (
        {"Type": "DeclClause", "Variant": {"Value": "export"}, "Args": 1},
        "a declaration's Args is not a list",
    ),
]


@pytest.mark.parametrize(("node", "message"), OUT_OF_SHAPE)
def test_a_node_out_of_shape_is_refused_by_name(
    node: dict[str, object],
    message: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tree shfmt printed with a node out of shape is never passed over."""
    stub = tmp_path / "shfmt"
    tree = json.dumps({"Type": "File", "Last": [node]})
    stub.write_text(f"#!/bin/sh\ncat > /dev/null\nprintf '%s' '{tree}'\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    with pytest.raises(decoded.UndecodableError) as caught:
        shell_tree.read(b"# x\n", "x.sh")
    assert (str(caught.value), caught.value.subject) == (message, "x.sh")
