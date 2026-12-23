"""`belt propose-mise-lock` and its job, against a stubbed forge (#2728).

The command turns the lock audit's artifact into a pull request. The
artifact was written by the job that ran `mise lock` on the
repository's config, so the rows that matter most are its refusals: a
path that is no `mise.lock`, a `..` segment and a symbolic link each
refuse the whole artifact, by name, with nothing committed. Each row
runs the command in process against tests/unit/release/stub_forge.py's
stubbed `gh`, first on PATH, which answers every call and records each
one, so a row asserts exactly what was written. The rows that hold
repo-dependencies.yml's shape are tests/repo/release/
test_propose_mise_lock.py's.

Each row asserts the message, not just the exit status.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from belt import decoded, lock_idempotent
from belt.release import propose_mise_lock
from tests.support import shared as support
from tests.unit.release import stub_forge

COMMAND = "propose-mise-lock"
REPO = stub_forge.REPO
OID = stub_forge.OID
MAIN = stub_forge.MAIN
BRANCH_HEAD = stub_forge.BRANCH_HEAD
TITLE = "build: regenerate mise.lock to what mise lock writes today"
OUTSIDE = "outside mise.lock and <dirs>/mise.lock"
REFUSED_WHOLE = f"{COMMAND}: the artifact is refused whole; nothing is committed\n"
SAID = (
    "mise.lock is NOT what `mise lock` writes today.\n"
    "entries that moved (tool#occurrence):\n"
    "aqua:theseus-rs/postgresql-binaries#1\n"
)
NO_KEY = (
    "a lock is staged, but the caller's stub passes no app-private-key,"
    " so nothing is proposed: its dependencies job passes"
    " secrets.TAG_MINT_APP_PRIVATE_KEY as app-private-key"
    " (workflow-templates/dependencies.yml)\n"
)
BODY = (
    "`audit:lock-idempotent` regenerated these locks under the belt's\n"
    "settings, and each is not what is committed (#2728):\n\n"
    f"```text\n{SAID}```\n\n"
    "This pull request's own gate installs every tool from the proposed\n"
    "lock under `locked_verify_provenance`, which is the proof that the\n"
    "newly resolved entries install and verify (#904). Nothing merges it\n"
    "automatically."
)


class Forge(stub_forge.Forge):
    """The stubbed forge, the artifact at `candidates` beside its summary."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Lay out the stub, then the artifact as the download leaves it."""
        super().__init__(tmp_path, monkeypatch, capfd, COMMAND)
        self.artifact = self.tmp / "mise-lock" / "candidates"
        self.artifact.mkdir(parents=True)
        self.summary = self.tmp / "mise-lock" / "candidates.md"
        self.summary.write_text(SAID)
        self.env |= {"CANDIDATES": str(self.artifact), "KEY_PASSED": "true"}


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
    "staged": ("CANDIDATES", "GITHUB_OUTPUT", "KEY_PASSED"),
    "check": ("CANDIDATES",),
    "propose": (
        "CANDIDATES",
        "GH_TOKEN",
        "GITHUB_REPOSITORY",
        "DEFAULT_BRANCH",
        "APP_SLUG",
    ),
}
REFUSALS = {
    "CANDIDATES": (
        "CANDIDATES must be set (the downloaded mise-lock-candidates artifact)"
    ),
    "GITHUB_OUTPUT": "GITHUB_OUTPUT must be set",
    "KEY_PASSED": "KEY_PASSED must be set (whether the caller passed app-private-key)",
    "GH_TOKEN": "GH_TOKEN must be set (the release App token)",
    "GITHUB_REPOSITORY": "GITHUB_REPOSITORY must be set",
    "DEFAULT_BRANCH": "DEFAULT_BRANCH must be set",
    "APP_SLUG": "APP_SLUG must be set (the create-github-app-token app-slug output)",
}


@pytest.mark.parametrize(
    ("mode", "first"),
    [(mode, name) for mode, names in MODE_INPUTS.items() for name in names],
)
def test_the_first_input_not_set_is_the_one_named(
    forge: Forge, mode: str, first: str
) -> None:
    """An input and every later one unset: it is named, before any other act."""
    forge.plant("mise.lock")
    names = MODE_INPUTS[mode]
    status, out, err = forge.run(mode, *names[names.index(first) :])
    assert (status, out, err) == (1, "", f"{COMMAND}: {REFUSALS[first]}\n")
    assert forge.calls() == []
    assert not (forge.tmp / "output").exists()


