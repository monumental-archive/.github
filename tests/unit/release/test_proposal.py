"""The one proposer, belt/release/proposal.py, a row per branch (#2728).

Each row calls the module's functions in process; the forge is
tests/unit/release/stub_forge.py's stubbed `gh`, first on PATH, which
answers every call and records each one. The two commands that call
the proposer have rows of their own, in test_propose_fuzz_corpus.py
and test_propose_mise_lock.py.
"""

from __future__ import annotations

import json
import os
import re
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings
from belt.release import proposal
from tests.unit.release import stub_forge

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

REPO = stub_forge.REPO
OID = stub_forge.OID
MAIN = stub_forge.MAIN
BRANCH_HEAD = stub_forge.BRANCH_HEAD
BRANCH = "some-branch"
TITLE = "build: change a thing"
REFUSED_WHOLE = "the artifact is refused whole; nothing is committed"
NEXT = f"{BRANCH}-next"
AT = proposal.Job(REPO, "main", "org-tag-mint", "https://github.example/run/1")
PULLS = (
    f"api repos/{REPO}/pulls?state=open&base=main"
    f"&head=monumental-archive:{BRANCH} --jq .[].number --include"
)
BASE = (
    (
        f"api repos/{REPO}/git/matching-refs/heads/main"
        ' --jq .[] | select(.ref == "refs/heads/main") | .object.sha --include'
    ),
    f"api repos/{REPO}/git/trees/{MAIN}?recursive=1 --include",
)
SIGNED_COMMIT = (
    "api users/org-tag-mint%5Bbot%5D --jq .id --include",
    "api graphql --input - --jq .data.createCommitOnBranch.commit.oid --include",
    f"api repos/{REPO}/commits/{OID} --jq .commit.verification.verified --include",
)


def head_read(branch: str) -> str:
    """Spell the read of a branch's head.

    Returns:
        Its argv, one line.

    """
    return (
        f"api repos/{REPO}/git/matching-refs/heads/{branch}"
        f' --jq .[] | select(.ref == "refs/heads/{branch}") | .object.sha --include'
    )


def created(branch: str, oid: str) -> str:
    """Spell a branch's creation at a commit.

    Returns:
        Its argv, one line.

    """
    return (
        f"api repos/{REPO}/git/refs --method POST"
        f" -f ref=refs/heads/{branch} -f sha={oid} --include"
    )


def moved(branch: str, oid: str) -> str:
    """Spell a branch's move to a commit, by force.

    Returns:
        Its argv, one line.

    """
    return (
        f"api repos/{REPO}/git/refs/heads/{branch} --method PATCH"
        f" -f sha={oid} -F force=true --include"
    )


def deleted(branch: str) -> str:
    """Spell a branch's deletion.

    Returns:
        Its argv, one line.

    """
    return f"api repos/{REPO}/git/refs/heads/{branch} --method DELETE --include"


def propose(files: dict[str, bytes]) -> None:
    """Propose `files` on BRANCH, as a caller whose step set every input."""
    proposal.propose(AT, proposal.Proposal(BRANCH, TITLE, "the body", files))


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
    store: standins.Store,
) -> stub_forge.Forge:
    """Give each row the stubbed forge, its inputs set.

    Returns:
        The row's Forge.

    """
    stubbed = stub_forge.Forge(tmp_path, monkeypatch, capfd, "proposal", store)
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
    (tmp_path / "d" / "b.txt").write_text("two")
    (tmp_path / "a.txt").write_text("one")
    assert list(proposal.check(tmp_path, only_txt).items()) == [
        ("a.txt", b"one"),
        ("d/b.txt", b"two"),
    ]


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


def test_check_lists_nothing_in_an_artifact_with_no_file(tmp_path: Path) -> None:
    """Only directories: no file, which is an answer and no refusal."""
    (tmp_path / "d").mkdir()
    assert proposal.check(tmp_path, only_txt) == {}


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


