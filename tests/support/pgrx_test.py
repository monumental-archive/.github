"""pgrx_test's helpers, shared by both suites (#2706).

tests/unit/test_pgrx_test.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""

import json
import os
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from belt import (
    coverage_floor,
    findings,
    launcher,
    pgrx_env,
    pgrx_postgres,
    pgrx_test,
)
from tests.support import standins

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest

    from tests.support import shared as support


# The words a planted refusal carries (#2675).
PLANTED = "planted refusal"
LABEL = "test:pgrx"


def floor_text() -> str:
    """Render a floor the derived-state law accepts (#2143).

    Returns:
        The gate's rust leg and both majors, each measured 82.0 and
        floored 80.0, the measurement minus the band, each its own.

    """
    return coverage_floor.render(
        {
            leg: coverage_floor.fresh(Decimal("82.0"))
            for leg in ("rust", "pgrx-pg17", "pgrx-pg18")
        },
        "v1.0.0",
    )


CARGO_STUB = r"""#!/usr/bin/env bash
printf 'cargo %s|cwd=%s|target=%s|profile=%s\n' "$*" "${PWD}" "${CARGO_TARGET_DIR:-}" \
  "${LLVM_PROFILE_FILE:-}" >> "${PLANT_LOG}"
out=""
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
  [[ ${args[i]} != --output-path ]] || out=${args[i + 1]}
done
lcov() {
  printf 'SF:%s/src/lib.rs\nLF:%s\nLH:%s\nend_of_record\n' "${PWD}" "${PLANT_LF:-18}" \
    "${PLANT_LH:-14}" > "${out}"
}
case "$1 $2" in
  "metadata --no-deps")
    [[ -z ${PLANT_METADATA_FAIL:-} ]] || exit 3
    cat "${PLANT_METADATA}"
    ;;
  "fetch --locked") exit "${PLANT_FETCH_STATUS:-0}" ;;
  "llvm-cov show-env")
    [[ -z ${PLANT_SHOW_ENV_FAIL:-} ]] || exit 4
    dir=${PLANT_PROFILE_DIR-${CARGO_TARGET_DIR}}
    [[ -n ${PLANT_NO_PROFILE_EXPORT:-} ]] ||
      printf "export LLVM_PROFILE_FILE='%s'\n" "${dir:+${dir}/}lab-%p-%m.profraw"
    printf "export CARGO_LLVM_COV_TARGET_DIR='%s'\n" "${CARGO_TARGET_DIR}"
    ;;
  "llvm-cov clean") printf '%s' "${PLANT_CLEAN_ERR:-}" >&2 ;;
  "llvm-cov report")
    [[ -z ${PLANT_REPORT_FAIL:-} ]] || exit 5
    lcov
    echo "llvm-cov: the report's own stdout"
    ;;
  "pgrx test")
    printf '%s\n' "${GIT_DIR:-}" "${GIT_INDEX_FILE:-}" > "${PLANT_LOG}.git"
    printf '%s|%s|%s\n' "$3" "${BINDGEN_EXTRA_CLANG_ARGS:-}" "${CFLAGS:-}" \
      >> "${PLANT_LOG}.icu"
    echo "test tests::pg_answers ... ok"
    echo "pgrx: the suite's own stderr" >&2
    if [[ -n ${PLANT_FAIL:-} || ${PLANT_FAIL_AT:-} == "$3" ]]; then
      printf 'not utf-8: \xff\n'
      exit 101
    fi
    if [[ -z ${PLANT_NO_PROFILE:-} && -n ${LLVM_PROFILE_FILE:-} ]]; then
      mkdir -p "$(dirname "${LLVM_PROFILE_FILE}")"
      : > "$(dirname "${LLVM_PROFILE_FILE}")/lab-1-1.profraw"
    fi
    ;;
  *) exit 99 ;;
esac
"""
RUSTUP_STUB = """#!/usr/bin/env bash
[[ -n ${PLANT_NO_LLVM_TOOLS:-} ]] || echo llvm-tools-aarch64-apple-darwin
"""
MISE_STUB = (
    standins.NAMING
    + """\
case "$1 $2" in
  "-E pgrx") [[ $3 == ls ]] && echo "${PLANT_PINS}" ;;
  "ls "*) echo '{}' && exit "${PLANT_MISE_STATUS:-0}" ;;
  "run "*) echo "mise $*" >> "${PLANT_LOG}" && exit "${PLANT_CELLS_STATUS:-0}" ;;
  *) exit 1 ;;
