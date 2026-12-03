"""`belt tag-release` against real git and stele, stubbed signer and forge.

The command decides whether a commit may be tagged at all, and every
refusal row stops before the signing step, which is the point: a tag is
immutable, so each is a version number NOT spent. The push rows reach
the push for real: a release commit the plan accepts, a stand-in
signer, and an `origin` whose pre-receive hook answers the way GitHub
answered edtf's v1.3.5 push (#1322). The mint guard's rows read edtf's
captures: its release listing and its extension's `sql/` directory at a
tag (testdata/edtf-*), through belt/release/pgrx/previous_release.py
(#1592). Each row runs `main` in process.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt.release import tag_release
from belt.release.pgrx import previous_release
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

COMMAND = "tag-release"
STELE_SUMMARY_END = "files=\n"
TESTDATA = Path(__file__).resolve().parent / "testdata"
STELE = support.optional_tool("stele")
JQ = support.optional_tool("jq")

# A stand-in for gitsign: git's x509 signing contract is the signature on
# stdout and a SIG_CREATED line on the status fd. Nothing here verifies
# the signature; the rows are about what happens after it is made.
GITSIGN_STUB = """#!/usr/bin/env bash
cat > /dev/null
printf '\\n[GNUPG:] SIG_CREATED ' >&2
printf -- '-----BEGIN SIGNED MESSAGE-----\\nAA==\\n-----END SIGNED MESSAGE-----\\n'
"""

# The forge: the release listing from a captured fixture, and the draft
# release, whose arguments and notes are kept in ${STUB_DRAFT} (an empty
# STUB_DRAFT refuses it, as an empty STUB_LISTING refuses the listing).
MINT_FORGE_STUB = """#!/usr/bin/env bash
if [[ $1 == release && $2 == create ]]; then
  [[ -n ${STUB_DRAFT:-} ]] || { echo "HTTP 502" >&2; exit 1; }
  { printf '%s ' "$@" | sed 's/ $//'; echo; cat; } > "${STUB_DRAFT}"
  exit 0