def test_a_mode_is_required(forge: Forge) -> None:
    """No mode is argparse's usage error, naming what is missing."""
    with pytest.raises(SystemExit) as stopped:
        propose_mise_lock.main([])
    assert stopped.value.code == support.USAGE
    assert forge.capfd.readouterr().err.endswith(
        "error: the following arguments are required: mode\n"
    )


def test_the_help_names_every_mode(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, the description, then each mode and what it does."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as stopped:
        propose_mise_lock.main(["--help"])
    out, err = forge.capfd.readouterr()
    assert (stopped.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[:9] == [
        "usage: belt propose-mise-lock [-h] {staged,check,propose} ...",
        "",
        "Propose the lock the lock audit wrote as a PR",
        "",
        "positional arguments:",
        "{staged,check,propose}",
        "staged say whether there is a lock to propose",
        "check refuse any entry that is no mise.lock",
        "propose check, then commit and open the PR",
    ]


def test_nothing_downloaded_stages_nothing(forge: Forge) -> None:
    """No artifact: staged=false, said, and green with no forge call."""
    forge.env["CANDIDATES"] = str(forge.tmp / "never-downloaded")
    status, out, err = forge.run("staged")
    assert status == 0, err
    assert (forge.tmp / "output").read_text() == "staged=false\n"
    assert out == "nothing staged: every lock is what `mise lock` writes today\n"
    assert forge.calls() == []


def test_a_handed_over_lock_is_staged(forge: Forge) -> None:
    """A lock and the key: staged=true, and nothing else said."""
    forge.plant("a/mise.lock")
    status, out, err = forge.run("staged")
    assert status == 0, err
    assert (forge.tmp / "output").read_text() == "staged=true\n"
    assert not out


def test_a_lock_with_no_key_ends_green_before_the_mint(forge: Forge) -> None:
    """Item 8: no app-private-key passed is green, saying why, staged=false."""
    forge.plant("mise.lock")
    forge.env["KEY_PASSED"] = "false"
    status, out, err = forge.run("staged")
    assert status == 0, err
    assert (forge.tmp / "output").read_text() == "staged=false\n"
    assert out == NO_KEY
    assert forge.calls() == []


@pytest.mark.parametrize(
    ("path", "why"),
    [
        ("mise.lock", ""),
        ("a/b-c/mise.lock", ""),
        ("../mise.lock", "a '..' segment"),
        ("a/../mise.lock", "a '..' segment"),
        ("./mise.lock", "a '.' segment"),
        ("a b/mise.lock", "a segment outside [A-Za-z0-9._-]"),
        ("mise.toml", OUTSIDE),
        ("a/mise.lock/x", OUTSIDE),
        ("a/xmise.lock", OUTSIDE),
    ],
)
def test_each_path_is_held_to_a_locks_shape(path: str, why: str) -> None:
    """No filesystem entry is named `..`, so the rule is held directly."""
    assert propose_mise_lock.lock_path_refusal(path) == why


def test_a_path_that_is_no_lock_is_refused_by_name(forge: Forge) -> None:
    """A workflow file beside a good lock: the whole artifact is refused."""
    forge.plant("mise.lock")
    forge.plant(".github/workflows/x.yml")
    status, out, err = forge.run("propose")
    assert status == 1, out
    assert err == (f"{REFUSED_WHOLE}  refused .github/workflows/x.yml: {OUTSIDE}\n")
    assert forge.calls() == []


def test_a_link_is_refused_by_name(forge: Forge) -> None:
    """A link at a lock's path is refused, and nothing is committed."""
    (forge.artifact / "a").mkdir()
    (forge.artifact / "a" / "mise.lock").symlink_to("/etc/passwd")
    status, out, err = forge.run("propose")
    assert status == 1, out
    assert err == f"{REFUSED_WHOLE}  refused a/mise.lock: a symbolic link\n"
    assert forge.calls() == []


@pytest.mark.parametrize("shape", ["absent", "link", "directory"])
def test_a_summary_that_is_no_file_is_refused(forge: Forge, shape: str) -> None:
    """The body's source must be the audit's file, never a link to another."""
    forge.plant("mise.lock")
    forge.summary.unlink()
    if shape == "link":
        forge.summary.symlink_to(forge.artifact / "mise.lock")
    elif shape == "directory":
        forge.summary.mkdir()
    status, out, err = forge.run("propose")
    assert status == 1, out
    assert err == (
        f"{COMMAND}: {forge.summary} is not the lock audit's summary;"
        " nothing is committed\n"
    )
    assert forge.calls() == []


def test_a_checked_artifact_is_counted(forge: Forge) -> None:
    """Every file a lock: the count is said, and nothing called."""
    forge.plant("mise.lock")
    forge.plant("a/mise.lock")
    status, out, err = forge.run("check")
    assert status == 0, err
    assert out == "the artifact holds 2 lock(s), every one at a lock's path\n"
    assert forge.calls() == []


def test_a_proposal_commits_on_mise_lock_and_opens_its_pr(forge: Forge) -> None:
    """No mise-lock branch: cut from main, one signed commit, the PR opened."""
    forge.plant("mise.lock", "fresh root\n")
    forge.plant("a/mise.lock", "fresh a\n")
    status, out, err = forge.run("propose")
    assert status == 0, err
    assert forge.calls() == [
        f"GET repos/{REPO}/git/ref/heads/mise-lock",
        f"GET repos/{REPO}/git/ref/heads/main",
        f"POST repos/{REPO}/git/refs",
        "GET users/org-tag-mint%5Bbot%5D",
        "graphql createCommitOnBranch",
        f"GET repos/{REPO}/commits/{OID}",
        "pr list",
        "pr create",
    ]
    sent = forge.commit()
    assert sent["expectedHeadOid"] == MAIN
    branch = decoded.as_object(sent["branch"], "branch")
    assert branch["branchName"] == "mise-lock"
    message = decoded.as_object(sent["message"], "message")
    assert message["headline"] == TITLE
    assert forge.added() == {"a/mise.lock": b"fresh a\n", "mise.lock": b"fresh root\n"}
    changes = decoded.as_object(sent["fileChanges"], "fileChanges")
    assert changes["deletions"] == []
    assert forge.argv()[-1] == (
        f"pr create --repo {REPO} --head mise-lock --base main"
        f" --title {TITLE} --body <body>"
    )
    assert (forge.state / "body").read_text() == BODY
    assert out == (
        f"created mise-lock at {MAIN}\n"
        f"committed {OID} to mise-lock, signature verified\n"
        f"https://github.com/{REPO}/pull/18\n"
        "opened the mise lock PR\n"
    )


@pytest.mark.parametrize(
    "last",
    ["aqua:x/FOX\n\n", "aqua:x/y  \n", "aqua:x/y"],
    ids=["capital", "blank", "unended"],
)
def test_a_summary_loses_only_its_trailing_newlines(forge: Forge, last: str) -> None:
    """The summary's own last characters stay, and the fence closes on its line."""
    forge.plant("mise.lock")
    forge.summary.write_text(f"{SAID}{last}")
    status, _, err = forge.run("propose")
    assert status == 0, err
    said = f"{SAID}{last}".rstrip("\n")
    assert f"```text\n{said}\n```\n\n" in (forge.state / "body").read_text()


def test_a_second_run_updates_the_open_pr(forge: Forge) -> None:
    """mise-lock and its PR exist: committed on its head, the PR edited."""
    forge.plant("mise.lock")
    (forge.state / "refs").write_text(f"main {MAIN}\nmise-lock {BRANCH_HEAD}\n")
    (forge.state / "open").write_text("17\n")
    status, out, err = forge.run("propose")
    assert status == 0, err
    assert forge.commit()["expectedHeadOid"] == BRANCH_HEAD
    assert forge.argv()[-1] == (
        f"pr edit 17 --repo {REPO} --title {TITLE} --body <body>"
    )
    assert out.endswith(f"https://github.com/{REPO}/pull/17\nupdated PR #17\n")


def test_what_the_audit_hands_over_is_what_the_proposal_reads(
    forge: Forge, tmp_path: Path
) -> None:
    """The audit's writer and this command's reader agree on every path."""
    fresh = tmp_path / "fresh.lock"
    fresh.write_text("fresh\n")
    candidates = tmp_path / "handed" / "candidates"
    lock_idempotent.hand_over(candidates, "a/mise.lock", fresh, ["said"])
    forge.env["CANDIDATES"] = str(candidates)
    status, out, err = forge.run("propose")
    assert status == 0, err
    assert forge.added() == {"a/mise.lock": b"fresh\n"}
    assert "```text\nsaid\n```" in (forge.state / "body").read_text()
    assert out.endswith("opened the mise lock PR\n")


def test_the_audit_names_the_summary_beside_its_candidates() -> None:
    """`<dir>.md`, whatever the directory is called."""
    assert lock_idempotent.summary(Path("/t/x/candidates")) == Path(
        "/t/x/candidates.md"
    )
