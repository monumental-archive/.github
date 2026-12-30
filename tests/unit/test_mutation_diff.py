"""What a change touched, belt/mutation_diff.py (#2977).

Every row plants a real git history and reads it through the module, so
the diff and the paths come from git; one row stands in for a git that a
write overtook, which no tree can plant.
"""

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, mutation_diff, tracked
from tests.support.answering import Answer, answering

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# A Python file: two functions, one decorated, a name defined twice, and
# a class with a method. A row edits it, and names what that touches.
SOURCE = '''"""A module."""

import functools

LIMIT = 3


def one(a: int) -> int:
    """Add."""
    b = a + 1  # pragma: no mutate -- a reason
    b += LIMIT
    return b  # the last line


# Above the decorator.
@functools.cache
@functools.wraps(one)
def two(a: int) -> int:
    return a


class Box:
    """A box."""

    side = 2

    async def size(self) -> int:
        return self.side

    @property
    def flat(self) -> int:
        return 1

    @flat.setter
    def flat(self, value: int) -> None:
        self.side = value


LAST = 1
'''
LINES = "".join(f"line {n}\n" for n in range(1, 9))


class Change:
    """A repository stepped into: its base committed, a change planted on it."""

    def __init__(self, root: Path, *, env: support.Env) -> None:
        """Make the repository, its HOME a directory of its own."""
        self.root = root / "tree"
        self.root.mkdir()
        home = root / "home"
        home.mkdir()
        self.env = env(home, GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "-q")

    def git(self, *args: str) -> str:
        """Run git in the repository.

        Returns:
            Its output, stripped.

        """
        return subprocess.run(
            ["git", *args],
            cwd=self.root,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def write(self, path: str, text: str) -> None:
        """Write one file and track it."""
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        self.git("add", "--", path)

    def commit(self) -> str:
        """Commit everything tracked.

        Returns:
            The commit.

        """
        self.git("commit", "-q", "--allow-empty", "-m", "planted")
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def change(tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch) -> Change:
    """Give each row a repository of its own, and step into it.

    Returns:
        The row's Change.

    """
    made = Change(tmp_path, env=env)
    for name, value in made.env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(made.root)
    return made


def test_the_patch_is_the_tree_against_the_base(change: Change) -> None:
    """A committed line and one not yet committed are both in it."""
    change.write("a.rs", "one\n")
    change.write("b.rs", "one\n")
    base = change.commit()
    change.write("a.rs", "two\n")
    change.commit()
    (change.root / "b.rs").write_text("three\n")
    said = mutation_diff.patch(base).decode().splitlines()
    assert [line for line in said if line[:1] in {"+", "-"}] == [
        *("--- a/a.rs", "+++ b/a.rs", "-one", "+two"),
        *("--- a/b.rs", "+++ b/b.rs", "-one", "+three"),
    ]


def test_a_users_diff_settings_change_nothing(change: Change) -> None:
    """Each setting that rewrites a bare `git diff` leaves the patch alone."""
    change.write("a.rs", LINES)
    change.write(".gitattributes", "*.rs diff=planted\n")
    base = change.commit()
    change.git("mv", "a.rs", "b.rs")
    change.write("b.rs", LINES.replace("line 5", "line five"))
    # A submodule moved: a listing of its commits is no part of a diff (#3660).
    change.git("update-index", "--add", "--cacheinfo", f"160000,{base},sub")
    (change.root / "sub").mkdir()
    change.commit()
    plain = mutation_diff.patch(base)
    assert b"rename from a.rs\nrename to b.rs\n" in plain
    for key, value in {
        "diff.noprefix": "true",
        "diff.mnemonicPrefix": "true",
        "diff.renames": "false",
        "diff.external": "false",
        "diff.planted.textconv": "false",
        "color.diff": "always",
        "diff.submodule": "log",
    }.items():
        change.git("config", "--global", key, value)
    assert mutation_diff.patch(base) == plain


def test_the_added_lines_are_each_files_own(change: Change) -> None:
    """Runs of added lines; a pure deletion, a mode and a deleted file add none."""
    change.write("edited.ts", LINES)
    change.write("shrunk.ts", LINES)
    change.write("gone.ts", LINES)
    change.write("mode.ts", LINES)
    base = change.commit()
    lines = LINES.replace("line 2\n", "line two\nand more\n").replace("line 6", "six")
    change.write("edited.ts", lines)
    change.write("shrunk.ts", LINES.replace("line 4\n", ""))
    change.git("rm", "-q", "gone.ts")
    change.git("update-index", "--chmod=+x", "mode.ts")
    (change.root / "mode.ts").chmod(0o755)
    change.write("new.ts", "one\ntwo\n")
    change.commit()
    assert mutation_diff.added(base) == {
        "edited.ts": [range(2, 4), range(7, 8)],
        "new.ts": [range(1, 3)],
    }
    assert mutation_diff.edited(base) == {
        "edited.ts": [range(2, 4), range(7, 8)],
        "gone.ts": [],
        "new.ts": [range(1, 3)],
        "shrunk.ts": [],
    }


def test_added_lines_that_look_like_a_diff_are_text(change: Change) -> None:
    """A file holding a diff, and a name git quotes, are read for what they are."""
    change.write("a.ts", "x\n")
    base = change.commit()
    text = "diff --git a/x b/x\n@@ -1 +9,9 @@\n++ b/x\n"
    change.write("a.ts", text)
    change.write('b "é".ts', "x\n")
    change.commit()
    assert mutation_diff.added(base) == {
        "a.ts": [range(1, 4)],
        'b "é".ts': [range(1, 2)],
    }


def test_a_renamed_file_adds_the_lines_it_was_renamed_with(change: Change) -> None:
    """Its new name, and a user's settings that would add context lines."""
    change.write("old.ts", LINES)
    base = change.commit()
    change.git("mv", "old.ts", "new.ts")
    change.write("new.ts", LINES.replace("line 3", "3").replace("line 6", "6"))
    change.commit()
    for key, value in {
        "diff.renames": "false",
        "diff.interHunkContext": "9",
        "diff.noprefix": "true",
        "color.diff": "always",
    }.items():
        change.git("config", "--global", key, value)
    assert mutation_diff.added(base) == {"new.ts": [range(3, 4), range(6, 7)]}


def test_a_base_named_as_a_file_is_the_base(change: Change) -> None:
    """A branch and a file of one name: the revision is asked for, not the path."""
    change.write("start", "one\n")
    change.commit()
    change.git("branch", "start")
    change.write("start", "one\ntwo\n")
    change.commit()
    assert b"\n+two\n" in mutation_diff.patch("start")
    assert mutation_diff.added("start") == {"start": [range(2, 3)]}
    assert mutation_diff.changed("start") == ["start"]


def test_a_line_that_is_not_utf8_is_a_line(change: Change) -> None:
    """The diff is read for its runs: a byte it cannot decode ends nothing."""
    change.write("a.ts", "x\n")
    base = change.commit()
    (change.root / "a.ts").write_bytes(b"x\ncaf\xe9\n")
    assert mutation_diff.added(base) == {"a.ts": [range(2, 3)]}


def test_names_and_parts_that_do_not_pair_are_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A file written back while git ran: no line goes to another file."""
    named = b":100644 100644 1 0 M\0a\0:100644 100644 2 0 M\0b\0\0"
    part = b"diff --git a/b b/b\n--- a/b\n+++ b/b\n@@ -0,0 +1 @@\n+x\n"
    monkeypatch.setattr(mutation_diff, "touched", lambda *_: named + part)
    with pytest.raises(ValueError, match=r"^zip\(\) argument 2 is shorter"):
        mutation_diff.added("base")


def test_a_file_only_touched_is_not_in_the_change(change: Change) -> None:
    """Its time moved and git was told not to look: still no change (#3660)."""
    change.write("a.ts", "one\n")
    change.write("b.ts", "one\n")
    base = change.commit()
    change.write("b.ts", "one\ntwo\n")
    os.utime(change.root / "a.ts", (0, 0))
    change.git("config", "--global", "diff.autoRefreshIndex", "false")
    assert mutation_diff.changed(base) == ["b.ts"]
    assert mutation_diff.edited(base) == {"b.ts": [range(2, 3)]}


def test_the_trees_attributes_alone_say_what_has_lines(change: Change) -> None:
    """A user's own hide no file; the tree's give one with NULs its lines."""
    change.write(".gitattributes", "b.ts diff\n")
    base = change.commit()
    mine = change.root.parent / "attributes"
    mine.write_text("*.ts -diff\n")
    change.git("config", "--global", "core.attributesFile", str(mine))
    change.write("a.ts", "one\n")
    change.write("b.ts", "one\n\0\0\n")
    change.write("c.ts", "\0\0\n")
    assert mutation_diff.edited(base) == {
        "a.ts": [range(1, 2)],
        "b.ts": [range(1, 3)],
    }


def test_a_file_that_became_a_link_is_one_file(change: Change) -> None:
    """Git prints what went and what came as two parts, under one name (#3660)."""
    change.write("a.ts", LINES)
    change.write("b.ts", LINES)
    change.write("c.ts", "one\n")
    base = change.commit()
    for path in ("a.ts", "c.ts"):
        (change.root / path).unlink()
    (change.root / "a.ts").symlink_to("b.ts")
    (change.root / "c.ts").symlink_to("b.ts")
    change.write("d.ts", "two\n")
    assert mutation_diff.edited(base) == {
        "a.ts": [range(1, 2)],
        "c.ts": [range(1, 2)],
        "d.ts": [range(1, 2)],
    }


def test_a_change_of_nothing_adds_nothing(change: Change) -> None:
    """The base itself: no part, no file."""
    change.write("a.ts", "x\n")
    assert mutation_diff.added(change.commit()) == {}


def test_every_path_is_named_once_as_it_is_on_disk(change: Change) -> None:
    """A deletion, both names of a rename, and a name git would quote."""
    change.write("gone.rs", "gone\n")
    change.write("old.rs", LINES)
    change.write("same.rs", "same\n")
    base = change.commit()
    change.git("rm", "-q", "gone.rs")
    change.git("mv", "old.rs", "new.rs")
    change.write('é "x".rs', "new\n")
    change.commit()
    assert mutation_diff.changed(base) == [
        "gone.rs",
        "new.rs",
        "old.rs",
        'é "x".rs',
    ]


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(("b = a + 1", "b = a + 2", ["one"]), id="a changed body"),
        pytest.param(("    b += LIMIT\n", "", ["one"]), id="a deleted line"),
        pytest.param(("(one)", "(len)", ["two"]), id="a changed decorator"),
        pytest.param(("@functools.cache\n", "", ["two"]), id="a removed decorator"),
        pytest.param(
            ("  # pragma: no mutate -- a reason", "", ["one"]), id="a removed pragma"
        ),
        pytest.param(("  # the last line", "", ["one"]), id="the last line's comment"),
        pytest.param(("self.side\n", "self.side + 1\n", ["Box.size"]), id="a method"),
        pytest.param(("return 1", "return 2", ["Box.flat"]), id="a name twice, first"),
        pytest.param(
            ("self.side = value", "self.side = 1", ["Box.flat"]),
            id="a name twice, last",
        ),
        pytest.param(
            ("    @flat.setter\n", "    @flat.deleter\n", ["Box.flat"]),
            id="a name twice, its decorator",
        ),
        pytest.param(
            ("async def size", "def size", ["Box.size"]), id="no longer async"
        ),
        pytest.param(("def one(", "def uno(", ["uno"]), id="a new name"),
        pytest.param(("LIMIT = 3\n", "LIMIT = 3\nMORE = 4\n", []), id="moved lines"),
        pytest.param(("# Above", "# Over", []), id="the line above a function"),
        pytest.param(("    side = 2", "    side = 3", []), id="a class's constant"),
        pytest.param(("LAST = 1", "LAST = 2", []), id="a constant"),
        pytest.param(("A module.", "The module.", []), id="a docstring"),
    ],
)
def test_a_function_is_touched_when_its_text_differs(
    row: tuple[str, str, list[str]], change: Change
) -> None:
    """From its first decorator to its last line, comments included (#3089)."""
    old, new, touched = row
    change.write("a.py", SOURCE)
    base = change.commit()
    assert old in SOURCE
    change.write("a.py", SOURCE.replace(old, new))
    assert mutation_diff.functions("a.py", base) == touched


