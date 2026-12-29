"""git_decoy.py's scrub, state and diff, on inputs nobody wrote down.

The properties of `test_git_decoy.py`'s fixed rows (#1548), over
generated environments, decoy states and leaks:

- Invariance (V): `scrubbed` removes every `GIT_*` name the caller's
  environment holds and keeps every other name with its value.
- Invariance (V): `changes` between a state and itself is nothing, but
  for a status that is not clean; between any two states, each of the
  six fields that differs is named, once and in one order, with the
  subjects and the staged files git answers.
- R: `run` on a real decoy names exactly what a drawn leak changed, by
  any mix of a commit, a branch, a moved or an unborn HEAD, a setting, a
  staged and an untracked file, and exits 1; a run that leaks nothing
  exits with its command's status; a decoy git can no longer read is one
  finding in git's words, never a traceback.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import dataclasses
import io
import os
import re
import shlex
import shutil
import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import git_decoy as gd
from tests.support.ended import ended
from tests.support.git_decoy import made
from tests.support.shared import USAGE

ENV_NAME = st.one_of(
    st.from_regex(r"GIT_[A-Z_]{1,12}", fullmatch=True),
    st.from_regex(r"[A-Z][A-Z0-9_]{0,10}", fullmatch=True),
)
VALUE = st.text(
    st.characters(blacklist_characters="\x00", blacklist_categories=["Cs"]), max_size=8
)
OID = st.from_regex(r"[0-9a-f]{8}", fullmatch=True)
# A ref's name holds no ASCII space or control character, by git's own
# rule, and may hold the other characters Python calls a space.
BRANCH = st.text("abc-_\u0085\u00a0\u2028", min_size=1, max_size=5).map("b{}".format)
REF = st.builds("refs/{}/{}".format, st.sampled_from(["heads", "tags"]), BRANCH)
REFS = st.dictionaries(REF, OID, max_size=5)
CONTENT = st.sampled_from([None, b"aaaa", b"bbbb"])
# A subject is one line to git: a newline alone ends it. The byte is one
# that is no text, as `os.fsdecode` spells it.
LINE = st.text(
    st.one_of(
        st.sampled_from("\r\f\u2028\udcff"),
        st.characters(blacklist_characters="\x00\n", blacklist_categories=["Cs"]),
    ),
    max_size=8,
)
STATE = st.builds(
    gd.State,
    head=st.sampled_from(["ref: refs/heads/main", "ref: refs/heads/topic", "c0ffee"]),
    commit=st.sampled_from(["", "c0ffee", "decade"]),
    refs=REFS.map(
        lambda refs: frozenset(f"{oid} {name}" for name, oid in refs.items())
    ),
    index_file=CONTENT,
    config=CONTENT,
    status=st.sampled_from([(), ("?? a",), ("A  a", "?? b")]),
)


# No repository reaches a scrubbed git.
@given(st.dictionaries(ENV_NAME, VALUE, max_size=10))
def test_every_git_name_and_nothing_else(environ: dict[str, str]) -> None:
    """GIT_* gone; the rest kept as they were."""
    with pytest.MonkeyPatch.context() as patched:
        for name in list(os.environ):
            patched.delenv(name)
        for name, value in environ.items():
            patched.setenv(name, value)
        got = gd.scrubbed()
    kept = {k: v for k, v in environ.items() if not k.startswith("GIT_")}
    assert got == kept


def named(
    before: gd.State, after: gd.State, log: list[str], staged: list[str]
) -> list[str]:
    """Model what `changes` says, apart from it.

    Returns:
        Its lines, in order.

    """
    moved = before.commit != after.commit and after.commit
    touched = before.index_file != after.index_file or after.status
    return [
        *([f"HEAD moved: {before.head} -> {after.head}"] * (before.head != after.head)),
        *(f"new commit: {subject}" for subject in log if moved),
        *(f"new or moved ref: {r[9:]}" for r in sorted(after.refs - before.refs)),
        *(f"lost ref: {r[9:]}" for r in sorted(before.refs - after.refs)),
        *(["config rewritten"] * (before.config != after.config)),
        *(f"staged: {line}" for line in staged if touched),
        *(f"status: {line}" for line in after.status),
        *(["index rewritten"] * bool(touched and not staged and not after.status)),
    ]


# Each change named once; no change, no line.
@given(
    st.tuples(STATE, STATE) | STATE.map(lambda one: (one, one)),
    st.lists(LINE, max_size=3),
    st.lists(BRANCH, max_size=2),
)
def test_each_field_that_differs_is_named(
    states: tuple[gd.State, gd.State], log: list[str], staged: list[str]
) -> None:
    """Every field that differs, by its own line, and nothing else."""
    before, after = states
    answers = {"log": log, "diff": staged}

    def answer(_decoy: Path, *args: str) -> str:
        """Answer as git does: a newline after each line.

        Returns:
            The drawn log or diff.

        """
        return "".join(f"{line}\n" for line in answers[args[0]])

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(gd, "git", answer)
        got = list(gd.changes(Path("/nonexistent"), before, after))
    assert got == named(before, after, log, staged)


@dataclasses.dataclass(frozen=True)
class Leak:
    """What a test did to the decoy, each part drawn or left out."""

    subject: str | None  # a commit's
    branch: str | None  # a branch made
    head: str | None  # the branch, not yet born, HEAD is moved to
    deleted: bool  # HEAD's own branch deleted
    index: bool  # the index file removed, before anything is staged
    staged: str | None  # a file staged, and not in the work tree
    untracked: str | None  # a file in the work tree alone
    setting: tuple[str, str] | None

    def script(self) -> str:
        """Write the leak as the shell commands that make it.

        Returns:
            The script.

        """
        steps: list[str] = []
        if self.subject is not None:
            steps.append(made(shlex.join(["printf", "%s", f"x{self.subject}x"])))
        if self.branch is not None:
            steps.append(f"git update-ref {shlex.quote(self.branch)} HEAD")
        if self.index:
            steps.append('rm "$GIT_INDEX_FILE"')
        if self.staged is not None:
            steps.append(
                "git update-index --add --cacheinfo"
                f" 100644,$(git hash-object -w --stdin </dev/null),{self.staged}"
            )
        if self.untracked is not None:
            steps.append(f': > "$GIT_DIR/../{self.untracked}"')
        if self.deleted:
            steps.append("git update-ref -d HEAD")
        if self.head is not None:
            steps.append(f"git symbolic-ref HEAD {shlex.quote(self.head)}")
        if self.setting is not None:
            steps.append(shlex.join(["git", "config", *self.setting]))
        return " && ".join([*steps, ":"])

    def said(self, main: str) -> set[str]:
        """Model what the finding says of the leak, `main` HEAD's branch.

        Returns:
            Its lines.

        """
        lines = self.moved(main) | self.touched()
        return lines if self.setting is None else lines | {"config rewritten"}

    def moved(self, main: str) -> set[str]:
        """Model what it says of HEAD, the commits and the refs.

        Returns:
            Its lines.

        """
        lines: set[str] = set()
        if self.subject is not None:
            lines |= {f"lost ref: {main}"}
            if not self.deleted:
                lines |= {f"new or moved ref: {main}"}
            if not self.deleted and self.head is None:
                lines |= {f"new commit: x{self.subject}x"}
        if self.branch is not None:
            lines |= {f"new or moved ref: {self.branch}"}
        if self.deleted:
            lines |= {f"lost ref: {main}"}
        if self.head is not None:
            lines |= {f"HEAD moved: ref: {main} -> ref: {self.head}"}
        return lines

    def touched(self) -> set[str]:
        """Model what it says of the index and the work tree.

        Returns:
            Its lines.

        """
        lines: set[str] = set()
        if self.staged is not None:
            lines |= {f"staged: A\t{self.staged}", f"status: AD {self.staged}"}
        if self.untracked is not None:
            lines |= {f"status: ?? {self.untracked}"}
        if self.index and self.staged is None and self.untracked is None:
            lines |= {"index rewritten"}
        return lines


def logged(line: str) -> str:
    """Model what belt/findings.py prints of a carriage return and a lost byte.

    Returns:
        The line, each as its escape.

    """
    return line.replace("\r", "\\r").replace("\udcff", "\\udcff")


HEADS = BRANCH.map("refs/heads/h{}".format)
LEAK = st.builds(
    Leak,
    subject=st.none() | LINE,
    branch=st.none() | BRANCH.map("refs/heads/{}".format),
    head=st.none() | HEADS,
    deleted=st.booleans(),
    index=st.booleans(),
    staged=st.none() | st.from_regex(r"s[a-z]{0,5}", fullmatch=True),
    untracked=st.none() | st.from_regex(r"u[a-z]{0,5}", fullmatch=True),
    setting=st.none()
    | st.sampled_from([
        ("core.bare", "true"),
        ("core.worktree", "/nonexistent"),
        ("core.quotePath", "false"),
        ("user.name", "leaked"),
    ]),
)
NOTHING = Leak(
    None,
    None,
    None,
    deleted=False,
    index=False,
    staged=None,
    untracked=None,
    setting=None,
)
# What leaves no repository git can read: each names a file it breaks.
BROKEN = st.sampled_from([
    'echo "[core" > "$GIT_DIR/config"',
    'echo x > "$GIT_DIR/HEAD"',
    'echo x > "$GIT_INDEX_FILE"',
    'rm -rf "$GIT_DIR"',
])


@pytest.fixture(scope="module")
def planted(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Plant one decoy, which each example takes a copy of.

    Returns:
        Its directory.

    """
    decoy = tmp_path_factory.mktemp("planted")
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("GIT_DIR", "/nonexistent")
        gd.main(["plant", str(decoy)])
    return decoy


