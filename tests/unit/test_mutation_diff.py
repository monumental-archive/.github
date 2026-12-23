"""What a change touched, belt/mutation_diff.py (#2977).

Every row plants a real git history and reads it through the module, so
the diff, the paths and the lock entries come from git, never a
stand-in.
"""

import functools
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import decoded, mutation_diff, tracked

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

ADOPTION = ".cargo/mutants.toml"
TOOL = "cargo:cargo-mutants"
LOCK = '[[tools."cargo:cargo-mutants"]]\nversion = "27.1.0"\n'
MOVED = LOCK.replace("27.1.0", "27.2.0")
OTHER = '[[tools.ruff]]\nversion = "1"\n'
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
        self.git("add", path)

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


def why(base: str) -> str | None:
    """Ask as the Rust leg does whether every mutant is judged.

    Returns:
        The reason, or None for the change's lines.

    """
    locks = {"mise.lock": functools.partial(mutation_diff.mise_entry, TOOL)}
    return mutation_diff.whole(base, ADOPTION, locks)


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
    ("before", "after", "reason"),
    [
        ({ADOPTION: ""}, {ADOPTION: "# x\n"}, f"the change touches {ADOPTION}"),
        ({}, {ADOPTION: ""}, f"the change touches {ADOPTION}"),
        ({"mise.lock": LOCK}, {"mise.lock": MOVED}, "mise.lock"),
        ({"a/mise.lock": LOCK}, {"a/mise.lock": MOVED}, "a/mise.lock"),
        ({}, {"mise.lock": LOCK}, "mise.lock"),
        ({"mise.lock": LOCK}, {"mise.lock": LOCK + OTHER}, None),
        ({"mise.lock": LOCK}, {"src/a.rs": "x\n"}, None),
        ({}, {"not-a-mise.lock": LOCK}, None),
    ],
    ids=[
        "adoption-edited",
        "adoption-added",
        "tool-moved",
        "tool-moved-below-the-root",
        "tool-pinned",
        "another-tool-moved",
        "lock-untouched",
        "another-file",
    ],
)
def test_the_whole_population_is_judged_when_the_leg_itself_changes(
    change: Change, before: dict[str, str], after: dict[str, str], reason: str | None
) -> None:
    """The adoption file or the tool's own lock entry, and nothing else."""
    for path, text in before.items():
        change.write(path, text)
    base = change.commit()
    for path, text in after.items():
        change.write(path, text)
    change.commit()
    if reason in after:
        reason = f"the change moves the leg's tool in {reason}"
    assert why(base) == reason


def test_a_deleted_lock_that_pinned_the_tool_moves_it(change: Change) -> None:
    """The side without the file holds no entry."""
    change.write("mise.lock", LOCK)
    base = change.commit()
    change.git("rm", "-q", "mise.lock")
    change.commit()
    assert why(base) == "the change moves the leg's tool in mise.lock"


def test_an_entry_is_read_by_the_tools_own_name() -> None:
    """The entry whole, None for a tool the lock lacks and for no tools."""
    lock = (LOCK + OTHER).encode()
    assert mutation_diff.mise_entry(TOOL, lock) == [{"version": "27.1.0"}]
    assert mutation_diff.mise_entry("go", lock) is None
    assert mutation_diff.mise_entry(TOOL, b"") is None


def test_a_lock_whose_tools_are_no_table_is_refused() -> None:
    """The decoder names the field."""
    with pytest.raises(decoded.UndecodableError, match="tools"):
        mutation_diff.mise_entry(TOOL, b"tools = 7\n")