def test_a_function_s_text_is_the_lines_ast_names() -> None:
    """`ast` ends a line at a lone carriage return, and not at a form feed."""
    source = b"# a\rb = 1  # \x0c c\r\ndef one():\n    return 1\nc = 2\n"
    assert mutation_diff.texts(source, "a.py") == {
        "one": [[b"def one():", b"    return 1"]]
    }


# A class in a class, and one in a function, whose methods mutmut passes over.
NESTED = """class Outer:
    @property
    def flat(self) -> int:
        return 3

    class Inner:
        def other(self, a: int) -> int:
            return a + 2

        class Core:
            def deep(self) -> int:
                return 4


def top(a: int) -> int:
    class Local:
        def hidden(self) -> int:
            return 5

    return a
"""


def test_a_nested_class_s_method_has_its_dotted_owner(change: Change) -> None:
    """At any depth in a class's body, and none in a function's (#3310)."""
    texts = mutation_diff.texts(NESTED.encode(), "a.py")
    assert [*texts] == [
        "Outer.flat",
        "Outer.Inner.other",
        "Outer.Inner.Core.deep",
        "top",
    ]
    assert texts["Outer.Inner.other"] == [
        [b"        def other(self, a: int) -> int:", b"            return a + 2"]
    ]
    change.write("a.py", NESTED)
    base = change.commit()
    change.write("a.py", NESTED.replace("a + 2", "a + 1"))
    assert mutation_diff.functions("a.py", base) == ["Outer.Inner.other"]


