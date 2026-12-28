"""Rows for coverage_owner.py, a run's claim on its build directory (#2062).

A row per branch of `claim`: no file, this run's own claim, a dead
pid's run, a missing gate-named run, a live other run, and two
claimants racing for one empty directory. The claim's cache directory
tag (#2070): a new directory, a restored untagged one, a valid tag
kept. And `clean` (#3477): on planted directories, what it removes in
each of cargo's layouts and what it refuses; and on a workspace the real
cargo builds and cargo-llvm-cov reports, that a second version's figure
is its own and that the incremental data and the dependencies stay.
"""

import contextlib
import json
import os
import shutil
import signal
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import coverage_owner, coverage_run, findings
from belt.cargo_env import INCREMENTAL
from tests.support import cargo_metadata, shared
from tests.support.processes import dead_pid

if TYPE_CHECKING:
    from tests.support import standins

# What cargo 1.97.1 wrote into a target directory it created, read off
# a real build (#2070); the claim must leave the same bytes.
CARGO_TAG = (
    "Signature: 8a477f597d28d172789f06886806bc55\n"
    "# This file is a cache directory tag created by cargo.\n"
    "# For information about cache directory tags see https://bford.info/cachedir/\n"
)


@pytest.fixture
def _as_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run `claim` under the task the belt runs it in."""
    monkeypatch.setenv("MISE_TASK_NAME", "test")


def owner(target: Path) -> str:
    """Read the claim a build directory records.

    Returns:
        The run directory the owner file names.

    """
    return (target / coverage_owner.OWNER).read_text()


def refused(target: Path, run: Path) -> str:
    """Claim `target` for `run`, which is refused.

    Returns:
        The finding as it is written.

    """
    with pytest.raises(findings.RefusedError) as raised:
        coverage_owner.claim(target, str(run))
    return raised.value.said()


class ClaimState:
    """A row per branch of `claim`."""

    def __init__(self, tmp_path: Path) -> None:
        """Make a temporary directory for the build directory and the runs."""
        self.tmp = Path(str(tmp_path)).resolve()
        self.target = self.tmp / "target" / "llvm-cov-target-0123"
        self.run_dir = self.tmp / "mine"
        self.run_dir.mkdir()

    def plant(self, held: Path) -> None:
        """Record `held` as the build directory's owner."""
        self.target.mkdir(parents=True)
        (self.target / coverage_owner.OWNER).write_text(f"{held}\n")


@pytest.fixture
def claim_state(tmp_path: Path) -> ClaimState:
    """Give each row its own ClaimState.

    Returns:
        The row's ClaimState.

    """
    return ClaimState(tmp_path)


@pytest.mark.usefixtures("_as_test")
def test_no_file_writes_this_run(
    claim_state: ClaimState, capfd: pytest.CaptureFixture[str]
) -> None:
    """No claim yet, and no directory: made, and claimed for this run."""
    coverage_owner.claim(claim_state.target, str(claim_state.run_dir))
    assert capfd.readouterr() == ("", "")
    assert f"{claim_state.run_dir}\n" == owner(claim_state.target)


@pytest.mark.usefixtures("_as_test")
def test_this_runs_own_claim_is_kept(claim_state: ClaimState) -> None:
    """A second call in the same run finds its own claim."""
    claim_state.plant(claim_state.run_dir)
    coverage_owner.claim(claim_state.target, str(claim_state.run_dir))
    assert f"{claim_state.run_dir}\n" == owner(claim_state.target)


@pytest.mark.usefixtures("_as_test")
def test_a_dead_pids_run_is_taken_over(claim_state: ClaimState) -> None:
    """`org-coverage-<pid>` present, its pid gone: not live, taken over."""
    dead = claim_state.tmp / f"org-coverage-{dead_pid()}"
    dead.mkdir()
    claim_state.plant(dead)
    coverage_owner.claim(claim_state.target, str(claim_state.run_dir))
    assert f"{claim_state.run_dir}\n" == owner(claim_state.target)


@pytest.mark.usefixtures("_as_test")
def test_a_missing_gate_named_run_is_taken_over(claim_state: ClaimState) -> None:
    """A gate-named run whose directory is gone: not live, taken over."""
    claim_state.plant(claim_state.tmp / "coverage-run")
    coverage_owner.claim(claim_state.target, str(claim_state.run_dir))
    assert f"{claim_state.run_dir}\n" == owner(claim_state.target)