def test_check_names_a_file_it_cannot_read(tmp_path: Path) -> None:
    """Beside one the rule refuses: both named, and no `PermissionError` (#3650)."""
    (tmp_path / "a.md").write_text("x")
    sealed = tmp_path / "b.txt"
    sealed.write_text("x")
    sealed.chmod(0)
    with pytest.raises(findings.RefusedError) as refused:
        proposal.check(tmp_path, only_txt)
    assert str(refused.value) == REFUSED_WHOLE
    assert list(refused.value.detail) == [
        "refused a.md: not a .txt",
        "refused b.txt: a file that cannot be read",
    ]


def test_a_handed_over_text_is_read_or_refused_by_name(tmp_path: Path) -> None:
    """A file's text; a link, a directory and an unreadable file named (#3650)."""
    good = tmp_path / "good"
    good.write_text("said\n")
    assert proposal.handed_text(good, "the word") == "said\n"
    link = tmp_path / "link"
    link.symlink_to(good)
    sealed = tmp_path / "sealed"
    sealed.write_text("x")
    sealed.chmod(0)
    for file, why in (
        (link, "is not the word"),
        (tmp_path, "is not the word"),
        (sealed, "cannot be read"),
    ):
        with pytest.raises(findings.RefusedError) as refused:
            proposal.handed_text(file, "the word")
        assert str(refused.value) == f"{file} {why}; nothing is committed"


def test_an_artifact_never_downloaded_is_made_empty(tmp_path: Path) -> None:
    """Its directory and the one above; one already there keeps its files."""
    candidates = tmp_path / "never" / "downloaded"
    proposal.make_absent(candidates)
    assert list(candidates.iterdir()) == []
    (candidates / "a.txt").write_text("one")
    proposal.make_absent(candidates)
    assert proposal.check(candidates, only_txt) == {"a.txt": b"one"}


def test_what_is_no_directory_is_left_for_check_to_refuse(tmp_path: Path) -> None:
    """A file, and a link to nothing: neither raises, neither is replaced (#3650)."""
    file = tmp_path / "file"
    file.write_text("x")
    dangling = tmp_path / "dangling"
    dangling.symlink_to(tmp_path / "absent")
    for candidates in (file, dangling):
        proposal.make_absent(candidates)
        with pytest.raises(findings.RefusedError) as refused:
            proposal.check(candidates, only_txt)
        assert str(refused.value) == (
            f"{candidates} is not the downloaded artifact directory"
        )
    assert not (tmp_path / "absent").exists()


def test_write_outputs_appends_each_step_output(tmp_path: Path) -> None:
    """Both answers, one line each, after what the step already wrote."""
    outputs = tmp_path / "output"
    outputs.write_text("before=1\n")
    proposal.write_outputs(outputs, staged=True, reported=False)
    assert outputs.read_text() == "before=1\nstaged=true\nreported=false\n"


@pytest.mark.parametrize(
    ("text", "oid"),
    [
        (b"", "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"),
        (b"x\n", "587be6b4c3f93f93c489c0111bba5596147a26cb"),
    ],
)
def test_a_blob_id_is_gits(text: bytes, oid: str) -> None:
    """The ids `git hash-object` prints for the same bytes."""
    assert proposal.blob_id(text) == oid


def test_a_tree_s_regular_files_are_listed(forge: stub_forge.Forge) -> None:
    """Executable or not; a directory, a link and a submodule are not files."""
    modes = {
        "a": "100644",
        "bin/run": "100755",
        "bin": "040000",
        "link": "120000",
        "module": "160000",
    }
    tree = [{"path": path, "mode": mode, "sha": path} for path, mode in modes.items()]
    (forge.state / f"tree-{OID}").write_text(
        json.dumps({"truncated": False, "tree": tree})
    )
    assert proposal.blobs(REPO, OID) == {"a": "a", "bin/run": "bin/run"}


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (
            '{"truncated": true, "tree": []}',
            f"the forge returned the tree of {OID} truncated; nothing is written",
        ),
        ("[]", f"the tree of {OID} is not an object"),
        ('{"tree": []}', f"the tree of {OID}'s truncated is not a boolean"),
        ('{"truncated": false}', f"the tree of {OID} is not a list"),
        (
            '{"truncated": false, "tree": [1]}',
            f"an entry of the tree of {OID} is not an object",
        ),
        (
            '{"truncated": false, "tree": [{}]}',
            f"a path of the tree of {OID} is not a string",
        ),
        (
            '{"truncated": false, "tree": [{"path": "a", "mode": "100644"}]}',
            "the blob id of a is not a string",
        ),
    ],
)
def test_a_tree_not_whole_is_refused(
    forge: stub_forge.Forge, answer: str, why: str
) -> None:
    """A file a truncated tree holds would read as absent, so none is read."""
    (forge.state / f"tree-{OID}").write_text(answer)
    with pytest.raises(findings.RefusedError) as refused:
        proposal.blobs(REPO, OID)
    assert str(refused.value) == why


