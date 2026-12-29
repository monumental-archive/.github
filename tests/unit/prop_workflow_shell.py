"""workflow_shell.py's debt line, on lines nobody wrote (#1555).

- Refusal (R): `parse_entry` reads any debt line into an entry or a
  sentence; none raises.
- R (#3653): `read_debt` reads any file's lines into entries and findings,
  one for each line that is neither blank nor a comment, in the file's own
  numbering; the second entry for a step is a finding.
- V (#3653): over a drawn repository, whose files yq reads, the lint is green
  exactly when each block over the ceiling is named once in its file and
  listed at its own number, and each entry names such a block.
- Round trip (T): an entry written as the file spells it reads back as
  written, and one at or under the ceiling is refused.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import re
import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, shell_ceiling, workflow_shell
from tests.support import trees
from tests.support.ended import ended
from tests.support.prop_workflows import NAME


# A debt line is an entry or a sentence, never a traceback.
@given(
    st.one_of(
        st.text(max_size=40),
        st.lists(st.text(max_size=10), min_size=4, max_size=4).map("\t".join),
    )
)
@example("ci.yml\tbuild\t²\t# #1")
@example("ci.yml\tbuild\t" + "9" * 5000 + "\t# #1")
def test_any_line_is_read(raw: str) -> None:
    """An Entry over the ceiling, or a message."""
    got = workflow_shell.parse_entry(raw, 1)
    if isinstance(got, str):
        assert got
    else:
        assert got.lines > shell_ceiling.CEILING


@given(
    st.from_regex(r"\.github/workflows/[a-z]{1,6}\.yml", fullmatch=True),
    NAME.filter(bool),
    st.integers(1, 200),
    st.integers(1, 9999),
)
def test_an_entry_reads_back(file: str, step: str, count: int, issue: int) -> None:
    """Written as the file spells it, read back as written."""
    note = f"# #{issue}"
    got = workflow_shell.parse_entry(f"{file}\t{step}\t{count}\t{note}", 1)
    if count <= shell_ceiling.CEILING:
        assert isinstance(got, str)
    else:
        assert got == workflow_shell.Entry(file, step, count, 1)


TASK = "lint:workflow-shell"
# A debt file's line: an entry, one that is wrong, a comment, a blank.
LINE = st.one_of(
    st.builds(
        "{}\t{}\t{}\t{}".format,
        st.sampled_from(["a.yml", "b.yml"]),
        st.sampled_from(["Build", "a b", "é"]),
        st.sampled_from([15, 16, 40, "x", "9" * 5000]),
        st.sampled_from(["# #1", "# #1", "# later", "soon #1"]),
    ),
    st.sampled_from(["", "  ", "# a note", "a.yml\tBuild\t16", "\t\t\t"]),
    st.text(max_size=6),
)


def decoded_text(content: bytes) -> str | None:
    """Read bytes as a text file's.

    Returns:
        The text, each line's end a newline; None where it is not UTF-8.

    """
    try:
        text = content.decode()
    except UnicodeDecodeError:
        return None
    return text.replace("\r\n", "\n").replace("\r", "\n")


def ends_at_newlines(content: bytes) -> bool:
    """Say whether no character but a newline ends a line, as Python reads one.

    What a U+2028 in a step's name does is #3566's, which gives every such
    reader git's rule.

    Returns:
        True where the file has as many lines as newlines, and one.

    """
    text = decoded_text(content) or ""
    return len(f"{text}.".splitlines()) == text.count("\n") + 1


@given(
    st.one_of(
        st.none(),
        st
        .lists(LINE, max_size=5)
        .map(lambda lines: "\n".join(lines).encode())
        .filter(ends_at_newlines),
        st.binary(max_size=8).filter(ends_at_newlines),
    )
)
@example(b"a.yml\tBuild\t16\t# #1\nbad")
def test_any_debt_file_is_read(content: bytes | None) -> None:
    """Each line an entry or a finding by its number, or the file refused."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "debt.txt"
        if content is not None:
            path.write_bytes(content)
        text = decoded_text(content or b"")
        if text is None:
            with pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: "):
                workflow_shell.read_debt(path)
            return
        entries, errors = workflow_shell.read_debt(path)
    numbered = enumerate(text.split("\n"), start=1)
    stated = {n: raw for n, raw in numbered if raw.strip() and raw[0] != "#"}
    said = [int(line.removeprefix(f"{path}:").partition(":")[0]) for line in errors]
    assert sorted([*(entry.lineno for entry in entries), *said]) == list(stated)
    for entry in entries:
        file, step, count, note = stated[entry.lineno].split("\t")
        assert re.match(r"#.*#\d", note)
        assert (entry.file, entry.step, entry.lines) == (file, step, int(count))
    keys = [(entry.file, entry.step) for entry in entries]
    assert len(set(keys)) == len(keys)


