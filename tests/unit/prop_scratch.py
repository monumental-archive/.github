"""scratch.py, on any exclude file a clone has and any file kept (#3681, #3858).

- Kept (K): every byte the clone's own exclude file holds stays, before the
  belt's line, and the line is in the file once, a line of its own.
- Standing (S): after each of any calls in a row, the folder holds every file
  named so far with the bytes last asked for, in the file first made, and
  nothing else.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import tempfile
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import scratch
from tests.support.answering import Answer, answering

# A line of a person's: any bytes, the belt's rule and what is near it. A
# carriage return alone ends no line, to git or to the belt.
OWN = st.binary(max_size=8).map(lambda line: line.replace(b"\n", b""))
LINE = OWN | st.sampled_from([
    scratch.RULE,
    b"!" + scratch.RULE,
    b"# " + scratch.RULE,
    scratch.RULE + b" ",
    b"*.log\r" + scratch.RULE,
])
RULES = st.builds(
    lambda lines, end, last: b"".join(line + end for line in lines) + last,
    st.lists(LINE, max_size=4),
    st.sampled_from([b"\n", b"\r\n"]),
    LINE,
)


@given(st.none() | RULES)
@example(b"*.log")
@example(b"\xff\n")
def test_the_clones_rules_are_kept_and_the_line_is_there_once(
    held: bytes | None,
) -> None:
    """K, where there is no file too, and however often a task runs."""
    exclude = Path("info", "exclude")
    with (
        tempfile.TemporaryDirectory() as made,
        contextlib.chdir(made),
        answering(lambda _: Answer(out=f"{exclude}\n".encode())),
    ):
        if held is not None:
            exclude.parent.mkdir()
            exclude.write_bytes(held)
        scratch.kept("a", b"")
        after = exclude.read_bytes()
        scratch.kept("a", b"")
        assert exclude.read_bytes() == after
    own = held or b""
    lines = own.replace(b"\r\n", b"\n").split(b"\n")
    if scratch.RULE in lines:
        assert after == own
    else:
        ended = not own or own.endswith(b"\n")
        assert after == own + (b"" if ended else b"\n") + scratch.RULE + b"\n"


# A file's name. `.` and `..` name folders, and no name here differs from
# another by its case or by how a letter is encoded, which a Mac's file
# system takes for one name.
NAMES = st.text("ab.- *!#é", min_size=1, max_size=8).filter(
    lambda name: name not in {".", ".."}
)


@given(st.lists(st.tuples(NAMES, st.binary()), min_size=1, max_size=6))
@example([("a", b"long"), ("a", b""), ("a", b"")])
def test_a_file_stands_with_the_bytes_last_asked_for(
    calls: list[tuple[str, bytes]],
) -> None:
    """S, whatever the names and the bytes."""
    wanted: dict[str, bytes] = {}
    inodes: dict[str, int] = {}
    with (
        tempfile.TemporaryDirectory() as made,
        contextlib.chdir(made),
        answering(lambda _: Answer(out=b"info/exclude\n")),
    ):
        folder = Path.cwd() / ".belt"
        for name, text in calls:
            wanted[name] = text
            path = scratch.kept(name, text)
            assert path == folder / name
            assert path.stat().st_ino == inodes.setdefault(name, path.stat().st_ino)
            assert {file.name: file.read_bytes() for file in folder.iterdir()} == wanted
        assert sorted(entry.name for entry in Path().iterdir()) == [".belt", "info"]