def test_a_blob_is_its_bytes(forge: stub_forge.Forge) -> None:
    """Decoded from the forge's base64, which breaks its lines."""
    text = bytes(range(256))
    forge.branch(BRANCH, BRANCH_HEAD, {"a": text})
    oid = proposal.blob_id(text)
    assert proposal.blob(REPO, "a", oid) == text
    assert forge.argv() == [f"api repos/{REPO}/git/blobs/{oid} --jq .content --include"]


@pytest.mark.parametrize("answer", ["abc", "{!}YWJj", "\u00e9"])
def test_a_blob_that_is_not_base64_is_refused(
    forge: stub_forge.Forge, answer: str
) -> None:
    """Cut short, with characters base64 has not, or not ASCII (#3650).

    The second was read as the bytes `abc`, its other characters dropped.
    """
    (forge.state / f"blob-{OID}").write_text(f"{answer}\n")
    with pytest.raises(findings.RefusedError) as refused:
        proposal.blob(REPO, "fuzz/corpus/t/a", OID)
    assert str(refused.value) == (
        f"the forge's answer for fuzz/corpus/t/a, blob {OID}, is not base64"
    )


def test_a_blob_the_forge_refuses_is_named_by_its_path(
    forge: stub_forge.Forge,
) -> None:
    """The path a reader knows, beside the id that was asked for."""
    (forge.state / "refuse").write_text(f"GET repos/{REPO}/git/blobs/{OID}\n")
    with pytest.raises(findings.RefusedError) as refused:
        proposal.blob(REPO, "fuzz/corpus/t/a", OID)
    assert str(refused.value) == f"could not read fuzz/corpus/t/a, blob {OID}"


def test_there_is_something_to_write_with_a_file_or_a_branch(
    forge: stub_forge.Forge,
) -> None:
    """A file to propose, or an old proposal to end; else nothing."""
    assert not proposal.writes(REPO, BRANCH, {})
    assert forge.argv() == [head_read(BRANCH)]
    assert proposal.writes(REPO, BRANCH, {"a": b"one"})
    forge.branch(BRANCH, BRANCH_HEAD, {})
    assert proposal.writes(REPO, BRANCH, {})


def test_a_proposal_is_one_commit_on_the_default_branch_s_head(
    forge: stub_forge.Forge,
) -> None:
    """Built beside the branch, then moved to; never through main's head (#3257)."""
    forge.branch(BRANCH, BRANCH_HEAD, {"old": b"gone"})
    (forge.state / "open").write_text("17\n")
    propose({"b/x": b"two", "a": b"one"})
    assert forge.added() == {"b/x": b"two", "a": b"one"}
    sent = forge.commit()
    assert sent["expectedHeadOid"] == MAIN
    assert decoded.as_object(sent["branch"], "branch")["branchName"] == NEXT
    changes = decoded.as_object(sent["fileChanges"], "fileChanges")
    assert changes["deletions"] == []
    assert forge.argv() == [
        *BASE,
        head_read(NEXT),
        created(NEXT, MAIN),
        *SIGNED_COMMIT,
        head_read(BRANCH),
        moved(BRANCH, OID),
        deleted(NEXT),
        PULLS,
        f"pr edit 17 --repo {REPO} --title {TITLE} --body-file -",
    ]
    assert (forge.state / "body").read_text() == "the body"
    assert forge.capfd.readouterr().out == (
        f"{BRANCH} is {MAIN} plus {OID}, signature verified\nupdated PR #17\n"
    )


