"""propose_mise_lock.py, on artifacts, inputs and forges nobody wrote.

The properties of `test_propose_mise_lock.py`'s fixed rows (#3650). The
artifact was written by the job that ran `mise lock` on the repository's
config, and what is accepted from it the App commits:

- Containment (V): a path the rule accepts, joined to a directory, names a
  file inside it, and is a lock's name or below `.mise/locks/`; the
  refusal of any other path is said, never raised.
- Conservation (P): the paths handed over as removed are taken whole and
  in order, or refused whole, each one that is no lock's by name.
- Model (O): `plan` says there is something to write exactly where the
  default branch does not hold the locks handed over, or an old proposal
  is there to end, and the caller passed the key; `propose` leaves the
  branch at the default branch's head plus those locks; `follow` adds the
  locks to the head branch and takes the removed ones out of it. An
  artifact refused, or an input not set, writes nothing.
- Refusal (R): whatever one call of the forge answers, a run ends or is
  refused by name, never with another exception.

What ends a line of the list of removed paths is `belt/decoded.py`'s to
say (#3566), so the list that is compared whole draws no other character
that some reader ends a line at.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import posixpath
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, lock_follow
from belt.release import propose_mise_lock
from tests.support import ended as endings
from tests.support import prop_artifact, prop_held_forge
from tests.support import shared as support
from tests.support.outcome import outcome
from tests.support.workflow_command import read_back

MAIN = "a" * 40
OLD = "b" * 40
HEAD = "d" * 40
FOLLOWED = "renovate/canon"
# Names a lock's path is made of, those near one, and any name at all.
PART: st.SearchStrategy[str] = st.one_of(
    st.sampled_from([".mise", "locks", "mise.lock", "mise.rust.lock", "a", "x.json"]),
    st.sampled_from(["mise..lock", "mise.a.b.lock", "xmise.lock", "", ".", ".."]),
    st.text(max_size=6),
)
PATH: st.SearchStrategy[str] = st.lists(PART, max_size=5).map("/".join)
# Paths that are a lock's, so that whole artifacts of them come up.
LOCK: st.SearchStrategy[str] = st.sampled_from([
    "mise.lock",
    "a/mise.lock",
    "mise.rust.lock",
    ".mise/locks/npm-x/1.0.0/aube-lock.yaml",
])
LINE: st.SearchStrategy[str] = st.text(
    st.characters(exclude_categories=["Cc", "Cs", "Zl", "Zp"]), max_size=6
)
LISTED: st.SearchStrategy[list[str]] = st.lists(LOCK) | st.lists(
    LOCK | LINE | PATH.filter(str.isprintable)
)
FILES: st.SearchStrategy[dict[str, bytes]] = st.dictionaries(
    LOCK | st.just("README.md"), st.binary(max_size=2)
)
ONLY_FILES: st.SearchStrategy[prop_artifact.Kind] = st.just("file")
ARTIFACT: st.SearchStrategy[prop_artifact.Download] = prop_artifact.downloads(
    prop_artifact.entries(LOCK, ONLY_FILES)
    | prop_artifact.entries(LOCK | prop_artifact.PATH)
)
# Most are a file, so that what follows a good one comes up.
KINDS: st.SearchStrategy[prop_artifact.Kind] = ONLY_FILES | prop_artifact.KIND
BESIDE: st.SearchStrategy[prop_artifact.Kind | None] = st.none() | KINDS
# What the audit said: any bytes, a NUL among them, and lines of what a fence
# is made of.
SAID: st.SearchStrategy[bytes] = st.one_of(
    st.binary(max_size=20), st.sampled_from([b"\0", b"a\0b\n"])
) | st.lists(st.sampled_from(["a", "", "```", "`````", "~~~", "``` text"])).map(
    "\n".join
).map(str.encode)
SUMMARY: st.SearchStrategy[prop_artifact.Entry | None] = st.none() | st.builds(
    prop_artifact.Entry, st.just("candidates.md"), KINDS, SAID
)
# An input the step did not set, or set empty, by its name.
UNSET: st.SearchStrategy[dict[str, str | None]] = prop_held_forge.unset(
    "CANDIDATES",
    "GITHUB_OUTPUT",
    "KEY_PASSED",
    "AUDIT",
    "GH_TOKEN",
    "GITHUB_REPOSITORY",
    "DEFAULT_BRANCH",
    "APP_SLUG",
    "GITHUB_SERVER_URL",
    "GITHUB_RUN_ID",
    "HEAD_REF",
    "HEAD_SHA",
)
# A job's result, and any other word a step's environment can hold.
RESULT: st.SearchStrategy[str] = st.sampled_from(["success", "failure"]) | st.text(
    st.characters(codec="utf-8", exclude_characters="\0"), min_size=1
)
KEYED: st.SearchStrategy[str] = st.sampled_from(["true", "false"])
WORDS: st.SearchStrategy[dict[str, str]] = st.fixed_dictionaries({
    "AUDIT": RESULT,
    "KEY_PASSED": KEYED,
})
# The inputs each mode reads.
READS = {
    "plan": {
        "CANDIDATES",
        "GITHUB_OUTPUT",
        "KEY_PASSED",
        "AUDIT",
        "GH_TOKEN",
        "GITHUB_REPOSITORY",
        "DEFAULT_BRANCH",
    },
    "propose": {
        "CANDIDATES",
        "GH_TOKEN",
        "GITHUB_REPOSITORY",
        "DEFAULT_BRANCH",
        "APP_SLUG",
        "GITHUB_SERVER_URL",
        "GITHUB_RUN_ID",
    },
    "plan-follow": {"CANDIDATES", "GITHUB_OUTPUT", "KEY_PASSED"},
    "follow": {
        "CANDIDATES",
        "GH_TOKEN",
        "APP_SLUG",
        "GITHUB_REPOSITORY",
        "HEAD_REF",
        "HEAD_SHA",
    },
}


def is_lock(path: str) -> bool:
    """Say whether a path the rule accepted is one a lock can have.

    Returns:
        True for a lock's name, or anything below a `.mise/locks/`.

    """
    name = posixpath.basename(path)
    named = name.startswith("mise.") and name.endswith(".lock")
    return named or "/.mise/locks/" in f"/{path}"


@given(PATH)
@example("mise.lock/..")
@example("mise.lock\n")
@example("/mise.lock")
@example(".mise/locks/../tasks/x")
def test_an_accepted_path_is_a_lock_s_inside_the_repository(path: str) -> None:
    """Accepted: normal, relative, and a lock's; refused: with a reason."""
    if propose_mise_lock.lock_path_refusal(path):
        return
    assert posixpath.normpath(path) == path
    assert not posixpath.isabs(path)
    assert is_lock(path)


