"""Table tests for `release/prepare-release.sh`'s tree decisions (#772).

Phase 1 step 1 decides nothing itself — every release decision is
`stele derive release-plan`'s (stele#155) — so what is testable here is
the INPUT CONTRACT the script hands the engine, and the two refusals the
script still owns: a plan that refuses, and a leftover `--next.sql` stub.

WHY THE CHANGELOG ROWS EXIST. The edtf import (#669) died twice on this
contract, both times on `main` after a merge:

  #742, first data point   `derive notes: reading CHANGELOG.md: open
                           CHANGELOG.md: no such file or directory` —
                           the repository arrived with six per-crate
                           changelogs and no root one
  #742, second data point  `derive notes: CHANGELOG.md already carries a
                           section for 1.3.0` — from a hand-invented
                           preamble whose h2 PROSE contained a version
                           string

NEITHER IS A CANON DEFECT, and the rows below are contract tests rather
than regression tests because of it: the deriver is right both times. A
version inside any `h2` IS that version's section, which is Keep a
Changelog's own convention, so the second message is correct and only
reads as a contradiction to someone who did not intend the heading as a
section. There is therefore no canon revision at which these two go red
— what was missing was a guard, not a fix, and the guard is
`lint:release-stub` plus a `scaffold/CHANGELOG.md`, which #847 landed
while this suite was being written.

So the positive control reads THE SCAFFOLD ITSELF rather than a
changelog invented here. That is #742's own "done when", measured
instead of argued: feeding the file the org tells every new repository
to copy, verbatim, to the deriver that killed edtf's first release, and
watching it report no existing section for any version. A synthetic
preamble would only prove the deriver agrees with my idea of one.

The third failure of that morning, the imported-tag-scheme misread
(#762/#766), IS a canon defect and is proven red on its pre-fix commit
in `test_generate_pgrx_upgrade.py`.

WHAT IS ASSERTED. The real script, run in a throwaway repository, with
the real `stele` from the belt. Nothing is stubbed: every input is a
tree, and the outputs asserted are the plan document, the step outputs
and the refusal text — the three things a caller reads.

WHAT IT MAY NOT TOUCH. Every subprocess here takes `hermetic_env()`:
this harness shells out to `git`, and the script it drives shells out to
`git` and `stele` again under whatever it is handed. #857 records what
inheriting the caller's git environment cost three lanes in one batch.

Run through the gate as `mise run test`, which `ci` collects.
"""

import os
import subprocess
import textwrap
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from belt import decoded
from belt.testing.typed_pytest import fixture
from tests import support

CANON = support.CANON
SCRIPT = CANON / "release" / "prepare-release.sh"
# Absolute, resolved once: a partial path lets PATH decide which binary a
# test ran, which is not a thing a test should leave open.
BASH = support.tool("bash")
GIT = support.tool("git")
CARGO = support.optional_tool("cargo")
STELE = support.optional_tool("stele")

# The real stub every new repository is told to copy (#742, shipped by
# #847). Read from the tree rather than transcribed: a copy here would
# drift from the file under test the first time the scaffold changed,
# and drift silently, since both would still parse as no section.
SCAFFOLD = (CANON / "scaffold" / "CHANGELOG.md").read_text()

# The hand-invented preamble that produced the second failure. The h2 is
# prose, not a section heading — but it carries a version, and a version
# inside an h2 is that version's section.
PROSE_H2_CARRYING_A_VERSION = """\
# Changelog

## Everything before 1.3.0 lived in the per-crate changelogs

See the crate directories for the history of each published component.
"""

# The same rule stated the way a reader expects it, so the row above
# cannot be mistaken for a quirk of prose parsing.
REAL_SECTION = """\
# Changelog

## [1.3.0] - 2026-08-21

### Added

- something that already shipped
"""