EVERY = ["one", "two", "Box.size", "Box.flat"]


def test_every_function_of_a_file_the_base_does_not_hold_is_touched(
    change: Change,
) -> None:
    """A new file, and a renamed one, whose text the base holds by another name."""
    change.write("old.py", SOURCE)
    base = change.commit()
    change.git("mv", "old.py", "renamed.py")
    change.write("new.py", SOURCE)
    assert mutation_diff.functions("new.py", base) == EVERY
    assert mutation_diff.functions("renamed.py", base) == EVERY


def test_a_name_that_reads_as_an_option_is_a_path(change: Change) -> None:
    """The base is asked for the file, never given a flag."""
    change.write("-a.py", SOURCE)
    base = change.commit()
    change.write("-a.py", SOURCE.replace("a + 1", "a + 2"))
    assert mutation_diff.functions("-a.py", base) == ["one"]


def test_a_base_that_does_not_parse_holds_no_function(change: Change) -> None:
    """Every function of the tree's file is touched."""
    change.write("a.py", f"{SOURCE}def (\n")
    base = change.commit()
    change.write("a.py", SOURCE)
    assert mutation_diff.functions("a.py", base) == EVERY


def test_a_file_of_the_tree_that_does_not_parse_is_refused_by_name(
    change: Change,
) -> None:
    """The file, and the parser's own words."""
    change.write("a.py", SOURCE)
    base = change.commit()
    change.write("a.py", "def (\n")
    with pytest.raises(findings.RefusedError) as refused:
        mutation_diff.functions("a.py", base)
    assert refused.value.subject == "a.py"
    assert str(refused.value) == "does not parse: invalid syntax (a.py, line 1)"


