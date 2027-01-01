"""regression_count.py's path and pin rules, on inputs nobody wrote down.

The properties of `test_regression_count.py`'s fixed rows (#1548), over
generated paths, diff lines and patches:

- Idempotence (I): blanking the pins of a line twice is blanking them
  once.
- Invariance (V): a patch whose added lines are its removed lines with
  only versions, hashes and dates changed is pin-only, in whatever
  order its lines come; one that changes any other word is not.
- Invariance (V): a test is a test by its basename wherever it sits,
  and anything under a `tests/` or `testdata/` directory is a test.

And over drawn histories, which git itself makes (`git fast-import`) in a
repository of either object format, and git answers for:

- R: a commit's changed paths come back as they were drawn, whatever
  bytes name them, and a commit with no test is classed by what each
  path is and by whether its text moved in anything but a pin.
- R: the window's fix-typed commits come back whole, newest first, each
  with its first parent or the empty tree; a tip that names no commit is
  the belt's one refusal of git, an option's spelling included.
- R: the command prints the report of exactly those commits and writes
  the summary where it is told to; a shallow clone is refused.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import dataclasses
import os
import re
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import regression_count as rc
from belt import tracked
from tests.support import histories
from tests.support.ended import ended

if TYPE_CHECKING:
    from collections.abc import Generator

WORD = st.from_regex(r"[g-z_]{1,8}", fullmatch=True)  # never a hex run
PINS = {
    "ver": st.from_regex(r"v?[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,2}", fullmatch=True),
    "hash": st.from_regex(r"[0-9a-f]{40}", fullmatch=True),
    "date": st.from_regex(r"20[0-9]{2}-[01][0-9]-[0-3][0-9]", fullmatch=True),
}
SEGMENT = st.from_regex(r"[a-z][a-z0-9_-]{0,6}", fullmatch=True)
# A patch's file headers and its hunk's, as git prints them: the lines
# after the `@@` are the hunk.
HEADER = "--- a/x\n+++ b/x\n@@ -1 +1 @@\n"


def draw_pinned_line(draw: st.DrawFn) -> list[tuple[str | None, str]]:
    """Draw a line of words with pins among them.

    Returns:
        (pin kind or None, text) per word.

    """
    kinds = draw(st.lists(st.sampled_from([None, *PINS]), min_size=1, max_size=6))
    return [(k, draw(PINS[k]) if k else draw(WORD)) for k in kinds]


pinned_line = st.composite(draw_pinned_line)


# Pins are blanked; nothing else is.
@given(st.text(max_size=80))
def test_twice_is_once(line: str) -> None:
    """A normalised line is its own normal form."""
    once = rc.normalise_pin_line(line)
    assert rc.normalise_pin_line(once) == once


@given(st.data(), st.lists(pinned_line(), min_size=1, max_size=5))
def test_a_pin_bump_is_pin_only(
    data: st.DataObject, lines: list[list[tuple[str | None, str]]]
) -> None:
    """Every pin moved, nothing else: pin-only, in any line order."""
    removed = [" ".join(w for _, w in line) for line in lines]
    added = [
        " ".join(data.draw(PINS[k]) if k else w for k, w in line) for line in lines
    ]
    patch = "\n".join(
        data.draw(
            st.permutations([f"-{r}" for r in removed] + [f"+{a}" for a in added])
        )
    )
    assert rc.is_pin_only(f"{HEADER}{patch}\n")


@given(st.lists(pinned_line(), min_size=1, max_size=5), WORD)
def test_another_word_is_not(
    lines: list[list[tuple[str | None, str]]], extra: str
) -> None:
    """A word added to one line: not pin-only."""
    removed = [" ".join(w for _, w in line) for line in lines]
    added = [*removed[:-1], removed[-1] + " " + extra]
    patch = "\n".join([*(f"-{r}" for r in removed), *(f"+{a}" for a in added)])
    assert not rc.is_pin_only(f"{HEADER}{patch}\n")


# Tests by name, anywhere; anything under a test directory.
@given(
    st.lists(SEGMENT, max_size=3),
    st.sampled_from(["test_x.py", "x_test.go", "x.test.ts", "x.spec.js"]),
)
def test_named_tests_anywhere(dirs: list[str], name: str) -> None:
    """The basename decides."""
    assert rc.is_test_path("/".join([*dirs, name]))


@given(
    st.lists(SEGMENT, max_size=2),
    st.sampled_from(sorted(rc.TEST_DIRS)),
    st.lists(SEGMENT, max_size=2),
    SEGMENT,
)
def test_under_a_test_dir(
    above: list[str], tests: str, below: list[str], name: str
) -> None:
    """Any file below a test directory."""
    assert rc.is_test_path("/".join([*above, tests, *below, name]))


# What git makes a drawn history from, and what it answers.

EMPTY_TREES = {
    "sha1": "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
    "sha256": "6ef19b41225c5369f1c104d45d8d85efa9b057b53b14b4b9b939dd74decc5321",
}
FORMAT = st.sampled_from(sorted(EMPTY_TREES))
BRANCH = "refs/heads/main"
START = datetime(2020, 1, 1, tzinfo=UTC)
# Characters Python ends a line at and git does not, and two bytes that
# are no text, as `os.fsdecode` spells them.
ODD = ("\f", "\r", "\x1f", "\x85", "\u2028", "\udcfe", "\udcff")


def shown(text: str) -> str:
    """Model how a report writes text git gave it as bytes.

    Returns:
        The text, each byte that is no text as its escape.

    """
    return re.sub(
        r"[\udc80-\udcff]", lambda byte: rf"\x{ord(byte[0]) - 0xDC00:x}", text
    )


@dataclasses.dataclass(frozen=True)
class Edit:
    """What a commit did to one path, and what that is to the classifier."""

    path: str
    kind: str  # "code", "data", "test" or "unknown"
    before: str | None  # its text
    after: str | None
    mode: bool = False  # it is made executable
    pins: bool = False  # nothing but a pin moved
    attribute: bool = False  # a line with a Rust test attribute is added

    @property
    def status(self) -> str:
        """The letter git gives the change."""
        if self.before is None:
            return "A"
        return "D" if self.after is None else "M"


@pytest.fixture(scope="module")
def repos() -> Generator[dict[str, histories.History]]:
    """Make one repository of each object format.

    Yields:
        Each repository, by its format.

    """
    with tempfile.TemporaryDirectory() as made:
        yield {
            name: histories.History(Path(made) / name, object_format=name)
            for name in EMPTY_TREES
        }


# A name starts `f` and a directory `d`, so no file is a directory too.
STEM = st.builds(
    "f{}{}".format,
    st.sampled_from(["", " ", '"', "\t", "\n", ":", "*", "\u00e9", *ODD]),
    st.from_regex(r"[a-z]{0,3}", fullmatch=True),
)
DIRS = st.lists(st.sampled_from(["d", "d d", "d\udcff"]), max_size=2)
NAMES = {
    "code": st.builds("{}{}".format, STEM, st.sampled_from(sorted(rc.CODE_SUFFIXES)))
    | st.sampled_from(sorted(rc.CODE_NAMES))
    | STEM.map("{}.rs".format),
    "data": st.builds("{}{}".format, STEM, st.sampled_from(sorted(rc.DATA_SUFFIXES)))
    | st.sampled_from(sorted(rc.DATA_NAMES)),
    "test": st.sampled_from(["test_f.py", "f_test.go", "f.test.ts", "tests/f.sh"]),
    "unknown": st.builds("{}{}".format, STEM, st.sampled_from(["", ".unplaced"])),
}
# How a file's one line changes. PINNED moves its version and nothing else.
PINNED = "a pin moved"
WAYS = (PINNED, "word", "odd", "indent", "mode", "binary", "added", "deleted")
RUST_WAYS = ("attribute", "no attribute", "attribute in a line")


def draw_edit(draw: st.DrawFn) -> Edit:
    """Draw one path of a known kind, and one way it changes.

    Returns:
        The edit.

    """
    kind = draw(st.sampled_from(sorted(NAMES)))
    path = "/".join([*draw(DIRS), draw(NAMES[kind])])
    way = draw(st.sampled_from(WAYS + RUST_WAYS * path.endswith(".rs")))
    odd, word = draw(st.sampled_from(ODD)), draw(WORD)
    old, new = draw(st.lists(PINS["ver"], min_size=2, max_size=2, unique=True))
    line = f"a{odd}{word} {old}\n"
    moved = f"a{odd}{word} {new}\n"
    attribute = draw(st.sampled_from(["#[test]", " #[pg_test]", "#[tokio::test(x)]"]))
    changed = {
        PINNED: moved,
        "word": f"a{odd}{word}_ {new}\n",
        "odd": f"a{draw(st.sampled_from([o for o in ODD if o != odd]))}{word} {new}\n",
        "indent": f"  {moved}",
        "mode": line,
        "attribute": f"{line}{attribute}\n",
        "no attribute": line,
        "attribute in a line": f"a{odd}+{attribute} {word}\n",
    }
    before, after = line, changed.get(way, moved)
    if way == "binary":
        before, after = f"\0{line}", f"\0{moved}"
    if way == "no attribute":
        before = f"{line}{attribute}\n"
    return Edit(
        path,
        kind,
        None if way == "added" else before,
        None if way == "deleted" else after,
        mode=way == "mode",
        pins=way == PINNED,
        attribute=way == "attribute" and path.endswith(".rs"),
    )


EDITS = st.lists(
    st.composite(draw_edit)(), max_size=4, unique_by=lambda edit: edit.path
).map(lambda edits: sorted(edits, key=lambda edit: os.fsencode(edit.path)))


def judged(edits: list[Edit]) -> tuple[str, str]:
    """Model a commit's class where it adds no test path, apart from the code.

    Returns:
        (class, reason).

    """
    code = [e for e in edits if e.kind == "code"]
    for edit in code:
        if edit.attribute:
            return rc.TEST_ADDED, f"{shown(edit.path)} (test attribute)"
    behaviour = [shown(e.path) for e in code if not e.pins]
    if behaviour:
        return rc.NO_TEST, ", ".join(behaviour)
    unknown = [shown(e.path) for e in edits if e.kind == "unknown"]
    if unknown:
        return rc.UNCLASSIFIABLE, "no rule places " + ", ".join(unknown)
    return rc.NOT_CODE, "docs, lockfiles, data or pins only"


# A Rust test added inside the code it tests.
IN_SOURCE = Edit("d/f.rs", "code", "a\n", "a\n#[test]\n", attribute=True)


@given(FORMAT, EDITS)
@example("sha1", [IN_SOURCE])
def test_a_commit_is_judged_by_each_path_it_changed(
    repos: dict[str, histories.History], name: str, edits: list[Edit]
) -> None:
    """The paths as drawn, and the class by what each is and what moved."""
    base, sha = repos[name].commit(
        histories.Commit(
            files={e.path: e.before for e in edits if e.before is not None}
        ),
        histories.Commit(
            files={e.path: e.after for e in edits if e.after is not None},
            parents=(0,),
            executable=frozenset(e.path for e in edits if e.mode),
        ),
    )
    with contextlib.chdir(repos[name].root):
        changed = rc.changes(base, sha)
        classed = rc.judge_paths(base, sha, changed)
    assert changed == [rc.Change(e.status, e.path) for e in edits]
    assert classed == judged(edits)


@dataclasses.dataclass(frozen=True)
class Subject:
    """A commit's message, and what the classifier reads of its subject."""

    text: str
    fix: bool
    scope: str | None
    body: str


