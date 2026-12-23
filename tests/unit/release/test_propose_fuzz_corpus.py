"""`belt propose-fuzz-corpus` against a stubbed forge (#1897).

The command turns the scheduled search's artifact into a pull request.
The artifact was written by the job that ran the repository's code, so
the rows that matter most are its refusals: a path outside the two
corpus shapes, a `..` segment and a symbolic link each refuse the whole
artifact, by name, with nothing committed. Each row runs `main` in
process against tests/unit/release/stub_forge.py's stubbed `gh`, first on
PATH, which answers every call and records each one, so a row asserts
exactly what was written.

The signed commit is belt/release/forge.py's; its own rows are in
test_forge.py. The two here hold that this command fails red,
naming its commit, when the forge's answer is not a signed commit.

Each row asserts the message, not just the exit status.
"""

from __future__ import annotations

import base64
import os
import shutil
import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded
from belt.release import forge as release_forge
from belt.release import propose_fuzz_corpus
from tests.support import shared as support
from tests.unit.release import stub_forge

if TYPE_CHECKING:
    from pathlib import Path

COMMAND = "propose-fuzz-corpus"
REPO = stub_forge.REPO
OID = stub_forge.OID
MAIN = stub_forge.MAIN
BRANCH_HEAD = stub_forge.BRANCH_HEAD
OUTSIDE = (
    "outside fuzz/corpus/<target>/<file> and <dirs>/testdata/fuzz/Fuzz<Name>/<file>"
)

PROPOSED: tuple[str, ...] = (
    f"GET repos/{REPO}/git/ref/heads/fuzz-corpus",
    f"GET repos/{REPO}/git/ref/heads/main",
    f"POST repos/{REPO}/git/refs",
    "GET users/org-tag-mint%5Bbot%5D",
    "graphql createCommitOnBranch",
    f"GET repos/{REPO}/commits/{OID}",
    "pr list",
    "pr create",
)

TITLE = "test(fuzz): add inputs that reach new code"
# The argv of the calls every proposal makes past the branch: the bot
# user's read, the signed commit (forge.py's), and the open PR's read.
SIGNED_COMMIT: tuple[str, ...] = (
    "api users/org-tag-mint%5Bbot%5D --jq .id --include",
    "api graphql --input - --jq .data.createCommitOnBranch.commit.oid --include",
    f"api repos/{REPO}/commits/{OID} --jq .commit.verification.verified --include",
)
PR_LIST: tuple[str, ...] = (
    (
        f"pr list --repo {REPO} --head fuzz-corpus --state open --json number"
        " --jq .[0].number // empty"
    ),
)


class Forge(stub_forge.Forge):
    """The stubbed forge, with the summaries tree the fuzz job hands over."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Lay out the stub and the artifact, then one runner's summary."""
        super().__init__(tmp_path, monkeypatch, capfd, COMMAND)
        self.summaries = self.tmp / "summaries"
        self.summaries.mkdir()
        (self.summaries / "rust-parse_marker.md").write_text(
            "- `parse_marker`: corpus 10% to 11%\n"
        )
        self.env["SUMMARIES"] = str(self.summaries)


@pytest.fixture
def forge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Forge:
    """Give each row its own Forge.

    Returns:
        The row's Forge.

    """
    return Forge(tmp_path, monkeypatch, capfd)


# Each mode's inputs in the order it reads them, and each one's refusal.
MODE_INPUTS = {
    "handover": ("SUMMARY", "GITHUB_STEP_SUMMARY", "CANDIDATES", "GITHUB_OUTPUT"),
    "staged": ("CANDIDATES", "GITHUB_OUTPUT"),
    "check": ("CANDIDATES",),
    "propose": (
        "CANDIDATES",
        "GH_TOKEN",
        "GITHUB_REPOSITORY",
        "DEFAULT_BRANCH",
        "APP_SLUG",
        "SUMMARIES",
    ),
}
REFUSALS = {
    "SUMMARY": "SUMMARY must be set",
    "GITHUB_STEP_SUMMARY": "GITHUB_STEP_SUMMARY must be set",
    "CANDIDATES": (
        "CANDIDATES must be set (the downloaded fuzz-corpus-candidates artifact)"
    ),
    "GITHUB_OUTPUT": "GITHUB_OUTPUT must be set",
    "GH_TOKEN": "GH_TOKEN must be set (the release App token)",
    "GITHUB_REPOSITORY": "GITHUB_REPOSITORY must be set",
    "DEFAULT_BRANCH": "DEFAULT_BRANCH must be set",
    "APP_SLUG": "APP_SLUG must be set (the create-github-app-token app-slug output)",
    "SUMMARIES": "SUMMARIES must be set (the downloaded fuzz-corpus-summary-* tree)",
}