# Nested deeper than Python reads: each ends its parser in another way (#3660).
TOO_DEEP = {
    "the parser's stack": b"x = " + b"-" * 100_000 + b"1\n",
    "the compiler's": b"x = a" + b".a" * 400_000 + b"\n",
}


@pytest.mark.parametrize("name", sorted(TOO_DEEP))
def test_a_file_nested_too_deep_does_not_parse(change: Change, name: str) -> None:
    """Refused by its name in the tree, and no function at the base."""
    change.write("a.py", "def f(): pass\n")
    (change.root / "a.py").write_bytes(TOO_DEEP[name])
    change.git("add", "a.py")
    base = change.commit()
    with pytest.raises(findings.RefusedError, match=r"^does not parse: ") as refused:
        mutation_diff.functions("a.py", base)
    assert refused.value.subject == "a.py"
    change.write("a.py", "def f(): pass\n")
    assert mutation_diff.functions("a.py", base) == ["f"]


def test_the_functions_are_in_the_files_order(change: Change) -> None:
    """A method before a function that stands below its class (#3660)."""
    base = change.commit()
    text = "class Box:\n    def size(self): pass\n\n\ndef one(): pass\n"
    change.write("a.py", text)
    assert mutation_diff.functions("a.py", base) == ["Box.size", "one"]


def test_functions_at_a_base_git_does_not_hold_are_gits_refusal(
    change: Change,
) -> None:
    """A base that cannot be read is never a file it does not hold."""
    change.write("a.py", SOURCE)
    with pytest.raises(tracked.GitUnanswerableError) as refused:
        mutation_diff.functions("a.py", "a" * 40)
    assert str(refused.value) == (
        "git could not say what the change touched (exit 128): fatal: not a tree object"
    )


def test_a_base_git_does_not_hold_is_gits_refusal(change: Change) -> None:
    """No diff is no answer, never an empty change."""
    change.commit()
    with pytest.raises(tracked.GitUnanswerableError) as refused:
        mutation_diff.changed("a" * 40)
    assert str(refused.value) == (
        "git could not say what the change touched (exit 128):"
        f" fatal: bad object {'a' * 40}"
    )