@given(
    st.sampled_from(["", "a/", "a/b-c/"]),
    st.from_regex(r"[A-Za-z0-9_-]+", fullmatch=True),
)
def test_every_lock_mise_writes_is_accepted(under: str, name: str) -> None:
    """The root's, an environment's, and a graph's file, under any directory."""
    for lock in ("mise.lock", f"mise.{name}.lock", f".mise/locks/{name}/1.0/{name}"):
        assert not propose_mise_lock.lock_path_refusal(f"{under}{lock}")


@given(LISTED)
def test_removed_paths_are_taken_whole_or_refused_by_name(listed: list[str]) -> None:
    """Every line in its order, or each line that is no lock's path."""
    refused = [path for path in listed if propose_mise_lock.lock_path_refusal(path)]
    with tempfile.TemporaryDirectory() as scratch:
        candidates = Path(scratch) / "candidates"
        text = "".join(f"{path}\n" for path in listed)
        lock_follow.deletions(candidates).write_text(text)
        if refused:
            with pytest.raises(findings.RefusedError) as raised:
                propose_mise_lock.deleted(candidates)
            named = [line.rpartition(": ")[0] for line in raised.value.detail]
            assert named == [f"refused {path}" for path in refused]
        else:
            assert propose_mise_lock.deleted(candidates) == listed


@given(st.binary() | st.text().map(str.encode), BESIDE)
def test_any_list_is_read_or_refused(
    text: bytes, kind: prop_artifact.Kind | None
) -> None:
    """Whatever is where the list goes: locks' paths, or a refusal by name."""
    with tempfile.TemporaryDirectory() as scratch:
        candidates = Path(scratch) / "candidates"
        if kind is not None:
            entry = prop_artifact.Entry("candidates.deleted", kind, text)
            prop_artifact.lay(Path(scratch), [entry])
        paths = outcome(lambda: propose_mise_lock.deleted(candidates))
    if kind is None:
        assert paths == []
    elif isinstance(paths, findings.RefusedError):
        assert str(paths)
    else:
        assert kind == "file"
        assert not any(map(propose_mise_lock.lock_path_refusal, paths))