@pytest.mark.usefixtures("_as_test")
def test_a_live_other_run_is_refused_by_name(
    claim_state: ClaimState,
    alive: subprocess.Popen[bytes],
) -> None:
    """A live pid, its directory present: refused, the claim kept (#2675)."""
    other = claim_state.tmp / f"org-coverage-{alive.pid}"
    other.mkdir()
    claim_state.plant(other)
    assert refused(claim_state.target, claim_state.run_dir) == (
        f"test: {claim_state.target} is being measured by another run ({other});"
        " wait for it to finish"
    )
    assert f"{other}\n" == owner(claim_state.target)


@pytest.mark.usefixtures("_as_test")
def test_a_present_gate_named_run_is_live(claim_state: ClaimState) -> None:
    """Any other name is live while its directory exists."""
    other = claim_state.tmp / "coverage-run"
    other.mkdir()
    claim_state.plant(other)
    assert f"another run ({other})" in refused(claim_state.target, claim_state.run_dir)


def test_two_concurrent_claimants_one_wins(claim_state: ClaimState) -> None:
    """Claimants started side by side on one empty directory: exactly one."""
    runs = [claim_state.tmp / f"run-{n}" for n in range(8)]
    for run in runs:
        run.mkdir()
    with ThreadPoolExecutor(max_workers=len(runs)) as pool:
        asked = [
            pool.submit(coverage_owner.claim, claim_state.target, str(run))
            for run in runs
        ]
    lost = [one.exception() for one in asked]
    (winner,) = [run for run, by in zip(runs, lost, strict=True) if by is None]
    assert f"{winner}\n" == owner(claim_state.target)
    named = (
        f"{claim_state.target} is being measured by another run ({winner});"
        " wait for it to finish"
    )
    assert [str(by) for by in lost if by is not None] == [named] * (len(runs) - 1)


class Tag:
    """Cargo refuses to clean a directory with no tag: the claim leaves one."""

    def __init__(self, tmp_path: Path) -> None:
        """Make a temporary directory for the build directory and the run."""
        self.tmp = Path(str(tmp_path)).resolve()
        self.target = self.tmp / "target" / "llvm-cov-target-0123"
        self.run_dir = self.tmp / "mine"
        self.run_dir.mkdir()

    def tag(self) -> str:
        """Read the build directory's cache directory tag.

        Returns:
            Its text.

        """
        return (self.target / coverage_owner.TAG).read_text()


@pytest.fixture
def tag_state(tmp_path: Path) -> Tag:
    """Give each row its own Tag.

    Returns:
        The row's Tag.

    """
    return Tag(tmp_path)


@pytest.mark.usefixtures("_as_test")
def test_a_new_directory_carries_cargos_tag(tag_state: Tag) -> None:
    """The planted row: on main the claim made the directory untagged."""
    coverage_owner.claim(tag_state.target, str(tag_state.run_dir))
    assert tag_state.tag() == CARGO_TAG


@pytest.mark.usefixtures("_as_test")
def test_a_restored_untagged_directory_is_tagged(tag_state: Tag) -> None:
    """A cache saved by main's claim holds the directory with no tag."""
    tag_state.target.mkdir(parents=True)
    (tag_state.target / "stale").write_text("from an earlier build\n")
    coverage_owner.claim(tag_state.target, str(tag_state.run_dir))
    assert tag_state.tag() == CARGO_TAG
    assert (tag_state.target / "stale").exists()


@pytest.mark.usefixtures("_as_test")
def test_an_invalid_tag_is_replaced(tag_state: Tag) -> None:
    """A tag with the wrong signature is what cargo calls invalid."""
    tag_state.target.mkdir(parents=True)
    (tag_state.target / coverage_owner.TAG).write_text("Signature: wrong\n")
    coverage_owner.claim(tag_state.target, str(tag_state.run_dir))
    assert tag_state.tag() == CARGO_TAG


@pytest.mark.usefixtures("_as_test")
def test_a_valid_tag_is_kept(tag_state: Tag) -> None:
    """Cargo's own tag, whatever its comments say, is left as it is."""
    tag_state.target.mkdir(parents=True)
    mine = "Signature: 8a477f597d28d172789f06886806bc55\n# written by cargo\n"
    (tag_state.target / coverage_owner.TAG).write_text(mine)
    coverage_owner.claim(tag_state.target, str(tag_state.run_dir))
    assert mine == tag_state.tag()


@pytest.mark.usefixtures("_as_test")
def test_a_tag_that_is_not_utf8_is_replaced(tag_state: Tag) -> None:
    """Bytes no text decodes are no signature, and never stop the claim."""
    tag_state.target.mkdir(parents=True)
    (tag_state.target / coverage_owner.TAG).write_bytes(b"\xff\xfe\n")
    coverage_owner.claim(tag_state.target, str(tag_state.run_dir))
    assert tag_state.tag() == CARGO_TAG