SCOPE = st.sampled_from(["deps", "canon", "", "x y"]) | WORD
WORDS = st.lists(st.sampled_from([" ", ":", ")", "fix: ", *ODD]) | WORD, max_size=4)


def draw_subject(draw: st.DrawFn) -> Subject:
    """Draw a commit's message, fix-typed or near it.

    Returns:
        The message.

    """
    fix = draw(st.booleans())
    scope = draw(st.none() | SCOPE)
    kind = (
        "fix" if fix else draw(st.sampled_from(["feat", "Fix", "fixup", " fix", "x"]))
    )
    head = kind if scope is None else f"{kind}({scope})"
    # A subject git keeps whole starts and ends with a letter.
    rest = f"g{''.join(draw(WORDS))}g"
    return Subject(
        f"x{head}: {rest}"
        if kind == " fix"
        else f"{head}{draw(st.sampled_from(['', '!']))}: {rest}",
        fix,
        scope,
        draw(st.sampled_from(["", "\n\nfix: in the body\n"])),
    )


@dataclasses.dataclass(frozen=True)
class Window:
    """A history and the part of it asked for."""

    commits: tuple[tuple[Subject, Edit | None, int | None], ...]
    since: int | None  # the first day asked for
    until: int | None  # the last

    def made(self) -> list[histories.Commit]:
        """Write the history, a commit a day, each on the one before.

        Returns:
            The commits to make.

        """
        files: dict[str, str] = {}
        commits: list[histories.Commit] = []
        for day, (subject, edit, merged) in enumerate(self.commits):
            if edit is not None:
                # A directory a commit, so each adds a file of its own.
                files[f"d{day}/{edit.path}"] = "x\n"
            before = () if day == 0 else (day - 1,)
            commits.append(
                histories.Commit(
                    os.fsencode(f"{subject.text}{subject.body}"),
                    dict(files),
                    before if merged is None else (*before, merged),
                    when=int((START + timedelta(days=day)).timestamp()),
                )
            )
        return commits

    def holds(self, day: int) -> bool:
        """Say whether a day is in the window.

        Returns:
            True from the first day to the last, both in it.

        """
        first = 0 if self.since is None else self.since
        last = day if self.until is None else self.until
        return first <= day <= last

    def fixes(
        self, shas: list[str], empty: str
    ) -> list[tuple[str, str, str, str, str | None]]:
        """Model the fix-typed commits of the window, newest first.

        Returns:
            What `fix_commits` yields.

        """
        return [
            (
                shas[day],
                shas[day - 1] if day else empty,
                dated(day),
                shown(subject.text),
                subject.scope,
            )
            for day, (subject, _, _) in reversed(list(enumerate(self.commits)))
            if subject.fix and self.holds(day)
        ]

    def measured(self, shas: list[str]) -> list[rc.Commit]:
        """Model the window's classes, newest first.

        Returns:
            What `measure` gives.

        """
        return [
            rc.Commit(sha, date, text, *self.classed(shas.index(sha)))
            for sha, _, date, text, _ in self.fixes(shas, "")
        ]

    def classed(self, day: int) -> tuple[str, str]:
        """Model one day's class.

        Returns:
            (class, reason).

        """
        subject, edit, _ = self.commits[day]
        if subject.scope in {"deps", "canon"}:
            return rc.NOT_CODE, f"Renovate scope fix({subject.scope})"
        if edit is None:
            return rc.UNCLASSIFIABLE, "empty diff"
        path = f"d{day}/{edit.path}"
        if edit.kind == "test":
            return rc.TEST_ADDED, shown(path)
        return judged([Edit(path, edit.kind, None, "x\n")])