def test_an_absent_branch_is_created_at_the_commit(forge: stub_forge.Forge) -> None:
    """No branch: created at the new commit, and its pull request opened."""
    propose({"a": b"one"})
    assert forge.argv()[-5:] == [
        head_read(BRANCH),
        created(BRANCH, OID),
        deleted(NEXT),
        PULLS,
        (
            f"pr create --repo {REPO} --head {BRANCH} --base main"
            f" --title {TITLE} --body-file -"
        ),
    ]
    assert forge.capfd.readouterr().out == (
        f"{BRANCH} is {MAIN} plus {OID}, signature verified\n"
        f"opened https://github.com/{REPO}/pull/18\n"
    )


def test_a_nul_in_the_words_is_proposed(forge: stub_forge.Forge) -> None:
    """In the title and the body, where no argument holds one: U+FFFD (#3721)."""
    proposal.propose(AT, proposal.Proposal(BRANCH, "a\0b", "c\0d\n", {"a": b"one"}))
    assert forge.argv()[-1] == (
        f"pr create --repo {REPO} --head {BRANCH} --base main"
        " --title a\ufffdb --body-file -"
    )
    assert (forge.state / "body").read_text() == "c\ufffdd\n"


def test_a_next_branch_left_by_a_dead_run_is_moved(
    forge: stub_forge.Forge,
) -> None:
    """Moved by force to today's head, before the commit is made (#3474)."""
    forge.branch(NEXT, BRANCH_HEAD, {})
    propose({"a": b"one"})
    assert forge.argv()[2:5] == [
        head_read(NEXT),
        moved(NEXT, MAIN),
        SIGNED_COMMIT[0],
    ]


def test_a_file_the_default_branch_holds_byte_for_byte_is_left_out(
    forge: stub_forge.Forge,
) -> None:
    """The same bytes at the same path; other bytes, or another path, stay."""
    forge.branch("main", MAIN, {"same": b"one", "changed": b"old"})
    propose({"same": b"one", "changed": b"new", "moved": b"one"})
    assert forge.added() == {"changed": b"new", "moved": b"one"}


def test_nothing_left_closes_the_open_pull_request_and_deletes_the_branch(
    forge: stub_forge.Forge,
) -> None:
    """One comment, naming the run; no commit is made."""
    forge.branch("main", MAIN, {"a": b"one"})
    forge.branch(BRANCH, BRANCH_HEAD, {"a": b"one"})
    (forge.state / "open").write_text("17\n")
    propose({"a": b"one"})
    assert forge.argv() == [
        *BASE,
        head_read(BRANCH),
        PULLS,
        f"pr close 17 --repo {REPO} --comment <comment>",
        deleted(BRANCH),
    ]
    assert (forge.state / "comment").read_text() == (
        "main needs nothing this proposed any more;"
        " closed by https://github.example/run/1"
    )
    assert forge.capfd.readouterr().out == (
        f"closed PR #17\ndeleted {BRANCH}: nothing is left to propose\n"
    )


def test_nothing_left_and_no_branch_writes_nothing(forge: stub_forge.Forge) -> None:
    """Three reads, and a line saying so."""
    propose({})
    assert forge.argv() == [*BASE, head_read(BRANCH)]
    assert forge.capfd.readouterr().out == (
        f"nothing to propose, and there is no branch {BRANCH}\n"
    )


def test_nothing_left_and_a_branch_with_no_pull_request_deletes_the_branch(
    forge: stub_forge.Forge,
) -> None:
    """Its pull request was closed by hand: the branch goes, with no comment."""
    forge.branch(BRANCH, BRANCH_HEAD, {"a": b"one"})
    propose({})
    assert forge.argv() == [*BASE, head_read(BRANCH), PULLS, deleted(BRANCH)]
    assert forge.capfd.readouterr().out == (
        f"deleted {BRANCH}: nothing is left to propose\n"
    )