@pytest.mark.usefixtures("_as_test")
def test_a_refusal_writes_no_tag(
    tag_state: Tag,
    alive: subprocess.Popen[bytes],
) -> None:
    """Another live run's directory is left exactly as it holds it."""
    other = tag_state.tmp / f"org-coverage-{alive.pid}"
    other.mkdir()
    tag_state.target.mkdir(parents=True)
    (tag_state.target / coverage_owner.OWNER).write_text(f"{other}\n")
    assert f"another run ({other})" in refused(tag_state.target, tag_state.run_dir)
    assert not (tag_state.target / coverage_owner.TAG).exists()


# What a build of this workspace leaves, as cargo 1.97.1 and cargo 1.100.1
# lay it out (#3477, read off real builds): the package `my-app` with a bin
# `tool`, a test `it` and an example `ex`, and `my-app-dep`, a dependency
# whose name opens with the package's.
METADATA = {
    "packages": [
        {
            "name": "my-app",
            "targets": [{"name": name} for name in ("my_app", "tool", "it", "ex")],
        }
    ]
}
HASH = "1581f64fa5bd5672"
OWN = {
    "1.97": (
        f".fingerprint/my-app-{HASH}/dep-lib-my_app",
        f"build/my-app-{HASH}/build-script-build",
        f"deps/libmy_app-{HASH}.rlib",
        f"deps/my_app-{HASH}",
        f"deps/it-{HASH}",
        f"deps/tool-{HASH}.0oc1.1v6r.rcgu.o",
        f"examples/ex-{HASH}.d",
        "tool",
    ),
    "1.100": (
        f"build/my-app/{HASH}/fingerprint/dep-lib-my_app",
        f"build/my-app/{HASH}/out/it-{HASH}",
        "examples/ex",
        "libmy_app.rlib",
        "tool",
    ),
}
KEPT = {
    "1.97": (
        ".cargo-lock",
        f".fingerprint/my-app-dep-{HASH}/dep-lib-my_app_dep",
        f"build/my-app-dep-{HASH}/output",
        f"deps/libmy_app_dep-{HASH}.rlib",
        "incremental/my_app-1eyv3zztsqhll/s-1/dep-graph.bin",
        "incremental/tool-1fx2pl4u1br6l/s-1/dep-graph.bin",
    ),
    "1.100": (
        ".cargo-lock",
        f"build/my-app-dep/{HASH}/out/libmy_app_dep-{HASH}.rlib",
        "incremental/my_app-1cjc48lpc13y4/s-1/dep-graph.bin",
        # A directory a target's name is also the name of is not its file.
        "it/notes",
    ),
}


def files(under: Path) -> set[str]:
    """List the files under a directory.

    Returns:
        Each one's path from there.

    """
    return {str(p.relative_to(under)) for p in under.rglob("*") if not p.is_dir()}