esac
"""
)
MAJORS = [17, 18]


def pins(*versions: str) -> str:
    """Answer as `mise ls --current --json` does where these are pinned.

    Returns:
        The listing, with the fields a pin is read from.

    """
    return json.dumps([
        {"version": version, "requested_version": version, "active": True}
        for version in versions
    ])


FLAGS = ("BINDGEN_EXTRA_CLANG_ARGS", "CFLAGS")


def marked(major: str, env: dict[str, str]) -> dict[str, str]:
    """Stand in for pgrx_env.major_env: mark both flags with the major.

    Returns:
        The flags, the parent's behind this major's mark.

    """
    return {name: f"-Iicu-pg{major} {env.get(name, '')}" for name in FLAGS}


def package(
    name: str, root: Path, *, pgrx: bool, majors: tuple[int, ...] = tuple(MAJORS)
) -> dict[str, object]:
    """Plant one workspace member as `cargo metadata` reports it.

    Returns:
        The package record.

    """
    features: dict[str, list[str]] = {"default": []}
    deps: list[dict[str, str]] = []
    if pgrx:
        features = {
            "default": ["pg18"],
            "pg_test": [],
            **{f"pg{m}": [f"pgrx/pg{m}"] for m in majors},
        }
        deps = [{"name": "pgrx"}]
    return {
        "id": f"path+file://{root}/crates/{name}#{name}@1.0.0",
        "name": name,
        "version": "1.0.0",
        "publish": None,
        "dependencies": deps,
        "features": features,
        "targets": [{"kind": ["lib"], "crate_types": ["lib"]}],
        "manifest_path": f"{root}/crates/{name}/Cargo.toml",
    }


def environ(monkeypatch: pytest.MonkeyPatch, values: dict[str, str]) -> None:
    """Make this process's environment `values` and nothing else."""
    for name in list(os.environ):
        monkeypatch.delenv(name)
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def stand_ins(bins: Path, store: standins.Store, rustc: support.Rustc) -> Path:
    """Plant every command test:pgrx starts in `bins`.

    cargo-pgrx and cargo-llvm-cov are run as cargo runs a plugin,
    `cargo-pgrx pgrx …`, so the one stub answers all three.

    Returns:
        `bins`, the directory to put first on a PATH.

    """
    for name, text in {
        "cargo": CARGO_STUB,
        "cargo-pgrx": CARGO_STUB,
        "cargo-llvm-cov": CARGO_STUB,
        "rustup": RUSTUP_STUB,
        "mise": MISE_STUB,
    }.items():
        store.plant(bins / name, text)
    rustc(bins)
    return bins


class Result:
    """One in-process run: its status, its two streams, the stubs' log."""

    def __init__(self, status: int, out: str, err: str, log: list[str]) -> None:
        """Keep what the run left."""
        self.returncode = status
        self.stdout = out
        self.stderr = err
        self.log = log


