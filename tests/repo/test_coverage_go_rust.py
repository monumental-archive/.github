"""coverage:check's Go and Rust legs, run under a real mise (#1651, #1653).

Each row plants a Go- or Rust-shaped tree whose test task counts its
runs, stand-ins for the toolchain first on PATH, and runs `mise run
coverage:check` with the belt's config global: the suite runs once,
measured, and the leg only reports. The stand-in cargo and rustup are
tests/unit/test_coverage_go_rust.py's, and the floor
tests/unit/test_coverage_tasks.py's.
"""

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt.tree import MISE as BELT
from tests.repo import support as repo_support
from tests.support.coverage_go_rust import CARGO, RUSTUP
from tests.support.coverage_tasks import floor_of

if TYPE_CHECKING:
    from tests.support import shared as support

GO_EXEC = """\
#!/usr/bin/env bash
out=""
for arg in "$@"; do
  case "${arg}" in -o=*) out=${arg#*=} ;; *) ;; esac
done
case "$1 ${2:-}" in
  "test "*)
    echo "${GOFLAGS:-}" >> "${STUB_DIR}/goflags.log"
    # GOFLAGS and -exec each take one level of quoting, as go splits them.
    eval "flags=(${GOFLAGS:-})"
    program=()
    for flag in "${flags[@]}"; do
      case "${flag}" in -exec=*) eval "program=(${flag#*=})" ;; *) ;; esac
    done
    "${program[@]}" "${STUB_DIR}/pkg.test" -test.paniconexit0 \\
      "-test.gocoverdir=${STUB_DIR}/go-build" -test.timeout=10m0s
    [[ -z ${STUB_GO_FAIL:-} ]] || exit 1
    ;;
  "tool covdata") echo "mode: atomic" > "${out}" ;;
  "tool cover") printf 'total:\\t(statements)\\t%s%%\\n' "${STUB_GO}" ;;
  *) exit 1 ;;
esac
"""
# A test binary: its counters land in the last -test.gocoverdir it is
# given, as Go's flag package takes the last.
PKG_TEST = """\
#!/usr/bin/env bash
dir=""
for arg in "$@"; do
  case "${arg}" in -test.gocoverdir=*) dir=${arg#*=} ;; *) ;; esac
done
mkdir -p "${dir}"
: > "${dir}/covcounters.stub.$$"
: > "${dir}/covmeta.stub"
"""

MEASURED_START = '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}" measured'
MEASURED = f"{MEASURED_START} go test -race ./..."


class GoOneRun:
    """coverage:check under a real mise reads the Go suite's one run (#1651)."""

    def __init__(self, *, env: support.Env) -> None:
        """Hold the conftest factories the rows' state uses."""
        self.make_env = env

    def plant(self, base: Path, *, command: str) -> Path:
        """Plant a Go-shaped tree whose test task sets GOFLAGS and counts runs.

        Returns:
            The tree.

        """
        tree = base / "tree"
        tree.mkdir()
        stubs = base / "stubs"
        stubs.mkdir()
        for path, text in ((stubs / "go", GO_EXEC), (base / "pkg.test", PKG_TEST)):
            path.write_text(text)
            path.chmod(0o755)
        (tree / "go.mod").write_text("module example.com/x\n")
        (tree / ".coverage-floor").write_text(floor_of("go"))
        (tree / "mise.toml").write_text(
            '[tasks.test]\nenv = { GOFLAGS = "-trimpath" }\nfile = "mise-tasks/test"\n'
        )
        plant_test_task(tree, command)
        env = self.make_env()
        for argv in (["git", "init", "-q"], ["git", "add", "-A"]):
            subprocess.run(argv, cwd=tree, env=env, check=True)
        self.stubs = stubs
        return tree

    def check(self, tree: Path, **given: str) -> subprocess.CompletedProcess[str]:
        """Run `mise run coverage:check` in the tree, the belt global.

        Returns:
            The finished run.

        """
        base = tree.parent
        config = base / "config"
        config.mkdir()
        (base / "tmp").mkdir()
        env = self.make_env(
            MISE_CONFIG_DIR=str(config),
            XDG_CONFIG_HOME=str(config),
            MISE_GLOBAL_CONFIG_FILE=str(BELT / "config.toml"),
            MISE_TRUSTED_CONFIG_PATHS=f"{base}:{BELT.parent}",
            MISE_OFFLINE="1",
            MISE_YES="1",
            MISE_AUTO_INSTALL="0",
            MISE_TASK_RUN_AUTO_INSTALL="0",
            TMPDIR=str(base / "tmp"),
            STUB_DIR=str(base),
            STUB_GO="91.0",
            **given,
        )
        env["PATH"] = f"{self.stubs}{os.pathsep}{env['PATH']}"
        return subprocess.run(
            ["mise", "run", "coverage:check"],
            cwd=tree,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=600,
        )


