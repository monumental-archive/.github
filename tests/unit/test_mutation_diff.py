"""What a change touched, belt/mutation_diff.py (#2977).

Every row plants a real git history and reads it through the module, so
the diff and the paths come from git, never a stand-in.
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import mutation_diff, tracked

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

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
    """The tree moved between git's two answers: no line goes to another file."""
    part = b"diff --git a/a b/a\n--- a/a\n+++ b/a\n@@ -0,0 +1 @@\n+x\n"
    monkeypatch.setattr(
        mutation_diff,
        "touched",
        lambda *asked: b"a\0b\0" if "--name-only" in asked else part,
    )
    with pytest.raises(ValueError, match=r"^zip\(\) argument 2 is shorter"):
        mutation_diff.added("base")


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