@pytest.fixture
def described(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Path:
    """Stand in a cargo that describes METADATA's workspace.

    Returns:
        The document it prints, for a row to replace.

    """
    document = tmp_path / "metadata.json"
    document.write_text(json.dumps(METADATA))
    store.plant(tmp_path / "bin" / "cargo", cargo_metadata.CARGO)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("PLANT_METADATA", str(document))
    return document


@pytest.mark.usefixtures("described")
@pytest.mark.parametrize("profile", ["debug", "aarch64-apple-darwin/release"])
@pytest.mark.parametrize("layout", list(OWN))
def test_the_workspaces_own_files_alone_are_removed(
    tmp_path: Path, layout: str, profile: str
) -> None:
    """In either of cargo's layouts, and in a cross build's directory."""
    target = tmp_path / "target"
    kept = {f"{profile}/{name}" for name in KEPT[layout]}
    # No profile directory of cargo's: a Postgres pgrx keeps in there.
    kept |= {"CACHEDIR.TAG", "pg/include/tool.h"}
    gone = {f"{profile}/{name}" for name in OWN[layout]}
    gone |= {"tree-1-1.profraw", "tree.profdata"}
    for name in kept | gone:
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        (target / name).touch()
    coverage_owner.clean(target, os.environ)
    assert files(target) == kept


@pytest.mark.usefixtures("described")
def test_a_directory_nothing_was_built_in_is_clean(tmp_path: Path) -> None:
    """A run's first build: the claim has made the directory, and no more."""
    coverage_owner.clean(tmp_path / "bin", os.environ)
    assert files(tmp_path / "bin") == {"cargo"}


@pytest.mark.usefixtures("_as_test", "described")
def test_a_file_that_cannot_be_removed_is_red_by_name(tmp_path: Path) -> None:
    """It would join the figure (#2061), so the run ends."""
    held = tmp_path / "held.profraw"
    held.mkdir()
    with pytest.raises(findings.RefusedError) as raised:
        coverage_owner.clean(tmp_path, os.environ)
    assert raised.value.said().startswith(f"test: could not clean {tmp_path}: [Errno ")


@pytest.mark.parametrize(
    ("document", "said"),
    [
        ({}, "cargo metadata's packages is not a list"),
        ({"packages": ["a"]}, "one of cargo metadata's packages is not an object"),
        ({"packages": [{}]}, "a package's name is not a string"),
        ({"packages": [{"name": "a"}]}, "a package's targets is not a list"),
        (
            {"packages": [{"name": "a", "targets": [{}]}]},
            "a target's name is not a string",
        ),
    ],
)
def test_a_workspace_that_does_not_read_is_refused(
    tmp_path: Path, described: Path, document: object, said: str
) -> None:
    """Never read as a workspace with nothing to remove."""
    described.write_text(json.dumps(document))
    with pytest.raises(findings.RefusedError) as raised:
        coverage_owner.clean(tmp_path, os.environ)
    assert str(raised.value) == said


# The same, on a workspace built for real (#3477).
APP = (
    '[package]\nname = "my-app"\nversion = "{}"\nedition = "2021"\n'
    '[[bin]]\nname = "tool"\npath = "src/tool.rs"\n'
    '[dependencies]\nmy-app-dep = {{ path = "../dep" }}\n'
)
FILES = {
    "Cargo.toml": '[workspace]\nresolver = "2"\nmembers = ["app"]\nexclude = ["dep"]\n',
    "app/src/lib.rs": (
        "pub fn a() -> u8 {\n    my_app_dep::d()\n}\n"
        "#[test]\nfn unit() {\n    assert_eq!(a(), 1);\n}\n"
    ),
    "app/src/tool.rs": "fn main() {\n    my_app::a();\n}\n",
    "app/tests/it.rs": "#[test]\nfn it() {\n    assert_eq!(my_app::a(), 1);\n}\n",
    "dep/Cargo.toml": (
        '[package]\nname = "my-app-dep"\nversion = "1.0.0"\nedition = "2021"\n'
    ),
    "dep/src/lib.rs": "pub fn d() -> u8 {\n    1\n}\n",
}
# Stands in for llvm-cov: it keeps the arguments the report hands it, among
# them every file whose lines are in the figure.
LLVM_COV = """#!/usr/bin/env bash
printf '%s\\n' "$@" > "${STUB_LOG}"
"""


class Built:
    """A workspace two versions of which are built in one directory."""

    def __init__(self, tree: Path, store: standins.Store) -> None:
        """Plant the workspace, and name the environment its builds get."""
        self.tree = tree
        for name, text in FILES.items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_text(text)
        self.log = tree / "llvm-cov.log"
        with contextlib.chdir(tree):
            self.version("1.0.0")
            self.env = os.environ | coverage_run.rust_env() | INCREMENTAL
        self.env |= {
            "LLVM_COV": str(store.plant(tree / "bin" / "llvm-cov", LLVM_COV)),
            "LLVM_PROFDATA": shared.tool("true"),
            "STUB_LOG": str(self.log),
        }
        self.target = Path(self.env["CARGO_TARGET_DIR"])

    def version(self, version: str) -> None:
        """Give the workspace's package a version, in its lockfile too."""
        (self.tree / "app" / "Cargo.toml").write_text(APP.format(version))
        subprocess.run(
            ["cargo", "generate-lockfile", "--offline"], cwd=self.tree, check=True
        )

    def clean(self) -> None:
        """Claim the build directory and clean it, as a run does first."""
        with contextlib.chdir(self.tree):
            coverage_owner.claim(self.target, str(self.tree))
            coverage_owner.clean(self.target, self.env)

    def test(self) -> str:
        """Clean the directory, then build and run the tests in it.

        Returns:
            What cargo said.

        """
        self.clean()
        return subprocess.run(
            ["cargo", "test", "--offline", "--tests"],
            cwd=self.tree,
            env=self.env,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        ).stderr

    def reported(self) -> set[Path]:
        """Report the run.

        Returns:
            Every file the report reads lines from.

        """
        subprocess.run(
            [*coverage_run.report(["cargo", "llvm-cov"]), "--lcov"],
            cwd=self.tree,
            env=self.env,
            check=True,
        )
        given = [self.tree / one for one in self.log.read_text().splitlines()]
        return {one for one in given if one.is_file() and self.target in one.parents}


@pytest.fixture
def built(tmp_path: Path, store: standins.Store) -> Built:
    """Plant a workspace for the real cargo to build.

    Returns:
        The workspace, nothing built yet.

    """
    return Built(tmp_path.resolve(), store)


@pytest.mark.skipif(not shutil.which("cargo"), reason="cargo builds the workspace")
def test_a_second_versions_run_reports_the_lines_of_that_version_alone(
    built: Built,
) -> None:
    """Two versions in one directory (#2061): nothing of the first is read."""
    built.test()
    first = {one: one.stat().st_mtime_ns for one in built.reported()}
    built.version("2.0.0")
    built.test()
    second = {one: one.stat().st_mtime_ns for one in built.reported()}
    assert len(first) == len(second) > 0
    assert min(second.values()) > max(first.values())


def beneath(target: Path, *names: str) -> set[str]:
    """List what a build directory holds under a crate's names.

    Returns:
        Each file with one of `names` opening a part of its path.

    """
    return {
        one
        for one in files(target)
        if any(part.startswith(names) for part in Path(one).parts)
    }


@pytest.mark.skipif(not shutil.which("cargo"), reason="cargo builds the workspace")
def test_the_own_crates_incremental_data_survives_the_clean(built: Built) -> None:
    """Cargo rebuilds the crates from it, and nothing else of them is left."""
    built.test()
    kept = files(built.target / "debug" / "incremental")
    assert beneath(built.target / "debug" / "incremental", "my_app-", "it-", "tool-")
    built.clean()
    assert files(built.target / "debug" / "incremental") == kept
    assert not {
        one
        for one in beneath(built.target, "my_app-", "libmy_app-", "it-", "tool")
        if "incremental" not in one
    }


@pytest.mark.skipif(not shutil.which("cargo"), reason="cargo builds the workspace")
def test_the_dependencies_files_survive_the_clean(built: Built) -> None:
    """Though its name opens with the package's, and it is not built again."""
    assert "Compiling my-app-dep v1.0.0" in built.test()
    names = ("my-app-dep", "my_app_dep-", "libmy_app_dep-")
    kept = beneath(built.target, *names)
    built.clean()
    assert beneath(built.target, *names) == kept
    again = built.test()
    assert "Compiling my-app v1.0.0" in again
    assert "Compiling my-app-dep" not in again


# The sweep's liveness rule, read directly.
def test_a_pid_another_user_holds_is_live() -> None:
    """Pid 1, not ours to signal, is live, as `ps -p` reads it."""
    with tempfile.TemporaryDirectory() as tmp:
        run = Path(tmp) / "org-coverage-1"
        run.mkdir()
        assert coverage_owner.live(str(run))


def test_no_run_named_is_not_live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty name is no run, never the directory it is read from (#1872).

    Fails before #1872, when `Path("")` read as `.` and so as live.
    """
    monkeypatch.chdir(tmp_path)
    assert not coverage_owner.live("")


@pytest.mark.usefixtures("_as_test")
def test_an_empty_claim_is_taken_over(claim_state: ClaimState) -> None:
    """An owner file naming no run: not live, claimed for this run."""
    claim_state.target.mkdir(parents=True)
    (claim_state.target / coverage_owner.OWNER).write_text("\n")
    coverage_owner.claim(claim_state.target, str(claim_state.run_dir))
    assert f"{claim_state.run_dir}\n" == owner(claim_state.target)


def test_liveness_is_asked_without_a_signal(
    tmp_path: Path, alive: subprocess.Popen[bytes]
) -> None:
    """Asking leaves the process as it was: it ends by the row's own signal."""
    run = tmp_path / f"org-coverage-{alive.pid}"
    run.mkdir()
    assert coverage_owner.live(str(run))
    alive.terminate()
    assert alive.wait() == -signal.SIGTERM


@pytest.mark.usefixtures("_as_test")
def test_a_claim_that_cannot_be_made_is_red_by_name(claim_state: ClaimState) -> None:
    """A build directory under a file: refused, the reason named."""
    blocker = claim_state.tmp / "file"
    blocker.write_text("")
    target = blocker / "target"
    assert refused(target, claim_state.run_dir) == (
        f"test: could not claim {target}: [Errno 20] Not a directory: '{target}'"
    )