@pytest.fixture
def go_one_run(env: support.Env) -> GoOneRun:
    """Give each row its own GoOneRun.

    Returns:
        The row's GoOneRun.

    """
    return GoOneRun(env=env)


def test_the_task_runs_once_measured_with_its_own_goflags(go_one_run: GoOneRun) -> None:
    """Counter 1, the go figure held, the task's GOFLAGS kept and extended."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = go_one_run.plant(Path(tmp), command=MEASURED)
        done = go_one_run.check(tree)
        out = done.stdout + done.stderr
        assert done.returncode == 0, out
        assert (Path(tmp) / "counter").read_text() == "ran\n"
        assert "coverage:check: go leg holds its floor 80.0 (91.0%)" in out
        goflags = (Path(tmp) / "goflags.log").read_text()
        assert goflags.startswith(
            "-trimpath -cover -coverpkg=./... -covermode=atomic \"-exec='"
        ), goflags
        assert goflags.endswith(f"' -I '{repo_support.CANON}' go-test-exec\"\n")
        counters = list((Path(tmp) / "tmp").glob("org-coverage-*/go/covcounters.*"))
        assert len(counters) == 1, out


def test_two_go_test_runs_in_one_command_both_land(go_one_run: GoOneRun) -> None:
    """Each `go test` writes counters of its own: nothing is overwritten."""
    with tempfile.TemporaryDirectory() as tmp:
        command = f"{MEASURED_START} bash -c 'go test ./a/... && go test ./b/...'"
        tree = go_one_run.plant(Path(tmp), command=command)
        done = go_one_run.check(tree)
        out = done.stdout + done.stderr
        assert done.returncode == 0, out
        counters = list((Path(tmp) / "tmp").glob("org-coverage-*/go/covcounters.*"))
        assert len(counters) == 2, out  # one per test binary


def test_a_failing_suite_holds_no_figure_though_counters_exist(
    go_one_run: GoOneRun,
) -> None:
    """The suite's status gates the figure: `test` red, nothing read."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = go_one_run.plant(Path(tmp), command=MEASURED)
        done = go_one_run.check(tree, STUB_GO_FAIL="1")
        out = done.stdout + done.stderr
        assert done.returncode != 0, out
        assert "go leg holds" not in out
        assert "[test] ERROR task failed" in out
        counters = list((Path(tmp) / "tmp").glob("org-coverage-*/go/covcounters.*"))
        assert len(counters) == 1, out


def test_the_tasks_own_coverprofile_is_refused_by_name(go_one_run: GoOneRun) -> None:
    """A -coverprofile of its own on `go test`: refused before it runs."""
    with tempfile.TemporaryDirectory() as tmp:
        command = MEASURED + " -coverprofile=own.out"
        tree = go_one_run.plant(Path(tmp), command=command)
        done = go_one_run.check(tree)
        out = done.stdout + done.stderr
        assert done.returncode != 0, out
        assert (
            "test: -coverprofile=own.out on its go test, which would"
            " measure Go a second way"
        ) in out
        assert not (Path(tmp) / "goflags.log").exists()


# A workspace with a pgrx extension, as `cargo metadata` reports it: a
# plain member and `ext`, which depends on pgrx and declares a major.
PGRX_METADATA = {
    "packages": [
        {
            "id": f"path+file://<root>/crates/{name}#{name}@1.0.0",
            "name": name,
            "version": "1.0.0",
            "publish": None,
            "dependencies": [{"name": "pgrx"}] if pgrx else [],
            "features": {"default": [], "pg18": ["pgrx/pg18"]} if pgrx else {},
            "targets": [{"kind": ["lib"], "crate_types": ["lib"]}],
            "manifest_path": f"<root>/crates/{name}/Cargo.toml",
        }
        for name, pgrx in (("core", False), ("ext", True))
    ],
    "workspace_members": [
        f"path+file://<root>/crates/{name}#{name}@1.0.0" for name in ("core", "ext")
    ],
}
# The repository's test task, as the rows plant it (#2189): a file task
# that counts its runs.
RUST_TASK = """\
[tasks.test]
file = "mise-tasks/test"
"""


