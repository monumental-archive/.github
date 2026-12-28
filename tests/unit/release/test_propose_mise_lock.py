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

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, lock_idempotent
from belt.release import propose_mise_lock
from tests.support import shared as support
from tests.unit.release import stub_forge

if TYPE_CHECKING:
    from tests.support import standins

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
    "there is a proposal to write, but the caller's stub passes no"
    " app-private-key, so nothing is written: its dependencies job passes"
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
        store: standins.Store,
    ) -> None:
        """Lay out the stub, then the artifact as the download leaves it."""
        super().__init__(tmp_path, monkeypatch, capfd, COMMAND, store)
        self.artifact = self.tmp / "mise-lock" / "candidates"
        self.artifact.mkdir(parents=True)
        self.summary = self.tmp / "mise-lock" / "candidates.md"
        self.summary.write_text(SAID)
        self.env |= {"CANDIDATES": str(self.artifact), "KEY_PASSED": "true"}
        self.env["AUDIT"] = "failure"


@pytest.fixture
def forge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Forge:
    """Give each row its own Forge.

    Returns:
        The row's Forge.

    """
    return Forge(tmp_path, monkeypatch, capfd, store)


# Each mode's inputs in the order it reads them, and each one's refusal.
MODE_INPUTS = {
    "plan": (
        "CANDIDATES",
        "GITHUB_OUTPUT",
        "KEY_PASSED",
        "AUDIT",
        "GH_TOKEN",
        "GITHUB_REPOSITORY",
        "DEFAULT_BRANCH",
    ),
}
REFUSALS = {
    "CANDIDATES": (
        "CANDIDATES must be set (the downloaded mise-lock-candidates artifact)"
    ),
    "GITHUB_OUTPUT": "GITHUB_OUTPUT must be set",
    "KEY_PASSED": "KEY_PASSED must be set (whether the caller passed app-private-key)",
    "AUDIT": "AUDIT must be set (the lock-idempotent job's result)",
    "GH_TOKEN": "GH_TOKEN must be set (the job's own token)",
    "GITHUB_REPOSITORY": "GITHUB_REPOSITORY must be set",
    "DEFAULT_BRANCH": "DEFAULT_BRANCH must be set",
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


@pytest.mark.parametrize(
    ("unset", "why"),
    [
        (("CANDIDATES", "GH_TOKEN"), REFUSALS["CANDIDATES"]),
        (("GH_TOKEN",), "GH_TOKEN must be set (the release App token)"),
    ],
)
def test_propose_names_the_first_input_not_set(
    forge: Forge, unset: tuple[str, ...], why: str
) -> None:
    """Its own, then the job's, before any call."""
    status, out, err = forge.run("propose", *unset)
    assert (status, out, err) == (1, "", f"{COMMAND}: {why}\n")
    assert forge.calls() == []


def test_a_mode_is_required(forge: Forge) -> None:
    """No mode is argparse's usage error, naming what is missing."""
    with pytest.raises(SystemExit) as stopped:
        propose_mise_lock.main([])
    assert stopped.value.code == support.USAGE
    assert forge.capfd.readouterr().err.endswith(
        "error: the following arguments are required: mode\n"
    )


def test_no_drift_and_no_proposal_writes_nothing(forge: Forge) -> None:
    """The audit passed and handed nothing over: said, and green before the mint."""
    forge.env |= {
        "CANDIDATES": str(forge.tmp / "never" / "downloaded"),
        "AUDIT": "success",
    }
    status, out, err = forge.run("plan")
    assert status == 0, err
    assert (forge.tmp / "output").read_text() == "writes=false\n"
    assert out == "nothing to propose: every lock is what `mise lock` writes today\n"
    assert forge.calls() == [
        f"GET repos/{REPO}/git/matching-refs/heads/main",
        f"GET repos/{REPO}/git/trees/{MAIN}?recursive=1",
        f"GET repos/{REPO}/git/matching-refs/heads/mise-lock",
    ]


def test_no_drift_and_a_proposal_open_closes_it(forge: Forge) -> None:
    """The old proposal is out of date: its PR closed, its branch deleted."""
    forge.env["AUDIT"] = "success"
    forge.summary.unlink()
    forge.branch("mise-lock", BRANCH_HEAD, {"mise.lock": b"fresh\n"})
    (forge.state / "open").write_text("17\n")
    status, _, err = forge.run("plan")
    assert status == 0, err
    assert (forge.tmp / "output").read_text() == "writes=true\n"
    status, out, err = forge.run("propose")
    assert status == 0, err
    # With no lock there is nothing to hold against the default branch.
    assert forge.calls()[-4:] == [
        f"GET repos/{REPO}/git/matching-refs/heads/mise-lock",
        (
            f"GET repos/{REPO}/pulls?state=open&base=main"
            "&head=monumental-archive:mise-lock"
        ),
        "pr close",
        f"DELETE repos/{REPO}/git/refs/heads/mise-lock",
    ]
    assert out == "closed PR #17\ndeleted mise-lock: nothing is left to propose\n"


@pytest.mark.parametrize("result", ["failure", "cancelled"])
def test_a_red_audit_with_no_lock_closes_nothing(forge: Forge, result: str) -> None:
    """It is no word on drift, so the proposal is left as it is."""
    forge.env["AUDIT"] = result
    forge.branch("mise-lock", BRANCH_HEAD, {"mise.lock": b"fresh\n"})
    status, out, err = forge.run("plan")
    assert status == 0, err
    assert (forge.tmp / "output").read_text() == "writes=false\n"
    assert out == (
        "the audit handed over no lock and did not pass: no proposal is touched\n"
    )
    assert forge.calls() == []


def test_a_handed_over_lock_is_planned(forge: Forge) -> None:
    """Locks and the key: writes=true, and the count said."""
    forge.plant("mise.lock")
    forge.plant("a/mise.lock")
    status, out, err = forge.run("plan")
    assert status == 0, err
    assert (forge.tmp / "output").read_text() == "writes=true\n"
    assert out == "2 lock(s) to propose, every one at a lock's path\n"


def test_a_lock_the_default_branch_already_holds_is_not_proposed(
    forge: Forge,
) -> None:
    """Main took the very lock while the audit ran: nothing to write."""
    forge.branch("main", MAIN, {"mise.lock": b"x"})
    forge.plant("mise.lock")
    status, _, err = forge.run("plan")
    assert status == 0, err
    assert (forge.tmp / "output").read_text() == "writes=false\n"


def test_a_lock_with_no_key_ends_green_before_the_mint(forge: Forge) -> None:
    """Item 8: no app-private-key passed is green, saying why, writes=false."""
    forge.plant("mise.lock")
    forge.env["KEY_PASSED"] = "false"
    status, out, err = forge.run("plan")
    assert status == 0, err
    assert (forge.tmp / "output").read_text() == "writes=false\n"
    assert out == NO_KEY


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


def test_a_proposal_commits_every_lock_and_opens_its_pr(forge: Forge) -> None:
    """The locks and the audit's words, under this command's branch and title."""
    forge.plant("mise.lock", "fresh root\n")
    forge.plant("a/mise.lock", "fresh a\n")
    status, out, err = forge.run("propose")
    assert status == 0, err
    message = decoded.as_object(forge.commit()["message"], "message")
    assert message["headline"] == TITLE
    assert forge.added() == {"a/mise.lock": b"fresh a\n", "mise.lock": b"fresh root\n"}
    assert forge.argv()[-1] == (
        f"pr create --repo {REPO} --head mise-lock --base main"
        f" --title {TITLE} --body <body>"
    )
    assert (forge.state / "body").read_text() == BODY
    assert out == (
        f"mise-lock is {MAIN} plus {OID}, signature verified\n"
        f"opened https://github.com/{REPO}/pull/18\n"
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
    assert out.endswith(f"opened https://github.com/{REPO}/pull/18\n")


def test_the_audit_names_the_summary_beside_its_candidates() -> None:
    """`<dir>.md`, whatever the directory is called."""
    assert lock_idempotent.summary(Path("/t/x/candidates")) == Path(
        "/t/x/candidates.md"
    )