# The one place every subprocess in this file gets its environment, and
# the same contract `test_generate_pgrx_upgrade.py` states for #857: drop
# every `GIT_*` but the editor, redirect HOME, and supply an identity.
#
# `cwd=` is no defence — `GIT_DIR` is an absolute override git obeys
# wherever it is standing — and git EXPORTS it to hooks in a linked
# worktree, so a `git push` from a session worktree ran a fixture's
# `git add -A` against the real index. This file needs it twice over: it
# shells out to git, and `prepare-release.sh` shells out to git and to
# `stele` for itself, under whatever environment it is handed.
#
# CARGO_HOME and RUSTUP_HOME are carried across the HOME redirect
# deliberately. The hazard is git config, not cargo's registry, and a
# fixture that had to re-fetch a toolchain under a fresh HOME would be
# neither hermetic nor offline.
IDENTITY_NAME = "prepare-release harness"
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
    # cargo and rustup keep their installs under the real home; a fixture
    # HOME would hide them, so their homes are stated unless the suite set them.
    real_home = Path(os.environ.get("HOME", "~")).expanduser()
    stated |= {
        "CARGO_HOME": os.environ.get("CARGO_HOME", str(real_home / ".cargo")),
        "RUSTUP_HOME": os.environ.get("RUSTUP_HOME", str(real_home / ".rustup")),
    }
    return env(home, **(stated | overrides))


class Tree:
    """A throwaway releasable repository with a chosen shape."""

    def __init__(
        self, root: str, changelog: str | None = SCAFFOLD, *, env: support.Env
    ) -> None:
        """Lay out a crate at 1.2.3, tag it, and add one releasable commit."""
        self.make_env = env
        # The repository and the HOME its git runs under are siblings,
        # never nested: anything git writes for this fixture would
        # otherwise land inside the very tree it is about to stage.
        self.home = Path(root) / "home"
        self.home.mkdir()
        self.root = Path(root) / "repo"
        self.root.mkdir()
        (self.root / "src").mkdir(parents=True)
        (self.root / "src" / "main.rs").write_text("fn main() {}\n")
        (self.root / "Cargo.toml").write_text(
            textwrap.dedent("""\
                [package]
                name = "demo"
                version = "1.2.3"
                edition = "2021"
                """)
        )
        if changelog is not None:
            (self.root / "CHANGELOG.md").write_text(changelog)
        self.git("init", "-q", ".")
        # A fixture answers for itself, not for whatever identity, signing
        # policy or hook path the machine running the suite happens to
        # carry: a global `core.hooksPath` would run the org's own
        # lefthook against these commits.
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "user.name", "Fixture")
        self.git("config", "commit.gpgSign", "false")
        self.git("config", "tag.gpgSign", "false")
        self.git("config", "core.hooksPath", str(self.root / ".githooks-none"))
        self.cargo("generate-lockfile", "--offline")
        self.commit("feat: initial")
        self.git("tag", "-a", "v1.2.3", "-m", "v1.2.3")
        (self.root / "src" / "lib.rs").write_text("pub fn helper() {}\n")
        self.commit("feat: add a helper")

    def git(self, *args: str) -> None:
        """Run one git command in the fixture, failing the test if it does."""
        subprocess.run(
            [GIT, *args],
            cwd=self.root,
            env=hermetic_env(self.home, env=self.make_env),
            check=True,
            capture_output=True,
        )

    def cargo(self, *args: str) -> None:
        """Run one cargo command in the fixture."""
        subprocess.run(
            [support.tool("cargo"), *args],
            cwd=self.root,
            env=hermetic_env(self.home, env=self.make_env),
            check=True,
            capture_output=True,
        )

    def write(self, path: str, text: str) -> None:
        """Write one tracked file, creating its parents."""
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self, subject: str) -> None:
        """Stage everything and commit it under the fixture's identity."""
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject)

    def add_fuzz_workspace(self) -> None:
        """Add the second cargo workspace `cargo-fuzz` convention creates."""
        self.write("fuzz/fuzz_targets/t.rs", "fn main() {}\n")
        self.write(
            "fuzz/Cargo.toml",
            textwrap.dedent("""\
                [package]
                name = "demo-fuzz"
                version = "0.0.0"
                edition = "2021"

                [dependencies]
                demo = { path = ".." }

                [[bin]]
                name = "t"
                path = "fuzz_targets/t.rs"
                """),
        )
        subprocess.run(
            [support.tool("cargo"), "generate-lockfile", "--offline"],
            cwd=self.root / "fuzz",
            env=hermetic_env(self.home, env=self.make_env),
            check=True,
            capture_output=True,
        )
        self.commit("feat: add the fuzz workspace")

    def prepare(self) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
        """Run the real phase-1 step and read back what a caller would.

        Returns:
            The completed process and the parsed step outputs. The plan
            document is left on disk at `.rt/release-plan.json` for rows
            that assert the contract handed to the executor.

        """
        runner_temp = self.root / ".rt"
        runner_temp.mkdir(exist_ok=True)
        outputs = self.root / ".outputs"
        outputs.write_text("")
        result = subprocess.run(
            [BASH, str(SCRIPT)],
            cwd=self.root,
            env=hermetic_env(
                self.home,
                GITHUB_REPOSITORY="monumental-archive/under-test",
                RUNNER_TEMP=str(runner_temp),
                GITHUB_OUTPUT=str(outputs),
                env=self.make_env,
            ),
            capture_output=True,
            text=True,
            check=False,
        )
        emitted = {}
        for line in outputs.read_text().splitlines():
            key, _, value = line.partition("=")
            emitted[key] = value
        return result, emitted

    def plan(self) -> dict[str, object]:
        """Read the plan document the step handed its executor.

        Returns:
            The parsed plan, whose `commit.additions` is the file list
            the release commit will carry.

        """
        text = (self.root / ".rt" / "release-plan.json").read_text()
        return decoded.as_object(decoded.load_json(text), "the plan")


