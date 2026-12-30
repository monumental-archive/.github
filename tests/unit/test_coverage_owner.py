"""Rows for coverage_owner.py, a run's claim on its build directory (#2062).

A row per branch of `claim`: no file, this run's own claim, a dead
pid's run, a missing gate-named run, a live other run, and two
claimants racing for one empty directory. The claim's cache directory
tag (#2070): a new directory, a restored untagged one, a valid tag
kept. And `clean`: a cargo-llvm-cov that reports a refused `cargo
clean` as a warning is red, one that cleaned is not; and, on a workspace
built for real, what stays, what goes and what is then reported (#3477).
"""

import contextlib
import os
import signal
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import coverage_owner, coverage_run, findings
from belt.cargo_env import INCREMENTAL
from tests.support import shared, standins
from tests.support.answering import Answer, answering
from tests.support.processes import dead_pid

if TYPE_CHECKING:
    from collections.abc import Callable


# The status the stub cargo-llvm-cov's `failed` mode exits with.
LLVM_COV_FAILED = 3

# What cargo 1.97.1 wrote into a target directory it created, read off
# a real build (#2070); the claim must leave the same bytes.
CARGO_TAG = (
    "Signature: 8a477f597d28d172789f06886806bc55\n"
    "# This file is a cache directory tag created by cargo.\n"
    "# For information about cache directory tags see https://bford.info/cachedir/\n"
)
# The build directory a `clean` row names; cargo is handed it.
TARGET = "/work/target/llvm-cov-target-0123"
# A stand-in cargo answering `llvm-cov clean` as cargo-llvm-cov 0.9.1
# does over a directory cargo refuses (edtf run 45197553295): the
# failed cargo as a warning, its own status 0. STUB_CLEAN says how. It
# removes every `incremental` it finds, as the real one does the workspace's.
CARGO = """#!/usr/bin/env bash
echo "$* | CARGO_TARGET_DIR=${CARGO_TARGET_DIR}" >> "${STUB_LOG}"
dir=${CARGO_TARGET_DIR}
case "${STUB_CLEAN}" in
  refused)
    echo "warning: process didn't exit successfully:" \\
      "\\`cargo clean --target-dir ${dir}\\` (exit status: 101)" >&2
    echo "--- stderr" >&2
    echo "error: cannot clean \\`${dir}\\`:" \\
      "missing or invalid \\`CACHEDIR.TAG\\` file" >&2
    ;;
  failed) exit 3 ;;
  *) ;;
esac
[[ ! -d ${dir} ]] || find "${dir}" -type d -name incremental -prune -exec rm -r {} +
"""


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
def test_a_signature_before_a_lone_carriage_return_is_no_first_line(
    tag_state: Tag,
) -> None:
    """The line goes on to its newline, so the tag is written again (#3679)."""
    tag_state.target.mkdir(parents=True)
    held = f"{coverage_owner.SIGNATURE}\r# more\n".encode()
    (tag_state.target / coverage_owner.TAG).write_bytes(held)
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


@pytest.fixture
def cargo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Callable[[str], Path]:
    """Stand a cargo in for `clean`, answering as a row tells it.

    Returns:
        A function that makes the stand-in answer `how` and returns the
        log of its calls.

    """
    stubs = tmp_path / "stubs"
    store.toolchain(stubs / "cargo", CARGO)
    log = tmp_path / "cargo.log"
    for name, value in {
        "MISE_TASK_NAME": "test",
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "STUB_LOG": str(log),
    }.items():
        monkeypatch.setenv(name, value)

    def answer(how: str) -> Path:
        monkeypatch.setenv("STUB_CLEAN", how)
        return log

    return answer


def files(under: Path) -> set[str]:
    """List the files under a directory.

    Returns:
        Each one's path from there.

    """
    return {str(p.relative_to(under)) for p in under.rglob("*") if p.is_file()}


def logged(log: Path) -> list[str]:
    """Read the stand-in cargo's calls.

    Returns:
        One argument line per call, in order.

    """
    return log.read_text().splitlines() if log.exists() else []


