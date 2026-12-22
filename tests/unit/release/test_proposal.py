"""The one proposer, belt/release/proposal.py, a row per branch (#2728).

Each row calls the module's functions in process; the forge is
tests/unit/release/stub_forge.py's stubbed `gh`, first on PATH, which
answers every call and records each one. The two commands that call
the proposer have rows of their own, in test_propose_fuzz_corpus.py
and test_propose_mise_lock.py.
"""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING

import pytest

from belt import findings
from belt.release import proposal
from tests.unit.release import stub_forge

if TYPE_CHECKING:
    from pathlib import Path

REPO = stub_forge.REPO
OID = stub_forge.OID
MAIN = stub_forge.MAIN
BRANCH_HEAD = stub_forge.BRANCH_HEAD
BRANCH = "some-branch"
TITLE = "build: change a thing"
REFUSED_WHOLE = "the artifact is refused whole; nothing is committed"
SIGNED_COMMIT = (
    "api users/org-tag-mint%5Bbot%5D --jq .id --include",
    "api graphql --input - --jq .data.createCommitOnBranch.commit.oid --include",
    f"api repos/{REPO}/commits/{OID} --jq .commit.verification.verified --include",
    (
        f"pr list --repo {REPO} --head {BRANCH} --state open --json number"
        " --jq .[0].number // empty"
    ),
)


def propose(files: dict[str, bytes]) -> None:
    """Propose `files` on BRANCH, as a caller whose step set every input."""
    made = proposal.Proposal(BRANCH, TITLE, "the body", files)
    proposal.propose(REPO, "main", "org-tag-mint", made)


def only_txt(path: str) -> str:
    """Accept a `.txt` file's path, as a caller's rule would.

    Returns:
        The reason, or the empty string for a `.txt` path.

    """
    return "" if path.endswith(".txt") else "not a .txt"


@pytest.fixture
def forge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> stub_forge.Forge:
    """Give each row the stubbed forge, its inputs set.

    Returns:
        The row's Forge.

    """
    stubbed = stub_forge.Forge(tmp_path, monkeypatch, capfd, "proposal")
    stubbed.inputs()
    return stubbed


def test_entries_lists_every_entry_in_byte_order(tmp_path: Path) -> None:
    """Directories and files alike, `t-x` before `t/`."""
    (tmp_path / "t").mkdir()
    (tmp_path / "t" / "abc").write_text("x")
    (tmp_path / "t-x").write_text("x")
    assert [p.relative_to(tmp_path).as_posix() for p in proposal.entries(tmp_path)] == [
        "t",
        "t-x",
        "t/abc",
    ]


def test_entries_never_follows_a_link(tmp_path: Path) -> None:
    """A linked directory is one entry; what it holds is not listed."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "abc").write_text("x")
    root = tmp_path / "root"
    root.mkdir()
    (root / "link").symlink_to(outside)
    assert proposal.entries(root) == [root / "link"]


def test_entries_raises_on_a_directory_it_cannot_read(tmp_path: Path) -> None:
    """An unreadable directory is the walk's OSError, never an empty list."""
    sealed = tmp_path / "sealed"
    sealed.mkdir()
    sealed.chmod(0)
    try:
        with pytest.raises(PermissionError):
            proposal.entries(tmp_path)
    finally:
        sealed.chmod(0o755)


@pytest.mark.parametrize(
    ("path", "why"),
    [
        ("a/../b", "a '..' segment"),
        ("a/..", "a '..' segment"),
        ("./a", "a '.' segment"),
        ("a/b c", "a segment outside [A-Za-z0-9._-]"),
        ("a//b", "a segment outside [A-Za-z0-9._-]"),
        ("a/B-1_2.x", ""),
    ],
)
def test_each_segment_is_held_to_the_grammar(path: str, why: str) -> None:
    """`.` and `..` are named as themselves; any other stray character by rule."""
    assert proposal.segment_refusal(path) == why