@pytest.mark.parametrize(
    ("mode", "first"),
    [(mode, name) for mode, names in MODE_INPUTS.items() for name in names],
)
def test_the_first_input_not_set_is_the_one_named(
    forge: Forge, mode: str, first: str
) -> None:
    """An input and every later one unset: it is named, before any other act."""
    summary = forge.tmp / "summary.md"
    summary.write_text("- `parse_marker`: 1 kept\n")
    page = forge.tmp / "page"
    forge.env |= {"SUMMARY": str(summary), "GITHUB_STEP_SUMMARY": str(page)}
    forge.plant("fuzz/corpus/parse_marker/abc")
    names = MODE_INPUTS[mode]
    status, out, err = forge.run(mode, *names[names.index(first) :])
    assert (status, out, err) == (1, "", f"{COMMAND}: {REFUSALS[first]}\n")
    assert forge.calls() == []
    assert not page.exists()
    assert not (forge.tmp / "output").exists()


def test_a_mode_is_required(forge: Forge) -> None:
    """No mode is argparse's usage error, listing the four."""
    with pytest.raises(SystemExit) as stopped:
        propose_fuzz_corpus.main([])
    assert stopped.value.code == support.USAGE
    assert "{handover,staged,check,propose}" in forge.capfd.readouterr().err