def require_engine() -> None:
    """Skip a row when a tool the prepare step runs is not installed."""
    if not STELE:
        pytest.skip("stele is the belt's release engine and derives the plan")
    if not CARGO:
        pytest.skip("cargo refreshes the lockfiles the plan declares")


# Decide, from a changelog's text, whether a version has a section.
#
# The four rows are the whole decision: the file is absent, the file
# names the version in an h2 two different ways, or it names no
# version at all.
@fixture
def _set_up_test_the_changelog_contract() -> None:
    """Skip unless stele and cargo are installed."""
    require_engine()


@pytest.mark.usefixtures("_set_up_test_the_changelog_contract")
def test_a_missing_changelog_refuses_and_names_the_file(env: support.Env) -> None:
    """#742's first data point: edtf carried no root CHANGELOG.md."""
    with TemporaryDirectory() as d:
        result, emitted = Tree(d, changelog=None, env=env).prepare()
    assert result.returncode == 1, result.stdout
    assert (
        "reading CHANGELOG.md: open CHANGELOG.md: no such file or directory"
        in result.stderr
    )
    assert "release" not in emitted


@pytest.mark.usefixtures("_set_up_test_the_changelog_contract")
def test_a_version_inside_any_h2_is_that_versions_section(env: support.Env) -> None:
    """#742's second data point, and the deriver is RIGHT.

    The heading was meant as prose. It carries 1.3.0, the version
    being released, so it is 1.3.0's section — Keep a Changelog's own
    convention. The message reads as the opposite of the truth only
    because the author did not intend a section.
    """
    with TemporaryDirectory() as d:
        result, _ = Tree(d, changelog=PROSE_H2_CARRYING_A_VERSION, env=env).prepare()
    assert result.returncode == 1, result.stdout
    assert "CHANGELOG.md already carries a section for 1.3.0" in result.stderr


@pytest.mark.usefixtures("_set_up_test_the_changelog_contract")
def test_a_conventional_section_for_the_version_refuses_identically(
    env: support.Env,
) -> None:
    """One rule, not a quirk: `## [1.3.0]` gets the same refusal."""
    with TemporaryDirectory() as d:
        result, _ = Tree(d, changelog=REAL_SECTION, env=env).prepare()
    assert result.returncode == 1, result.stdout
    assert "CHANGELOG.md already carries a section for 1.3.0" in result.stderr


@pytest.mark.usefixtures("_set_up_test_the_changelog_contract")
def test_the_scaffold_reports_no_section_for_any_version(env: support.Env) -> None:
    """Measure #742's own "done when" on the real scaffold file.

    The file the org hands every new repository must feed the
    deriver cleanly: no heading in it may parse as a version's
    section, or the first release of every repository that copies it
    dies the way edtf's did. This is the row that makes the three
    refusals above mean something, and it reds if the scaffold ever
    grows a version-shaped heading.
    """
    with TemporaryDirectory() as d:
        tree = Tree(d, changelog=SCAFFOLD, env=env)
        result, emitted = tree.prepare()
        written = (tree.root / "CHANGELOG.md").read_text()
    assert result.returncode == 0, result.stderr
    assert emitted["release"] == "true"
    assert emitted["version"] == "1.3.0"
    assert emitted["current"] == "1.2.3"
    assert "1.3.0" in written
    assert "add a helper" in written


# The decisions phase 1 step 1 still owns after stele took the rest.
@fixture
def _set_up_test_the_tree_decisions() -> None:
    """Skip unless stele and cargo are installed."""
    require_engine()