@pytest.mark.parametrize(
    "touched",
    [".cargo/mutants.toml", ".gomuignore", "stryker.config.json", "src/a.rs"],
)
def test_every_change_is_judged_by_what_it_touches(
    change: Change,
    touched: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The clone's base, said in the log, whichever file changed (#3059).

    An adoption file is a file like any other: what is read from the
    base is that file alone.
    """
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    monkeypatch.setenv("MISE_TASK_NAME", "test:rust-mutants")
    change.write("src/b.rs", "x\n")
    base = change.commit()
    change.git("update-ref", "refs/remotes/origin/main", base)
    change.write(touched, "x\n")
    change.commit()
    assert mutation_diff.measured("rust") == base
    said = capsys.readouterr().out
    assert said == f"test:rust-mutants: rust: judging what changed since {base}\n"
    assert mutation_diff.changed(base) == [touched]
    assert mutation_diff.added(base) == {touched: [range(1, 2)]}


def test_a_file_left_changed_is_refused_blaming_neither(change: Change) -> None:
    """Git says which file, not whether the tool or a test changed it (#3374)."""
    change.write("a.rs", "one\n")
    change.write("b.rs", "one\n")
    change.commit()
    assert mutation_diff.unrestored("rust", "a-tool") == []
    (change.root / "b.rs").write_text("two\n")
    (change.root / "new.rs").touch()
    (left,) = mutation_diff.unrestored("rust", "a-tool")
    assert str(left) == "left changed after the run:  M b.rs"
    (remedy,) = left.detail
    assert remedy == (
        "a tracked file changed while a-tool ran in place, by the tool or by a"
        " test; restore it with git"
    )
    assert left.subject == "rust"


def refused(words: str) -> pytest.RaisesExc[findings.RefusedError]:
    """Expect one refusal by its words.

    Returns:
        The matcher.

    """
    return pytest.RaisesExc(findings.RefusedError, match=f"^{words}$")


def test_what_was_refused_is_raised_with_what_the_body_refuses(
    as_task: Callable[[str], None],
) -> None:
    """One flat group, in order, a lone refusal and a group alike (#2500)."""
    as_task("audit:mutants")
    first = findings.RefusedError("first")
    with (
        pytest.RaisesGroup(
            refused("first"), refused("second"), match=r"^audit:mutants: rust$"
        ),
        mutation_diff.beside("rust", [first]),
    ):
        raise findings.RefusedError("second")
    with (
        pytest.RaisesGroup(refused("first"), refused("second"), refused("third")),
        mutation_diff.beside("rust", [first]),
    ):
        raise ExceptionGroup(
            "planted", [findings.RefusedError("second"), findings.RefusedError("third")]
        )


def test_what_was_refused_is_raised_after_a_body_that_refuses_nothing() -> None:
    """The body ran to its end; and nothing refused raises nothing."""
    ran: list[str] = []
    with (
        pytest.RaisesGroup(refused("first")),
        mutation_diff.beside("rust", [findings.RefusedError("first")]),
    ):
        ran.append("refused")
    with mutation_diff.beside("rust", []):
        ran.append("clean")
    assert ran == ["refused", "clean"]


@pytest.mark.parametrize(
    ("counts", "said"),
    [
        ((0, 0, 4), "count=0\nshards=[]\nof=0\n"),
        ((3, 3, 4), "count=3\nshards=[1]\nof=1\n"),
        ((75, 45, 4), "count=75\nshards=[1, 2]\nof=2\n"),
        ((200, 200, 4), "count=200\nshards=[1, 2, 3, 4]\nof=4\n"),
    ],
)
def test_a_shard_starts_for_every_twenty_mutants_of_the_largest_run(
    counts: tuple[int, int, int],
    said: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One at the least, none for none, and the plan's at the most (#3249)."""
    out = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    mutation_diff.start(*counts)
    assert out.read_text() == said


def test_a_blob_whose_id_is_not_utf8_is_refused() -> None:
    """Git's answer is read by the belt's one rule (#3679)."""
    with (
        answering(lambda _: Answer(out=b"\xff")),
        pytest.raises(decoded.UndecodableError, match=r"^not UTF-8: byte 0 "),
    ):
        mutation_diff.texts_before("a.py", "main")