class Step:
    """One step of the job: its artifact, its inputs and its repository."""

    def __init__(
        self, scratch: str, drawn: prop_artifact.Download, forge: prop_held_forge.Held
    ) -> None:
        """Lay the artifact out, and set every input a mode reads."""
        self.forge = forge
        self.tmp = Path(scratch)
        self.candidates = self.tmp / "candidates"
        laid = drawn.lay(self.candidates)
        self.locks = {e.path: e.text for e in laid if e.kind == "file"}
        self.whole = drawn.place in {None, "directory"} and all(
            entry.kind == "directory"
            or (
                entry.kind == "file"
                and not propose_mise_lock.lock_path_refusal(entry.path)
            )
            for entry in laid
        )
        self.output = self.tmp / "output"
        self.env = {
            "CANDIDATES": str(self.candidates),
            "GITHUB_OUTPUT": str(self.output),
            "KEY_PASSED": "true",
            "AUDIT": "success",
            "GH_TOKEN": support.FAKE_CREDENTIAL,
            "GITHUB_REPOSITORY": prop_held_forge.REPO,
            "DEFAULT_BRANCH": "main",
            "APP_SLUG": "org-propose",
            "GITHUB_SERVER_URL": "https://forge.example",
            "GITHUB_RUN_ID": "99",
            "HEAD_REF": FOLLOWED,
            "HEAD_SHA": HEAD,
        }

    def run(self, mode: str, unset: dict[str, str | None]) -> endings.Ended:
        """Run one mode, some inputs empty or not set.

        Returns:
            How it ended.

        """
        return self.forge.run(lambda: propose_mise_lock.main([mode]), self.env | unset)

    def said(self) -> dict[str, str]:
        """Read the step's outputs.

        Returns:
            Each value the run gave; none where it gave none.

        """
        if not self.output.exists():
            return {}
        return dict(read_back(self.output.read_text()))


def repository(
    main: dict[str, bytes],
    old: dict[str, bytes] | None,
    broken: prop_held_forge.Broken | None,
    *,
    stale: bool,
) -> prop_held_forge.Held:
    """Hold a repository, a pull request that moves pins, and the old proposal.

    `stale` is whether that pull request's branch has moved from HEAD.

    Returns:
        The repository.

    """
    held = prop_held_forge.Held(
        {"main": MAIN, FOLLOWED: HEAD}, {MAIN: main, HEAD: main}
    )
    if old is not None:
        held.refs[propose_mise_lock.BRANCH] = OLD
        held.commits[OLD] = old
    held.broken = broken
    if stale:
        held.refs[FOLLOWED] = MAIN
    return held


REPOSITORY: st.SearchStrategy[prop_held_forge.Held] = st.builds(
    repository, FILES, st.none() | FILES, prop_held_forge.BROKEN, stale=st.booleans()
)


def is_read(summary: prop_artifact.Entry | None) -> bool:
    """Say whether a summary is one the command reads.

    Returns:
        True for a file that can be read and is UTF-8.

    """
    if summary is None or summary.kind != "file":
        return False
    return summary.text.decode(errors="replace").encode() == summary.text


def refusal_is_whole(step: Step, ended: endings.Ended) -> None:
    """Assert a refused run said why, and changed nothing."""
    assert ended.status == 1
    assert ended.err
    assert not step.forge.wrote
    assert step.said() == {}


@given(REPOSITORY, ARTIFACT, SUMMARY, WORDS, UNSET)
def test_a_plan_says_whether_there_is_a_proposal_to_write(
    held: prop_held_forge.Held,
    drawn: prop_artifact.Download,
    summary: prop_artifact.Entry | None,
    words: dict[str, str],
    unset: dict[str, str | None],
) -> None:
    """Read from the artifact, the audit's result, the key and two branches."""
    main = held.commits[MAIN]
    with tempfile.TemporaryDirectory() as scratch:
        step = Step(scratch, drawn, held)
        step.env |= words
        if summary is not None:
            prop_artifact.lay(step.tmp, [summary])
        ended = step.run("plan", unset)
        assert not held.wrote
        described = not step.locks or is_read(summary)
        if READS["plan"] & unset.keys() or not (step.whole and described):
            refusal_is_whole(step, ended)
        elif held.struck:
            assert ended.status in {0, 1}
        else:
            assert (ended.status, ended.err) == (0, "")
            fresh = not step.locks.items() <= main.items()
            stands = propose_mise_lock.BRANCH in held.refs
            judged = bool(step.locks) or words["AUDIT"] == "success"
            writes = judged and (fresh or stands) and words["KEY_PASSED"] == "true"
            assert step.said() == {"writes": str(writes).lower()}