def test_an_entry_is_a_regular_file_the_rule_accepts(tmp_path: Path) -> None:
    """A link, a pipe and a refused path are each named; a good file is not."""
    good = tmp_path / "a.txt"
    good.write_text("x")
    link = tmp_path / "link.txt"
    link.symlink_to(good)
    pipe = tmp_path / "pipe.txt"
    os.mkfifo(pipe)
    other = tmp_path / "a.md"
    other.write_text("x")
    rows = (
        (link, "a symbolic link"),
        (pipe, "not a regular file"),
        (other, "not a .txt"),
        (good, ""),
    )
    for entry, why in rows:
        assert proposal.entry_refusal(entry, entry.name, only_txt) == why, entry


def test_check_lists_the_files_in_path_order(tmp_path: Path) -> None:
    """Directories are walked, not listed; each file is its repository path."""
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "b.txt").write_text("x")
    (tmp_path / "a.txt").write_text("x")
    assert proposal.check(tmp_path, only_txt) == ["a.txt", "d/b.txt"]


def test_check_refuses_the_whole_artifact_naming_every_entry(tmp_path: Path) -> None:
    """Two refused entries beside a good one: both named, nothing kept."""
    (tmp_path / "a.txt").write_text("x")
    (tmp_path / "b.md").write_text("x")
    (tmp_path / "c.txt").symlink_to(tmp_path / "a.txt")
    with pytest.raises(findings.RefusedError) as refused:
        proposal.check(tmp_path, only_txt)
    assert str(refused.value) == REFUSED_WHOLE
    assert list(refused.value.detail) == [
        "refused b.md: not a .txt",
        "refused c.txt: a symbolic link",
    ]


def test_check_refuses_an_artifact_with_no_file(tmp_path: Path) -> None:
    """Only directories: nothing to propose."""
    (tmp_path / "d").mkdir()
    with pytest.raises(
        findings.RefusedError,
        match=r"^the artifact holds no file; nothing to propose$",
    ):
        proposal.check(tmp_path, only_txt)


def test_check_refuses_what_is_no_directory(tmp_path: Path) -> None:
    """Absent, or a link to a directory: never read as the artifact."""
    real = tmp_path / "real"
    real.mkdir()
    (real / "a.txt").write_text("x")
    linked = tmp_path / "linked"
    linked.symlink_to(real)
    for candidates in (tmp_path / "absent", linked):
        with pytest.raises(findings.RefusedError) as refused:
            proposal.check(candidates, only_txt)
        assert str(refused.value) == (
            f"{candidates} is not the downloaded artifact directory"
        )


def test_check_refuses_an_artifact_it_cannot_list(tmp_path: Path) -> None:
    """A directory that cannot be read fails by name, never as empty."""
    sealed = tmp_path / "d"
    sealed.mkdir()
    sealed.chmod(0)
    try:
        with pytest.raises(findings.RefusedError) as refused:
            proposal.check(tmp_path, only_txt)
    finally:
        sealed.chmod(0o755)
    assert str(refused.value) == f"could not list {tmp_path}"


def test_holds_a_file_counts_only_a_regular_file(tmp_path: Path) -> None:
    """Absent, empty, a link only: no; a file at any depth: yes."""
    candidates = tmp_path / "candidates"
    assert not proposal.holds_a_file(candidates)
    candidates.mkdir()
    (candidates / "d").mkdir()
    assert not proposal.holds_a_file(candidates)
    (candidates / "link").symlink_to(tmp_path)
    assert not proposal.holds_a_file(candidates)
    (candidates / "d" / "f").write_text("x")
    assert proposal.holds_a_file(candidates)


def test_write_staged_appends_the_step_output(tmp_path: Path) -> None:
    """Both answers, appended in order."""
    outputs = tmp_path / "output"
    proposal.write_staged(outputs, staged=True)
    proposal.write_staged(outputs, staged=False)
    assert outputs.read_text() == "staged=true\nstaged=false\n"


