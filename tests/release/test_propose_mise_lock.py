"""`belt propose-mise-lock` and its job, against a stubbed forge (#2728).

The command turns the lock audit's artifact into a pull request. The
artifact was written by the job that ran `mise lock` on the
repository's config, so the rows that matter most are its refusals: a
path that is no `mise.lock`, a `..` segment and a symbolic link each
refuse the whole artifact, by name, with nothing committed. Each row
runs the command in process against tests/release/stub_forge.py's
stubbed `gh`, first on PATH, which answers every call and records each
one, so a row asserts exactly what was written.

The last rows hold repo-dependencies.yml's shape: only `propose-lock`
mints a token, it checks out nothing and runs nothing but this
command, and with a lock staged and no key passed it ends green before
the mint.

Each row asserts the message, not just the exit status.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from belt import decoded, lock_idempotent, workflow_yaml
from belt.release import propose_mise_lock
from belt.testing.typed_pytest import fixture
from tests import support
from tests.release import stub_forge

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
WORKFLOWS = support.CANON / ".github" / "workflows"
WORKFLOW = WORKFLOWS / "repo-dependencies.yml"
CALLERS = (
    WORKFLOWS / "self-dependencies.yml",
    support.CANON / "workflow-templates" / "dependencies.yml",
)
LAUNCH = '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}/belt" propose-mise-lock '
STAGED_IF = "${{ steps.staged.outputs.staged == 'true' }}"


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


@fixture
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


@pytest.mark.parametrize(
    ("mode", "missing", "said"),
    [
        (
            "staged",
            "CANDIDATES",
            "CANDIDATES must be set (the downloaded mise-lock-candidates artifact)",
        ),
        ("staged", "GITHUB_OUTPUT", "GITHUB_OUTPUT must be set"),
        (
            "staged",
            "KEY_PASSED",
            "KEY_PASSED must be set (whether the caller passed app-private-key)",
        ),
        (
            "check",
            "CANDIDATES",
            "CANDIDATES must be set (the downloaded mise-lock-candidates artifact)",
        ),
        ("propose", "GH_TOKEN", "GH_TOKEN must be set (the release App token)"),
        ("propose", "GITHUB_REPOSITORY", "GITHUB_REPOSITORY must be set"),
        ("propose", "DEFAULT_BRANCH", "DEFAULT_BRANCH must be set"),
        (
            "propose",
            "APP_SLUG",
            "APP_SLUG must be set (the create-github-app-token app-slug output)",
        ),
    ],
)
def test_each_required_input_is_named_when_it_is_missing(
    forge: Forge, mode: str, missing: str, said: str
) -> None:
    """A mode refuses to run blind, naming the input; no forge call is made."""
    forge.plant("mise.lock")
    status, out, err = forge.run(mode, missing)
    assert status == 1, out
    assert err == f"{COMMAND}: {said}\n"
    assert forge.calls() == []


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


def jobs() -> dict[str, dict[str, object]]:
    """Read repo-dependencies.yml's jobs.

    Returns:
        Each job by its id.

    """
    return workflow_yaml.jobs(workflow_yaml.document(WORKFLOW))


def names(job: dict[str, object]) -> list[str]:
    """Name a job's steps, in order.

    Returns:
        Each step's name.

    """
    return [decoded.as_str(s.get("name"), "name") for s in workflow_yaml.steps(job)]


def test_only_propose_lock_mints_and_reads_the_key() -> None:
    """No other job mints a token or reads the release App's key."""
    minting = sorted(
        name
        for name, job in jobs().items()
        for s in workflow_yaml.steps(job)
        if "create-github-app-token" in str(s.get("uses", ""))
    )
    assert minting == ["propose-lock"]
    reading = sorted(
        name for name, job in jobs().items() if "secrets.app-private-key" in str(job)
    )
    assert reading == ["propose-lock"]
    lock = jobs()["lock-idempotent"]
    assert "permissions" not in lock
    assert "secrets." not in str(lock)


