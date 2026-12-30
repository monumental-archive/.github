"""`belt tag-release` against real git and stele, stubbed signer and forge.

The command decides whether a commit may be tagged at all, and every
refusal row stops before the signing step, which is the point: a tag is
immutable, so each is a version number NOT spent. The push rows reach
the push for real: a release commit the plan accepts, a stand-in
signer, and an `origin` whose pre-receive hook answers the way GitHub
answered edtf's v1.3.5 push (#1322). The mint guard's rows read edtf's
captures: its release listing and its extension's `sql/` directory at a
tag (tests/testdata/release/edtf-*), through
belt/release/pgrx/previous_release.py (#1592). Each row runs `main` in process.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, launcher
from belt.release import tag_release
from belt.release.notes import GROUPS, ORDER
from tests.support import shared as support
from tests.unit.release import stubs

if TYPE_CHECKING:
    from tests.support import standins

COMMAND = "tag-release"
STELE_SUMMARY_END = "files=\n"
TESTDATA = Path(__file__).resolve().parents[2] / "testdata" / "release"

# A stand-in for gitsign: git's x509 signing contract is the signature on
# stdout and a SIG_CREATED line on the status fd. Nothing here verifies
# the signature; the rows are about what happens after it is made. It
# signs only in the offline Rekor mode the mint asks for (stele#167).
GITSIGN_STUB = """#!/usr/bin/env bash
cat > /dev/null
[[ $(git config --get gitsign.rekorMode) == offline ]] || exit 1
printf '\\n[GNUPG:] SIG_CREATED ' >&2
printf -- '-----BEGIN SIGNED MESSAGE-----\\nAA==\\n-----END SIGNED MESSAGE-----\\n'
"""

# The forge: its releases are those of ${STUB_LISTING}, a captured
# listing, and the drafts made here, kept in ${STUB_DRAFTS}, each with the
# arguments and the notes that last wrote it. As GitHub does, a second
# create for one tag makes a second draft. It refuses, with a status of
# its own, a call that starts with ${STUB_REFUSES}.
MINT_FORGE_STUB = """#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "$*" >> "${STUB_GH_LOG}"
if [[ -n ${STUB_REFUSES} && $* == "${STUB_REFUSES}"* ]]; then
  echo "HTTP 502" >&2
  exit 4
fi
written() {
  jq --arg tag "$3" --arg argv "$*" --rawfile body /dev/stdin "${write}" \\
    "${STUB_DRAFTS}" > "${STUB_DRAFTS}.new"
  mv "${STUB_DRAFTS}.new" "${STUB_DRAFTS}"
}
case "$1 $2" in
  "release create")
    write='. + [{tag_name: $tag, draft: true, assets: [], $argv, $body}]'
    written "$@"
    ;;
  "release edit")
    write='map(if .tag_name == $tag then . + {$argv, $body} else . end)'
    written "$@"
    ;;
  *)
    while [[ $1 != --jq ]]; do shift; done
    jq -s add "${STUB_LISTING}" "${STUB_DRAFTS}" | jq -r "$2"
    ;;
