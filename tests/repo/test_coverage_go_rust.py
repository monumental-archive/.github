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
from typing import TYPE_CHECKING, ClassVar

import pytest

from tests.repo import support as repo_support
from tests.support import shared as support
from tests.support import standins
from tests.support.coverage_go_rust import CARGO, RUSTUP
from tests.support.coverage_tasks import floor_of

if TYPE_CHECKING:
    from pathlib import Path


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

MEASURED_START = "mise run belt -- measured"
MEASURED = f"{MEASURED_START} go test -race ./..."


class OneRun:
    """coverage:check under a real mise reads a suite's one run (#1651, #1653)."""

    # What the language's stand-ins answer, where a row says nothing else.
    answers: ClassVar[dict[str, str]]

    def __init__(
        self, *, env: support.Env, store: standins.Store, track: support.Track
    ) -> None:
        """Hold the conftest factories the rows' state uses."""
        self.make_env = env
        self.store = store
        self.track = track

    def planted(self, base: Path, files: dict[str, str], *, command: str) -> Path:
        """Plant a tree of `files` whose test task, a file, counts its runs (#2189).

        Returns:
            The tree, tracked.

        """
        stubs = base / "stubs"
        self.store.plant(stubs / "mise", standins.over(support.tool("mise")))
        repo_support.plant_ps(self.store, stubs)
        tree = base / "tree"
        self.store.plant(
            tree / "mise-tasks" / "test",
            "#!/usr/bin/env bash\nset -euo pipefail\n"
            f"echo ran >> ../counter\n{command}\n",
        )
        for name, text in files.items():
            (tree / name).write_text(text)
        self.track(tree)
        return tree

    def check(self, tree: Path, **given: str) -> subprocess.CompletedProcess[str]:
        """Run `mise run coverage:check` in the tree.

        Returns:
            The finished run.

        """
        base = tree.parent
        (base / "tmp").mkdir()
        env = repo_support.mise_env(
            base,
            env=self.make_env,
            **{"TMPDIR": str(base / "tmp"), "STUB_DIR": str(base)}
            | self.answers
            | given,
        )
        env["PATH"] = f"{base / 'stubs'}{os.pathsep}{env['PATH']}"
        return subprocess.run(
            ["mise", "run", "coverage:check"],
            cwd=tree,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=600,
        )


class GoOneRun(OneRun):
    """A Go suite's one run (#1651)."""

    answers: ClassVar[dict[str, str]] = {"STUB_GO": "91.0"}

    def plant(self, base: Path, *, command: str) -> Path:
        """Plant a Go-shaped tree whose test task sets GOFLAGS and counts runs.

        Returns:
            The tree.

        """
        self.store.toolchain(base / "stubs" / "go", GO_EXEC)
        self.store.plant(base / "pkg.test", PKG_TEST)
        files = {
            "go.mod": "module example.com/x\n",
            ".coverage-floor": floor_of("go"),
            "mise.toml": repo_support.delivered(
                '[tasks.test]\nenv = { GOFLAGS = "-trimpath" }\n'
                'file = "mise-tasks/test"\n'
            ),
        }
        return self.planted(base, files, command=command)


@pytest.fixture
def go_one_run(
    env: support.Env, store: standins.Store, track: support.Track
) -> GoOneRun:
    """Give each row its own GoOneRun.

    Returns:
        The row's GoOneRun.

    """
    return GoOneRun(env=env, store=store, track=track)


def test_the_task_runs_once_measured_with_its_own_goflags(
    go_one_run: GoOneRun, tmp_path: Path
) -> None:
    """Counter 1, the go figure held, the task's GOFLAGS kept and extended."""
    tree = go_one_run.plant(tmp_path, command=MEASURED)
    done = go_one_run.check(tree)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert (tmp_path / "counter").read_text() == "ran\n"
    assert "coverage:check: go leg holds its floor 80.0 (91.0%)" in out
    goflags = (tmp_path / "goflags.log").read_text()
    assert goflags.startswith(
        "-trimpath -cover -coverpkg=./... -covermode=atomic \"-exec='"
    ), goflags
    assert goflags.endswith(f"' -I '{repo_support.CANON}' go-test-exec\"\n")
    counters = list((tmp_path / "tmp").glob("org-coverage-*/go/covcounters.*"))
    assert len(counters) == 1, out


def test_two_go_test_runs_in_one_command_both_land(
    go_one_run: GoOneRun, tmp_path: Path
) -> None:
    """Each `go test` writes counters of its own: nothing is overwritten."""
    command = f"{MEASURED_START} bash -c 'go test ./a/... && go test ./b/...'"
    tree = go_one_run.plant(tmp_path, command=command)
    done = go_one_run.check(tree)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    counters = list((tmp_path / "tmp").glob("org-coverage-*/go/covcounters.*"))
    assert len(counters) == 2, out  # one per test binary


def test_a_failing_suite_holds_no_figure_though_counters_exist(
    go_one_run: GoOneRun, tmp_path: Path
) -> None:
    """The suite's status gates the figure: `test` red, nothing read."""
    tree = go_one_run.plant(tmp_path, command=MEASURED)
    done = go_one_run.check(tree, STUB_GO_FAIL="1")
    out = done.stdout + done.stderr
    assert done.returncode != 0, out
    assert "go leg holds" not in out
    assert "[test] ERROR task failed" in out
    counters = list((tmp_path / "tmp").glob("org-coverage-*/go/covcounters.*"))
    assert len(counters) == 1, out


