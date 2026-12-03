"""Table tests for the release scripts' guard branches (#772).

The scripts in `release/` are mostly capability — build a container,
call an API, sign a tag — and capability is release-lab's to prove at
full width. What is testable here without any of that is every branch
that maps an input to a DECISION before the capability starts: a missing
variable, a tree that is not applicable, a forge answer that means
"nothing to do", a refusal.

Those branches are the least exercised code in the org, and #364 named
the failure mode precisely: a guard that skips when it should run looks
exactly like success. Each row below therefore states which branch it
is, and the negative rows matter as much as the positive ones — a skip
that cannot be told from a pass is the defect.

WHAT IS NOT HERE, deliberately. `derive-coverage-floor.sh`'s measuring
branch shells into the belt's `coverage-measure.sh`; `rust-build.sh`
past its input validation runs a real `cargo auditable build`;
`tag-release.sh` past its refusals signs with gitsign and pushes.
None of those is a pure input-to-decision mapping, and #772 kept the
container integration legs with release-lab on exactly that line.
The Release-PR writers' rows are `belt release-pr`'s, in process, in
test_release_pr.py.

WHAT IT MAY NOT TOUCH. Every subprocess here takes `hermetic_env()`,
the contract `test_generate_pgrx_upgrade.py` states for #857: every
`GIT_*` dropped but the editor, HOME redirected, an identity supplied.
`cwd=` is no defence, because `GIT_DIR` is an absolute override git
obeys wherever it is standing.

Run through the gate as `mise run test`, which `ci` collects.
"""

import os
import subprocess
import tempfile
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from belt.testing.typed_pytest import fixture
from tests import support

CANON = support.CANON
RELEASE = CANON / "release"
TESTDATA = Path(__file__).resolve().parent / "testdata"
BASH = support.tool("bash")


GIT = support.optional_tool("git")
JQ = support.optional_tool("jq")
STELE = support.optional_tool("stele")


# `gh` for the record-draft rows. It answers the two reads the script
# makes from a fixture the test writes, and captures the notes body the
# script would have posted so the row can assert what was written rather
# than that something was.
GH_STUB = """#!/usr/bin/env bash
set -uo pipefail
if [[ ${1:-} == release && ${2:-} == view ]]; then
  [[ -f ${STATE}/exists ]] || exit 1
  for arg in "$@"; do
    case "${arg}" in
      isDraft) cat "${STATE}/isDraft"; exit 0 ;;
      body) cat "${STATE}/body"; exit 0 ;;
    esac
  done
  exit 0
fi
if [[ ${1:-} == release && ${2:-} == edit ]]; then
  prev=""
  while [[ $# -gt 0 ]]; do
    if [[ $1 == --notes-file ]]; then prev="$2"; fi
    shift
  done
  cp "${prev}" "${STATE}/posted"
  exit 0
fi
echo "gh stub: refusing '$*'" >&2
exit 1
"""


IDENTITY_NAME = "release guard harness"
IDENTITY_EMAIL = "harness@example.invalid"


# A row that asserts an input is REQUIRED only means something in an
# environment where the input is genuinely absent, and a GitHub runner
# supplies several of them ambiently — `GITHUB_REPOSITORY`, `GITHUB_SHA`,
# `RUNNER_TEMP` — as the release job supplies its step inputs
# (`VERSION`, `PLAN`, `APP_SLUG`). So nothing reaches a fixture by
# inheritance except what tests/support.py names; every input a row wants is
# supplied explicitly through `overrides`.


def hermetic_env(home: Path, *, env: support.Env, **overrides: str) -> dict[str, str]:
    """Build a fixture's environment through tests/support.py (#1508, #1514).

    Returns:
        support.env for `home`, with this harness's git identity, and
        any overrides applied last.

    """
    stated = {
        "GIT_AUTHOR_NAME": IDENTITY_NAME,
        "GIT_AUTHOR_EMAIL": IDENTITY_EMAIL,
        "GIT_COMMITTER_NAME": IDENTITY_NAME,
        "GIT_COMMITTER_EMAIL": IDENTITY_EMAIL,
    }
    return env(home, **(stated | overrides))


def run_script(
    name: str, root: Path, *, make_env: support.Env, **env: str
) -> subprocess.CompletedProcess[str]:
    """Run one release script in a fixture directory.

    Returns:
        The completed process, never raising on a non-zero status: a
        refusal is the thing under test.

    """
    # Inside the fixture, never beside it: a sibling of a
    # `TemporaryDirectory()` outlives the cleanup and leaks a directory
    # per row. None of these scripts stages anything, so a dot-directory
    # in the tree is invisible to the `git ls-files` reads they do make.
    home = root / ".home"
    home.mkdir(exist_ok=True)
    return subprocess.run(
        [BASH, str(RELEASE / name)],
        cwd=root,
        env=hermetic_env(home, **env, env=make_env),
        capture_output=True,
        text=True,
        check=False,
    )


def emitted(path: Path) -> dict[str, str]:
    """Parse a GITHUB_OUTPUT file into its key/value pairs.

    Returns:
        The emitted step outputs; an absent file reads as none emitted.

    """
    if not path.exists():
        return {}
    pairs = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        pairs[key] = value
    return pairs