class Planted:
    """A planted extension-shaped tree, its stand-ins on PATH and in the belt."""

    # The majors the planted extension declares.
    declares: ClassVar[tuple[int, ...]] = tuple(MAJORS)

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        *,
        env: support.Env,
        bins: Path,
    ) -> None:
        """Plant a tracked workspace with one extension and one plain crate.

        `bins` is the directory `stand_ins` planted.
        """
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.make_env = env
        self.tmp = Path(str(tmp_path)).resolve()
        self.tree = self.tmp / "tree"
        (self.tree / "crates" / "lab-pg").mkdir(parents=True)
        (self.tree / "crates" / "core").mkdir(parents=True)
        self.bins = bins
        self.log = self.tmp / "log"
        self.log.touch()
        # The run the belt's `[env]` names, present, so live (#2062).
        self.run_dir = self.tmp / "coverage-run"
        self.run_dir.mkdir()
        self.metadata = self.tmp / "metadata.json"
        self.packages = [
            package("lab-pg", self.tree, pgrx=True, majors=self.declares),
            package("core", self.tree, pgrx=False),
        ]
        self.write_metadata()
        self.env = env(MISE_TASK_NAME=LABEL, ORG_FINDINGS="") | {
            "PATH": f"{self.bins}{os.pathsep}{os.environ['PATH']}",
            "RUSTUP_TOOLCHAIN": "stable",
            "PLANT_LOG": str(self.log),
            "PLANT_METADATA": str(self.metadata),
            "ORG_COVERAGE_RUN": str(self.run_dir),
        }
        (self.tree / "Cargo.toml").write_text("[workspace]\n")
        self.git("init", "-q")
        self.git("add", "Cargo.toml")
        monkeypatch.chdir(self.tree)
        monkeypatch.setattr(pgrx_env, "check", self.check)
        monkeypatch.setattr(pgrx_env, "major_env", marked)
        monkeypatch.setattr(pgrx_postgres, "resolved", self.resolved)
        self.pins: list[Path] | None = [Path("plan")]
        # What the row's last `measure` returned.
        self.lines: list[str] = []

    def write_metadata(self, **extra: object) -> None:
        """Write what the stub `cargo metadata` prints."""
        document: dict[str, object] = {
            "packages": self.packages,
            "workspace_members": [p["id"] for p in self.packages],
            "workspace_root": str(self.tree),
            "target_directory": str(self.tree / "target"),
            **extra,
        }
        self.metadata.write_text(json.dumps(document))

    def check(self, majors: str, env: object) -> dict[str, str]:
        """Stand in for pgrx_env.check: log the majors it was asked for.

        Returns:
            No SDK correction.

        """
        assert env is not None
        with Path(f"{self.log}.icu").open("a") as out:
            out.write(f"icu-check [{majors}]\n")
        return {}

    def resolved(self, majors: str, listing: bytes) -> list[Path]:
        """Stand in for pgrx_postgres.resolved: the row's pins.

        Returns:
            The planted records.

        Raises:
            findings.RefusedError: the row plants no pin.

        """
        assert (majors, listing) != ("", b"")
        if self.pins is None:
            raise findings.RefusedError(PLANTED)
        return self.pins

    def git(self, *args: str) -> None:
        """Run git in the planted tree, scrubbed of the caller's git state."""
        subprocess.run(["git", *args], cwd=self.tree, env=self.make_env(), check=True)

    def floor(self) -> None:
        """Commit a derived floor of 80.0 to the planted tree."""
        (self.tree / ".coverage-floor").write_text(floor_text())

    def icu(self) -> list[str]:
        """Read what the ICU stand-ins and the stub suite recorded.

        Returns:
            The check's line first, then each suite's flags, sorted: the
            side-by-side runs finish in any order.

        """
        lines = Path(f"{self.log}.icu").read_text().splitlines()
        return lines[:1] + sorted(lines[1:])

    def run_pgrx(self, **env: str) -> Result:
        """Run test:pgrx:major in process, for pg18 unless a row names otherwise.

        Returns:
            The run's status, streams and the stubs' call log.

        """
        cell = {"MISE_TASK_MATRIX": f"{pgrx_postgres.PACKAGE}@18.7.0"}
        return self.ended(lambda: pgrx_test.main(["--cell"]), cell | env)

    def run_every(self, **env: str) -> Result:
        """Run test:pgrx in process, pg17 and pg18 pinned unless a row says.

        Returns:
            The run's status, streams and the stubs' call log.

        """
        pinned = {"PLANT_PINS": pins("17.12.0", "18.7.0")}
        return self.ended(lambda: pgrx_test.main([]), pinned | env)

    def run_measure(self, **env: str) -> Result:
        """Run `measure` in process: every declared major, side by side.

        Returns:
            The run's status, streams and the stubs' call log.

        """

        def measured() -> None:
            self.lines = pgrx_test.measure(self.env | env)

        return self.ended(measured, env)

    def ended(self, call: Callable[[], int | None], env: dict[str, str]) -> Result:
        """End a call as the launcher does, under the row's environment.

        Returns:
            The run's status, streams and the stubs' call log.

        """
        self.log.write_text("")
        environ(self.monkeypatch, self.env | env)
        self.capfd.readouterr()
        status = launcher.ended(call)
        out, err = self.capfd.readouterr()
        return Result(status, out, err, self.log.read_text().splitlines())


def suites(log: list[str]) -> list[str]:
    """Keep only the suite runs from a call log.

    Returns:
        The `cargo pgrx test` lines, in order.

    """
    return [ln for ln in log if ln.startswith("cargo pgrx test")]