def dated(day: int) -> str:
    """Write a day of the drawn histories as git's short date.

    Returns:
        The date.

    """
    return f"{START + timedelta(days=day):%Y-%m-%d}"


def moment(day: int) -> str:
    """Write the start of a day, when its commit is made.

    Returns:
        The moment, as a window's option names it.

    """
    return f"{dated(day)}T00:00:00Z"


def draw_window(draw: st.DrawFn) -> Window:
    """Draw a history, a merge among its commits, and a window over it.

    Returns:
        The window.

    """
    count = draw(st.integers(min_value=1, max_value=4))
    commits = tuple(
        (
            draw(st.composite(draw_subject)()),
            draw(st.none() | st.composite(draw_edit)()),
            # The commit before is the first parent already.
            draw(st.none() | st.integers(0, day - 2)) if day > 1 else None,
        )
        for day in range(count)
    )
    bound = st.none() | st.integers(min_value=0, max_value=count)
    return Window(commits, draw(bound), draw(bound))


WINDOW = st.composite(draw_window)()


@given(FORMAT, WINDOW, st.sampled_from(["HEAD", "main", BRANCH, None]))
def test_the_window_s_fixes_come_back_whole(
    repos: dict[str, histories.History], name: str, window: Window, tip: str | None
) -> None:
    """Each fix with its base, date, subject and scope; no other commit."""
    shas = repos[name].commit(*window.made())
    repos[name].refs({BRANCH: shas[-1]})
    since, until = (
        None if day is None else moment(day) for day in (window.since, window.until)
    )
    with contextlib.chdir(repos[name].root):
        found = list(rc.fix_commits(tip or shas[-1], since, until))
        empty = rc.empty_tree()
    assert empty == EMPTY_TREES[name]
    assert found == window.fixes(shas, EMPTY_TREES[name])