def ran(planted: Path, script: str) -> tuple[int, list[str]]:
    """Run a script under a copy of the decoy, as the `test` task does.

    Returns:
        The task's status and the lines it says.

    """
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        decoy = Path(scratch) / "decoy"
        shutil.copytree(planted, decoy)
        patched.chdir(scratch)
        command = ["run", str(decoy), "--", "sh", "-c", script]
        done = ended("test", lambda: gd.main(command))
    return done.status, done.err.split("\n")[:-1]


@given(LEAK, st.integers(min_value=0, max_value=125))
def test_a_leak_is_named_whole(planted: Path, leak: Leak, status: int) -> None:
    """Exactly what the leak changed, and 1; the command's own status for none."""
    main = (planted / ".git" / "HEAD").read_text().strip().removeprefix("ref: ")
    script = f"{leak.script()} && exit {status}"
    got, said = ran(planted, script)
    if leak == NOTHING:
        assert (got, said) == (status, [])
        return
    assert got == 1
    wanted = {f"  {logged(line)}" for line in leak.said(main)}
    assert said[0].startswith(f"test: {gd.MESSAGE}, running: sh -c ")
    assert len(said) == len(set(said))
    assert set(said[1:-1]) == wanted
    assert said[-1].endswith("(#857)")


@given(BROKEN, st.integers(min_value=0, max_value=125))
def test_a_decoy_git_cannot_read_is_one_finding(
    planted: Path, broken: str, status: int
) -> None:
    """Red in git's own words, whatever the command's status."""
    got, said = ran(planted, f"{broken}; exit {status}")
    assert got == 1
    assert len(said) == 1
    assert re.match(
        r"test: git [a-z-]+ failed on the decoy \(exit 128\): fatal: ", said[0]
    )


@given(st.sampled_from([[], ["--"]]), VALUE.map("d{}".format))
def test_no_command_is_a_usage_error(separator: list[str], decoy: str) -> None:
    """Whatever directory is named, and with the separator or without."""
    with (
        contextlib.redirect_stderr(io.StringIO()) as said,
        pytest.raises(SystemExit) as stopped,
    ):
        gd.main(["run", decoy, *separator])
    assert stopped.value.code == USAGE
    assert said.getvalue().endswith(": error: run: no command after the decoy\n")
