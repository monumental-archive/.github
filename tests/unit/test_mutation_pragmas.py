"""Every mutation pragma is the reasoned line form (#1354, #1555, #2177).

`refusal` judges one comment; `main` judges every pragma comment in the
files it is given, and names a file that does not tokenize; one it cannot
read, or that is not UTF-8, is the belt's refusal (belt/decoded.py).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from belt import decoded
from belt import mutation_pragmas as mp
from belt.python_source import Comment

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "audit:mutants"
LINE_ONLY = "only the line form exists; mark each line, with its reason"
NO_REASON = "# pragma: no mutate with no reason — write it after ' -- '"
WHY = "  an exclusion records a mutant the suite cannot kill; say why at the site\n"


@pytest.mark.parametrize(
    ("comment", "word"),
    [
        ("# pragma: no mutate -- the width", "--"),
        ("# pragma: no mutate", ""),
        ("# pragma: no mutate block", "block"),
        ("# pragma: no mutate: start, why", "start"),
        ("# pragma: no mutate end", "end"),
        ("# pragma: no mutate: start, why, and more", "start"),
        ("# pragma: no mutate block -- not no mutate", "block"),
        ("# pragma: no mutate Xblock", "Xblock"),
    ],
)
def test_the_word_is_read_as_mutmut_reads_it(comment: str, word: str) -> None:
    """The first word after `no mutate`, past a colon, before a comma."""
    assert mp.word(comment) == word


@pytest.mark.parametrize(
    ("comment", "refused"),
    [
        pytest.param("# pragma: no mutate -- the fixture's width", None, id="reasoned"),
        pytest.param("# pragma: no mutate", NO_REASON, id="no reason"),
        pytest.param("# pragma: no mutate --   ", NO_REASON, id="an empty reason"),
        pytest.param(
            "# pragma: no mutate -- no mutate, said again", None, id="said again"
        ),
        pytest.param("# pragma: no mutate -- why -- ", None, id="a dash in the reason"),
        pytest.param("# pragma: no mutate --  -- why", None, id="a dash first"),
        pytest.param(
            "# pragma: no mutate block -- why",
            f"# pragma: no mutate block — {LINE_ONLY}",
            id="block",
        ),
        pytest.param(
            "# pragma: no mutate start",
            f"# pragma: no mutate start — {LINE_ONLY}",
            id="start",
        ),
        pytest.param(
            "# pragma: no mutate end",
            f"# pragma: no mutate end — {LINE_ONLY}",
            id="end",
        ),
    ],
)
def test_each_pragma_is_judged(comment: str, refused: str | None) -> None:
    """The line form with its reason passes; every other form is named."""
    assert mp.refusal(comment) == refused


def test_a_refused_pragma_alone_is_red(
    tmp_path: Path,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One file, one pragma with no reason: named, exit 1."""
    as_task(TASK)
    path = tmp_path / "f.py"
    path.write_text("x = 1  # pragma: no mutate\n")
    status = mp.main([str(path)])
    _out, err = capfd.readouterr()
    assert (status, err) == (1, f"{TASK}: {path}:1: {NO_REASON}\n{WHY}")


def test_a_file_that_does_not_tokenize_alone_is_red(
    tmp_path: Path,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A site nobody checked: exit 1."""
    as_task(TASK)
    path = tmp_path / "f.py"
    path.write_text("x = '''\n")
    status = mp.main([str(path)])
    _out, err = capfd.readouterr()
    assert status == 1
    assert err.startswith(f"{TASK}: {path}: could not tokenize: "), err


def test_a_comment_that_says_half_of_a_pragma_is_none(tmp_path: Path) -> None:
    """One comment holds both words, as mutmut reads it."""
    path = tmp_path / "f.py"
    path.write_text("x = 1  # pragma: no cover\ny = 2  # no mutate\n")
    assert mp.pragmas(path) == []


def test_a_file_that_is_not_there_is_refused(tmp_path: Path) -> None:
    """A site nobody checked, in the system's words and by its path."""
    path = tmp_path / "gone.py"
    with pytest.raises(decoded.AbsentError) as raised:
        mp.main([str(path)])
    assert raised.value.subject == str(path)


def test_a_file_that_is_not_utf8_is_refused(tmp_path: Path) -> None:
    """In decoded's words, whatever encoding the file names for itself (#3834)."""
    path = tmp_path / "a.py"
    path.write_bytes(b"# coding: latin-1\n# \xe9\n")
    with pytest.raises(
        decoded.UndecodableError, match=r"^not UTF-8: byte 20 "
    ) as raised:
        mp.main([str(path)])
    assert raised.value.subject == str(path)


def test_a_region_opened_after_a_lone_carriage_return_is_refused(
    tmp_path: Path,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Mutmut reads one there and ignores the lines to its end (#3834)."""
    as_task(TASK)
    path = tmp_path / "f.py"
    path.write_bytes(
        b"x = 1\r# pragma: no mutate start\ny = 2\nz = 3\n# pragma: no mutate end\n"
    )
    status = mp.main([str(path)])
    _out, err = capfd.readouterr()
    assert (status, err) == (
        1,
        (
            f"{TASK}: {path}:1: # pragma: no mutate start — {LINE_ONLY}\n{WHY}"
            f"{TASK}: {path}:4: # pragma: no mutate end — {LINE_ONLY}\n{WHY}"
        ),
    )


def test_a_pragma_before_a_lone_carriage_return_is_taken_off() -> None:
    """It ends Python's line and not git's (#3834)."""
    words = "# pragma: no mutate -- r"
    source = f"x = 1  {words}\ry = 2\n"
    assert mp.without(source, [Comment(1, 7, words)]) == "x = 1  \ry = 2\n"


def test_two_pragmas_of_one_file_are_taken_off_in_one_call() -> None:
    """In whichever order they are given, the third left."""
    one, two, three = "# a", "# bb", "# a"
    source = f"x = 1  {one}\ny = 2  {two}\nz = 3  {three}\n"
    first, second = Comment(1, 7, one), Comment(2, 18, two)
    bare = f"x = 1  \ny = 2  \nz = 3  {three}\n"
    assert mp.without(source, [first, second]) == bare
    assert mp.without(source, [second, first]) == bare


def test_a_pragma_in_a_string_is_not_a_site(
    tmp_path: Path,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A fixture's planted pragma text is string, not comment."""
    as_task(TASK)
    path = tmp_path / "f.py"
    path.write_text('X = "# pragma: no mutate block"\n')
    status = mp.main([str(path)])
    _out, err = capfd.readouterr()
    assert (status, err) == (0, "")


def test_a_file_that_does_not_tokenize_is_named_and_the_rest_read(
    tmp_path: Path,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A string nothing closes, before a file that holds a finding."""
    as_task(TASK)
    bad = tmp_path / "bad.py"
    bad.write_bytes(b"x = '''\n")
    good = tmp_path / "good.py"
    good.write_text("x = 1  # pragma: no mutate\n")
    status = mp.main([str(bad), str(good)])
    _out, err = capfd.readouterr()
    assert status == 1
    assert err.startswith(f"{TASK}: {bad}: could not tokenize:")
    assert err.endswith(f"{TASK}: {good}:1: {NO_REASON}\n{WHY}")