class DraftRecorder:
    """`record-draft.sh` driven against a stubbed forge."""

    def __init__(self, root: str, *, env: support.Env) -> None:
        """Install the stub and default the forge to an unannotated draft."""
        self.make_env = env
        self.root = Path(root)
        self.state = self.root / "state"
        self.state.mkdir()
        bindir = self.root / "stubbin"
        bindir.mkdir()
        gh = bindir / "gh"
        gh.write_text(GH_STUB)
        gh.chmod(0o755)
        self.bindir = bindir
        self.forge(exists=True, is_draft=True, body="the release notes\n")

    def forge(self, *, exists: bool, is_draft: bool = True, body: str = "") -> None:
        """Set what the stubbed forge will say about the release."""
        marker = self.state / "exists"
        if exists:
            marker.write_text("")
        elif marker.exists():
            marker.unlink()
        (self.state / "isDraft").write_text("true" if is_draft else "false")
        (self.state / "body").write_text(body)

    def record(self, **env: str) -> subprocess.CompletedProcess[str]:
        """Run the recorder with the stub first on PATH.

        Returns:
            The completed process.

        """
        return run_script(
            "record-draft.sh",
            self.root,
            PATH=f"{self.bindir}:{os.environ['PATH']}",
            STATE=str(self.state),
            **env,
            make_env=self.make_env,
        )

    def posted(self) -> str:
        """Read back what the script would have published.

        Returns:
            The notes body the script posted, or the empty string when
            it posted nothing — which several rows assert.

        """
        posted = self.state / "posted"
        return posted.read_text(encoding="utf-8") if posted.exists() else ""


# The inputs `record-draft.sh` will not act on.
def test_a_missing_repo_is_refused(env: support.Env) -> None:
    """REPO defaults to GITHUB_REPOSITORY, and neither being set is fatal."""
    with TemporaryDirectory() as d:
        result = DraftRecorder(d, env=env).record(TAG="v1.0.0", KIND="burn")
    assert result.returncode == 1
    assert "REPO is unset" in result.stderr


def test_a_missing_tag_is_refused(env: support.Env) -> None:
    """There is no default tag: a record is about one version number."""
    with TemporaryDirectory() as d:
        result = DraftRecorder(d, env=env).record(REPO="o/r", KIND="burn")
    assert result.returncode == 1
    assert "TAG is unset" in result.stderr


def test_a_kind_outside_the_two_is_refused_by_name(env: support.Env) -> None:
    """Burn and rehearsal are different claims; a third is neither."""
    with TemporaryDirectory() as d:
        result = DraftRecorder(d, env=env).record(
            REPO="o/r", TAG="v1.0.0", KIND="cleanup"
        )
    assert result.returncode == 1
    assert "KIND must be burn or rehearsal, got 'cleanup'" in result.stderr


def test_a_read_that_fails_is_never_read_as_no_record_yet(env: support.Env) -> None:
    """Degraded-forge discipline: an unreadable release stops the script.

    Treating a failed read as "nothing there" would annotate a
    release that has already published, or write a second record
    onto an annotated draft.
    """
    with TemporaryDirectory() as d:
        recorder = DraftRecorder(d, env=env)
        recorder.forge(exists=False)
        result = recorder.record(REPO="o/r", TAG="v1.0.0", KIND="burn")
        posted = recorder.posted()
    assert result.returncode == 1
    assert "no release at o/r@v1.0.0, or it could not be read" in result.stderr
    assert not posted


# The two states that are already correct, and must not be rewritten.
def test_a_published_release_is_its_own_record(env: support.Env) -> None:
    """Not a failure: exit 0, and nothing posted."""
    with TemporaryDirectory() as d:
        recorder = DraftRecorder(d, env=env)
        recorder.forge(exists=True, is_draft=False)
        result = recorder.record(REPO="o/r", TAG="v1.0.0", KIND="burn")
        posted = recorder.posted()
    assert result.returncode == 0, result.stderr
    assert "a published release is its own record" in result.stdout
    assert not posted


def test_an_existing_record_is_left_alone(env: support.Env) -> None:
    """Idempotent: the marker is the check, so re-running is safe."""
    with TemporaryDirectory() as d:
        recorder = DraftRecorder(d, env=env)
        recorder.forge(
            exists=True, body="<!-- draft-record: burn -->\nalready written\n"
        )
        result = recorder.record(REPO="o/r", TAG="v1.0.0", KIND="burn")
        posted = recorder.posted()
    assert result.returncode == 0, result.stderr
    assert "already carries a record, leaving it" in result.stdout
    assert not posted


# What the record SAYS, which is the whole point of writing one.
def test_a_burn_with_a_run_cites_it(env: support.Env) -> None:
    """The evidence outlives the logs, which expire at 90 days."""
    with TemporaryDirectory() as d:
        recorder = DraftRecorder(d, env=env)
        result = recorder.record(
            REPO="o/r", TAG="v1.0.0", KIND="burn", RUN_URL="https://example/run/1"
        )
        posted = recorder.posted()
    assert result.returncode == 0, result.stderr
    assert "<!-- draft-record: burn -->" in posted
    assert "**Burned version — never released.**" in posted
    assert "its publish run failed before anything" in posted
    assert "- Burned by: https://example/run/1" in posted
    assert "the release notes" in posted


def test_a_burn_with_no_run_does_not_fabricate_one(env: support.Env) -> None:
    """A citation for a run that never existed is the shape audits catch.

    The sentence follows the evidence rather than the other way
    round, so the two burns are not the same claim.
    """
    with TemporaryDirectory() as d:
        recorder = DraftRecorder(d, env=env)
        recorder.record(REPO="o/r", TAG="v1.0.0", KIND="burn")
        posted = recorder.posted()
    assert "no publish run for it" in posted
    assert "- Burned by: no run recorded" in posted
    assert "its publish run failed" not in posted


def test_a_burn_leaves_the_fix_pending_until_one_is_cut(env: support.Env) -> None:
    """The fix does not exist at burn time, and the record says so."""
    with TemporaryDirectory() as d:
        recorder = DraftRecorder(d, env=env)
        recorder.record(REPO="o/r", TAG="v1.0.0", KIND="burn")
        pending = recorder.posted()
    with TemporaryDirectory() as d:
        recorder = DraftRecorder(d, env=env)
        recorder.record(REPO="o/r", TAG="v1.0.0", KIND="burn", FIXED_FORWARD="v1.0.1")
        completed = recorder.posted()
    assert "- Fixed forward in: pending" in pending
    assert "- Fixed forward in: v1.0.1" in completed


