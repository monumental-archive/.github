"""Table tests for `belt prepare-release`'s tree decisions (#772, #2191).

Phase 1 step 1 decides nothing itself — every release decision is
`stele derive release-plan`'s (stele#155) — so what is testable here is
the INPUT CONTRACT the command hands the engine, what it does with the
plan's answer, and the one refusal the command still owns: a leftover
`--next.sql` stub.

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

WHAT IS ASSERTED. The command's `main`, run in process in a throwaway
repository, with the real `stele` from the belt and the real `cargo`.
Every input is a tree, and the outputs asserted are the plan document,
the step outputs and what the step prints — the three things a caller
reads. The two rows about cargo's offline-then-online refresh put a
stand-in cargo first on PATH: no hermetic tree makes a real offline
update fail.

WHAT IT MAY NOT TOUCH. The suite's hooks clear the process to
tests/support.py's environment; a row's HOME is its own, so neither
git nor stele reads the machine's configuration (#857).
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, Protocol

import pytest

from belt import decoded
from belt.release import prepare_release
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

COMMAND = "prepare-release"
CANON = support.CANON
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

# A stand-in cargo for the refresh's two paths: it logs each call to
# ${STUB_CARGO_LOG}, answers an --offline call with
# ${STUB_CARGO_OFFLINE}, refusing it as a missing index does when that
# is not 0, and answers an online call with ${STUB_CARGO_ONLINE}.
CARGO_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${STUB_CARGO_LOG}"
for word; do
  if [[ ${word} == --offline ]]; then
    if [[ ${STUB_CARGO_OFFLINE} != 0 ]]; then
      echo "error: no matching package named demo found (offline)" >&2
    fi
    exit "${STUB_CARGO_OFFLINE}"
  fi
done
exit "${STUB_CARGO_ONLINE}"
"""

# The status the stand-in's online update fails with, so the row can
# tell cargo's status from any of the step's own.
ONLINE_FAILS = 7

STUB_REFUSAL = (
    f"{COMMAND}: --next.sql stubs are retired; upgrade scripts are derived by\n"
    "  belt generate-pgrx-upgrade. Delete: sql/addon--next.sql sql/demo--next.sql\n"
    "  (A data migration for this cycle belongs in sql/next-data.sql.)\n"
)


class Step(NamedTuple):
    """What a row's step runs under: its environment and its captured output."""

    monkeypatch: pytest.MonkeyPatch
    capfd: pytest.CaptureFixture[str]