def test_a_refused_read_of_the_open_pull_request_is_named(
    forge: stub_forge.Forge,
) -> None:
    """The finding says whose pull requests could not be listed."""
    pulls = f"repos/{REPO}/pulls?state=open&base=main&head=monumental-archive:{BRANCH}"
    (forge.state / "refuse").write_text(f"GET {pulls}\n")
    with pytest.raises(findings.RefusedError) as refused:
        proposal.open_pull(REPO, "main", BRANCH)
    assert str(refused.value) == (
        f"could not list the pull requests open from {BRANCH}"
    )


def test_a_branch_s_name_is_quoted_in_the_address(forge: stub_forge.Forge) -> None:
    """A `#` cut the address before `head`, so any open pull request answered."""
    proposal.open_pull(REPO, "release#1", "a&b/c")
    assert forge.argv() == [
        (
            f"api repos/{REPO}/pulls?state=open&base=release%231"
            "&head=monumental-archive:a%26b/c --jq .[].number --include"
        )
    ]


def test_a_repository_with_no_owner_is_the_forge_s_to_refuse(
    forge: stub_forge.Forge,
) -> None:
    """Asked for as it is given; it ended in a `ValueError` (#3650)."""
    asked = f"repos/under-test/pulls?state=open&base=main&head=under-test:{BRANCH}"
    (forge.state / "refuse").write_text(f"GET {asked}\n")
    with pytest.raises(findings.RefusedError, match=r"^could not list the pull"):
        proposal.open_pull("under-test", "main", BRANCH)
    assert forge.calls() == [f"GET {asked}"]


def test_an_unsigned_commit_is_named_and_the_branch_never_moved(
    forge: stub_forge.Forge,
) -> None:
    """The commit's noun is the branch's words."""
    (forge.state / "verified").write_text("false\n")
    with pytest.raises(findings.RefusedError) as refused:
        propose({"a": b"one"})
    assert str(refused.value) == (
        f"some branch commit {OID} is unsigned; the PR would be unmergeable"
    )
    assert forge.argv()[-1] == SIGNED_COMMIT[-1]


@pytest.mark.parametrize("failing", ["create", "edit", "close"])
def test_a_failed_pr_call_is_refused_by_name(
    forge: stub_forge.Forge, failing: str
) -> None:
    """Gh says why; the refusal names the subcommand and its status."""
    if failing != "create":
        forge.branch(BRANCH, BRANCH_HEAD, {})
        (forge.state / "open").write_text("17\n")
    (forge.state / f"pr-fails-{failing}").write_text("")
    with pytest.raises(
        findings.RefusedError, match=rf"^gh pr {re.escape(failing)} exited 1$"
    ):
        propose({} if failing == "close" else {"a": b"one"})
    assert forge.calls()[-1] == f"pr {failing}"
    assert "PR" not in forge.capfd.readouterr().out


# Each input `job` reads, in order, and its refusal.
JOB_INPUTS = {
    "GH_TOKEN": "GH_TOKEN must be set (the propose App token)",
    "GITHUB_REPOSITORY": "GITHUB_REPOSITORY must be set",
    "DEFAULT_BRANCH": "DEFAULT_BRANCH must be set",
    "APP_SLUG": "APP_SLUG must be set (the create-github-app-token app-slug output)",
    "GITHUB_SERVER_URL": "GITHUB_SERVER_URL must be set",
    "GITHUB_RUN_ID": "GITHUB_RUN_ID must be set",
}


@pytest.mark.parametrize("first", list(JOB_INPUTS))
def test_the_first_job_input_not_set_is_the_one_named(
    forge: stub_forge.Forge, first: str
) -> None:
    """An input and every later one unset: it is the one refused."""
    names = list(JOB_INPUTS)
    forge.inputs(*names[names.index(first) :])
    with pytest.raises(findings.RefusedError) as refused:
        proposal.job()
    assert str(refused.value) == JOB_INPUTS[first]


@pytest.mark.usefixtures("forge")
def test_a_job_names_its_run() -> None:
    """Every input set: the job, its run spelled as the forge serves it."""
    assert proposal.job() == proposal.Job(
        REPO,
        "main",
        "org-tag-mint",
        f"https://github.example/{REPO}/actions/runs/99",
    )