# `clean` is red when cargo-llvm-cov did not clean (#2070), and cleans
# the directory it is named, whatever the environment says (#2191).
def test_a_clean_that_ran_is_green(
    cargo: Callable[[str], Path],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Nothing reported or refused, and the workspace clean was the call."""
    log = cargo("ok")
    monkeypatch.setenv("CARGO_TARGET_DIR", "/elsewhere")
    coverage_owner.clean(Path(TARGET), os.environ)
    assert capfd.readouterr() == ("", "")
    assert logged(log) == [f"llvm-cov clean --workspace | CARGO_TARGET_DIR={TARGET}"]


def test_a_refused_clean_is_red_by_name(
    cargo: Callable[[str], Path], capfd: pytest.CaptureFixture[str]
) -> None:
    """The planted row: cargo-llvm-cov exits 0 over a refused clean."""
    cargo("refused")
    with pytest.raises(findings.RefusedError) as raised:
        coverage_owner.clean(Path(TARGET), os.environ)
    assert "missing or invalid `CACHEDIR.TAG` file\n" in capfd.readouterr().err
    assert (raised.value.said(), raised.value.status) == (
        (
            "test: the workspace clean of /work/target/llvm-cov-target-0123 did"
            " not happen — its old executables would join the figure with zero"
            " hits (#2061): cargo-llvm-cov reported the failure above as a"
            " warning"
        ),
        1,
    )


def test_a_failed_cargo_llvm_cov_is_its_status(cargo: Callable[[str], Path]) -> None:
    """cargo-llvm-cov's own failure: the command named, its status kept."""
    cargo("failed")
    with pytest.raises(findings.RefusedError) as raised:
        coverage_owner.clean(Path(TARGET), os.environ)
    assert (raised.value.said(), raised.value.status) == (
        f"test: cargo llvm-cov clean --workspace exited {LLVM_COV_FAILED}",
        LLVM_COV_FAILED,
    )


DATA = "my_app-1eyv3zztsqhll/s-1/dep-graph.bin"


@pytest.mark.parametrize("profile", ["debug", "aarch64-apple-darwin/release"])
def test_an_incremental_kept_a_killed_run_left_is_removed(
    cargo: Callable[[str], Path], tmp_path: Path, profile: str
) -> None:
    """What stands under cargo's own name is the data, and stays (#3477)."""
    cargo("ok")
    built = tmp_path / "target" / profile
    for name in (f"incremental/{DATA}", "incremental.kept/older"):
        (built / name).parent.mkdir(parents=True)
        (built / name).touch()
    (built / ".cargo-lock").touch()
    coverage_owner.clean(tmp_path / "target", os.environ)
    assert files(built) == {".cargo-lock", f"incremental/{DATA}"}


def test_only_the_data_of_a_profile_directory_is_set_aside(
    cargo: Callable[[str], Path], tmp_path: Path
) -> None:
    """A package named `incremental` has its units under that name (#3477)."""
    cargo("ok")
    target = tmp_path / "target"
    units = target / "debug" / "build" / "incremental"
    units.mkdir(parents=True)
    (target / "debug" / ".cargo-lock").touch()
    coverage_owner.clean(target, os.environ)
    assert files(target) == {"debug/.cargo-lock"}
    assert not units.exists()


def test_data_that_cannot_be_set_aside_is_red_by_name(
    cargo: Callable[[str], Path], tmp_path: Path
) -> None:
    """Nothing is cleaned, and the reason is named."""
    log = cargo("ok")
    held = tmp_path / "debug" / "incremental.kept"
    held.parent.mkdir()
    held.touch()
    (held.parent / ".cargo-lock").touch()
    with pytest.raises(findings.RefusedError) as raised:
        coverage_owner.clean(tmp_path, os.environ)
    said = raised.value.said()
    assert said.startswith(f"test: could not clean {tmp_path}: [Errno 20] ")
    assert str(held) in said
    assert logged(log) == []


# `clean` on a workspace the real cargo builds and cargo-llvm-cov cleans
# and reports (#3477): the package `my-app`, with a bin `tool` and a test
# `it`, neither named after it, and a dependency whose name opens with its.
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

    def __init__(
        self, tree: Path, store: standins.Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Plant the workspace, and name the environment its builds get.

        The two llvm tools are named before cargo-llvm-cov is started: it
        has rustup add them to the toolchain where one is not (#3539).
        """
        self.tree = tree
        for name, text in FILES.items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_text(text)
        self.log = tree / "llvm-cov.log"
        for name, value in {
            "LLVM_COV": str(store.plant(tree / "bin" / "llvm-cov", LLVM_COV)),
            "LLVM_PROFDATA": shared.tool("true"),
            "STUB_LOG": str(self.log),
        }.items():
            monkeypatch.setenv(name, value)
        with contextlib.chdir(tree):
            self.version("1.0.0")
            self.env = os.environ | coverage_run.rust_env() | INCREMENTAL
        self.target = Path(self.env["CARGO_TARGET_DIR"])
        self.incremental = self.target / "debug" / "incremental"

    def objects(self) -> set[tuple[int, int]]:
        """Identify the object files the incremental data holds.

        rustc links the ones it uses again into the new session, so one it
        used is the same file after a build.

        Returns:
            Each file's inode and the time it was written.

        """
        held = [one.stat() for one in self.incremental.rglob("*.o")]
        return {(one.st_ino, one.st_mtime_ns) for one in held}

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
def built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Built:
    """Plant a workspace for the real cargo to build.

    Returns:
        The workspace, nothing built yet.

    """
    return Built(tmp_path.resolve(), store, monkeypatch)


@pytest.fixture
def _no_rustup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> None:
    """Plant a `rustup` first on PATH that fails when it is started."""
    stubs = tmp_path / "stubs"
    store.toolchain(stubs / "rustup", "#!/usr/bin/env bash\nexit 1\n")
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")


# First of the rows that build one: on a toolchain with no llvm-tools, a
# row before it could have installed them.
@pytest.mark.usefixtures("machine_pins")
@pytest.mark.usefixtures("_no_rustup")
def test_a_run_of_the_workspace_installs_no_component(built: Built) -> None:
    """The toolchain is every worker's, so two installs at once collide (#3539)."""
    built.test()
    assert built.reported()


@pytest.mark.usefixtures("machine_pins")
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


@pytest.mark.usefixtures("machine_pins")
def test_an_integration_test_named_apart_from_its_package_is_rebuilt(
    built: Built,
) -> None:
    """A second build's `it` is the one reported, at the same version too."""
    built.test()
    (first,) = [one for one in built.reported() if one.name.startswith("it-")]
    before = first.stat().st_mtime_ns
    built.clean()
    assert not first.exists()
    built.test()
    (second,) = [one for one in built.reported() if one.name.startswith("it-")]
    assert second.stat().st_mtime_ns > before


@pytest.mark.usefixtures("machine_pins")
def test_the_own_crates_incremental_data_survives_the_clean(built: Built) -> None:
    """Every file of it, and the next build compiles from it."""
    built.test()
    kept, objects = files(built.incremental), built.objects()
    crates = {name.partition("-")[0] for name in kept}
    assert {"my_app", "it", "tool"} <= crates
    built.clean()
    assert files(built.incremental) == kept
    assert "Compiling my-app v1.0.0" in built.test()
    assert built.objects() == objects


@pytest.mark.usefixtures("machine_pins")
def test_the_files_of_a_dependency_survive_the_clean(built: Built) -> None:
    """Though its name opens with the package's: it is not built again."""
    assert "Compiling my-app-dep v1.0.0" in built.test()
    again = built.test()
    assert "Compiling my-app v1.0.0" in again
    assert "Compiling my-app-dep" not in again


@pytest.mark.usefixtures("machine_pins")
def test_the_incremental_data_is_back_when_the_clean_is_refused(built: Built) -> None:
    """Cargo cleans no directory without its tag (#2070)."""
    built.test()
    kept = files(built.incremental)
    (built.target / coverage_owner.TAG).unlink()
    with (
        contextlib.chdir(built.tree),
        pytest.raises(findings.RefusedError, match="did not happen"),
    ):
        coverage_owner.clean(built.target, built.env)
    assert files(built.incremental) == kept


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


def test_a_pid_no_process_can_have_is_not_live(tmp_path: Path) -> None:
    """One past the system's type, in a name nothing here makes (#3662)."""
    named = tmp_path / f"org-coverage-{2**31}"
    named.mkdir()
    assert not coverage_owner.live(str(named))


def test_a_clean_shows_words_that_are_not_utf8(tmp_path: Path) -> None:
    """Cargo's words are one line, a lone carriage return its character (#3679)."""
    with answering(lambda _: Answer(err=b"a\rb \xff\n")) as tools:
        coverage_owner.clean(tmp_path, os.environ)
    assert tools.err == "a\\rb \\xff\n"