def test_an_absent_branch_is_cut_from_the_default_head(
    forge: stub_forge.Forge,
) -> None:
    """No branch: created at the default branch's head, which is returned."""
    assert proposal.branch_head(REPO, "main", BRANCH) == MAIN
    assert forge.calls() == [
        f"GET repos/{REPO}/git/ref/heads/{BRANCH}",
        f"GET repos/{REPO}/git/ref/heads/main",
        f"POST repos/{REPO}/git/refs",
    ]
    assert forge.capfd.readouterr().out == f"created {BRANCH} at {MAIN}\n"


def test_an_existing_branch_is_built_on(forge: stub_forge.Forge) -> None:
    """The branch exists: its head is returned, never reset."""
    (forge.state / "refs").write_text(f"main {MAIN}\n{BRANCH} {BRANCH_HEAD}\n")
    assert proposal.branch_head(REPO, "main", BRANCH) == BRANCH_HEAD
    assert forge.calls() == [
        f"GET repos/{REPO}/git/ref/heads/{BRANCH}",
        f"GET repos/{REPO}/git/ref/heads/{BRANCH}",
    ]
    assert forge.capfd.readouterr().out == (
        f"{BRANCH} exists at {BRANCH_HEAD}; adding to it\n"
    )


def test_a_proposal_opens_its_pull_request(forge: stub_forge.Forge) -> None:
    """One signed commit of every file, then the PR opened, named by branch."""
    propose({"b/x": b"two", "a": b"one"})
    assert forge.added() == {"b/x": b"two", "a": b"one"}
    sent = forge.commit()
    assert sent["expectedHeadOid"] == MAIN
    assert forge.argv()[3:] == [
        *SIGNED_COMMIT,
        (
            f"pr create --repo {REPO} --head {BRANCH} --base main"
            f" --title {TITLE} --body <body>"
        ),
    ]
    assert (forge.state / "body").read_text() == "the body"
    assert forge.capfd.readouterr().out == (
        f"created {BRANCH} at {MAIN}\n"
        f"committed {OID} to {BRANCH}, signature verified\n"
        f"https://github.com/{REPO}/pull/18\n"
        "opened the some branch PR\n"
    )


def test_a_proposal_updates_the_open_pull_request(forge: stub_forge.Forge) -> None:
    """An open PR from the branch is edited, never a second one opened."""
    (forge.state / "refs").write_text(f"main {MAIN}\n{BRANCH} {BRANCH_HEAD}\n")
    (forge.state / "open").write_text("17\n")
    propose({"a": b"one"})
    assert forge.commit()["expectedHeadOid"] == BRANCH_HEAD
    assert forge.argv()[-1] == (
        f"pr edit 17 --repo {REPO} --title {TITLE} --body <body>"
    )
    assert forge.capfd.readouterr().out.endswith(
        f"https://github.com/{REPO}/pull/17\nupdated PR #17\n"
    )


def test_an_unsigned_commit_is_named_by_the_branch(forge: stub_forge.Forge) -> None:
    """The commit's noun is the branch's words."""
    (forge.state / "verified").write_text("false\n")
    with pytest.raises(findings.RefusedError) as refused:
        propose({"a": b"one"})
    assert str(refused.value) == (
        f"some branch commit {OID} is unsigned; the PR would be unmergeable"
    )
    assert "pr list" not in forge.calls()


@pytest.mark.parametrize("failing", ["list", "create", "edit"])
def test_a_failed_pr_call_is_refused_by_name(
    forge: stub_forge.Forge, failing: str
) -> None:
    """Gh says why; the refusal names the subcommand and its status."""
    if failing == "edit":
        (forge.state / "open").write_text("17\n")
    (forge.state / f"pr-fails-{failing}").write_text("")
    with pytest.raises(
        findings.RefusedError, match=rf"^gh pr {re.escape(failing)} exited 1$"
    ):
        propose({"a": b"one"})
    assert "PR" not in forge.capfd.readouterr().out