@given(st.from_regex(r"-{0,2}[g-z][g-z0-9]{0,5}(=[a-z]{1,4})?", fullmatch=True))
@example("--all")
@example("-1")
def test_a_tip_that_names_no_commit_is_refused(
    repos: dict[str, histories.History], tip: str
) -> None:
    """A refusal of git's, never a window: an option's spelling is a tip too."""
    (sha,) = repos["sha1"].commit(histories.Commit(b"fix: x"))
    repos["sha1"].refs({BRANCH: sha})
    with (
        contextlib.chdir(repos["sha1"].root),
        pytest.raises(tracked.GitUnanswerableError, match=r"^git could not walk "),
    ):
        list(rc.fix_commits(tip, None, None))


@dataclasses.dataclass(frozen=True)
class Asked:
    """One run of the command: its options, and the repository it finds."""

    window: Window
    recent: int | None  # the first day the summary lists
    state: str  # "born", "unborn" or "shallow"
    page: str  # who names the summary: "option", "runner", "empty" or "none"

    def argv(self, summary: Path) -> list[str]:
        """Write the command line.

        Returns:
            Its arguments.

        """
        days = {
            "--since": self.window.since,
            "--until": self.window.until,
            "--recent": self.recent,
        }
        return [
            *(
                word
                for option, day in days.items()
                if day is not None
                for word in (option, moment(day))
            ),
            *(["--summary", str(summary)] if self.page == "option" else []),
        ]

    def named(self, summary: Path) -> str | None:
        """Name the job's summary, as the runner's variable holds it.

        Returns:
            The variable's value; None where it is not set.

        """
        return {"runner": str(summary), "empty": ""}.get(self.page)

    def reports(self, shas: list[str]) -> tuple[str, str | None]:
        """Model the log's report and the summary's.

        Returns:
            The two; None where nobody names a summary.

        """
        late = self.window
        if self.recent is not None:
            late = dataclasses.replace(late, since=self.recent)
        found, listed = (
            [] if self.state == "unborn" else asked.measured(shas)
            for asked in (self.window, late)
        )
        whole, part = (
            "all history" if asked.since is None else f"since {moment(asked.since)}"
            for asked in (self.window, late)
        )
        return rc.text_report(found, whole), (
            rc.summary_report(found, listed, whole, part)
            if self.page in {"option", "runner"}
            else None
        )