def test_a_rehearsal_is_not_described_as_a_burn(env: support.Env) -> None:
    """A dry run leaves a draft ON PURPOSE and is otherwise identical."""
    with TemporaryDirectory() as d:
        recorder = DraftRecorder(d, env=env)
        recorder.record(
            REPO="o/r", TAG="v1.0.0", KIND="rehearsal", RUN_URL="https://e/r/2"
        )
        posted = recorder.posted()
    assert "<!-- draft-record: rehearsal -->" in posted
    assert "**Rehearsal — deliberately left unpublished.**" in posted
    assert "- Rehearsed by: https://e/r/2" in posted
    assert "Burned" not in posted
    assert "Fixed forward" not in posted


RUN = "https://example/run/1"
NOTHING_PUBLIC = (
    "`v1.0.0` was tagged, and its publish run failed before anything"
    " became public. Tags are immutable, so this version number is spent:"
    " nothing shipped under it and nothing can. This draft is the record"
    " of that, not a release in flight."
)
SOME_PUBLIC_HEAD = (
    "`v1.0.0` was tagged, and its publish run failed after these became"
    " public, and they remain:\n\n"
)
SOME_PUBLIC_TAIL = (
    "\nTags are immutable, so this version number is spent: the release"
    " never published, and nothing more can ship under it. This draft is"
    " the record of that, not a release in flight."
)


# What a burn left on the registries, read from its job results (#1280).
#
# The uploads run beside each other after the commit point, so a run
# that dies at one may already have shipped another, and "nothing
# became public" is then false.
def burn(registries: str, *, env: support.Env) -> str:
    """Record a burn with these job results and return the body.

    Returns:
        The notes body the script posted.

    """
    with TemporaryDirectory() as d:
        recorder = DraftRecorder(d, env=env)
        result = recorder.record(
            REPO="o/r",
            TAG="v1.0.0",
            KIND="burn",
            RUN_URL=RUN,
            REGISTRIES=registries,
        )
        posted = recorder.posted()
    assert result.returncode == 0, result.stderr
    return posted


def test_nothing_public_when_every_registry_job_skipped(env: support.Env) -> None:
    """A run that died before its commit point keeps the old sentence."""
    posted = burn(
        "crates.io=skipped\nnpm=skipped\n"
        "ghcr.io (extension images)=skipped\nghcr.io (image)=\n",
        env=env,
    )
    assert NOTHING_PUBLIC in posted
    assert "remain" not in posted


def test_nothing_public_when_no_registry_list_is_given(env: support.Env) -> None:
    """The backfill and older callers pass no list: the sentence is unchanged."""
    posted = burn("", env=env)
    assert NOTHING_PUBLIC in posted


def test_some_public_names_each_registry_that_succeeded(env: support.Env) -> None:
    """The shape edtf v1.3.3 burned in: npm and image tags out, crates.io red."""
    posted = burn(
        "crates.io=failure\nnpm=success\n"
        "ghcr.io (extension images)=success\nghcr.io (image)=skipped\n",
        env=env,
    )
    assert (
        SOME_PUBLIC_HEAD
        + "- npm\n- ghcr.io (extension images)\n"
        + "- crates.io: may be partly published\n"
        + SOME_PUBLIC_TAIL
    ) in posted
    assert "before anything" not in posted
    assert "nothing shipped under it" not in posted
    assert "ghcr.io (image)" not in posted


def test_one_partly_published_is_listed_alone(env: support.Env) -> None:
    """A failed upload is neither public nor nothing: it may be partial."""
    posted = burn("crates.io=failure\nnpm=skipped\n", env=env)
    assert (
        SOME_PUBLIC_HEAD + "- crates.io: may be partly published\n" + SOME_PUBLIC_TAIL
    ) in posted
    assert "before anything" not in posted


def test_a_cancelled_upload_may_be_partly_published(env: support.Env) -> None:
    """Cancelled mid-upload is the same claim as failed mid-upload."""
    posted = burn("npm=cancelled\n", env=env)
    assert "- npm: may be partly published\n" in posted


def refused(message: str, *, make_env: support.Env, **env: str) -> None:
    """Assert the run refuses with this message and posts nothing."""
    with TemporaryDirectory() as d:
        recorder = DraftRecorder(d, env=make_env)
        result = recorder.record(REPO="o/r", TAG="v1.0.0", **env)
        posted = recorder.posted()
    assert result.returncode == 1
    assert f"record-draft: {message}\n" == result.stderr
    assert not posted


def test_a_registry_list_without_a_run_is_refused(env: support.Env) -> None:
    """Job results are evidence of a run; with no run they cite nothing."""
    refused(
        "REGISTRIES is evidence of a publish run: it needs KIND=burn and RUN_URL",
        KIND="burn",
        REGISTRIES="npm=success",
        make_env=env,
    )


def test_a_registry_list_on_a_rehearsal_is_refused(env: support.Env) -> None:
    """A dry run publishes to no registry, so a list there is a wrong call."""
    refused(
        "REGISTRIES is evidence of a publish run: it needs KIND=burn and RUN_URL",
        KIND="rehearsal",
        RUN_URL=RUN,
        REGISTRIES="npm=success",
        make_env=env,
    )


def test_a_line_without_a_result_is_refused(env: support.Env) -> None:
    """A line is <registry>=<job result>, never a bare name."""
    refused(
        "REGISTRIES line 'npm' is not <registry>=<job result>",
        KIND="burn",
        RUN_URL=RUN,
        REGISTRIES="npm",
        make_env=env,
    )


def test_a_line_without_a_registry_is_refused(env: support.Env) -> None:
    """An unnamed result could not say what became public."""
    refused(
        "REGISTRIES line '=success' is not <registry>=<job result>",
        KIND="burn",
        RUN_URL=RUN,
        REGISTRIES="=success",
        make_env=env,
    )