def test_propose_lock_runs_only_the_canon_and_no_repository_code() -> None:
    """No checkout, no mise; every run is this command; the mint follows check."""
    job = jobs()["propose-lock"]
    steps = workflow_yaml.steps(job)
    allowed = (
        "$/.github/actions/canon",
        "actions/download-artifact@",
        "actions/create-github-app-token@",
        "actions/upload-artifact@",
    )
    for s in steps:
        uses = str(s.get("uses", ""))
        if uses:
            assert uses.startswith(allowed), uses
            continue
        run = decoded.as_str(s["run"], "run")
        assert re.search(r"\bmise\s", run) is None, run
        assert run.startswith(LAUNCH), run
    assert not any("actions/checkout@" in str(s.get("uses", "")) for s in steps)
    said = names(job)
    assert said.index("Refuse any entry that is no mise.lock") < said.index(
        "Mint the proposal token"
    )
    assert decoded.as_object(job["permissions"], "permissions") == {"contents": "read"}


def test_propose_lock_waits_on_staged_on_the_default_branch_only() -> None:
    """It runs whenever the audit ran, on the default branch; staged gates the rest."""
    job = jobs()["propose-lock"]
    assert job["needs"] == "lock-idempotent"
    assert " ".join(decoded.as_str(job["if"], "if").split()) == (
        "${{ !cancelled() && needs.lock-idempotent.result != 'skipped'"
        " && github.ref_name == github.event.repository.default_branch }}"
    )
    steps = workflow_yaml.steps(job)
    said = names(job)
    reader = steps[said.index("Read whether there is a lock to propose")]
    assert reader["id"] == "staged"
    assert decoded.as_str(reader["run"], "run") == f"{LAUNCH}staged"
    env = decoded.as_object(reader["env"], "env")
    assert env["KEY_PASSED"] == "${{ secrets.app-private-key != '' }}"
    gated = [n for n, s in zip(said, steps, strict=True) if s.get("if") == STAGED_IF]
    assert gated == [
        "Refuse any entry that is no mise.lock",
        "Mint the proposal token",
        "Commit the locks to mise-lock and open its pull request",
    ]


def test_the_audit_hands_its_locks_to_propose_lock() -> None:
    """LOCK_CANDIDATES set on the audit; one artifact up, the same one down."""
    temp = "${{ runner.temp }}"
    lock = jobs()["lock-idempotent"]
    audit = next(
        s
        for s in workflow_yaml.steps(lock)
        if s.get("run") == "mise run audit:lock-idempotent"
    )
    env = decoded.as_object(audit["env"], "env")
    assert env["LOCK_CANDIDATES"] == f"{temp}/mise-lock/candidates"
    upload = next(
        decoded.as_object(s["with"], "with")
        for s in workflow_yaml.steps(lock)
        if s.get("name") == "Hand the drifted locks to the propose-lock job"
    )
    assert upload["name"] == "mise-lock-candidates"
    assert upload["path"] == f"{temp}/mise-lock/"
    assert upload["if-no-files-found"] == "ignore"
    download = next(
        decoded.as_object(s["with"], "with")
        for s in workflow_yaml.steps(jobs()["propose-lock"])
        if "download-artifact" in str(s.get("uses", ""))
    )
    assert download == {
        "pattern": "mise-lock-candidates",
        "merge-multiple": True,
        "path": f"{temp}/mise-lock",
    }


def test_both_canon_callers_pass_the_key() -> None:
    """The canon's own stub and the template pass the release App's key."""
    for caller in CALLERS:
        document = workflow_yaml.jobs(workflow_yaml.document(caller))
        secrets = decoded.as_object(document["dependencies"]["secrets"], "secrets")
        assert secrets == {
            "app-private-key": "${{ secrets.TAG_MINT_APP_PRIVATE_KEY }}"
        }, caller


def test_the_audit_names_the_summary_beside_its_candidates() -> None:
    """`<dir>.md`, whatever the directory is called."""
    assert lock_idempotent.summary(Path("/t/x/candidates")) == Path(
        "/t/x/candidates.md"
    )
