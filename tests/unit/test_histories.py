"""Rows for tests/support/histories.py: a history git reads as it was given (#3701).

What was written is read back with git, never from the helper: `git log` for
a commit's message, address, time and parents, `git ls-tree` and `git show`
for its files. A property hands the helper bytes nobody chose, so the rows
hold the ones a helper loses: bytes that are no UTF-8, a name git quotes, a
message with no newline at its end.
"""

import os
from pathlib import Path

import pytest

from belt import tracked
from tests.support import histories

# A name git quotes in a listing: a newline, a quote, and a byte that is no
# UTF-8, as os.fsdecode spells it.
ODD = 'sub/a "b"\n\udce9'


@pytest.fixture
def history(tmp_path: Path) -> histories.History:
    """Give each row a repository of its own.

    Returns:
        The history, with no commit yet.

    """
    return histories.History(tmp_path)


def test_every_byte_is_read_back(history: histories.History) -> None:
    """A message, an address, a name and a content, none of them UTF-8."""
    message, email = b"fix: \xff\n\nno newline at the end", b"a+\xe9@example.invalid"
    [made] = history.commit(
        histories.Commit(message, {ODD: "one\r\n\udcff"}, email=email)
    )
    said = history.git("log", "-1", "--format=%ae%x00%ce%x00%B", made)
    # git ends the log's record with a newline of its own.
    assert said == b"%s\0%s\0%s\n" % (email, email, message)
    listed = history.git("ls-tree", "-r", "-z", "--name-only", made)
    assert listed == os.fsencode(ODD) + b"\0"
    assert history.git("cat-file", "blob", f"{made}:{ODD}") == b"one\r\n\xff"


def test_parents_are_places_or_ids(history: histories.History) -> None:
    """In the order given, across calls, and none where none is named."""
    root, side = history.commit(histories.Commit(), histories.Commit(b"another"))
    merge, after = history.commit(
        histories.Commit(b"merge", parents=(side, root)),
        histories.Commit(b"after", parents=(0,)),
    )
    listed = history.git("log", "--all", "--format=%H %P").decode().splitlines()
    assert {line.strip() for line in listed} == {
        root,
        side,
        f"{merge} {side} {root}",
        f"{after} {merge}",
    }


def test_a_commit_holds_its_own_files_alone(history: histories.History) -> None:
    """A file its parent had and it does not name is gone."""
    first, second = history.commit(
        histories.Commit(files={"a": "1", "b": "1"}),
        histories.Commit(files={"b": "2"}, parents=(0,)),
    )
    changed = history.git("diff", "--name-status", first, second)
    assert changed == b"D\ta\nM\tb\n"


def test_a_mode_alone_is_a_change(history: histories.History) -> None:
    """The files `executable` names are 100755, and the others 100644."""
    files = {"run": "x", "read": "x"}
    plain, marked = history.commit(
        histories.Commit(files=files),
        histories.Commit(files=files, parents=(0,), executable=frozenset({"run"})),
    )
    changed = history.git("diff", "--summary", plain, marked)
    assert changed == b" mode change 100644 => 100755 run\n"


def test_a_time_is_the_commits(history: histories.History) -> None:
    """`--since` leaves out the commit before it."""
    _, late = history.commit(
        histories.Commit(when=1_000_000_000),
        histories.Commit(parents=(0,), when=1_100_000_000),
    )
    said = history.git("log", "--since=2004-01-01", "--format=%H %at %ct", late)
    assert said.decode() == f"{late} 1100000000 1100000000\n"


@pytest.mark.parametrize(("name", "digits"), [("sha1", 40), ("sha256", 64)])
def test_an_id_is_of_the_format_asked(name: str, digits: int, tmp_path: Path) -> None:
    """Git says the repository's format, and every id is as long as its hash."""
    history = histories.History(tmp_path, name)
    [made] = history.commit(histories.Commit(files={"a": "1"}))
    assert len(made) == digits
    assert history.git("rev-parse", "--show-object-format").decode() == f"{name}\n"
    history.refs({"HEAD": made})
    assert history.git("rev-parse", "HEAD").decode() == f"{made}\n"


def test_the_belts_reader_stands_in_it(
    history: histories.History, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HEAD, a ref, the index and what is stated, and all put back after."""
    monkeypatch.setenv("STATED", "before")
    start = Path.cwd()
    assert tracked.unborn(history.root)
    base, head = history.commit(
        histories.Commit(), histories.Commit(files={ODD: "x"}, parents=(0,))
    )
    history.refs({"HEAD": head, "refs/remotes/origin/main": base})
    history.track(head)
    with histories.standing(history.root, {"STATED": "inside"}):
        assert tracked.commit("HEAD^") == tracked.commit("origin/main") == base
        assert tracked.tracked() == [ODD]
        assert os.environ["STATED"] == "inside"
        assert os.environ["GIT_CONFIG_GLOBAL"] == os.devnull
    assert (Path.cwd(), os.environ["STATED"]) == (start, "before")
    assert "GIT_CONFIG_GLOBAL" not in os.environ


def test_no_stated_name_leads_git_to_another_repository(
    history: histories.History, tmp_path: Path
) -> None:
    """GIT_DIR and GIT_INDEX_FILE name another one, which is left as it was."""
    other = histories.History(tmp_path / "other")
    [theirs] = other.commit(histories.Commit(files={"theirs": "x"}))
    other.refs({"HEAD": theirs})
    other.track(theirs)
    stated = {
        "GIT_DIR": str(other.store),
        "GIT_INDEX_FILE": str(other.store / "index"),
    }
    with histories.standing(history.root, stated):
        [ours] = history.commit(histories.Commit(files={"ours": "x"}))
        history.track(ours)
    assert other.git("rev-parse", "refs/planted/0").decode() == f"{theirs}\n"
    assert other.git("ls-files") == b"theirs\n"
    assert history.git("rev-parse", "refs/planted/0").decode() == f"{ours}\n"
    assert history.git("ls-files") == b"ours\n"


def test_an_origin_is_the_repository_or_the_url_named(
    history: histories.History,
) -> None:
    """It answers for its own refs, then the url is as it was given."""
    [made] = history.commit(histories.Commit())
    history.refs({"refs/pull/7/head": made})
    said = history.git("ls-remote", "origin", "refs/pull/7/head")
    assert said.decode() == f"{made}\trefs/pull/7/head\n"
    history.origin("\udce9t\udce9")
    assert history.git("config", "remote.origin.url") == b"\xe9t\xe9\n"