def plant_test_task(tree: Path, command: str) -> None:
    """Write a planted repository's test task file, which counts its runs."""
    path = tree / "mise-tasks" / "test"
    path.parent.mkdir(parents=True)
    path.write_text(
        f"#!/usr/bin/env bash\nset -euo pipefail\necho ran >> ../counter\n{command}\n"
    )
    path.chmod(0o755)


RUST_ONE_RUN_MEASURED = f"{MEASURED_START} cargo nextest run --workspace --all-features"

# The rust surface's refusal of the removed COVERAGE_EXCLUDE (#1653).
COVERAGE_EXCLUDE_REFUSAL = (
    "coverage:check: COVERAGE_EXCLUDE is set ({named}) — it is removed (#1653):\n"
    "  the rust leg measures what the test task's own command builds, so the"
    " command\n"
    "  says what it leaves out (cargo nextest run --workspace --exclude <member>);"
    " delete\n"
    "  the variable from mise.toml's [env] (a pgrx extension needs no line:"
    " test:pgrx\n"
    "  measures it)\n"
)


class RustOneRun:
    """coverage:check under a real mise reads the Rust suite's one run (#1653)."""

    def __init__(self, *, env: support.Env, rustc: support.Rustc) -> None:
        """Hold the conftest factories the rows' state uses."""
        self.make_env = env
        self.plant_rustc = rustc

    def plant(self, base: Path, *, command: str) -> Path:
        """Plant a Rust-shaped tree whose test task counts its runs.

        Returns:
            The tree.

        """
        tree = base / "tree"
        tree.mkdir()
        stubs = base / "stubs"
        stubs.mkdir()
        for name, text in (
            ("cargo", CARGO),
            ("rustup", RUSTUP),
        ):
            (stubs / name).write_text(text)
            (stubs / name).chmod(0o755)
        self.plant_rustc(stubs)
        (tree / "Cargo.toml").write_text("[workspace]\n")
        (tree / ".coverage-floor").write_text(floor_of("rust"))
        (tree / "mise.toml").write_text(RUST_TASK)
        plant_test_task(tree, command)
        env = self.make_env()
        for argv in (["git", "init", "-q"], ["git", "add", "-A"]):
            subprocess.run(argv, cwd=tree, env=env, check=True)
        self.stubs = stubs
        return tree

    def check(self, tree: Path, **given: str) -> subprocess.CompletedProcess[str]:
        """Run `mise run coverage:check` in the tree, the belt global.

        Returns:
            The finished run.

        """
        base = tree.parent
        config = base / "config"
        config.mkdir()
        (base / "tmp").mkdir()
        env = self.make_env(
            MISE_CONFIG_DIR=str(config),
            XDG_CONFIG_HOME=str(config),
            MISE_GLOBAL_CONFIG_FILE=str(BELT / "config.toml"),
            MISE_TRUSTED_CONFIG_PATHS=f"{base}:{BELT.parent}",
            MISE_OFFLINE="1",
            MISE_YES="1",
            MISE_AUTO_INSTALL="0",
            MISE_TASK_RUN_AUTO_INSTALL="0",
            TMPDIR=str(base / "tmp"),
            STUB_DIR=str(base),
            RUSTUP_TOOLCHAIN="stable",
            **({"STUB_FILES": "crates/core/src/lib.rs:20:18"} | given),
        )
        env["PATH"] = f"{self.stubs}{os.pathsep}{env['PATH']}"
        return subprocess.run(
            ["mise", "run", "coverage:check"],
            cwd=tree,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=600,
        )


@pytest.fixture
def rust_one_run(env: support.Env, rustc: support.Rustc) -> RustOneRun:
    """Give each row its own RustOneRun.

    Returns:
        The row's RustOneRun.

    """
    return RustOneRun(env=env, rustc=rustc)


def calls(base: Path) -> list[str]:
    """Read the stand-in cargo's log.

    Returns:
        Each call's arguments, in order.

    """
    log = base / "cargo.log"
    return log.read_text().splitlines() if log.exists() else []