def test_the_help_names_every_mode(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, the description, then each mode and what it does."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as stopped:
        propose_fuzz_corpus.main(["--help"])
    out, err = forge.capfd.readouterr()
    assert (stopped.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[:10] == [
        "usage: belt propose-fuzz-corpus [-h] {handover,staged,check,propose} ...",
        "",
        "Propose what the scheduled fuzz search kept as a PR",
        "",
        "positional arguments:",
        "{handover,staged,check,propose}",
        "handover (a fuzz runner) say whether it staged",
        "staged (propose) say whether any runner did",
        "check refuse any entry outside the corpus shapes",
        "propose check, then commit and open the PR",
    ]


def test_a_path_outside_the_corpus_shapes_is_refused_by_name(forge: Forge) -> None:
    """A workflow file beside a good seed: the whole artifact is refused."""
    forge.plant("fuzz/corpus/parse_marker/abc")
    forge.plant(".github/workflows/x.yml")
    status, out, err = forge.run("propose")
    assert status == 1, out
    assert err == (
        f"{COMMAND}: the artifact is refused whole; nothing is committed\n"
        f"  refused .github/workflows/x.yml: {OUTSIDE}\n"
    )
    assert forge.calls() == []


def test_every_refused_path_is_named(forge: Forge) -> None:
    """Two paths outside the shapes: each is said before the artifact goes."""
    forge.plant("fuzz/corpus/parse_marker/abc")
    forge.plant(".github/workflows/x.yml")
    forge.plant("src/lib.rs")
    status, out, err = forge.run("check")
    assert status == 1, out
    assert err == (
        f"{COMMAND}: the artifact is refused whole; nothing is committed\n"
        f"  refused .github/workflows/x.yml: {OUTSIDE}\n"
        f"  refused src/lib.rs: {OUTSIDE}\n"
    )


def test_a_link_to_a_directory_is_refused_and_never_entered(forge: Forge) -> None:
    """A linked directory is one refused entry; what it holds is not listed."""
    outside = forge.tmp / "outside"
    outside.mkdir()
    (outside / "abc").write_text("x")
    (forge.artifact / "fuzz/corpus").mkdir(parents=True)
    (forge.artifact / "fuzz/corpus/t").symlink_to(outside)
    status, out, err = forge.run("check")
    assert status == 1, out
    assert err == (
        f"{COMMAND}: the artifact is refused whole; nothing is committed\n"
        f"  refused fuzz/corpus/t: a symbolic link\n"
    )


def test_a_symbolic_link_is_refused_by_name(forge: Forge) -> None:
    """A link at a corpus path is refused, and nothing is committed."""
    (forge.artifact / "fuzz/corpus/t").mkdir(parents=True)
    (forge.artifact / "fuzz/corpus/t/abc").symlink_to("/etc/passwd")
    status, out, err = forge.run("propose")
    assert status == 1, out
    assert err == (
        f"{COMMAND}: the artifact is refused whole; nothing is committed\n"
        f"  refused fuzz/corpus/t/abc: a symbolic link\n"
    )
    assert forge.calls() == []


def test_a_file_that_is_not_regular_is_refused_by_name(forge: Forge) -> None:
    """A named pipe at a corpus path is no file to commit."""
    (forge.artifact / "fuzz/corpus/t").mkdir(parents=True)
    os.mkfifo(forge.artifact / "fuzz/corpus/t/abc")
    status, out, err = forge.run("check")
    assert status == 1, out
    assert err == (
        f"{COMMAND}: the artifact is refused whole; nothing is committed\n"
        f"  refused fuzz/corpus/t/abc: not a regular file\n"
    )


def test_a_candidates_path_that_is_no_directory_is_refused(forge: Forge) -> None:
    """Absent, or a link to a directory: never read as the artifact."""
    linked = forge.tmp / "linked"
    linked.symlink_to(forge.artifact)
    for candidates in (forge.tmp / "absent", linked):
        forge.env["CANDIDATES"] = str(candidates)
        status, out, err = forge.run("check")
        assert status == 1, out
        assert err == (
            f"{COMMAND}: {candidates} is not the downloaded artifact directory\n"
        )


def test_an_artifact_that_cannot_be_listed_is_refused(forge: Forge) -> None:
    """A directory the reader cannot open fails by name, never as empty."""
    sealed = forge.artifact / "fuzz"
    sealed.mkdir()
    sealed.chmod(0)
    try:
        status, out, err = forge.run("check")
    finally:
        sealed.chmod(0o755)
    assert status == 1, out
    assert err == f"{COMMAND}: could not list {forge.artifact}\n"


def test_each_path_is_held_to_the_corpus_shapes() -> None:
    """No filesystem entry is named `..`, so the reader is held directly."""
    rows = (
        ("fuzz/corpus/../x", "a '..' segment"),
        ("fuzz/corpus/t/..", "a '..' segment"),
        ("a/./testdata/fuzz/FuzzX/f", "a '.' segment"),
        ("fuzz/corpus/t/a b", "a segment outside [A-Za-z0-9._-]"),
        ("fuzz/corpus/t/x/y", OUTSIDE),
        ("fuzz/corpus/t", OUTSIDE),
        ("testdata/fuzz/Fuzz-x/abc", OUTSIDE),
        ("fuzz/corpus/t/abc", ""),
        ("internal/policy/testdata/fuzz/FuzzLoad/crash-abc", ""),
        ("testdata/fuzz/FuzzLoad/abc", ""),
        ("testdata/fuzz/Fuzz/abc", ""),
    )
    for path, why in rows:
        assert why == propose_fuzz_corpus.corpus_path_refusal(path), path


def test_an_empty_artifact_proposes_nothing(forge: Forge) -> None:
    """No file: refused before any call."""
    (forge.artifact / "fuzz/corpus/t").mkdir(parents=True)
    status, out, err = forge.run("check")
    assert status == 1, out
    assert err == f"{COMMAND}: the artifact holds no file; nothing to propose\n"
    assert forge.calls() == []


def test_a_checked_artifact_is_counted(forge: Forge) -> None:
    """Every file at a corpus path: the count is said, and nothing called."""
    forge.plant("fuzz/corpus/parse_marker/abc")
    forge.plant("testdata/fuzz/FuzzLoad/f1")
    status, out, err = forge.run("check")
    assert status == 0, err
    assert out == ("the artifact holds 2 corpus file(s), every one at a corpus path\n")
    assert forge.calls() == []


def test_a_new_branch_is_cut_from_the_default_head(forge: Forge) -> None:
    """No fuzz-corpus: created at main's head, committed, PR opened."""
    forge.plant("fuzz/corpus/parse_marker/abc", "raise")
    forge.plant(
        "internal/policy/testdata/fuzz/FuzzLoad/crash-f00d", "go test fuzz v1\n"
    )
    status, out, err = forge.run("propose")
    assert status == 0, err
    assert list(PROPOSED) == forge.calls()
    assert out == (
        f"created fuzz-corpus at {MAIN}\n"
        f"committed {OID} to fuzz-corpus, signature verified\n"
        f"https://github.com/{REPO}/pull/18\n"
        "opened the fuzz corpus PR\n"
    )
    sent = forge.commit()
    assert sent["expectedHeadOid"] == MAIN
    assert [
        f"api repos/{REPO}/git/ref/heads/fuzz-corpus",
        f"api repos/{REPO}/git/ref/heads/main --jq .object.sha --include",
        (
            f"api repos/{REPO}/git/refs --method POST"
            f" -f ref=refs/heads/fuzz-corpus -f sha={MAIN} --include"
        ),
        *SIGNED_COMMIT,
        *PR_LIST,
        (
            f"pr create --repo {REPO} --head fuzz-corpus --base main"
            f" --title {TITLE} --body <body>"
        ),
    ] == forge.argv()
    branch = decoded.as_object(sent["branch"], "branch")
    assert branch["repositoryNameWithOwner"] == REPO
    assert branch["branchName"] == "fuzz-corpus"
    message = decoded.as_object(sent["message"], "message")
    assert message["headline"] == TITLE
    assert message["body"] == (
        "Signed-off-by: org-tag-mint[bot]"
        " <4242+org-tag-mint[bot]@users.noreply.github.com>"
    )
    changes = decoded.as_object(sent["fileChanges"], "fileChanges")
    added = [
        decoded.as_object(entry, "addition")
        for entry in decoded.as_array(changes["additions"], "additions")
    ]
    assert [decoded.as_str(entry["path"], "path") for entry in added] == [
        "fuzz/corpus/parse_marker/abc",
        "internal/policy/testdata/fuzz/FuzzLoad/crash-f00d",
    ]
    assert [
        base64.b64encode(b"raise").decode(),
        base64.b64encode(b"go test fuzz v1\n").decode(),
    ] == [decoded.as_str(entry["contents"], "contents") for entry in added]
    assert not decoded.as_array(changes["deletions"], "deletions")
    assert (forge.state / "body").read_text() == (
        "The scheduled fuzz search kept these inputs (#1897):\n\n"
        "each raised its target's corpus coverage, or crashed it.\n\n"
        "- `parse_marker`: corpus 10% to 11%\n\n"
        "A crash- file keeps the gate red until its fix is pushed here."
    )


def test_an_unmerged_proposal_is_built_on_and_its_pr_updated(forge: Forge) -> None:
    """fuzz-corpus exists: committed on its head, the open PR edited."""
    forge.plant("fuzz/corpus/parse_marker/abc")
    (forge.state / "refs").write_text(f"main {MAIN}\nfuzz-corpus {BRANCH_HEAD}\n")
    (forge.state / "open").write_text("17\n")
    status, out, err = forge.run("propose")
    assert status == 0, err
    assert forge.commit()["expectedHeadOid"] == BRANCH_HEAD
    assert [
        f"api repos/{REPO}/git/ref/heads/fuzz-corpus",
        f"api repos/{REPO}/git/ref/heads/fuzz-corpus --jq .object.sha --include",
        *SIGNED_COMMIT,
        *PR_LIST,
        f"pr edit 17 --repo {REPO} --title {TITLE} --body <body>",
    ] == forge.argv()
    assert [
        f"GET repos/{REPO}/git/ref/heads/fuzz-corpus",
        f"GET repos/{REPO}/git/ref/heads/fuzz-corpus",
        *PROPOSED[3:7],
        "pr edit",
    ] == forge.calls()
    assert out == (
        f"fuzz-corpus exists at {BRANCH_HEAD}; adding to it\n"
        f"committed {OID} to fuzz-corpus, signature verified\n"
        f"https://github.com/{REPO}/pull/17\n"
        "updated PR #17\n"
    )


def test_a_refused_call_names_itself_and_stops_there(forge: Forge) -> None:
    """A 403 says which call was refused, and nothing after it is made."""
    rows = (
        (f"GET repos/{REPO}/git/ref/heads/main", "read the head of main", 2),
        (f"POST repos/{REPO}/git/refs", f"create fuzz-corpus at {MAIN}", 3),
        ("GET users/org-tag-mint%5Bbot%5D", "read the bot user of org-tag-mint", 4),
        (
            "graphql createCommitOnBranch",
            "create the fuzz corpus commit on fuzz-corpus",
            5,
        ),
    )
    forge.plant("fuzz/corpus/parse_marker/abc")
    for refuse, what, made in rows:
        (forge.state / "calls").unlink(missing_ok=True)
        (forge.state / "refuse").write_text(refuse + "\n")
        status, out, err = forge.run("propose")
        assert status == 1, out
        assert err == (
            "gh: Resource not accessible by integration (HTTP 403)\n"
            f"{COMMAND}: could not {what}\n"
            "  HTTP/2.0 403 Forbidden\n"
            "  X-Github-Request-Id: STUB:633\n"
        )
        assert list(PROPOSED[:made]) == forge.calls()


def test_a_refused_read_of_the_existing_branch_stops_the_run(forge: Forge) -> None:
    """The branch exists but its head cannot be read: red, by name."""
    forge.plant("fuzz/corpus/parse_marker/abc")
    (forge.state / "refs").write_text(f"main {MAIN}\nfuzz-corpus {BRANCH_HEAD}\n")
    ref = f"GET repos/{REPO}/git/ref/heads/fuzz-corpus"
    # The existence probe passes; the read that carries --include is
    # the one refused.
    (forge.state / "refuse").write_text(ref + "\n")
    status, out, err = forge.run("propose")
    assert status == 1, out
    assert err == (
        "gh: Resource not accessible by integration (HTTP 403)\n"
        f"{COMMAND}: could not read the head of fuzz-corpus\n"
        "  HTTP/2.0 403 Forbidden\n"
        "  X-Github-Request-Id: STUB:633\n"
    )
    assert [ref, ref] == forge.calls()


def test_an_unsigned_answer_is_refused_by_name(forge: Forge) -> None:
    """GitHub reports the commit unverified: red, naming the commit."""
    forge.plant("fuzz/corpus/parse_marker/abc")
    (forge.state / "verified").write_text("false\n")
    status, out, err = forge.run("propose")
    assert status == 1, out
    assert err == (
        f"{COMMAND}: fuzz corpus commit {OID} is unsigned;"
        " the PR would be unmergeable\n"
    )
    assert list(PROPOSED[:6]) == forge.calls()


def test_no_commit_in_the_answer_is_refused(forge: Forge) -> None:
    """An empty oid is never read back as a commit."""
    forge.plant("fuzz/corpus/parse_marker/abc")
    (forge.state / "oid").write_text("")
    status, out, err = forge.run("propose")
    assert status == 1, out
    assert err == f"{COMMAND}: the API returned no commit\n"
    assert list(PROPOSED[:5]) == forge.calls()


@pytest.mark.parametrize("failing", ["list", "create", "edit"])
def test_a_failed_pr_call_stops_the_run(forge: Forge, failing: str) -> None:
    """The forge says why, then the refusal; it opened or updated nothing."""
    forge.plant("fuzz/corpus/parse_marker/abc")
    if failing == "edit":
        (forge.state / "open").write_text("17\n")
    (forge.state / f"pr-fails-{failing}").write_text("")
    status, out, err = forge.run("propose")
    assert status == 1, out
    assert err == f"gh: HTTP 502\n{COMMAND}: gh pr {failing} exited 1\n"
    assert "opened the fuzz corpus PR" not in out
    assert "updated PR" not in out


def test_every_pr_call_of_a_proposal_names_the_repository(forge: Forge) -> None:
    """Opened, then updated: both runs pass the stub's --repo check."""
    forge.plant("fuzz/corpus/parse_marker/abc")
    opened, _, err = forge.run("propose")
    assert opened == 0, err
    assert forge.calls()[-2:] == ["pr list", "pr create"]
    (forge.state / "open").write_text("17\n")
    updated, _, err = forge.run("propose")
    assert updated == 0, err
    assert forge.calls()[-2:] == ["pr list", "pr edit"]


class Runners(Forge):
    """One runner per target (#1899): every staging runner reaches the PR."""

    def runner(self, name: str, files: dict[str, str]) -> None:
        """Run one fuzz runner's hand-over, then its two uploads' `if:`.

        A runner whose hand-over says `staged=true` uploads its stage
        into the candidates tree and its summary into the summaries
        tree, as the propose job's merged downloads lay them out.

        """
        stage = self.tmp / "runners" / name / "stage"
        stage.mkdir(parents=True)
        for path, text in files.items():
            (stage / path).parent.mkdir(parents=True, exist_ok=True)
            (stage / path).write_text(text)
        summary = self.tmp / "runners" / name / f"{name}.md"
        summary.write_text(f"- `{name}`: {len(files)} kept\n")
        output = self.tmp / "runners" / name / "output"
        for key, value in {
            "CANDIDATES": str(stage),
            "SUMMARY": str(summary),
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(self.tmp / "runners" / name / "page"),
        }.items():
            self.monkeypatch.setenv(key, value)
        assert propose_fuzz_corpus.main(["handover"]) == 0
        if output.read_text() != "staged=true\n":
            return
        shutil.copytree(stage, self.artifact, dirs_exist_ok=True)
        shutil.copy(summary, self.summaries / summary.name)


@pytest.fixture
def runners(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Runners:
    """Give each row its own Runners.

    Returns:
        The row's Runners.

    """
    return Runners(tmp_path, monkeypatch, capfd)


def test_two_staging_runners_and_one_quiet_one_make_one_proposal(
    runners: Runners,
) -> None:
    """Both staging runners' files are committed, both summaries in the body."""
    (runners.summaries / "rust-parse_marker.md").unlink()
    runners.runner("go-FuzzLoad", {"internal/policy/testdata/fuzz/FuzzLoad/f1": "g"})
    runners.runner("rust-parse_date", {})
    runners.runner("rust-parse_marker", {"fuzz/corpus/parse_marker/abc": "r"})
    status, _, err = runners.run("propose")
    assert status == 0, err
    changes = decoded.as_object(runners.commit()["fileChanges"], "fileChanges")
    paths = [
        decoded.as_str(decoded.as_object(e, "addition")["path"], "path")
        for e in decoded.as_array(changes["additions"], "additions")
    ]
    assert paths == [
        "fuzz/corpus/parse_marker/abc",
        "internal/policy/testdata/fuzz/FuzzLoad/f1",
    ]
    body = (runners.state / "body").read_text()
    assert "- `go-FuzzLoad`: 1 kept\n- `rust-parse_marker`: 1 kept\n\n" in body
    assert "parse_date" not in body


def test_the_commit_lists_its_files_in_byte_order(forge: Forge) -> None:
    """`t-x` before `t/`: the order of the path's bytes, not its parts'."""
    forge.plant("fuzz/corpus/t/abc")
    forge.plant("fuzz/corpus/t-x/abc")
    status, _, err = forge.run("propose")
    assert status == 0, err
    changes = decoded.as_object(forge.commit()["fileChanges"], "fileChanges")
    assert [
        decoded.as_str(decoded.as_object(e, "addition")["path"], "path")
        for e in decoded.as_array(changes["additions"], "additions")
    ] == ["fuzz/corpus/t-x/abc", "fuzz/corpus/t/abc"]


@pytest.mark.parametrize(
    "summary",
    ["- `FuzzX`: crashed in FuzzX\n\n", "- `t`: kept, line broken here  \n"],
)
def test_a_summary_loses_only_its_trailing_newlines(forge: Forge, summary: str) -> None:
    """The summary's own last characters stay; a link beside it is not read."""
    (forge.summaries / "rust-parse_marker.md").write_text(summary)
    (forge.summaries / "z.md").symlink_to(forge.summaries / "rust-parse_marker.md")
    forge.plant("fuzz/corpus/parse_marker/abc")
    status, _, err = forge.run("propose")
    assert status == 0, err
    assert (forge.state / "body").read_text() == (
        "The scheduled fuzz search kept these inputs (#1897):\n\n"
        "each raised its target's corpus coverage, or crashed it.\n\n"
        f"{summary.rstrip(chr(10))}\n\n"
        "A crash- file keeps the gate red until its fix is pushed here."
    )


def test_no_summaries_tree_leaves_the_body_without_one(forge: Forge) -> None:
    """A summaries download that made no directory: the body still opens."""
    forge.plant("fuzz/corpus/parse_marker/abc")
    forge.env["SUMMARIES"] = str(forge.tmp / "never-downloaded")
    status, _, err = forge.run("propose")
    assert status == 0, err
    assert (forge.state / "body").read_text() == (
        "The scheduled fuzz search kept these inputs (#1897):\n\n"
        "each raised its target's corpus coverage, or crashed it.\n\n\n\n"
        "A crash- file keeps the gate red until its fix is pushed here."
    )


def test_no_candidates_means_no_mint_and_no_forge_call(runners: Runners) -> None:
    """No runner staged: the propose job's reader says so, and stops it green."""
    runners.env["CANDIDATES"] = str(runners.tmp / "never-downloaded")
    status, out, err = runners.run("staged")
    assert status == 0, err
    output = runners.tmp / "output"
    assert output.read_text() == "staged=false\n"
    assert out == (
        "nothing staged: no runner kept an input or a crash, so nothing is proposed\n"
    )
    assert runners.calls() == []


def test_a_link_is_not_a_staged_file(runners: Runners) -> None:
    """Only a regular file, never a link to one, counts as staged."""
    (runners.artifact / "abc").symlink_to(runners.summaries / "rust-parse_marker.md")
    status, _, err = runners.run("staged")
    assert status == 0, err
    assert (runners.tmp / "output").read_text() == "staged=false\n"


def test_a_downloaded_candidate_lets_the_proposal_run(runners: Runners) -> None:
    """One file in the merged tree: staged=true, and nothing else said."""
    runners.plant("fuzz/corpus/parse_marker/abc")
    status, out, err = runners.run("staged")
    assert status == 0, err
    assert (runners.tmp / "output").read_text() == "staged=true\n"
    assert not out


def test_a_runner_that_staged_says_so_and_pages_its_summary(
    runners: Runners,
) -> None:
    """handover: the summary onto the job's page, and the hand-over said."""
    summary = runners.tmp / "summary.md"
    summary.write_text("- `parse_marker`: 1 kept\n")
    page = runners.tmp / "page"
    page.write_text("before\n")
    runners.plant("fuzz/corpus/parse_marker/abc")
    runners.env |= {"SUMMARY": str(summary), "GITHUB_STEP_SUMMARY": str(page)}
    status, out, err = runners.run("handover")
    assert status == 0, err
    assert out == (
        "the search staged inputs; the propose job opens them as a pull request\n"
    )
    assert page.read_text() == "before\n- `parse_marker`: 1 kept\n"
    assert (runners.tmp / "output").read_text() == "staged=true\n"


def test_a_runner_that_staged_nothing_says_so(runners: Runners) -> None:
    """handover: nothing staged and no summary written, so no page either."""
    page = runners.tmp / "page"
    runners.env |= {
        "SUMMARY": str(runners.tmp / "never-written.md"),
        "GITHUB_STEP_SUMMARY": str(page),
    }
    status, out, err = runners.run("handover")
    assert status == 0, err
    assert out == "the search staged nothing; nothing to propose\n"
    assert not page.exists()
    assert (runners.tmp / "output").read_text() == "staged=false\n"


def test_a_pr_call_without_the_repository_is_refused_by_the_stub(
    forge: Forge,
) -> None:
    """The stub answers as gh does outside a git repository."""
    forge.inputs()
    forge.capfd.readouterr()
    done = release_forge.gh("pr", "list", "--head", "fuzz-corpus")
    assert done.returncode == 1, done.stdout
    assert forge.capfd.readouterr().err == (
        "failed to run git: fatal: not a git repository\n"
    )