fi
expr="."
while (($#)); do
  if [[ $1 == --jq ]]; then expr="$2"; shift; fi
  shift
done
[[ -n ${STUB_LISTING:-} ]] || { echo "HTTP 502" >&2; exit 1; }
jq -r "${expr}" "${STUB_LISTING}"
"""


# A stand-in for stele, for the rows about what a plan says: it writes
# ${STUB_PLAN} to --out, or refuses as stele does when that is unset.
STELE_STUB = """#!/usr/bin/env bash
out=""
while (($#)); do
  if [[ $1 == --out ]]; then out=$2; fi
  shift
done
if [[ -z ${STUB_PLAN:-} ]]; then
  echo "stele: refused: tag-taken: v1.1.0 already exists" >&2
  exit 3
fi
printf '%s' "${STUB_PLAN}" > "${out}"
"""

# GitHub's refusal, as edtf's release run 43786670848 printed it, sent by
# a pre-receive hook so git relays it with the same `remote:` prefix.
WORKFLOW_REFUSAL = (
    "error: GH013: Repository rule violations found for refs/tags/v1.1.0.\n"
    "- refusing to allow a GitHub App to create or update workflow"
    " `.github/workflows/audit.yml` without `workflows` permission\n"
)

TAG_REFUSED = (
    f"::error::{COMMAND}: the push of v1.1.0 was refused: a workflow-changing"
    " commit"
    " reached the default branch after the release commit, so its workflow"
    " files differ from the release commit's, and GitHub will not let the"
    " tag-mint App create a ref that would change them. v1.1.0 has not been"
    " minted and 1.1.0 is not spent. Land one change on the default branch"
    " that makes its workflow files equal to the release commit's again (the"
    " commit that moved them, reverted), then re-run this job"
    " (docs/runbook.md).\n"
)


class Mint:
    """A release repository, its origin, and the stand-ins on PATH."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        env: support.Env,
    ) -> None:
        """Lay out the stubs; each row builds the history it is about."""
        if not STELE:
            pytest.skip("stele derives the plan the command reads")
        self.tmp = tmp_path
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        home = tmp_path / "home"
        home.mkdir()
        self.env = env(home)
        self.remote = tmp_path / "remote.git"
        self.repo = tmp_path / "repo"
        self.repo.mkdir()
        self.stubs = tmp_path / "stubs"
        self.stubs.mkdir()
        self.stub("gitsign", GITSIGN_STUB)
        self.stub("gh", MINT_FORGE_STUB)
        self.draft = tmp_path / "draft"
        self.git(tmp_path, "init", "-q", "--bare", str(self.remote))
        self.git(self.repo, "init", "-q", ".")
        self.git(self.repo, "config", "commit.gpgSign", "false")
        self.git(self.repo, "config", "tag.gpgSign", "false")
        self.git(self.repo, "config", "core.hooksPath", str(self.repo / ".hooks-none"))
        self.git(self.repo, "remote", "add", "origin", str(self.remote))
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("PATH", f"{self.stubs}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("GITHUB_REPOSITORY", "monumental-archive/under-test")
        monkeypatch.setenv("STUB_DRAFT", str(self.draft))
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.setattr(previous_release, "GH", str(self.stubs / "gh"))
        monkeypatch.setattr(sys, "argv", [COMMAND])
        monkeypatch.chdir(self.repo)

    def stub(self, name: str, body: str) -> None:
        """Put a stand-in first on PATH."""
        (self.stubs / name).write_text(body)
        (self.stubs / name).chmod(0o755)

    def git(self, cwd: Path, *args: str) -> str:
        """Run git on the fixture.

        Returns:
            Its output.

        """
        return subprocess.run(
            [support.tool("git"), *args],
            cwd=cwd,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def history(self, subject: str, *, first: str = "v1.0.0") -> None:
        """Commit an initial tree tagged `first`, a feature, then `subject`."""
        (self.repo / "a.txt").write_text("x\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-q", "-m", "feat: initial")
        self.git(self.repo, "tag", "-a", first, "-m", first)
        (self.repo / "b.txt").write_text("y\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-q", "-m", "feat: a change")
        self.git(self.repo, "commit", "-q", "--allow-empty", "-m", subject)

    def hook(self, said: str) -> None:
        """Make origin refuse every push, printing `said`."""
        pre = self.remote / "hooks" / "pre-receive"
        pre.write_text(f"#!/usr/bin/env bash\nprintf %s {said!r} >&2\nexit 1\n")
        pre.chmod(0o755)

    def run(self) -> tuple[int, str, str]:
        """Run the command on the repository.

        Returns:
            The status, what it printed to stdout after stele's own
            summary of the plan (which ends `files=`), and its stderr.

        """
        self.capfd.readouterr()
        status = tag_release.main([])
        out, err = self.capfd.readouterr()
        return status, out.rpartition(STELE_SUMMARY_END)[2], err

    def tags(self, where: Path) -> str:
        """List a repository's v1.1.0 tag.

        Returns:
            The tag's line, or empty.

        """
        return self.git(where, "tag", "--list", "v1.1.0")


@fixture
def mint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
) -> Mint:
    """Give each row its own Mint.

    Returns:
        The row's Mint.

    """
    return Mint(tmp_path, monkeypatch, capfd, env)


def test_the_repository_is_required(
    mint: Mint, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No repository, no URLs and no listing: named, nothing run."""
    monkeypatch.delenv("GITHUB_REPOSITORY")
    status, out, err = mint.run()
    assert (status, out, err) == (1, "", f"{COMMAND}: GITHUB_REPOSITORY must be set\n")


def test_an_ordinary_commit_is_not_a_release_commit(mint: Mint) -> None:
    """A workflow_dispatch on main must not mint a tag for an unprepared tree.

    The manifests and changelog were never bumped, so the version the
    plan derives has nothing behind it.
    """
    mint.history("feat: an ordinary change")
    status, out, err = mint.run()
    assert (status, out) == (1, "")
    assert err.endswith(
        f"{COMMAND}: HEAD is not the release commit for v1.1.0\n"
        "  expected: chore: release v1.1.0\n"
        "  subject:  feat: an ordinary change\n"
    )
    assert not mint.tags(mint.repo)


def test_a_commit_already_tagged_is_a_resume_not_a_failure(mint: Mint) -> None:
    """A re-dispatch onto a tagged commit is a resume, not a failure (#864).

    The work is already done, the tag minted and the version spent, so
    the run has nothing to do and says so. The highest tag on HEAD is
    the one named.
    """
    mint.history("feat: an ordinary change")
    for tag in ("v1.1.0", "v1.10.0", "v1.9.0", "not-a-release"):
        mint.git(mint.repo, "tag", "-a", tag, "-m", tag)
    status, out, err = mint.run()
    assert (status, out, err) == (0, "already minted, nothing to do: v1.10.0\n", "")


def test_a_refused_plan_is_reported_as_one(mint: Mint) -> None:
    """Stele's refusal is followed by this command's: nothing spent (#864)."""
    mint.stub("stele", STELE_STUB)
    mint.history("chore: release v1.1.0")
    status, out, err = mint.run()
    assert (status, out) == (1, "")
    assert err == (
        "stele: refused: tag-taken: v1.1.0 already exists\n"
        f"{COMMAND}: the release plan was refused — see the refusal above\n"
        "  Nothing was minted and no version was spent. A 'tag-taken'\n"
        "  refusal means the namespace already carries this version:\n"
        "  the release is done, or the tag was minted outside this job.\n"
    )


@pytest.mark.parametrize(
    ("plan", "said"),
    [
        pytest.param(
            '{"release": false, "refusals": [{"cause": "empty",'
            ' "detail": "nothing\\nto release"}]}',
            "the plan names no tag to mint",
            id="no-tag",
        ),
        pytest.param(
            '{"version": "1.1.0", "refusals": [{"cause": "empty",'
            ' "detail": "nothing\\nto release"}]}',
            "the plan names no tag to mint",
            id="no-tag-with-version",
        ),
        pytest.param(
            '{"version": "1.1.0", "tag": "v1.1.0", "refusals": [{"cause":'
            ' "empty", "detail": "nothing\\nto release"}]}',
            "the release plan refuses:",
            id="refusals",
        ),
    ],
)
def test_a_plan_that_mints_nothing_names_each_refusal(
    mint: Mint, monkeypatch: pytest.MonkeyPatch, plan: str, said: str
) -> None:
    """Each refusal is one annotation, its newline kept inside it (#1660)."""
    mint.stub("stele", STELE_STUB)
    monkeypatch.setenv("STUB_PLAN", plan)
    mint.history("chore: release v1.1.0")
    status, out, err = mint.run()
    assert (status, out) == (1, "")
    annotation = f"::error::{COMMAND}: empty: nothing%0Ato release\n"
    assert err == f"{COMMAND}: {said}\n{annotation}"


def test_the_workflow_refusal_is_named_and_mints_nothing(mint: Mint) -> None:
    """GitHub's workflows-permission refusal becomes one ::error and a remedy."""
    mint.history("chore: release v1.1.0")
    mint.hook(WORKFLOW_REFUSAL)
    status, out, err = mint.run()
    assert status == 1, err
    assert [TAG_REFUSED.rstrip("\n")] == [
        ln for ln in err.splitlines() if ln.startswith("::")
    ]
    assert err.endswith(TAG_REFUSED), err
    assert "pushed v1.1.0" not in out
    assert "GH013" not in err
    assert not mint.tags(mint.repo)
    assert not mint.tags(mint.remote)


def test_an_unrelated_push_failure_keeps_gits_own_output(mint: Mint) -> None:
    """Any other refusal passes through as before: git's text, git's status."""
    mint.history("chore: release v1.1.0")
    mint.hook("error: some other rule said no\n")
    status, out, err = mint.run()
    assert status == 1, err
    assert "remote: error: some other rule said no" in err
    assert "[remote rejected] v1.1.0 -> v1.1.0" in err
    assert "::error::" not in err
    assert not out
    assert mint.tags(mint.repo) == "v1.1.0\n"
    assert not mint.tags(mint.remote)


def test_an_accepted_push_says_so_and_cuts_the_draft(mint: Mint) -> None:
    """The baseline: the signed tag lands, and the draft carries the notes."""
    mint.history("chore: release v1.1.0")
    status, out, err = mint.run()
    assert status == 0, err
    assert out == "pushed v1.1.0 (signed)\ncreated draft release v1.1.0\n"
    assert mint.tags(mint.remote) == "v1.1.0\n"
    assert "-----BEGIN SIGNED MESSAGE-----" in mint.git(
        mint.remote, "cat-file", "tag", "v1.1.0"
    )
    draft = mint.draft.read_text().splitlines()
    assert draft[0] == "release create v1.1.0 --draft --title v1.1.0 --notes-file -"
    assert "a change" in "\n".join(draft[1:])


def test_a_draft_the_forge_refuses_fails_the_step(
    mint: Mint, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tag is pushed; the draft's failure is still the step's."""
    monkeypatch.setenv("STUB_DRAFT", "")
    mint.history("chore: release v1.1.0")
    status, out, _ = mint.run()
    assert (status, out) == (1, "pushed v1.1.0 (signed)\n")
    assert mint.tags(mint.remote) == "v1.1.0\n"


def test_a_tag_the_signer_cannot_sign_is_not_minted(mint: Mint) -> None:
    """Fail closed: no signature, no tag, nothing pushed (#349 S4)."""
    mint.stub("gitsign", "#!/usr/bin/env bash\nexit 1\n")
    mint.history("chore: release v1.1.0")
    status, out, _ = mint.run()
    assert (status, out) == (128, "")
    assert not mint.tags(mint.repo)
    assert not mint.tags(mint.remote)


class UpgradePath:
    """The mint guard acts on previous_release.py's predecessor (#1592)."""

    def __init__(self, mint: Mint, monkeypatch: pytest.MonkeyPatch) -> None:
        """Lay out edtf's extension in the row's repository."""
        if not JQ:
            pytest.skip("jq drives the forge stub")
        self.mint = mint
        self.monkeypatch = monkeypatch
        self.sql = mint.repo / "crates" / "edtf-postgres" / "sql"
        self.sql.mkdir(parents=True)
        (self.sql.parent / "edtf_postgres.control").write_text("default_version = ''\n")
        monkeypatch.setenv("GITHUB_REPOSITORY", "monumental-archive/edtf")

    def run(
        self, listing: str, sql_at: str, subject: str, *extra: str, graph: bool = True
    ) -> tuple[int, str, str, str]:
        """Mint over edtf's `sql/` at `sql_at`: a feature, then `subject`.

        Returns:
            The status, stdout, stderr, and the remote's tags after it.

        """
        scripts = (TESTDATA / f"edtf-sql-{sql_at}.txt").read_text().split()
        for name in scripts if graph else ():
            (self.sql / name).write_text("")
        for name in extra:
            (self.sql / name).write_text("")
        self.monkeypatch.setenv(
            "STUB_LISTING", str(TESTDATA / listing) if listing else ""
        )
        self.mint.history(subject, first=sql_at)
        status, out, err = self.mint.run()
        return status, out, err, self.mint.git(self.mint.remote, "tag", "--list")


@fixture
def upgrade_path(mint: Mint, monkeypatch: pytest.MonkeyPatch) -> UpgradePath:
    """Give each row its own UpgradePath.

    Returns:
        The row's UpgradePath.

    """
    return UpgradePath(mint, monkeypatch)


def test_an_imported_predecessor_without_a_path_refuses_the_mint(
    upgrade_path: UpgradePath,
) -> None:
    """No 1.2.3--1.3.0 path: refused, naming `edtf-postgres-v1.2.3`."""
    status, _, err, pushed = upgrade_path.run(
        "edtf-releases.json", "v1.2.3", "chore: release v1.3.0"
    )
    assert status == 1
    assert err == (
        f"{COMMAND}: refusing to mint v1.3.0 — no upgrade path"
        " crates/edtf-postgres/sql/edtf_postgres--1.2.3--1.3.0.sql from"
        " published 1.2.3 (edtf-postgres-v1.2.3)\n"
        "  The Release PR derived its path before edtf-postgres-v1.2.3"
        " finished publishing\n"
        "  (#358 seam 5). No tag was minted, so 1.3.0 is NOT burned:\n"
        "  once the in-flight publish is complete, refresh the derivation via\n"
        "  the Release-PR leg (a push to the default branch, or the\n"
        "  release-published trigger) and re-run this job on the refreshed\n"
        "  release commit.\n"
    )
    assert not pushed


def test_the_path_from_the_newest_mints_past_an_older_latest(
    upgrade_path: UpgradePath,
) -> None:
    """Latest is v1.3.4; the path from 1.3.5 is the one owed, and is there."""
    status, out, err, pushed = upgrade_path.run(
        "edtf-releases-v1.3.5.json",
        "v1.3.5",
        "chore: release v1.4.0",
        "edtf_postgres--1.3.5--1.4.0.sql",
    )
    assert status == 0, err
    assert "pushed v1.4.0 (signed)\n" in out
    assert "v1.4.0\n" in pushed


def test_no_installable_predecessor_is_a_first_publish(
    upgrade_path: UpgradePath,
) -> None:
    """An extension with no upgrade scripts yet: no predecessor, it mints."""
    status, out, err, pushed = upgrade_path.run(
        "edtf-releases.json", "v1.2.3", "chore: release v1.3.0", graph=False
    )
    assert status == 0, err
    assert "pushed v1.3.0 (signed)\n" in out
    assert "v1.3.0\n" in pushed


def test_an_unreadable_listing_refuses_the_mint(upgrade_path: UpgradePath) -> None:
    """A failed listing read is a refusal by name, never a pass."""
    status, _, err, pushed = upgrade_path.run("", "v1.2.3", "chore: release v1.3.0")
    assert status == 1
    assert err == (
        "HTTP 502\n"
        f"{COMMAND}: refusing to mint v1.3.0 — the release listing could not be"
        " read\n  to find edtf_postgres's predecessor; nothing was minted,"
        " re-run this job.\n"
    )
    assert not pushed


def test_a_git_read_that_fails_stops_the_step(
    mint: Mint, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Outside a repository git's own failure is the step's status."""
    monkeypatch.chdir(mint.tmp)
    status, out, err = mint.run()
    assert (status, out) == (128, "")
    assert "not a git repository" in err


def test_version_order_is_numeric() -> None:
    """`sort -V`'s order for release tags: 1.10.0 above 1.9.0."""
    order: Callable[[str], tuple[int, ...]] = tag_release.version_key
    assert sorted(["v1.10.0", "v1.9.0", "v1.1.0"], key=order) == [
        "v1.1.0",
        "v1.9.0",
        "v1.10.0",
    ]