def test_the_task_runs_once_and_the_leg_only_reports(rust_one_run: RustOneRun) -> None:
    """Counter 1, one nextest run, the leg's `report`, and no build."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = rust_one_run.plant(Path(tmp), command=RUST_ONE_RUN_MEASURED)
        done = rust_one_run.check(tree)
        out = done.stdout + done.stderr
        assert done.returncode == 0, out
        assert (Path(tmp) / "counter").read_text() == "ran\n"
        assert "coverage:check: rust leg holds its floor 80.0 (90%)" in out
        made = calls(Path(tmp))
        suites = [c for c in made if c.startswith("nextest")]
        assert suites == ["nextest run --workspace --all-features"]
        (report,) = [c for c in made if c.startswith("llvm-cov report")]
        assert re.search(
            r"^llvm-cov report --lcov --output-path /\S+/lcov\.info$", report
        )
        # Every llvm-cov call is the environment, the clean or the
        # report: none builds or runs a suite of the leg's own.
        builds = [
            c
            for c in made
            if c.startswith("llvm-cov")
            and c.split()[1] not in {"show-env", "clean", "report"}
        ]
        assert builds == []


@pytest.mark.parametrize(
    "command",
    ["cargo nextest run --workspace", f"{MEASURED_START} cargo test --workspace"],
    ids=["outside measured", "no nextest run"],
)
def test_a_test_command_that_measures_no_rust_is_red_naming_the_remedy(
    rust_one_run: RustOneRun, command: str
) -> None:
    """No profile from this run: refused by name, no figure."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = rust_one_run.plant(Path(tmp), command=command)
        done = rust_one_run.check(tree)
        out = done.stdout + done.stderr
        assert done.returncode != 0, out
        assert (
            "coverage:check: the test task ran no measured Rust — its test"
            " command runs\n  `cargo nextest run` through"
            ' "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}"'
            " measured (#1653), or"
            " no suite ran under mise\n"
        ) in done.stderr
        assert "rust leg holds" not in out
        reports = [c for c in calls(Path(tmp)) if "report" in c]
        assert reports == []


def test_a_failed_test_leaves_coverage_check_not_run(rust_one_run: RustOneRun) -> None:
    """The suite's status gates the figure: `test` red, no report read."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = rust_one_run.plant(Path(tmp), command=RUST_ONE_RUN_MEASURED)
        done = rust_one_run.check(tree, STUB_CARGO_FAIL="1")
        out = done.stdout + done.stderr
        assert done.returncode != 0, out
        assert "[test] ERROR task failed" in out
        assert "rust leg holds" not in out
        reports = [c for c in calls(Path(tmp)) if "report" in c]
        assert reports == []


def test_a_pgrx_crate_the_command_built_is_absent_from_the_figure(
    rust_one_run: RustOneRun,
) -> None:
    """The extension's file leaves the report by path; the figure is core's."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = rust_one_run.plant(Path(tmp), command=RUST_ONE_RUN_MEASURED)
        metadata = Path(tmp) / "metadata.json"
        metadata.write_text(json.dumps(PGRX_METADATA))
        done = rust_one_run.check(
            tree,
            STUB_METADATA=str(metadata),
            STUB_FILES="crates/core/src/lib.rs:20:18 crates/ext/src/lib.rs:80:0",
        )
        out = done.stdout + done.stderr
        assert done.returncode == 0, out
        # 18 of 20: the extension's 80 unhit lines are not counted.
        assert "coverage:check: rust leg holds its floor 80.0 (90%)" in out
        assert "coverage:check: pgrx-pg18: measured and held by test:pgrx" in out
        (report,) = [c for c in calls(Path(tmp)) if "llvm-cov report" in c]
        assert re.search(
            r"^llvm-cov report --ignore-filename-regex \^/\S+/crates/ext/ --lcov ",
            report,
        )


def test_coverage_exclude_set_is_red_by_name(rust_one_run: RustOneRun) -> None:
    """The removed variable, set: refused with its remedy, no figure."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = rust_one_run.plant(Path(tmp), command=RUST_ONE_RUN_MEASURED)
        done = rust_one_run.check(tree, COVERAGE_EXCLUDE="lab-wasm")
        out = done.stdout + done.stderr
        assert done.returncode != 0, out
        assert COVERAGE_EXCLUDE_REFUSAL.format(named="lab-wasm") in done.stderr
        assert "rust leg holds" not in out