def test_an_unknown_result_is_refused_by_name(env: support.Env) -> None:
    """A result outside GitHub's set is never guessed public or not."""
    refused(
        "REGISTRIES: npm has job result 'neutral', not success, failure,"
        " cancelled, skipped or empty",
        KIND="burn",
        RUN_URL=RUN,
        REGISTRIES="npm=neutral",
        make_env=env,
    )


# A fixture's environment is what the row gives it (#1508).
def test_the_release_job_inputs_do_not_reach_a_fixture(
    env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The release job exports its step inputs; no fixture sees them."""
    planted = {"VERSION": "1.69.4", "PLAN": "{}", "APP_SLUG": "canon-release"}
    with TemporaryDirectory() as d:
        for name, value in planted.items():
            monkeypatch.setenv(name, value)
        environ = hermetic_env(Path(d), env=env)
    leaked = sorted(set(planted) & set(environ))
    assert list[str]() == leaked


def test_a_row_still_states_its_own_input(
    env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Overrides are how a row gives a fixture an input."""
    planted = {"VERSION": "1.69.4"}
    with TemporaryDirectory() as d:
        for name, value in planted.items():
            monkeypatch.setenv(name, value)
        environ = hermetic_env(Path(d), VERSION="2.0.0", env=env)
    assert environ["VERSION"] == "2.0.0"


# `derive-coverage-floor.sh` decides whether it applies at all (#652).
def test_the_version_is_required(env: support.Env) -> None:
    """The floor records the release it was measured for."""
    with TemporaryDirectory() as d:
        result = run_script("derive-coverage-floor.sh", Path(d), make_env=env)
    assert result.returncode == 1
    assert "VERSION must be set" in result.stderr


def test_no_floor_file_is_an_adoption_decision_not_a_failure(env: support.Env) -> None:
    """The belt offers the mechanism; the committed file is the adoption."""
    with TemporaryDirectory() as d:
        out = Path(d) / "outputs"
        result = run_script(
            "derive-coverage-floor.sh",
            Path(d),
            VERSION="1.0.0",
            GITHUB_OUTPUT=str(out),
            make_env=env,
        )
        files = emitted(out)
    assert result.returncode == 0, result.stderr
    assert "no .coverage-floor, skipped" in result.stdout
    assert not files["files"]


# `rust-build.sh` validates its scope before it compiles anything.
def test_the_target_is_required(env: support.Env) -> None:
    """There is no default triple: the artifact's platform is the caller's."""
    with TemporaryDirectory() as d:
        result = run_script("rust-build.sh", Path(d), STAGE_DIR="stage", make_env=env)
    assert result.returncode == 1
    assert "rust-build: TARGET is unset" in result.stderr


def test_the_stage_directory_is_required(env: support.Env) -> None:
    """Two callers stage differently; neither inherits a default."""
    with TemporaryDirectory() as d:
        result = run_script(
            "rust-build.sh", Path(d), TARGET="x86_64-unknown-linux-musl", make_env=env
        )
    assert result.returncode == 1
    assert "rust-build: STAGE_DIR is unset" in result.stderr


def test_a_plan_class_without_a_document_prefix_is_refused(env: support.Env) -> None:
    """A plan names a document; the prefix says what the artifact IS.

    The prefix and the params disagreeing silently is #544, so the
    pair is required together rather than defaulted apart.
    """
    with TemporaryDirectory() as d:
        result = run_script(
            "rust-build.sh",
            Path(d),
            TARGET="x86_64-unknown-linux-musl",
            STAGE_DIR="stage",
            PLAN_CLASS="oci-image",
            make_env=env,
        )
    assert result.returncode == 1
    assert "PLAN_CLASS is set but PLAN_DOC_PREFIX is not" in result.stderr


def test_the_build_is_handed_fat_lto(env: support.Env) -> None:
    """Release builds link with fat LTO, the fourth determinism input (#778).

    Cargo's `lto = false` default still runs thin LOCAL LTO, whose
    `.llvm.<hash>` symbols differed between two clean builds of the
    same tree, so the repro gate failed on iiif-server. A stand-in
    cargo records what the build step was handed and stops there.
    """
    if not JQ:
        pytest.skip("jq reads cargo's metadata")
    with TemporaryDirectory() as d:
        root = Path(d)
        stubs = root / "stubs"
        stubs.mkdir()
        seen = root / "build-env"
        stub = (
            "#!/usr/bin/env bash\n"
            "if [[ $1 == metadata ]]; then\n"
            '  echo \'{"packages": [{"name": "demo", "targets": []}]}\'\n'
            "  exit 0\n"
            "fi\n"
            f'printf "%s" "${{CARGO_PROFILE_RELEASE_LTO-unset}}" > "{seen}"\n'
            "exit 1\n"
        )
        for name, body in (
            ("cargo", stub),
            ("rustup", "#!/usr/bin/env bash\nexit 0\n"),
            ("cargo-auditable", "#!/usr/bin/env bash\nexit 0\n"),
        ):
            (stubs / name).write_text(body)
            (stubs / name).chmod(0o755)
        result = run_script(
            "rust-build.sh",
            root,
            TARGET="x86_64-unknown-linux-gnu",
            STAGE_DIR="stage",
            SOURCE_DATE_EPOCH="1700000000",
            PACKAGE="demo",
            PATH=f"{stubs}:{os.environ['PATH']}",
            make_env=env,
        )
        assert seen.exists(), result.stdout + result.stderr
        assert seen.read_text() == "fat"


# `tag-release.sh` decides whether a commit may be tagged at all.
#
# Every row here stops before the signing step, which is the point:
# a tag is immutable, so each of these is a version number NOT spent.
@fixture
def _set_up_test_tag_release_refusals() -> None:
    """Nothing shared; each row builds the history it is about."""
    if not STELE:
        pytest.skip("stele derives the plan tag-release.sh reads")
    if not GIT:
        pytest.skip("the fixture is a git repository")


def _repo(root: str, *, subject: str, env: support.Env) -> Path:
    """Lay out a repository whose HEAD carries `subject`.

    Returns:
        The repository root, a sibling of the HOME its git runs
        under so that nothing git writes for the fixture lands
        inside the tree being staged.

    """
    home = Path(root) / "home"
    home.mkdir()
    repo = Path(root) / "repo"
    repo.mkdir()
    (repo / "a.txt").write_text("x\n")

    def git(*args: str) -> None:
        subprocess.run(
            [support.tool("git"), *args],
            cwd=repo,
            env=hermetic_env(home, env=env),
            check=True,
            capture_output=True,
        )

    git("init", "-q", ".")
    git("config", "user.email", "fixture@example.invalid")
    git("config", "user.name", "Fixture")
    git("config", "commit.gpgSign", "false")
    git("config", "tag.gpgSign", "false")
    git("config", "core.hooksPath", str(repo / ".githooks-none"))
    git("add", "-A")
    git("commit", "-q", "-m", "feat: initial")
    git("tag", "-a", "v1.0.0", "-m", "v1.0.0")
    (repo / "b.txt").write_text("y\n")
    git("add", "-A")
    git("commit", "-q", "-m", subject)
    return repo


def _run(repo: Path, *, env: support.Env) -> subprocess.CompletedProcess[str]:
    """Run the tag step against a fixture repository.

    Returns:
        The completed process.

    """
    return run_script(
        "tag-release.sh",
        repo,
        GITHUB_REPOSITORY="monumental-archive/under-test",
        RUNNER_TEMP=str(repo / ".rt"),
        make_env=env,
    )


@pytest.mark.usefixtures("_set_up_test_tag_release_refusals")
def test_an_ordinary_commit_is_not_a_release_commit(env: support.Env) -> None:
    """A workflow_dispatch on main must not mint a tag for an unprepared tree.

    The manifests and changelog were never bumped, so the version
    the plan derives has nothing behind it.
    """
    with TemporaryDirectory() as d:
        repo = _repo(d, subject="feat: an ordinary change", env=env)
        (repo / ".rt").mkdir()
        result = _run(repo, env=env)
    assert result.returncode == 1, result.stdout
    assert "HEAD is not the release commit" in result.stderr
    assert "expected: chore: release v" in result.stderr


@pytest.mark.usefixtures("_set_up_test_tag_release_refusals")
def test_a_commit_already_tagged_is_a_resume_not_a_failure(env: support.Env) -> None:
    """A re-dispatch onto a tagged commit is a resume, not a failure.

    The work is already done — the tag is minted and the version
    spent — so the run has nothing to do and says so. #864 made
    this reachable: the resume is asked of HEAD before the plan is
    derived, because once the tag is on the commit the range is
    empty and the plan correctly names no tag at all.

    Written as the contract and marked expected-failure while the
    defect stood, so that the fix would force the decorator off
    (#772). It did exactly that: the fix landed, this row reported
    an unexpected success, and the decorator went with it.
    """
    with TemporaryDirectory() as d:
        repo = _repo(d, subject="feat: an ordinary change", env=env)
        (repo / ".rt").mkdir()
        first = _run(repo, env=env)
        tag = ""
        for line in first.stderr.splitlines():
            if "expected: chore: release v" in line:
                tag = "v" + line.rsplit("release v", 1)[1].strip()
        assert tag, first.stderr
        subprocess.run(
            [support.tool("git"), "tag", "-a", tag, "-m", tag],
            cwd=repo,
            env=hermetic_env(repo.parent / "home", env=env),
            check=True,
            capture_output=True,
        )
        result = _run(repo, env=env)
    assert result.returncode == 0, result.stderr
    assert f"already minted, nothing to do: {tag}" in result.stdout


# A stand-in for gitsign: git's x509 signing contract is the signature on
# stdout and a SIG_CREATED line on the status fd. Nothing here verifies
# the signature; the rows are about what happens after it is made.
GITSIGN_STUB = """#!/usr/bin/env bash
cat > /dev/null
printf '\\n[GNUPG:] SIG_CREATED ' >&2
printf -- '-----BEGIN SIGNED MESSAGE-----\\nAA==\\n-----END SIGNED MESSAGE-----\\n'
"""

# GitHub's refusal, as edtf's release run 43786670848 printed it, sent by
# a pre-receive hook so git relays it with the same `remote:` prefix.
WORKFLOW_REFUSAL = (
    "error: GH013: Repository rule violations found for refs/tags/v1.1.0.\n"
    "- refusing to allow a GitHub App to create or update workflow"
    " `.github/workflows/audit.yml` without `workflows` permission\n"
)

TAG_REFUSED = (
    "::error::tag-release.sh: the push of v1.1.0 was refused: a workflow-changing"
    " commit"
    " reached the default branch after the release commit, so its workflow"
    " files differ from the release commit's, and GitHub will not let the"
    " tag-mint App create a ref that would change them. v1.1.0 has not been"
    " minted and 1.1.0 is not spent. Land one change on the default branch"
    " that makes its workflow files equal to the release commit's again (the"
    " commit that moved them, reverted), then re-run this job"
    " (docs/runbook.md).\n"
)


class TagReleasePush:
    """What `tag-release.sh` says when the tag push itself fails (#1322).

    The rows reach the push for real: a release commit the plan accepts,
    a stand-in signer, and an `origin` whose pre-receive hook answers
    the way GitHub answered edtf's v1.3.5 push.
    """

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Set up the rows' state."""
        self.make_env = env
        self.tmp = tmp_path
        if not STELE:
            pytest.skip("stele derives the plan tag-release.sh reads")

    def run(self, hook: str) -> tuple[subprocess.CompletedProcess[str], str, str]:
        """Run the tag step against a remote whose hook prints `hook`.

        Returns:
            The completed process, the fixture's local tags after it,
            and the remote's tags after it.

        """
        root = Path(tempfile.mkdtemp(dir=self.tmp))
        home = root / "home"
        home.mkdir()
        env = hermetic_env(home, env=self.make_env)
        remote = root / "remote.git"
        repo = root / "repo"
        repo.mkdir()

        def git(cwd: Path, *args: str) -> str:
            return subprocess.run(
                [support.tool("git"), *args],
                cwd=cwd,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            ).stdout

        git(root, "init", "-q", "--bare", str(remote))
        if hook:
            pre = remote / "hooks" / "pre-receive"
            pre.write_text(f"#!/usr/bin/env bash\nprintf %s {hook!r} >&2\nexit 1\n")
            pre.chmod(0o755)
        git(repo, "init", "-q", ".")
        git(repo, "config", "commit.gpgSign", "false")
        git(repo, "config", "core.hooksPath", str(repo / ".githooks-none"))
        (repo / "a.txt").write_text("x\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "feat: initial")
        git(repo, "tag", "-a", "v1.0.0", "-m", "v1.0.0")
        (repo / "b.txt").write_text("y\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "feat: a change")
        git(repo, "commit", "-q", "--allow-empty", "-m", "chore: release v1.1.0")
        git(repo, "remote", "add", "origin", str(remote))
        stubs = root / "stubs"
        stubs.mkdir()
        (stubs / "gitsign").write_text(GITSIGN_STUB)
        (stubs / "gitsign").chmod(0o755)
        # The draft release after an accepted push needs the forge; the
        # stand-in refuses, so no row can reach the network.
        (stubs / "gh").write_text("#!/usr/bin/env bash\nexit 1\n")
        (stubs / "gh").chmod(0o755)
        (repo / ".rt").mkdir()
        result = run_script(
            "tag-release.sh",
            repo,
            GITHUB_REPOSITORY="monumental-archive/under-test",
            RUNNER_TEMP=str(repo / ".rt"),
            PATH=f"{stubs}:{os.environ['PATH']}",
            make_env=self.make_env,
        )
        local = git(repo, "tag", "--list", "v1.1.0")
        pushed = git(remote, "tag", "--list", "v1.1.0")
        self.pushed_tag = git(remote, "cat-file", "tag", "v1.1.0") if pushed else ""
        return result, local, pushed


@fixture
def tag_release_push(tmp_path: Path, env: support.Env) -> TagReleasePush:
    """Give each row its own TagReleasePush.

    Returns:
        The row's TagReleasePush.

    """
    return TagReleasePush(tmp_path, env=env)


def test_the_workflow_refusal_is_named_and_mints_nothing(
    tag_release_push: TagReleasePush,
) -> None:
    """GitHub's workflows-permission refusal becomes one ::error and a remedy."""
    result, local, pushed = tag_release_push.run(WORKFLOW_REFUSAL)
    assert result.returncode == 1, result.stderr
    errors = [ln for ln in result.stderr.splitlines() if ln.startswith("::")]
    want: list[str] = [TAG_REFUSED.rstrip("\n")]
    assert want == errors
    assert result.stderr.endswith(TAG_REFUSED), result.stderr
    assert "pushed v1.1.0" not in result.stdout
    assert "GH013" not in result.stderr
    assert not local
    assert not pushed


def test_an_unrelated_push_failure_keeps_gits_own_output(
    tag_release_push: TagReleasePush,
) -> None:
    """Any other refusal passes through as before: git's text, git's status."""
    result, local, pushed = tag_release_push.run("error: some other rule said no\n")
    assert result.returncode == 1, result.stderr
    assert "remote: error: some other rule said no" in result.stderr
    assert "[remote rejected] v1.1.0 -> v1.1.0" in result.stderr
    assert "::error::" not in result.stderr
    assert "pushed v1.1.0" not in result.stdout
    assert local == "v1.1.0\n"
    assert not pushed


def test_an_accepted_push_says_so(tag_release_push: TagReleasePush) -> None:
    """The baseline: with no refusal the tag lands and the script says so.

    It stops at the draft release, which needs the forge; the row is
    about the push.
    """
    result, _, pushed = tag_release_push.run("")
    assert "pushed v1.1.0 (signed)" in result.stdout
    assert pushed == "v1.1.0\n"


def test_the_pushed_tag_carries_the_signers_signature(
    tag_release_push: TagReleasePush,
) -> None:
    """The tag is signed through gitsign, not merely annotated (#349 S4).

    An unsigned annotated tag minted by the App and one minted by
    hand at break-glass were indistinguishable by inspection; the
    x509 signature in the tag object is what tells them apart.
    """
    result, _, pushed = tag_release_push.run("")
    assert pushed == "v1.1.0\n", result.stderr
    assert "-----BEGIN SIGNED MESSAGE-----" in tag_release_push.pushed_tag, (
        tag_release_push.pushed_tag
    )


# The forge for the mint guard's rows: the release listing from a
# captured fixture, and `gh release view` answered as GitHub would, so a
# row run against the inline guard this replaced fails on its decision
# rather than on a refused call. Everything else (the draft release after
# a push) is refused.
MINT_FORGE_STUB = """#!/usr/bin/env bash
expr="."
tag=""
verb="$1 $2"
shift 2
while (($#)); do
  case "$1" in
    --jq) expr="$2"; shift ;;
    --json | --repo) shift ;;
    -*) ;;
    *) tag="$1" ;;
  esac
  shift
done
[[ -n ${STUB_LISTING} ]] || { echo "HTTP 502" >&2; exit 1; }
case "${verb}" in
  api\\ *) jq -r "${expr}" "${STUB_LISTING}" ;;
  "release view")
    if [[ -z ${tag} ]]; then printf '%s\\n' "${STUB_LATEST}"; exit 0; fi
    jq --arg t "${tag}" 'first(.[] | select(.tag_name == $t))' "${STUB_LISTING}" \\
      | jq -r "${expr}"
    ;;
  *) exit 1 ;;
esac
"""


class TagReleaseUpgradePath:
    """The mint guard acts on previous_release.py's predecessor (#1592).

    edtf's captures: its release listing and its extension's `sql/`
    directory at a tag (testdata/edtf-*). The guard used GitHub's latest
    release and a `v` on its tag, so an imported scheme passed unread and
    a maintenance release marked latest was checked in place of the
    newest. Each row reaches the push or stops before signing.
    """

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Set up the rows' state."""
        self.make_env = env
        self.tmp = tmp_path
        if not STELE:
            pytest.skip("stele derives the plan tag-release.sh reads")
        if not JQ:
            pytest.skip("jq drives the forge stub")

    def run(
        self, listing: str, sql_at: str, latest: str, subject: str, *extra: str
    ) -> tuple[subprocess.CompletedProcess[str], str]:
        """Mint over edtf's `sql/` at `sql_at`: a feature, then `subject`.

        Returns:
            The completed process, and the remote's tags after it.

        """
        root = Path(tempfile.mkdtemp(dir=self.tmp))
        home = root / "home"
        home.mkdir()
        env = hermetic_env(home, env=self.make_env)
        remote = root / "remote.git"
        repo = root / "repo"
        sql = repo / "crates" / "edtf-postgres" / "sql"
        sql.mkdir(parents=True)

        def git(cwd: Path, *args: str) -> str:
            return subprocess.run(
                [support.tool("git"), *args],
                cwd=cwd,
                env=env,
                check=True,
                capture_output=True,
                text=True,
            ).stdout

        git(root, "init", "-q", "--bare", str(remote))
        (sql.parent / "edtf_postgres.control").write_text("default_version = ''\n")
        for name in (TESTDATA / f"edtf-sql-{sql_at}.txt").read_text().split():
            (sql / name).write_text("")
        git(repo, "init", "-q", ".")
        git(repo, "config", "commit.gpgSign", "false")
        git(repo, "config", "core.hooksPath", str(repo / ".githooks-none"))
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "feat: initial")
        git(repo, "tag", "-a", sql_at, "-m", sql_at)
        (repo / "b.txt").write_text("y\n")
        for name in extra:
            (sql / name).write_text("")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "feat: a change")
        git(repo, "commit", "-q", "--allow-empty", "-m", subject)
        git(repo, "remote", "add", "origin", str(remote))
        stubs = root / "stubs"
        stubs.mkdir()
        for name, body in (("gitsign", GITSIGN_STUB), ("gh", MINT_FORGE_STUB)):
            (stubs / name).write_text(body)
            (stubs / name).chmod(0o755)
        (repo / ".rt").mkdir()
        result = run_script(
            "tag-release.sh",
            repo,
            GITHUB_REPOSITORY="monumental-archive/edtf",
            RUNNER_TEMP=str(repo / ".rt"),
            PATH=f"{stubs}:{os.environ['PATH']}",
            STUB_LISTING=str(TESTDATA / listing) if listing else "",
            STUB_LATEST=latest,
            make_env=self.make_env,
        )
        return result, git(remote, "tag", "--list")


@fixture
def tag_release_upgrade_path(tmp_path: Path, env: support.Env) -> TagReleaseUpgradePath:
    """Give each row its own TagReleaseUpgradePath.

    Returns:
        The row's TagReleaseUpgradePath.

    """
    return TagReleaseUpgradePath(tmp_path, env=env)


def test_an_imported_predecessor_without_a_path_refuses_the_mint(
    tag_release_upgrade_path: TagReleaseUpgradePath,
) -> None:
    """No 1.2.3--1.3.0 path: refused, naming `edtf-postgres-v1.2.3`."""
    result, pushed = tag_release_upgrade_path.run(
        "edtf-releases.json",
        "v1.2.3",
        "edtf-postgres-v1.2.3",
        "chore: release v1.3.0",
    )
    assert result.returncode == 1, result.stdout
    assert (
        "tag-release.sh: refusing to mint v1.3.0 — no upgrade path"
        " crates/edtf-postgres/sql/edtf_postgres--1.2.3--1.3.0.sql from"
        " published 1.2.3 (edtf-postgres-v1.2.3)\n"
        "  The Release PR derived its path before edtf-postgres-v1.2.3"
        " finished publishing\n"
    ) in result.stderr
    assert not pushed


def test_the_path_from_the_newest_mints_past_an_older_latest(
    tag_release_upgrade_path: TagReleaseUpgradePath,
) -> None:
    """Latest is v1.3.4; the path from 1.3.5 is the one owed, and is there."""
    result, pushed = tag_release_upgrade_path.run(
        "edtf-releases-v1.3.5.json",
        "v1.3.5",
        "v1.3.4",
        "chore: release v1.4.0",
        "edtf_postgres--1.3.5--1.4.0.sql",
    )
    assert "pushed v1.4.0 (signed)" in result.stdout, result.stderr
    assert "v1.4.0\n" in pushed


def test_an_unreadable_listing_refuses_the_mint(
    tag_release_upgrade_path: TagReleaseUpgradePath,
) -> None:
    """A failed listing read is a refusal by name, never a pass."""
    result, pushed = tag_release_upgrade_path.run(
        "", "v1.2.3", "", "chore: release v1.3.0"
    )
    assert result.returncode == 1, result.stdout
    assert (
        "HTTP 502\n"
        "tag-release.sh: refusing to mint v1.3.0 — the release listing could not be"
        " read\n  to find edtf_postgres's predecessor; nothing was minted,"
        " re-run this job.\n"
    ) in result.stderr
    assert not pushed


STEP = "Derive the per-artifact inventories and the release view"


class InventoryStepWiring:
    """publish.yml's inventory step: what it hands its one stele call.

    The class rules this step used to hold in shell (.github#784's
    binaries-beside-a-plan refusal, the binaries and plans branches, the
    per-major coverage) are stele's now, tabled there (stele#396,
    TestDeriveInventoriesRefusals), so the rows that ran them here went
    with them (#1371). What stays canon-side is the call's wiring: the
    rows run the step's own `run:` block, extracted from the workflow,
    with `stele`, `git` and `date` stubbed — stele records its argv and
    prints a list, and GNU `date -d` is not the Mac's.
    """

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.make_env = env
        self.tmp = tmp_path

    def run(
        self, *, binaries: bool, plans: int, variants: str, refuse: bool = False
    ) -> tuple[subprocess.CompletedProcess[str], list[str], Path]:
        """Run the inventory step over planted binaries, plans and variants.

        Returns:
            The finished step, the stub stele's argv and the planted root.

        """
        root = Path(tempfile.mkdtemp(dir=self.tmp))
        stubs = root / ".stubs"
        stubs.mkdir()
        calls = root / ".stele-argv"
        (stubs / "stele").write_text(
            "#!/usr/bin/env bash\n"
            f"printf '%s\\n' \"$@\" > {calls}\n"
            + ("echo refused >&2; exit 1\n" if refuse else "echo '[\"\"]'\n"),
            encoding="utf-8",
        )
        (stubs / "git").write_text(
            "#!/usr/bin/env bash\n[[ $1 == log ]] && echo 1700000000\nexit 0\n",
            encoding="utf-8",
        )
        (stubs / "date").write_text(
            "#!/usr/bin/env bash\necho 2023-11-14T22:13:20Z\n", encoding="utf-8"
        )
        for stub in stubs.iterdir():
            stub.chmod(0o755)
        (root / ".org-canon").mkdir()
        (root / ".org-canon" / "CITATION.cff").write_text("version: 1.69.1\n")
        for n in range(plans):
            leg = root / "plans" / f"sbom-plan-{n}"
            leg.mkdir(parents=True)
            (leg / "plan.json").write_text("[]\n", encoding="utf-8")
        bins = root / ".bins"
        bins.mkdir()
        script = root / ".step.sh"
        script.write_text(_block(), encoding="utf-8")
        home = root / ".home"
        home.mkdir()
        extra = {"BINARIES_DIR": str(bins)} if binaries else {}
        env = hermetic_env(
            home,
            PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}",
            CLASSES="go-binary",
            EVIDENCE_CLASSES="go-binary",
            VERSION="1.0.0",
            SBOM_BASENAME="",
            VARIANTS=variants,
            GITHUB_REPOSITORY="monumental-archive/tool",
            GITHUB_ENV=str(root / ".env"),
            GITHUB_OUTPUT=str(root / ".output"),
            **extra,
            env=self.make_env,
        )
        result = subprocess.run(
            [BASH, str(script)],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        argv = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
        return result, argv, root


@fixture
def inventory_step_wiring(tmp_path: Path, env: support.Env) -> InventoryStepWiring:
    """Give each row its own InventoryStepWiring.

    Returns:
        The row's InventoryStepWiring.

    """
    return InventoryStepWiring(tmp_path, env=env)


def _block() -> str:
    workflow = CANON / ".github/workflows/publish.yml"
    lines = workflow.read_text(encoding="utf-8").splitlines()
    name = f"- name: {STEP}"
    start = next(i for i, line in enumerate(lines) if line.strip() == name)
    run = next(i for i in range(start, len(lines)) if lines[i].strip() == "run: |")
    body = []
    indent = None
    for line in lines[run + 1 :]:
        if not line.strip():
            body.append("")
            continue
        width = len(line) - len(line.lstrip())
        if indent is None:
            indent = width
        if width < indent:
            break
        body.append(line[indent:])
    return "\n".join(body) + "\n"


def test_a_binaries_release_hands_stele_the_binaries(
    inventory_step_wiring: InventoryStepWiring,
) -> None:
    """The binaries directory goes in; the list comes out unchanged."""
    result, argv, root = inventory_step_wiring.run(binaries=True, plans=0, variants="")
    assert result.returncode == 0, result.stdout + result.stderr
    want: list[str] = ["derive", "inventories"]
    assert want == argv[:2]
    assert str(root / ".bins") == argv[argv.index("--binaries-dir") + 1]
    assert "--variants" not in argv
    assert argv[argv.index("--machinery-version") + 1] == "1.69.1"
    assert argv[argv.index("--created") + 1] == "2023-11-14T22:13:20Z"
    output = (root / ".output").read_text(encoding="utf-8")
    assert output == 'list=[""]\n'
    assert "SBOM_CREATED=2023-11-14T22:13:20Z" in (root / ".env").read_text()


def test_plans_follow_every_flag(inventory_step_wiring: InventoryStepWiring) -> None:
    """Go's flag parser stops at the first operand: plans go last."""
    result, argv, _ = inventory_step_wiring.run(
        binaries=False, plans=2, variants="16,17"
    )
    assert result.returncode == 0, result.stdout + result.stderr
    want: list[str] = ["plans/sbom-plan-0/plan.json", "plans/sbom-plan-1/plan.json"]
    assert want == argv[-2:]
    assert argv[argv.index("--variants") + 1] == "16,17"
    assert "--binaries-dir" not in argv
    assert all(a.startswith("plans/") for a in argv[-2:])
    flags = [a for a in argv[:-2] if a.startswith("--")]
    assert flags, argv


def test_no_plans_hands_stele_no_operand(
    inventory_step_wiring: InventoryStepWiring,
) -> None:
    """An unmatched glob is no plan, never a literal path."""
    result, argv, _ = inventory_step_wiring.run(binaries=False, plans=0, variants="")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not any("sbom-plan-" in a for a in argv), argv
    assert argv[argv.index("--tree") + 1] == "."
    assert argv[argv.index("--out-dir") + 1] == "dist"


def test_a_stele_refusal_fails_the_step(
    inventory_step_wiring: InventoryStepWiring,
) -> None:
    """Nothing is written for a refused derivation."""
    result, _, root = inventory_step_wiring.run(
        binaries=True, plans=0, variants="", refuse=True
    )
    assert result.returncode != 0
    assert "refused" in result.stderr
    output = root / ".output"
    assert not (output.exists() and output.read_text()), "a list was written"