ASKED = st.builds(
    Asked,
    window=WINDOW,
    recent=st.none() | st.integers(min_value=0, max_value=4),
    state=st.sampled_from(["born", "unborn", "shallow"]),
    page=st.sampled_from(["option", "runner", "empty", "none"]),
)


@contextlib.contextmanager
def left(history: histories.History, asked: Asked, root: str) -> Generator[None]:
    """Leave a repository on a branch with no commit, or shallow; put it back.

    Yields:
        Nothing.

    """
    head, shallow = history.store / "HEAD", history.store / "shallow"
    if asked.state == "unborn":
        head.write_text("ref: refs/heads/none\n")
    if asked.state == "shallow":
        shallow.write_text(f"{root}\n")
    try:
        yield
    finally:
        head.write_text(f"ref: {BRANCH}\n")
        shallow.unlink(missing_ok=True)


# A fix with its test, reported in full.
TESTED = Edit("test_f.py", "test", None, "x\n")
SUBJECT = Subject("fix: g", fix=True, scope=None, body="")
FIXED = Window(((SUBJECT, TESTED, None),), None, None)
# The same, its test's path holding a byte that is no text.
ODDLY = dataclasses.replace(TESTED, path="d\udcff/test_f.py")
FIXED_ODDLY = dataclasses.replace(FIXED, commits=((SUBJECT, ODDLY, None),))


@given(FORMAT, ASKED)
@example("sha1", Asked(FIXED, None, "born", "option"))
@example("sha1", Asked(FIXED_ODDLY, None, "born", "option"))
def test_the_command_reports_the_window(
    repos: dict[str, histories.History], name: str, asked: Asked
) -> None:
    """The lists of the window's fixes, and the summary where one is asked for."""
    shas = repos[name].commit(*asked.window.made())
    repos[name].refs({BRANCH: shas[-1]})
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
        contextlib.chdir(repos[name].root),
        left(repos[name], asked, shas[0]),
    ):
        summary = Path(scratch) / "summary.md"
        if (page := asked.named(summary)) is not None:
            patched.setenv("GITHUB_STEP_SUMMARY", page)
        argv = asked.argv(summary)
        said = ended("audit:x", lambda: rc.main(argv))
        written = summary.read_bytes().decode() if summary.exists() else None
    if asked.state == "shallow":
        assert (said.status, said.out, written) == (1, "", None)
        assert said.err.startswith("audit:x: the clone is shallow, ")
        return
    assert (said.status, said.err) == (0, "")
    report, page = asked.reports(shas)
    assert (said.out, written) == (report, page)