esac
"""


# Origin's pre-receive hook: it refuses every push, printing
# ${STUB_HOOK_SAYS}. The second also drops the file ${STUB_HOOK_DROPS}
# names, before the refusal reaches the pusher.
HOOK_REFUSES = """#!/usr/bin/env bash
printf '%s' "${STUB_HOOK_SAYS}" >&2
exit 1
"""
HOOK_DROPS = """#!/usr/bin/env bash
printf '%s' "${STUB_HOOK_SAYS}" >&2
rm "${STUB_HOOK_DROPS}"
exit 1
"""

# GitHub's refusal, as edtf's release run 43786670848 printed it, sent by
# a pre-receive hook so git relays it with the same `remote:` prefix.
WORKFLOW_REFUSAL = (
    "error: GH013: Repository rule violations found for refs/tags/v1.1.0.\n"
    "- refusing to allow a GitHub App to create or update workflow"
    " `.github/workflows/audit.yml` without `workflows` permission\n"
)

# A plan stele accepts, as the stand-in writes it for the rows that read
# what the command hands stele and gh.
PLAN_DOCUMENT: dict[str, object] = {
    "release": True,
    "version": "1.1.0",
    "tag": "v1.1.0",
    "commit": {"subject": "chore: release v1.1.0"},
    "notes": "## v1.1.0\n\n- a change",
}
PLAN = json.dumps(PLAN_DOCUMENT)

# The arguments that make a draft and those that bring it up to date.
CREATED = "release create v1.1.0 --draft --title v1.1.0 --notes-file -"
EDITED = "release edit v1.1.0 --notes-file -"

URL = "https://github.com/monumental-archive/under-test"

TAG_REFUSED = (
    f"::error::{COMMAND}: the push of v1.1.0 was refused: a workflow-changing"
    " commit"
    " reached the default branch after the release commit, so its workflow"
    " files differ from the release commit's, and GitHub will not let the"
    " tag-mint App create a ref that would change them. v1.1.0 has not been"
    " minted and 1.1.0 is not spent. Land one change on the default branch"
    " that makes its workflow files equal to the release commit's again (the"
    " commit that moved them, reverted); the next run of the release workflow"
    " then tags it (docs/runbook.md).\n"
)


class Mint:
    """A release repository, its origin, and the stand-ins on PATH."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Lay out the stubs; each row builds the history it is about."""
        self.tmp = tmp_path
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.store = store
        home = tmp_path / "home"
        home.mkdir()
        self.env = env(home)
        self.remote = tmp_path / "remote.git"
        self.repo = tmp_path / "repo"
        self.repo.mkdir()
        self.stubs = tmp_path / "stubs"
        self.stub("gitsign", GITSIGN_STUB)
        self.stub("gh", MINT_FORGE_STUB)
        for name in ("stele", "jq"):
            (self.stubs / name).symlink_to(support.tool(name))
        self.releases = tmp_path / "releases.json"
        self.releases.write_text("[]")
        self.made = tmp_path / "drafts.json"
        self.made.write_text("[]")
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
        monkeypatch.setenv("STUB_LISTING", str(self.releases))
        monkeypatch.setenv("STUB_DRAFTS", str(self.made))
        monkeypatch.setenv("STUB_REFUSES", "")
        monkeypatch.setenv("STUB_GH_LOG", str(tmp_path / "gh.log"))
        monkeypatch.setenv("STUB_STELE_LOG", str(tmp_path / "stele.log"))
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.setattr(sys, "argv", [COMMAND])
        monkeypatch.chdir(self.repo)

    def stub(self, name: str, body: str) -> None:
        """Put a stand-in first on PATH."""
        self.store.plant(self.stubs / name, body)

    def git(self, cwd: Path, *args: str) -> str:
        """Run git on the fixture.

        Returns:
            Its output.

        """
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def commit(self, subject: str, name: str) -> str:
        """Commit the tree with one more line in the file `name`.

        Returns:
            The commit.

        """
        with (self.repo / name).open("a") as written:
            written.write(f"{subject}\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-q", "-m", subject)
        return self.head()

    def head(self) -> str:
        """Name the commit the repository is at.

        Returns:
            The commit.

        """
        return self.git(self.repo, "rev-parse", "HEAD").strip()

    def history(self, subject: str, *, first: str = "v1.0.0") -> str:
        """Commit a tree tagged `first`, a feature, then `subject`'s changelog.

        Returns:
            The last commit, the one that wrote CHANGELOG.md.

        """
        self.commit("feat: initial", "a.txt")
        self.git(self.repo, "tag", "-a", first, "-m", first)
        self.commit("feat: a change", "b.txt")
        return self.commit(subject, "CHANGELOG.md")

    def hook(self, said: str, body: str = HOOK_REFUSES) -> None:
        """Make origin refuse every push, printing `said`."""
        pre = self.remote / "hooks" / "pre-receive"
        self.store.plant(pre, body)
        self.monkeypatch.setenv("STUB_HOOK_SAYS", said)

    def run(self) -> tuple[int, str, str]:
        """Run the command on the repository.

        Returns:
            The status, what it printed to stdout after stele's own
            summary of the plan (which ends `files=`), and its stderr.

        """
        self.capfd.readouterr()
        status = launcher.ended(lambda: tag_release.main([]))
        out, err = self.capfd.readouterr()
        return status, out.rpartition(STELE_SUMMARY_END)[2], err

    def drafts(self) -> list[tuple[str, str]]:
        """Read the drafts the forge holds.

        Returns:
            For each, the `gh` arguments that last wrote it and its notes.

        """
        made = decoded.as_array(decoded.load_json(self.made.read_bytes()), "drafts")
        drafts = [decoded.as_object(draft, "a draft") for draft in made]
        return [
            (
                decoded.as_str(draft["argv"], "its arguments"),
                decoded.as_str(draft["body"], "its notes"),
            )
            for draft in drafts
        ]

    def tags(self, where: Path) -> str:
        """List a repository's v1.1.0 tag.

        Returns:
            The tag's line, or empty.

        """
        return self.git(where, "tag", "--list", "v1.1.0")