class Block(NamedTuple):
    """A step's `run:` block as drawn: its name, and its lines that count."""

    name: str | None
    lines: int


BLOCK = st.builds(
    Block,
    st.one_of(st.none(), st.sampled_from(["Build", "Test"])),
    st.sampled_from([1, 15, 16, 17]),
)
FILES = st.sampled_from([
    ".github/workflows/a.yml",
    "tools/action.yaml",
    "workflow-templates/b.yml",
    "docs/not-one.yml",
])
OWED = st.dictionaries(
    st.tuples(FILES, st.sampled_from(["Build", "Test"])),
    st.integers(16, 17),
    max_size=2,
)


def written(blocks: list[Block]) -> str:
    """Write a file of steps, each a block of commands, a comment and a blank.

    Returns:
        The file's text.

    """
    lines = ["runs:", "  using: composite", "  steps:"]
    for block in blocks:
        named = [f"name: {block.name}"] if block.name is not None else []
        keys = [*named, "shell: bash", "run: |"]
        lines += [f"    {'  ' if at else '- '}{key}" for at, key in enumerate(keys)]
        lines += ["        # a comment", "", *["        echo x"] * block.lines]
    return "\n".join(lines) + "\n"


@given(
    st.dictionaries(FILES, st.lists(BLOCK, min_size=1, max_size=3), max_size=2),
    OWED,
    st.sampled_from([None, None, None, "tools/action.yaml"]),
)
@example({"tools/action.yaml": [Block("Build", 16)]}, {}, None)
@example(
    {"tools/action.yaml": [Block("Build", 16)]},
    {("tools/action.yaml", "Build"): 16},
    None,
)
def test_a_block_is_held_to_its_entry(
    files: dict[str, list[Block]], debt: dict[tuple[str, str], int], broken: str | None
) -> None:
    """Green when every block over the ceiling is listed, and nothing else is."""
    texts = {name: written(blocks) for name, blocks in files.items()}
    if broken in texts:
        texts[broken] = "a: [\n"
    texts[str(workflow_shell.DEBT)] = "".join(
        f"{name}\t{step}\t{count}\t# #1\n" for (name, step), count in debt.items()
    )
    with trees.standing(texts):
        got = ended(TASK, lambda: workflow_shell.main([]))
    read = {name: blocks for name, blocks in files.items() if name[:4] != "docs"}
    if not read:
        why = "no workflows, actions or templates"
        assert got == (0, f"{TASK}: {why}, skipped\n", "")
        return
    unread = {broken} & set(read)
    owed = {key: count for key, count in debt.items() if key[0] not in unread}
    over = [
        ((name, block.name), block.lines)
        for name, blocks in read.items()
        for block in blocks
        if name not in unread and block.lines > shell_ceiling.CEILING
    ]
    every = [(name, block.name) for name, blocks in read.items() for block in blocks]
    held = all(
        owed.get((name, step or "")) == count and every.count((name, step)) == 1
        for (name, step), count in over
    )
    listed = {key for key, _ in over}
    clean = held and not unread and set(owed) <= listed
    assert (got.status, bool(got.out)) == ((0, True) if clean else (1, False)), got