class Tree:
    """A throwaway releasable repository with a chosen shape."""

    def __init__(
        self,
        tmp_path: Path,
        step: Step,
        env: support.Env,
        changelog: str | None = SCAFFOLD,
        *,
        crate: bool = True,
    ) -> None:
        """Lay out the tree; a crate at 1.2.3, tagged, plus one feature.

        Without a crate the tree is a first release: one feature commit,
        no tag and no cargo workspace.
        """
        if not STELE:
            pytest.skip("stele is the belt's release engine and derives the plan")
        if crate and not CARGO:
            pytest.skip("cargo refreshes the lockfiles the plan declares")
        self.monkeypatch = step.monkeypatch
        self.capfd = step.capfd
        # The repository and the HOME its git runs under are siblings,
        # never nested: anything git writes for this fixture would
        # otherwise land inside the very tree it is about to stage.
        home = tmp_path / "home"
        home.mkdir()
        # cargo and rustup keep their installs under the real home; a
        # fixture HOME would hide them, so their homes are stated unless
        # the suite set them.
        real_home = Path(os.environ.get("HOME", "~")).expanduser()
        self.env = env(
            home,
            CARGO_HOME=os.environ.get("CARGO_HOME", str(real_home / ".cargo")),
            RUSTUP_HOME=os.environ.get("RUSTUP_HOME", str(real_home / ".rustup")),
        )
        self.root = tmp_path / "repo"
        self.root.mkdir()
        self.stubs = tmp_path / "stubs"
        self.stubs.mkdir()
        self.runner_temp = tmp_path / "rt"
        self.runner_temp.mkdir()
        self.outputs = tmp_path / "outputs"
        self.outputs.write_text("")
        if changelog is not None:
            self.write("CHANGELOG.md", changelog)
        self.git("init", "-q", ".")
        # A fixture answers for itself, not for whatever signing policy
        # or hook path the machine running the suite happens to carry: a
        # global `core.hooksPath` would run the org's own lefthook
        # against these commits.
        self.git("config", "commit.gpgSign", "false")
        self.git("config", "tag.gpgSign", "false")
        self.git("config", "core.hooksPath", str(self.root / ".githooks-none"))
        if not crate:
            self.write("notes.txt", "x\n")
            self.commit("feat: initial")
            return
        self.write("src/main.rs", "fn main() {}\n")
        self.write(
            "Cargo.toml",
            textwrap.dedent("""\
                [package]
                name = "demo"
                version = "1.2.3"
                edition = "2021"
                """),
        )
        self.cargo(self.root, "generate-lockfile", "--offline")
        self.commit("feat: initial")
        self.git("tag", "-a", "v1.2.3", "-m", "v1.2.3")
        self.write("src/lib.rs", "pub fn helper() {}\n")
        self.commit("feat: add a helper")

    def git(self, *args: str) -> None:
        """Run one git command in the fixture, failing the test if it does."""
        subprocess.run(
            ["git", *args], cwd=self.root, env=self.env, check=True, capture_output=True
        )

    def cargo(self, cwd: Path, *args: str) -> None:
        """Run one cargo command in the fixture."""
        subprocess.run(
            ["cargo", *args],
            cwd=cwd,
            env=self.env,
            check=True,
            capture_output=True,
        )

    def write(self, path: str, text: str) -> None:
        """Write one file, creating its parents."""
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self, subject: str) -> None:
        """Stage everything and commit it under the fixture's identity."""
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject)

    def silence(self) -> None:
        """Release 1.3.0, then add only a commit that releases nothing."""
        self.git("tag", "-a", "v1.3.0", "-m", "v1.3.0")
        self.write("docs/notes.md", "notes\n")
        self.commit("docs: write some notes")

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
        self.cargo(self.root / "fuzz", "generate-lockfile", "--offline")
        self.commit("feat: add the fuzz workspace")

    def stub_cargo(self, online: int = 0, offline: int = 101) -> Path:
        """Put the stand-in cargo first on PATH for `prepare`.

        Returns:
            The file each call it takes is logged to.

        """
        stub = self.stubs / "cargo"
        stub.write_text(CARGO_STUB)
        stub.chmod(0o755)
        log = self.stubs / "cargo.log"
        self.env["PATH"] = f"{self.stubs}{os.pathsep}{self.env['PATH']}"
        self.env["STUB_CARGO_LOG"] = str(log)
        self.env["STUB_CARGO_ONLINE"] = str(online)
        self.env["STUB_CARGO_OFFLINE"] = str(offline)
        return log

    def prepare(self) -> tuple[int, str, str, dict[str, str]]:
        """Run the command in the tree and read back what a caller would.

        Returns:
            The status, stdout, stderr and the parsed step outputs. The
            plan document is left on disk for rows that assert the
            contract handed to the executor.

        """
        for name, value in self.env.items():
            self.monkeypatch.setenv(name, value)
        self.monkeypatch.setenv("GITHUB_REPOSITORY", "monumental-archive/under-test")
        self.monkeypatch.setenv("RUNNER_TEMP", str(self.runner_temp))
        self.monkeypatch.setenv("GITHUB_OUTPUT", str(self.outputs))
        self.monkeypatch.setenv("ORG_FINDINGS", "")
        self.monkeypatch.setattr(sys, "argv", [COMMAND])
        self.monkeypatch.chdir(self.root)
        self.capfd.readouterr()
        status = prepare_release.main([])
        out, err = self.capfd.readouterr()
        emitted = {}
        for line in self.outputs.read_text().splitlines():
            key, _, value = line.partition("=")
            emitted[key] = value
        return status, out, err, emitted

    def plan(self) -> dict[str, object]:
        """Read the plan document the step handed its executor.

        Returns:
            The parsed plan, whose `commit.additions` is the file list
            the release commit will carry.

        """
        document = (self.runner_temp / "release-plan.json").read_bytes()
        return decoded.as_object(decoded.load_json(document), "the plan")