@pytest.fixture
def mint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    store: standins.Store,
) -> Mint:
    """Give each row its own Mint.

    Returns:
        The row's Mint.

    """
    return Mint(tmp_path, monkeypatch, capfd, env, store)


def test_the_repository_is_required(
    mint: Mint, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No repository, no URLs and no listing: named, nothing run."""
    monkeypatch.delenv("GITHUB_REPOSITORY")
    status, out, err = mint.run()
    assert (status, out, err) == (1, "", f"{COMMAND}: GITHUB_REPOSITORY must be set\n")


def test_a_release_commit_behind_the_tip_is_tagged(mint: Mint) -> None:
    """The branch holds it untagged, so the run tags it, not its tip (#3008).

    The merge queue pushed the release commit and the entry behind it as
    one update, so no run ever has the release commit as its head.
    """
    release = mint.history("chore: release v1.1.0")
    tip = mint.commit("fix: a merge behind the release", "c.txt")
    status, out, err = mint.run()
    assert (status, out) == (
        0,
        "created draft release v1.1.0\npushed v1.1.0 (signed)\n",
    ), err
    assert mint.git(mint.remote, "rev-parse", "v1.1.0^{commit}").strip() == release
    assert release != tip
    ((argv, notes),) = mint.drafts()
    assert argv == CREATED
    assert "a change" in notes
    assert "a merge behind the release" not in notes


def test_a_reverted_release_commit_is_not_tagged(mint: Mint) -> None:
    """A revert is the last writer, and the release it took back stays untagged."""
    release = mint.history("chore: release v1.1.0")
    mint.git(mint.repo, "revert", "--no-commit", release)
    subject = "revert: take back the v1.1.0 release commit"
    mint.git(mint.repo, "commit", "-q", "-m", subject)
    status, out, err = mint.run()
    assert status == 0, err
    assert out == (
        f"nothing awaits a tag: {mint.head()}, the last commit to write"
        f" CHANGELOG.md, is not a release commit: {subject}\n"
    )
    assert (mint.tags(mint.repo), mint.tags(mint.remote)) == ("", "")
    assert not mint.drafts()


def test_a_tagged_release_commit_awaits_nothing(mint: Mint) -> None:
    """The tag is minted and the version spent: success, and no second tag (#864)."""
    release = mint.history("chore: release v1.1.0")
    mint.git(mint.repo, "tag", "-a", "v1.1.0", "-m", "v1.1.0")
    mint.commit("feat: the next change", "c.txt")
    mint.git(mint.repo, "tag", "-a", "v1.1.1", "-m", "v1.1.1")
    status, out, err = mint.run()
    assert (status, err) == (0, "")
    assert out == (
        f"nothing awaits a tag: {release}, the last commit to write"
        " CHANGELOG.md, is in v1.1.0, v1.1.1\n"
    )
    assert mint.git(mint.repo, "tag", "--list") == "v1.0.0\nv1.1.0\nv1.1.1\n"
    assert not mint.git(mint.remote, "tag", "--list")
    assert not mint.drafts()


def test_a_tree_with_no_changelog_writer_awaits_nothing(mint: Mint) -> None:
    """A repository before its first release has nothing to tag."""
    mint.commit("feat: initial", "a.txt")
    status, out, err = mint.run()
    assert (status, out, err) == (
        0,
        "nothing awaits a tag: no commit wrote CHANGELOG.md\n",
        "",
    )
    assert not mint.git(mint.repo, "tag", "--list")


def test_an_ordinary_commit_is_not_a_release_commit(mint: Mint) -> None:
    """An ordinary commit that writes the changelog is passed over by name.

    The manifests were never bumped, so the version the plan derives has
    nothing behind it.
    """
    ordinary = mint.history("feat: an ordinary change")
    status, out, err = mint.run()
    assert status == 0, err
    assert out == (
        f"nothing awaits a tag: {ordinary}, the last commit to write"
        " CHANGELOG.md, is not a release commit: feat: an ordinary change\n"
    )
    assert (mint.tags(mint.repo), mint.tags(mint.remote)) == ("", "")
    assert not mint.drafts()


def test_a_history_that_is_no_text_is_refused(mint: Mint) -> None:
    """A last writer whose subject is not UTF-8 is named, never guessed at (#3649).

    `git commit` writes such a subject as UTF-8, so this one is written as
    another tool may write it.
    """
    mint.commit("feat: initial", "CHANGELOG.md")
    raw = mint.git(mint.repo, "cat-file", "commit", "HEAD").encode()
    made = subprocess.run(
        ["git", "hash-object", "-t", "commit", "-w", "--stdin"],
        cwd=mint.repo,
        env=mint.env,
        input=raw.replace(b"feat: initial", b"docs: a \xff"),
        check=True,
        capture_output=True,
    ).stdout.decode()
    mint.git(mint.repo, "reset", "-q", "--hard", made.strip())
    status, out, err = mint.run()
    assert (status, out) == (1, "")
    assert err == (
        f"{COMMAND}: could not find what wrote CHANGELOG.md:"
        " git's answer is not UTF-8: byte 49 cannot be decoded\n"
    )
    assert not mint.drafts()


def test_a_writer_with_nothing_to_release_is_passed_over(mint: Mint) -> None:
    """A changelog amended after a release: the plan at it names no commit."""
    mint.commit("feat: initial", "CHANGELOG.md")
    mint.git(mint.repo, "tag", "-a", "v1.0.0", "-m", "v1.0.0")
    amended = mint.commit("docs: amend the changelog", "CHANGELOG.md")
    status, out, err = mint.run()
    assert status == 0, err
    assert out.endswith(
        f"\nnothing awaits a tag: {amended}, the last commit to write"
        " CHANGELOG.md, is not a release commit: docs: amend the changelog\n"
    )
    assert mint.git(mint.repo, "tag", "--list") == "v1.0.0\n"
    assert not mint.drafts()


def test_a_release_commit_on_a_merged_branch_is_not_tagged(mint: Mint) -> None:
    """The branch's own commit is the merge; what it brought in is not tagged."""
    mint.commit("feat: initial", "a.txt")
    mint.git(mint.repo, "tag", "-a", "v1.0.0", "-m", "v1.0.0")
    mint.git(mint.repo, "checkout", "-q", "-b", "side")
    mint.commit("feat: a change", "b.txt")
    mint.commit("chore: release v1.1.0", "CHANGELOG.md")
    mint.git(mint.repo, "checkout", "-q", "-")
    subject = "chore: merge the side branch"
    mint.git(mint.repo, "merge", "-q", "--no-ff", "-m", subject, "side")
    merge = mint.head()
    status, out, err = mint.run()
    assert status == 0, err
    assert out == (
        f"nothing awaits a tag: {merge}, the last commit to write"
        f" CHANGELOG.md, is not a release commit: {subject}\n"
    )
    assert (mint.tags(mint.repo), mint.tags(mint.remote)) == ("", "")


def test_a_tag_that_names_no_release_is_not_its_tag(mint: Mint) -> None:
    """Only a `v<digit>` tag is a minted release: the commit still awaits one."""
    mint.history("chore: release v1.1.0")
    mint.git(mint.repo, "tag", "-a", "latest", "-m", "latest")
    status, out, err = mint.run()
    assert (status, out) == (
        0,
        "created draft release v1.1.0\npushed v1.1.0 (signed)\n",
    ), err
    assert mint.tags(mint.remote) == "v1.1.0\n"


def test_a_refused_plan_is_reported_as_one(mint: Mint) -> None:
    """Stele's refusal is followed by this command's: nothing spent (#864)."""
    mint.stub("stele", stubs.STELE_PLAN)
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
    assert (mint.tags(mint.repo), mint.tags(mint.remote)) == ("", "")
    assert not mint.drafts()


@pytest.mark.parametrize(
    "plan",
    [
        pytest.param({"tag": None}, id="no-tag"),
        pytest.param({"tag": 1}, id="tag-not-a-string"),
        pytest.param({"version": None}, id="no-version"),
        pytest.param({"tag": "v1.1.0\0"}, id="a-nul-in-the-tag"),
    ],
)
def test_a_plan_that_names_no_tag_mints_nothing(
    mint: Mint, monkeypatch: pytest.MonkeyPatch, plan: dict[str, object]
) -> None:
    """No tag, no version, or a tag no program can be given: refused by name."""
    mint.stub("stele", stubs.STELE_PLAN)
    monkeypatch.setenv("STUB_PLAN", json.dumps(PLAN_DOCUMENT | plan))
    mint.history("chore: release v1.1.0")
    status, out, err = mint.run()
    assert (status, out) == (1, "")
    assert err == f"{COMMAND}: the plan names no tag to mint\n"
    assert (mint.tags(mint.repo), mint.tags(mint.remote)) == ("", "")


@pytest.mark.parametrize(
    "plan",
    [
        pytest.param({"commit": None}, id="no-commit"),
        pytest.param({"commit": "x"}, id="commit-not-an-object"),
    ],
)
def test_a_plan_that_names_no_release_commit_mints_nothing(
    mint: Mint, monkeypatch: pytest.MonkeyPatch, plan: dict[str, object]
) -> None:
    """With no subject to compare, any commit would pass: refused by name."""
    mint.stub("stele", stubs.STELE_PLAN)
    monkeypatch.setenv("STUB_PLAN", json.dumps(PLAN_DOCUMENT | plan))
    mint.history("feat: an ordinary change")
    status, out, err = mint.run()
    assert (status, out) == (1, "")
    assert err == f"{COMMAND}: the plan names no release commit\n"
    assert (mint.tags(mint.repo), mint.tags(mint.remote)) == ("", "")


def test_a_plan_that_is_not_an_object_ends_the_step(
    mint: Mint, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan is read by the loader, and its refusal names the plan."""
    mint.stub("stele", stubs.STELE_PLAN)
    monkeypatch.setenv("STUB_PLAN", "[]")
    mint.history("chore: release v1.1.0")
    with pytest.raises(decoded.UndecodableError) as refused:
        tag_release.main([])
    assert str(refused.value) == "the release plan is not an object"
    assert (mint.tags(mint.repo), mint.tags(mint.remote)) == ("", "")


def test_a_plan_that_does_not_decode_carries_its_file(
    mint: Mint, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The plan stele wrote is the subject, by its path (#3116)."""
    mint.stub("stele", stubs.STELE_PLAN)
    monkeypatch.setenv("STUB_PLAN", '{"a": ')
    plan = tmp_path / "tag-plan.json"
    with pytest.raises(decoded.UndecodableError) as caught:
        tag_release.derive(plan, "o/r")
    assert (caught.value.subject, str(caught.value)) == (
        str(plan),
        "Expecting value: line 1 column 7 (char 6)",
    )


def test_stele_and_gh_are_handed_the_repository_and_the_plan(
    mint: Mint, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The URLs stele is handed name the repository; the notes are the plan's."""
    mint.stub("stele", stubs.STELE_PLAN)
    monkeypatch.setenv("STUB_PLAN", PLAN)
    mint.history("chore: release v1.1.0")
    status, out, err = mint.run()
    assert (status, out) == (
        0,
        "created draft release v1.1.0\npushed v1.1.0 (signed)\n",
    ), err
    argv = (mint.tmp / "stele.log").read_text().split("\0")[:-1]
    assert argv[:-1] == [
        "derive",
        "release-plan",
        "--git-dir",
        ".",
        "--compat-record",
        ":(glob)**/*.snapshot.*",
        "--groups",
        GROUPS,
        "--group-order",
        ORDER,
        "--breaking-group",
        "Breaking",
        "--compare-url",
        f"{URL}/compare/",
        "--release-url",
        f"{URL}/releases/tag/",
        "--pull-url",
        f"{URL}/pull/",
        "--out",
    ]
    assert mint.drafts() == [(CREATED, "## v1.1.0\n\n- a change\n")]
    listed = (
        "api --paginate repos/monumental-archive/under-test/releases"
        ' --jq .[] | select(.tag_name == "v1.1.0") | .draft'
    )
    assert (mint.tmp / "gh.log").read_text() == f"{listed}\n{CREATED}\n"


def test_no_gitsign_on_path_mints_nothing(
    mint: Mint, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The signer is named before git is asked to sign (#349 S4)."""
    mint.stub("stele", stubs.STELE_PLAN)
    (mint.stubs / "gitsign").unlink()
    monkeypatch.setenv("STUB_PLAN", PLAN)
    mint.history("chore: release v1.1.0")
    monkeypatch.setenv("PATH", f"{mint.stubs}{os.pathsep}/usr/bin{os.pathsep}/bin")
    status, out, err = mint.run()
    assert (status, out) == (1, "created draft release v1.1.0\n")
    assert err == (
        f"{COMMAND}: gitsign is not on PATH, so v1.1.0 cannot be signed;"
        " nothing was minted\n"
    )
    assert (mint.tags(mint.repo), mint.tags(mint.remote)) == ("", "")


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
    assert err.endswith(f"{COMMAND}: git push origin v1.1.0 exited 1\n")
    assert "::error::" not in err
    assert out == "created draft release v1.1.0\n"
    assert mint.tags(mint.repo) == "v1.1.0\n"
    assert not mint.tags(mint.remote)


def test_a_push_refused_in_words_that_are_no_text_keeps_them(mint: Mint) -> None:
    """A byte that is not UTF-8 is its escape, and the refusal is said (#3649)."""
    mint.history("chore: release v1.1.0")
    pre = mint.remote / "hooks" / "pre-receive"
    pre.write_text("#!/bin/sh\nprintf 'no: \\377\\n' >&2\nexit 1\n")
    pre.chmod(0o755)
    status, out, err = mint.run()
    assert (status, out) == (1, "created draft release v1.1.0\n")
    assert "remote: no: \\xff" in err
    assert err.endswith(f"{COMMAND}: git push origin v1.1.0 exited 1\n")


def test_a_push_that_cannot_reach_origin_keeps_gits_status(mint: Mint) -> None:
    """The step ends with git's own status, not 1: here 128, no such remote."""
    mint.history("chore: release v1.1.0")
    mint.git(mint.repo, "remote", "remove", "origin")
    status, out, err = mint.run()
    assert (status, out) == (128, "created draft release v1.1.0\n")
    assert err.endswith(f"{COMMAND}: git push origin v1.1.0 exited 128\n")
    assert [argv for argv, _ in mint.drafts()] == [CREATED]


def test_an_accepted_push_says_so_and_cuts_the_draft(mint: Mint) -> None:
    """The baseline: the signed tag lands, and the draft carries the notes."""
    mint.history("chore: release v1.1.0")
    status, out, err = mint.run()
    assert status == 0, err
    assert out == "created draft release v1.1.0\npushed v1.1.0 (signed)\n"
    assert mint.tags(mint.remote) == "v1.1.0\n"
    assert "-----BEGIN SIGNED MESSAGE-----" in mint.git(
        mint.remote, "cat-file", "tag", "v1.1.0"
    )
    ((argv, notes),) = mint.drafts()
    assert argv == CREATED
    assert "a change" in notes


def test_a_draft_the_forge_refuses_mints_nothing(
    mint: Mint, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The draft comes before the tag, so its failure spends nothing (#3043)."""
    monkeypatch.setenv("STUB_REFUSES", "release create")
    mint.history("chore: release v1.1.0")
    status, out, err = mint.run()
    assert (mint.tags(mint.repo), mint.tags(mint.remote)) == ("", "")
    assert (status, out) == (4, "")
    assert err.endswith("HTTP 502\n")
    assert not mint.drafts()


def test_a_push_that_fails_after_the_draft_is_finished_by_the_next_run(
    mint: Mint,
) -> None:
    """The next run updates the draft it finds and pushes the tag (#3043)."""
    mint.history("chore: release v1.1.0")
    mint.hook(WORKFLOW_REFUSAL)
    status, out, _ = mint.run()
    assert (status, out) == (1, "created draft release v1.1.0\n")
    ((created, notes),) = mint.drafts()
    assert created == CREATED
    assert not mint.tags(mint.remote)
    (mint.remote / "hooks" / "pre-receive").unlink()
    status, out, err = mint.run()
    assert (status, out) == (
        0,
        "updated draft release v1.1.0\npushed v1.1.0 (signed)\n",
    ), err
    assert mint.drafts() == [(EDITED, notes)]
    assert mint.tags(mint.remote) == "v1.1.0\n"


def test_a_listing_that_fails_mints_nothing(
    mint: Mint, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A listing that could not be read is never read as "no release"."""
    monkeypatch.setenv("STUB_REFUSES", "api ")
    mint.history("chore: release v1.1.0")
    status, out, err = mint.run()
    assert (status, out) == (4, "")
    assert err.endswith("HTTP 502\n")
    assert not mint.drafts()
    assert (mint.tags(mint.repo), mint.tags(mint.remote)) == ("", "")


def test_a_published_release_with_no_tag_is_refused(mint: Mint) -> None:
    """No run of this job makes one, so it is named and left alone."""
    mint.releases.write_text(
        '[{"tag_name": "v1.0.0", "draft": false, "assets": []},'
        ' {"tag_name": "v1.1.0", "draft": false, "assets": []}]'
    )
    mint.history("chore: release v1.1.0")
    status, out, err = mint.run()
    assert (status, out) == (1, "")
    assert err.endswith(
        f"{COMMAND}: refusing to mint v1.1.0 — a published release already"
        " names it\n"
        "  This job publishes nothing, so that release was made outside it.\n"
    )
    assert not mint.drafts()
    assert (mint.tags(mint.repo), mint.tags(mint.remote)) == ("", "")


def test_a_tag_the_signer_cannot_sign_is_not_minted(mint: Mint) -> None:
    """Fail closed: git's one finding, no tag, nothing pushed (#349 S4, #3063)."""
    mint.stub("gitsign", "#!/usr/bin/env bash\nexit 1\n")
    mint.history("chore: release v1.1.0")
    mint.stub("stele", stubs.STELE_PLAN)
    mint.monkeypatch.setenv("STUB_PLAN", PLAN)
    status, out, err = mint.run()
    assert (status, out) == (1, "created draft release v1.1.0\n")
    assert err.startswith(
        f"{COMMAND}: git could not sign v1.1.0 (exit 128):"
        " error: gpg failed to sign the data"
    ), err
    assert err.count("\n") == 1, err
    assert not mint.tags(mint.repo)
    assert not mint.tags(mint.remote)


def test_a_refused_tag_git_cannot_drop_is_named(mint: Mint) -> None:
    """The push refused and the local tag already gone: git's finding (#3063)."""
    mint.stub("stele", stubs.STELE_PLAN)
    mint.monkeypatch.setenv("STUB_PLAN", PLAN)
    mint.history("chore: release v1.1.0")
    mint.hook(WORKFLOW_REFUSAL, HOOK_DROPS)
    dropped = mint.repo / ".git" / "refs" / "tags" / "v1.1.0"
    mint.monkeypatch.setenv("STUB_HOOK_DROPS", str(dropped))
    status, out, err = mint.run()
    assert (status, out) == (1, "created draft release v1.1.0\n")
    assert err == (
        f"{COMMAND}: git could not drop the local tag v1.1.0 (exit 1):"
        " error: tag 'v1.1.0' not found.\n"
    )
    assert not mint.tags(mint.remote)


def test_a_release_commit_git_cannot_check_out_mints_nothing(mint: Mint) -> None:
    """A local change in the way: git's finding, and no plan is derived (#3063)."""
    release = mint.history("chore: release v1.1.0")
    mint.commit("fix: a merge behind the release", "b.txt")
    (mint.repo / "b.txt").write_text("not committed\n")
    status, out, err = mint.run()
    assert (status, out) == (1, "")
    assert err.startswith(
        f"{COMMAND}: git could not check out {release} (exit 1):"
        " error: Your local changes to the following files would be overwritten"
    ), err
    assert err.count("\n") == 1, err
    assert not mint.drafts()
    assert (mint.tags(mint.repo), mint.tags(mint.remote)) == ("", "")


def test_release_tags_git_cannot_list_are_not_no_tags(mint: Mint) -> None:
    """A setting only `git tag` refuses: its finding, and nothing minted (#3063)."""
    mint.history("chore: release v1.1.0")
    mint.git(mint.repo, "config", "tag.sort", "bogus")
    assert mint.run() == (
        1,
        "",
        (
            f"{COMMAND}: git could not list the release tags (exit 128):"
            " fatal: unknown field name: bogus\n"
        ),
    )
    assert not mint.drafts()


class UpgradePath:
    """The mint guard acts on previous_release.py's predecessor (#1592)."""

    def __init__(self, mint: Mint, monkeypatch: pytest.MonkeyPatch) -> None:
        """Lay out edtf's extension in the row's repository."""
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
        if listing:
            self.monkeypatch.setenv("STUB_LISTING", str(TESTDATA / listing))
        else:
            self.monkeypatch.setenv("STUB_REFUSES", "api ")
        self.mint.history(subject, first=sql_at)
        status, out, err = self.mint.run()
        return status, out, err, self.mint.git(self.mint.remote, "tag", "--list")


@pytest.fixture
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
        " was published\n"
        "  (#358 seam 5). No tag was minted, so 1.3.0 is NOT burned:\n"
        "  revert the release commit in one pull request. The Release PR is\n"
        "  then regenerated from the default branch, with a path derived\n"
        "  against what is published now (docs/runbook.md).\n"
    )
    assert not pushed
    (listed,) = (upgrade_path.mint.tmp / "gh.log").read_text().splitlines()
    assert listed.startswith("api repos/monumental-archive/edtf/releases --paginate ")


def test_an_extension_with_no_predecessor_does_not_end_the_check(
    upgrade_path: UpgradePath,
) -> None:
    """A first publish listed before edtf's missing path: still refused."""
    first = upgrade_path.mint.repo / "crates" / "aaa"
    first.mkdir(parents=True)
    (first / "aaa.control").write_text("default_version = ''\n")
    status, _, err, pushed = upgrade_path.run(
        "edtf-releases.json", "v1.2.3", "chore: release v1.3.0"
    )
    assert status == 1
    assert err.startswith(
        f"{COMMAND}: refusing to mint v1.3.0 — no upgrade path"
        " crates/edtf-postgres/sql/edtf_postgres--1.2.3--1.3.0.sql from"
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
    """Outside a repository: git's own words, in one finding."""
    monkeypatch.chdir(mint.tmp)
    status, out, err = mint.run()
    assert (status, out) == (1, "")
    assert "git could not find what wrote CHANGELOG.md (exit 128): fatal: not a" in err