@given(REPOSITORY, ARTIFACT, SUMMARY, UNSET)
def test_a_proposal_is_the_locks_the_default_branch_lacks(
    held: prop_held_forge.Held,
    drawn: prop_artifact.Download,
    summary: prop_artifact.Entry | None,
    unset: dict[str, str | None],
) -> None:
    """Rebuilt with those alone, or ended; or refused, with nothing written."""
    main = dict(held.commits[MAIN])
    with tempfile.TemporaryDirectory() as scratch:
        step = Step(scratch, drawn, held)
        if summary is not None:
            prop_artifact.lay(step.tmp, [summary])
        ended = step.run("propose", unset)
        described = not step.locks or is_read(summary)
        whole = step.whole and drawn.place is not None
        refused = READS["propose"] & unset.keys() or not (whole and described)
        if refused:
            refusal_is_whole(step, ended)
    assert held.files("main") == main
    if refused:
        return
    if held.struck:
        assert ended.status in {0, 1}
        return
    assert (ended.status, ended.err) == (0, "")
    if step.locks.items() <= main.items():
        assert propose_mise_lock.BRANCH not in held.refs
    else:
        assert held.files(propose_mise_lock.BRANCH) == main | step.locks
        lines = held.pulls[propose_mise_lock.BRANCH].body.split("\n")
        opened = next(at for at, line in enumerate(lines) if line.startswith("```"))
        fence = lines[opened].removesuffix("text")
        closed = (
            lines.index(
                "This pull request's own gate installs every tool from the proposed"
            )
            - 2
        )
        assert lines[closed] == fence
        assert summary is not None
        # GitHub shows a NUL as U+FFFD, and takes the body with it there.
        said = decoded.load_text(summary.text).replace("\0", "\ufffd")
        assert "\n".join(lines[opened + 1 : closed]) == said.rstrip("\n")
        # Markdown ends a fence at a line of as many backticks or more.
        assert not any(
            line.strip().startswith(fence) for line in lines[opened + 1 : closed]
        )


@given(REPOSITORY, ARTIFACT, LISTED, KEYED, UNSET)
def test_a_follow_adds_and_removes_what_was_handed_over(
    held: prop_held_forge.Held,
    drawn: prop_artifact.Download,
    listed: list[str],
    keyed: str,
    unset: dict[str, str | None],
) -> None:
    """On the head it was written for, and on no other; or nothing at all."""
    before = dict(held.commits[HEAD])
    stale = held.refs[FOLLOWED] != HEAD
    with tempfile.TemporaryDirectory() as scratch:
        step = Step(scratch, drawn, held)
        # lock-follow lists a path or copies its file, never both.
        listed = [path for path in listed if path not in step.locks]
        text = "".join(f"{path}\n" for path in listed)
        lock_follow.deletions(step.candidates).write_text(text)
        step.env["KEY_PASSED"] = keyed
        whole = step.whole and not any(map(propose_mise_lock.lock_path_refusal, listed))
        planned = step.run("plan-follow", unset)
        assert not held.made
        if READS["plan-follow"] & unset.keys() or not whole:
            refusal_is_whole(step, planned)
        else:
            assert (planned.status, planned.err) == (0, "")
            moved = bool(step.locks or listed) and keyed == "true"
            assert step.said() == {"writes": str(moved).lower()}
            step.output.unlink()
        ended = step.run("follow", unset)
        if READS["follow"] & unset.keys() or not whole:
            refusal_is_whole(step, ended)
            return
    if held.struck:
        assert ended.status in {0, 1}
        return
    assert (ended.status, ended.err) == (0, "")
    kept = {path: text for path, text in before.items() if path not in listed}
    assert held.files(FOLLOWED) == (before if stale else kept | step.locks)
    assert held.wrote != stale