class MakeTree(Protocol):
    """The `make_tree` fixture: a maker of a row's one tree."""

    def __call__(self, changelog: str | None = SCAFFOLD, *, crate: bool = True) -> Tree:
        """Lay out the row's tree; see Tree."""
        ...


@fixture
def make_tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
) -> MakeTree:
    """Give each row a maker of its one tree.

    Returns:
        A maker taking Tree's changelog and crate.

    """

    def make(changelog: str | None = SCAFFOLD, *, crate: bool = True) -> Tree:
        return Tree(tmp_path, Step(monkeypatch, capfd), env, changelog, crate=crate)

    return make


# The step's inputs are the runner's: each is named when it is missing,
# before anything runs.
@pytest.mark.parametrize("name", prepare_release.INPUTS)
def test_each_runner_input_is_required(
    name: str, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No repository, no scratch or no outputs file: named, nothing run."""
    for each in prepare_release.INPUTS:
        monkeypatch.setenv(each, "set")
    monkeypatch.delenv(name)
    monkeypatch.setenv("ORG_FINDINGS", "")
    monkeypatch.setattr(sys, "argv", [COMMAND])
    status = prepare_release.main([])
    out, err = capfd.readouterr()
    assert (status, out, err) == (1, "", f"{COMMAND}: {name} must be set\n")


def test_the_help_says_what_the_command_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, then the description, read from argv."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        prepare_release.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt prepare-release [-h]",
        "",
        "Derive the release plan and write the tree it describes",
    ]


def derived(_repo: str, _plan: Path, _locks: tuple[str, ...]) -> int:
    """Stand in for stele's derivation of a plan already on disk.

    Returns:
        0, stele's status for a plan derived.

    """
    return 0


# A plan stele could not have written is refused by the reader that
# meets it, naming the part that is wrong.
@pytest.mark.parametrize(
    ("document", "refusal"),
    [
        (b"[]", "the release plan is not an object"),
        (b'{"release": true, "version": 1}', "the plan's version is not a string"),
        (
            b'{"release": true, "version": "1.0.0", "base": 1}',
            "the plan's base is not a string",
        ),
        (
            b'{"release": true, "version": "1.0.0", "commit": "x"}',
            "the plan's commit is not an object",
        ),
        (
            b'{"release": true, "version": "1.0.0", "commit": {"additions": "x"}}',
            "commit.additions is not a list",
        ),
        (
            b'{"release": true, "version": "1.0.0", "commit": {"additions": [1]}}',
            "an addition is not a string",
        ),
    ],
)
def test_a_plan_of_the_wrong_shape_is_refused_by_name(
    document: bytes,
    refusal: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each part the step reads is checked as it is read."""
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    plan = tmp_path / "release-plan.json"
    plan.write_bytes(document)
    monkeypatch.setattr(prepare_release, "derive", derived)
    with pytest.raises(decoded.UndecodableError) as refused:
        prepare_release.prepare("o/r", plan, tmp_path / "outputs")
    assert str(refused.value) == refusal


# Decide, from a changelog's text, whether a version has a section.
#
# The four rows are the whole decision: the file is absent, the file
# names the version in an h2 two different ways, or it names no
# version at all.
def test_a_missing_changelog_refuses_and_names_the_file(make_tree: MakeTree) -> None:
    """#742's first data point: edtf carried no root CHANGELOG.md."""
    status, out, err, emitted = make_tree(changelog=None).prepare()
    assert status == 1, out
    assert "reading CHANGELOG.md: open CHANGELOG.md: no such file or directory" in err
    assert emitted == {}


def test_a_version_inside_any_h2_is_that_versions_section(make_tree: MakeTree) -> None:
    """#742's second data point, and the deriver is RIGHT.

    The heading was meant as prose. It carries 1.3.0, the version
    being released, so it is 1.3.0's section — Keep a Changelog's own
    convention. The message reads as the opposite of the truth only
    because the author did not intend a section.
    """
    status, out, err, _ = make_tree(changelog=PROSE_H2_CARRYING_A_VERSION).prepare()
    assert status == 1, out
    assert "CHANGELOG.md already carries a section for 1.3.0" in err


def test_a_conventional_section_for_the_version_refuses_identically(
    make_tree: MakeTree,
) -> None:
    """One rule, not a quirk: `## [1.3.0]` gets the same refusal."""
    status, out, err, _ = make_tree(changelog=REAL_SECTION).prepare()
    assert status == 1, out
    assert "CHANGELOG.md already carries a section for 1.3.0" in err


def test_the_scaffold_reports_no_section_for_any_version(make_tree: MakeTree) -> None:
    """Measure #742's own "done when" on the real scaffold file.

    The file the org hands every new repository must feed the
    deriver cleanly: no heading in it may parse as a version's
    section, or the first release of every repository that copies it
    dies the way edtf's did. This is the row that makes the three
    refusals above mean something, and it reds if the scaffold ever
    grows a version-shaped heading.
    """
    tree = make_tree()
    status, out, err, emitted = tree.prepare()
    written = (tree.root / "CHANGELOG.md").read_text()
    assert status == 0, err
    assert emitted == {
        "branch": "release/next",
        "release": "true",
        "version": "1.3.0",
        "current": "1.2.3",
        "plan": str(tree.runner_temp / "release-plan.json"),
    }
    assert "current: 1.2.3\nnext:    1.3.0\n" in out
    assert out.endswith("prepared 1.3.0 (CHANGELOG.md Cargo.lock Cargo.toml)\n")
    assert (
        "## [1.3.0](https://github.com/monumental-archive/under-test"
        "/compare/v1.2.3...v1.3.0)"
    ) in written
    assert "### Added\n\n- add a helper\n" in written


def test_a_first_release_names_no_tag_and_refreshes_no_lockfile(
    make_tree: MakeTree,
) -> None:
    """No tag yet: nothing is current. No crate: cargo is never called.

    The plan of a first release carries no base, so `current` is
    emitted empty, and a tree that tracks no Cargo.lock has no lockfile
    to refresh — a cargo update there would fail the release.
    """
    tree = make_tree(crate=False)
    log = tree.stub_cargo(online=1)
    status, out, err, emitted = tree.prepare()
    assert status == 0, err
    assert emitted["release"] == "true"
    assert emitted["version"] == "0.1.0"
    assert not emitted["current"]
    assert "current: <no tag yet>\nnext:    0.1.0\n" in out
    assert out.endswith("prepared 0.1.0 (CHANGELOG.md)\n")
    assert not log.exists()


# The decisions phase 1 step 1 still owns after stele took the rest.
def test_the_lockfiles_are_declared_to_the_plan_and_refreshed(
    make_tree: MakeTree,
) -> None:
    """`--also` carries both cargo workspaces into the plan's file list.

    The commit's contents are one list with one author. A lockfile
    refreshed after the plan was made would be a second author, which
    is the shape #374 found four releases of drift in. Both lockfiles
    then name the released version: cargo refreshed each.
    """
    tree = make_tree()
    tree.add_fuzz_workspace()
    status, _, err, _ = tree.prepare()
    commit = decoded.as_object(tree.plan()["commit"], "the plan's commit")
    additions = sorted(
        decoded.as_str(a, "an addition")
        for a in decoded.as_array(commit["additions"], "commit.additions")
    )
    assert status == 0, err
    assert additions == ["CHANGELOG.md", "Cargo.lock", "Cargo.toml", "fuzz/Cargo.lock"]
    released = 'name = "demo"\nversion = "1.3.0"\n'
    assert released in (tree.root / "Cargo.lock").read_text()
    assert released in (tree.root / "fuzz" / "Cargo.lock").read_text()


def test_an_offline_refresh_that_fails_is_retried_online(make_tree: MakeTree) -> None:
    """Offline first, quietly; online when it fails, for each workspace."""
    tree = make_tree()
    tree.add_fuzz_workspace()
    log = tree.stub_cargo()
    status, _, err, emitted = tree.prepare()
    assert status == 0, err
    assert "(offline)" not in err
    assert log.read_text().splitlines() == [
        "update --workspace --offline",
        "update --workspace",
        "update --workspace --manifest-path fuzz/Cargo.toml --offline",
        "update --workspace --manifest-path fuzz/Cargo.toml",
    ]
    assert emitted["release"] == "true"


def test_an_offline_refresh_that_works_is_not_repeated(make_tree: MakeTree) -> None:
    """A workspace cargo updates offline is not updated again online."""
    tree = make_tree()
    tree.add_fuzz_workspace()
    log = tree.stub_cargo(online=ONLINE_FAILS, offline=0)
    status, _, err, emitted = tree.prepare()
    assert status == 0, err
    assert log.read_text().splitlines() == [
        "update --workspace --offline",
        "update --workspace --manifest-path fuzz/Cargo.toml --offline",
    ]
    assert emitted["release"] == "true"


def test_an_online_refresh_that_fails_fails_the_step(make_tree: MakeTree) -> None:
    """Cargo's status is the step's, and nothing is stated as released."""
    tree = make_tree()
    tree.add_fuzz_workspace()
    log = tree.stub_cargo(online=ONLINE_FAILS)
    status, _, _, emitted = tree.prepare()
    assert status == ONLINE_FAILS
    assert log.read_text().splitlines() == [
        "update --workspace --offline",
        "update --workspace",
    ]
    assert emitted == {"branch": "release/next"}


def test_a_silent_range_releases_nothing_and_says_so(make_tree: MakeTree) -> None:
    """chore/ci/docs/style/test release nothing; the step is not a failure."""
    tree = make_tree()
    tree.silence()
    status, out, err, emitted = tree.prepare()
    assert status == 0, err
    assert out.endswith("nothing to release\n")
    assert emitted == {"branch": "release/next", "release": "false"}


def test_the_release_branch_is_emitted_on_both_paths_and_agrees(
    make_tree: MakeTree,
) -> None:
    """One spelling of the release branch, on both paths (#1260).

    A nothing plan names no branch, so the step that closes a stale
    Release PR reads the prepare step's `branch` output. On a release
    the plan's own `.branch.name` must be that same value, or the
    open and close legs would maintain different branches.
    """
    tree = make_tree()
    status, _, err, releasing = tree.prepare()
    branch = decoded.as_object(tree.plan()["branch"], "the plan's branch")
    planned = decoded.as_str(branch["name"], "branch.name")
    assert status == 0, err
    assert releasing["release"] == "true"
    assert planned == releasing["branch"]
    tree.git("reset", "-q", "--hard")
    tree.silence()
    tree.outputs.write_text("")
    status, _, err, quiet = tree.prepare()
    assert status == 0, err
    assert quiet["release"] == "false"
    assert releasing["branch"] == quiet["branch"]


def test_a_leftover_next_sql_stub_refuses_with_the_remedy(
    make_tree: MakeTree, flushed: Callable[[], support.Flushed]
) -> None:
    """Derived state written by hand is a refusal, never a rename (#132).

    The stub is checked AFTER the plan is derived, so this row also
    pins that a refusal at this point spends no version: the step
    fails before the release is stated. Every stub is named, and the
    versions stated before it reach the log ahead of the refusal: a
    tree with no lockfile starts no command between them.
    """
    tree = make_tree(crate=False)
    tree.write("sql/demo--next.sql", "-- hand-authored\n")
    tree.write("sql/addon--next.sql", "-- hand-authored\n")
    tree.commit("feat: leave two stubs behind")
    out = flushed()
    status, _, err, emitted = tree.prepare()
    assert status == 1, err
    assert err.endswith(STUB_REFUSAL)
    assert out.at[-1] == "current: <no tag yet>\nnext:    0.1.0\n"
    assert emitted == {"branch": "release/next"}


def test_an_untracked_next_sql_stub_is_not_a_refusal(make_tree: MakeTree) -> None:
    """`git ls-files`, never a walker: an untracked file is not the tree.

    The belt's own convention, and the difference matters here — a
    scratch file in a maintainer's working copy must not be able to
    refuse a release.
    """
    tree = make_tree()
    tree.write("sql/demo--next.sql", "-- never staged\n")
    status, _, err, emitted = tree.prepare()
    assert status == 0, err
    assert "--next.sql stubs are retired" not in err
    assert emitted["release"] == "true"