def test_the_tasks_own_coverprofile_is_refused_by_name(
    go_one_run: GoOneRun, tmp_path: Path
) -> None:
    """A -coverprofile of its own on `go test`: refused before it runs."""
    command = MEASURED + " -coverprofile=own.out"
    tree = go_one_run.plant(tmp_path, command=command)
    done = go_one_run.check(tree)
    out = done.stdout + done.stderr
    assert done.returncode != 0, out
    assert (
        "test: -coverprofile=own.out on its go test, which would"
        " measure Go a second way"
    ) in out
    assert not (tmp_path / "goflags.log").exists()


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
# The repository's own config, naming the test task's file.
RUST_TASK = """\
[tasks.test]
file = "mise-tasks/test"
"""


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


class RustOneRun(OneRun):
    """A Rust suite's one run (#1653)."""

    answers: ClassVar[dict[str, str]] = {
        "RUSTUP_TOOLCHAIN": "stable",
        "STUB_FILES": "crates/core/src/lib.rs:20:18",
    }

    def __init__(
        self,
        *,
        env: support.Env,
        rustc: support.Rustc,
        store: standins.Store,
        track: support.Track,
    ) -> None:
        """Hold the planter of the stand-in compiler beside the others."""
        super().__init__(env=env, store=store, track=track)
        self.plant_rustc = rustc

    def plant(self, base: Path, *, command: str) -> Path:
        """Plant a Rust-shaped tree whose test task counts its runs.

        Returns:
            The tree.

        """
        self.store.toolchain(base / "stubs" / "cargo", CARGO)
        self.store.toolchain(base / "stubs" / "rustup", RUSTUP)
        self.plant_rustc(base / "stubs")
        files = {
            "Cargo.toml": "[workspace]\n",
            ".coverage-floor": floor_of("rust"),
            "mise.toml": repo_support.delivered(RUST_TASK),
        }
        return self.planted(base, files, command=command)


@pytest.fixture
def rust_one_run(
    env: support.Env,
    rustc: support.Rustc,
    store: standins.Store,
    track: support.Track,
) -> RustOneRun:
    """Give each row its own RustOneRun.

    Returns:
        The row's RustOneRun.

    """
    return RustOneRun(env=env, rustc=rustc, store=store, track=track)


def calls(base: Path) -> list[str]:
    """Read the stand-in cargo's log.

    Returns:
        Each call's arguments, in order.

    """
    log = base / "cargo.log"
    return log.read_text().splitlines() if log.exists() else []


def test_the_task_runs_once_and_the_leg_only_reports(
    rust_one_run: RustOneRun, tmp_path: Path
) -> None:
    """Counter 1, one nextest run, the leg's `report`, and no build."""
    tree = rust_one_run.plant(tmp_path, command=RUST_ONE_RUN_MEASURED)
    done = rust_one_run.check(tree)
    out = done.stdout + done.stderr
    assert done.returncode == 0, out
    assert (tmp_path / "counter").read_text() == "ran\n"
    assert "coverage:check: rust leg holds its floor 80.0 (90%)" in out
    made = calls(tmp_path)
    suites = [c for c in made if c.startswith("nextest")]
    assert suites == ["nextest run --workspace --all-features"]
    (report,) = [c for c in made if c.startswith("llvm-cov report")]
    assert re.search(
        r"^llvm-cov report --remap-path-prefix --lcov --output-path /\S+/lcov\.info$",
        report,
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
    rust_one_run: RustOneRun, command: str, tmp_path: Path
) -> None:
    """No profile from this run: refused by name, no figure."""
    tree = rust_one_run.plant(tmp_path, command=command)
    done = rust_one_run.check(tree)
    out = done.stdout + done.stderr
    assert done.returncode != 0, out
    assert (
        "coverage:check: the test task ran no measured Rust — its test"
        " command runs\n  `cargo nextest run` through"
        " mise run belt --"
        " measured (#1653), or"
        " no suite ran under mise\n"
    ) in done.stderr
    assert "rust leg holds" not in out
    reports = [c for c in calls(tmp_path) if "report" in c]
    assert reports == []


def test_a_failed_test_leaves_coverage_check_not_run(
    rust_one_run: RustOneRun, tmp_path: Path
) -> None:
    """The suite's status gates the figure: `test` red, no report read."""
    tree = rust_one_run.plant(tmp_path, command=RUST_ONE_RUN_MEASURED)
    done = rust_one_run.check(tree, STUB_CARGO_FAIL="1")
    out = done.stdout + done.stderr
    assert done.returncode != 0, out
    assert "[test] ERROR task failed" in out
    assert "rust leg holds" not in out
    reports = [c for c in calls(tmp_path) if "report" in c]
    assert reports == []


def test_a_pgrx_crate_the_command_built_is_absent_from_the_figure(
    rust_one_run: RustOneRun, tmp_path: Path
) -> None:
    """The extension's file leaves the report by path; the figure is core's."""
    tree = rust_one_run.plant(tmp_path, command=RUST_ONE_RUN_MEASURED)
    metadata = tmp_path / "metadata.json"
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
    (report,) = [c for c in calls(tmp_path) if "llvm-cov report" in c]
    assert re.search(
        r"^llvm-cov report --remap-path-prefix"
        r" --ignore-filename-regex \^crates/ext/ --lcov ",
        report,
    )


def test_coverage_exclude_set_is_red_by_name(
    rust_one_run: RustOneRun, tmp_path: Path
) -> None:
    """The removed variable, set: refused with its remedy, no figure."""
    tree = rust_one_run.plant(tmp_path, command=RUST_ONE_RUN_MEASURED)
    done = rust_one_run.check(tree, COVERAGE_EXCLUDE="lab-wasm")
    out = done.stdout + done.stderr
    assert done.returncode != 0, out
    assert COVERAGE_EXCLUDE_REFUSAL.format(named="lab-wasm") in done.stderr
    assert "rust leg holds" not in out