@pytest.mark.usefixtures("_set_up_test_the_tree_decisions")
def test_the_lockfiles_are_declared_to_the_plan_not_appended_after(
    env: support.Env,
) -> None:
    """`--also` carries both cargo workspaces into the plan's file list.

    The commit's contents are one list with one author. A lockfile
    refreshed after the plan was made would be a second author, which
    is the shape #374 found four releases of drift in.
    """
    with TemporaryDirectory() as d:
        tree = Tree(d, env=env)
        tree.add_fuzz_workspace()
        result, _ = tree.prepare()
        commit = decoded.as_object(tree.plan()["commit"], "the plan's commit")
        additions = sorted(
            decoded.as_str(a, "an addition")
            for a in decoded.as_array(commit["additions"], "commit.additions")
        )
    assert result.returncode == 0, result.stderr
    want: list[str] = [
        "CHANGELOG.md",
        "Cargo.lock",
        "Cargo.toml",
        "fuzz/Cargo.lock",
    ]
    assert want == additions


@pytest.mark.usefixtures("_set_up_test_the_tree_decisions")
def test_a_silent_range_releases_nothing_and_says_so(env: support.Env) -> None:
    """chore/ci/docs/style/test release nothing; the step is not a failure."""
    with TemporaryDirectory() as d:
        tree = Tree(d, env=env)
        tree.git("tag", "-a", "v1.3.0", "-m", "v1.3.0")
        tree.write("docs/notes.md", "notes\n")
        tree.commit("docs: write some notes")
        result, emitted = tree.prepare()
    assert result.returncode == 0, result.stderr
    assert "nothing to release" in result.stdout
    assert emitted["release"] == "false"
    assert "version" not in emitted


@pytest.mark.usefixtures("_set_up_test_the_tree_decisions")
def test_the_release_branch_is_emitted_on_both_paths_and_agrees(
    env: support.Env,
) -> None:
    """One spelling of the release branch, on both paths (#1260).

    A nothing plan names no branch, so the step that closes a stale
    Release PR reads the prepare step's `branch` output. On a release
    the plan's own `.branch.name` must be that same value, or the
    open and close legs would maintain different branches.
    """
    with TemporaryDirectory() as d:
        tree = Tree(d, env=env)
        result, releasing = tree.prepare()
        branch = decoded.as_object(tree.plan()["branch"], "the plan's branch")
        planned = decoded.as_str(branch["name"], "branch.name")
    assert result.returncode == 0, result.stderr
    assert releasing["release"] == "true"
    assert planned
    assert planned == releasing["branch"]
    with TemporaryDirectory() as d:
        tree = Tree(d, env=env)
        tree.git("tag", "-a", "v1.3.0", "-m", "v1.3.0")
        tree.write("docs/notes.md", "notes\n")
        tree.commit("docs: write some notes")
        result, quiet = tree.prepare()
    assert result.returncode == 0, result.stderr
    assert quiet["release"] == "false"
    assert releasing["branch"] == quiet["branch"]


@pytest.mark.usefixtures("_set_up_test_the_tree_decisions")
def test_a_leftover_next_sql_stub_refuses_with_the_remedy(env: support.Env) -> None:
    """Derived state written by hand is a refusal, never a rename (#132).

    The stub is checked AFTER the plan is derived, so this row also
    pins that a refusal at this point spends no version: the step
    fails before anything is emitted.
    """
    with TemporaryDirectory() as d:
        tree = Tree(d, env=env)
        tree.write("sql/demo--next.sql", "-- hand-authored\n")
        tree.commit("feat: leave a stub behind")
        result, emitted = tree.prepare()
    assert result.returncode == 1, result.stdout
    assert "--next.sql stubs are retired" in result.stderr
    assert "sql/demo--next.sql" in result.stderr
    assert "sql/next-data.sql" in result.stderr
    assert "release" not in emitted


@pytest.mark.usefixtures("_set_up_test_the_tree_decisions")
def test_an_untracked_next_sql_stub_is_not_a_refusal(env: support.Env) -> None:
    """`git ls-files`, never a walker: an untracked file is not the tree.

    The belt's own convention, and the difference matters here — a
    scratch file in a maintainer's working copy must not be able to
    refuse a release.
    """
    with TemporaryDirectory() as d:
        tree = Tree(d, env=env)
        tree.write("sql/demo--next.sql", "-- never staged\n")
        result, emitted = tree.prepare()
    assert result.returncode == 0, result.stderr
    assert "--next.sql stubs are retired" not in result.stderr
    assert emitted["release"] == "true"
