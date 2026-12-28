"""measured's helpers, shared by both suites (#2706).

tests/unit/test_measured.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""

from __future__ import annotations

import os
import subprocess
from typing import TYPE_CHECKING, NoReturn

import pytest

from belt import (
    findings,
    launcher,
    measured,
    pytest_env,
)
from tests.support.shared import stand_in_digest

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins


# A status the command exits with, for measured to pass back.
CHILD_STATUS = 7
TASK = "test"
# The environment's interpreter the stand-in answers.
VENV = "/venv/bin/python"


class ExecdError(Exception):
    """The command `measured` would have become, and its environment."""

    def __init__(self, path: str, args: list[str], env: Mapping[str, str]) -> None:
        """Hold what exec was handed."""
        super().__init__(args)
        self.path = path
        self.argv = list(args)
        self.env = dict(env)


def recorded(path: str, args: list[str], env: Mapping[str, str]) -> NoReturn:
    """Stand in for `os.execvpe`: raise what it was handed.

    Raises:
        ExecdError: always.

    """
    raise ExecdError(path, args, env)


class Measured:
    """One planted tree per row, `measured` called in it."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Hold the row's scratch; exec is recorded, not done."""
        self.tmp = tmp_path
        self.monkeypatch = monkeypatch
        self.tree = tmp_path / "tree"
        self.run_dir = tmp_path / "run"
        self.checked: list[str] = []
        monkeypatch.setattr(os, "execvpe", recorded)

    def plant(
        self, tracked: Mapping[str, str] | None = None, *, floor: bool = True
    ) -> Path:
        """Make the git tree, with or without a `.coverage-floor`, and go in.

        `tracked` names the files git tracks, and their text: `measured`
        asks git (#2013).

        Returns:
            The tree, resolved as git names it.

        """
        self.tree.mkdir()
        subprocess.run(["git", "init", "-q", str(self.tree)], check=True)
        if floor:
            (self.tree / ".coverage-floor").write_text("python 50.0\n")
        for name, text in (tracked or {}).items():
            (self.tree / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / name).write_text(text)
        if tracked:
            subprocess.run(["git", "add", *tracked], cwd=self.tree, check=True)
        self.monkeypatch.chdir(self.tree)
        return self.tree.resolve()

    def in_run(self, run: Path | None = None) -> None:
        """Name the run's directory, as the belt's `[env]` does."""
        self.monkeypatch.setenv("ORG_COVERAGE_RUN", str(run or self.run_dir))

    def venv(self, refusal: str | None = None) -> None:
        """Stand in for the environment: its interpreter, or its refusal."""

        def python(*, subject: str = "") -> str:
            self.checked.append(subject)
            if refusal is None:
                return VENV
            raise findings.RefusedError(refusal)

        self.monkeypatch.setattr(pytest_env, "python", python)


def reached(argv: list[str]) -> ExecdError:
    """Call `measured`, which must reach exec.

    Returns:
        What exec was handed.

    """
    with pytest.raises(ExecdError) as caught:
        measured.main(argv)
    return caught.value


# A stand-in cargo, enough to follow the Rust mechanism (#1653): it logs
# each call with the CARGO_TARGET_DIR it was started with, answers `cargo
# metadata` with the planted tree's target directory, and `llvm-cov
# show-env` as cargo-llvm-cov 0.9.1 does: the profile path is under the
# CARGO_TARGET_DIR it is given, or under `target/` without one (probed on
# release-lab). STUB_NO_TARGET answers a metadata with an empty target
# directory; STUB_LISTING is what `nextest list` prints; STUB_CLEAN_SECONDS
# makes `llvm-cov clean` take that long and log its end;
# STUB_REFUSE_UNTAGGED makes it refuse a directory with no CACHEDIR.TAG,
# and STUB_REFUSE_CLEAN any directory.
CARGO = """#!/usr/bin/env bash
echo "$* | CARGO_TARGET_DIR=${CARGO_TARGET_DIR:-}" >> "${STUB_LOG}"
case "$1 ${2:-}" in
  "metadata --no-deps")
    if [[ -n ${STUB_NO_TARGET:-} ]]; then
      echo '{"packages": [], "target_directory": ""}'
    else
      printf '{"target_directory": "%s/target"}\\n' "${PWD}"
    fi
    ;;
  "llvm-cov show-env")
    dir=${CARGO_TARGET_DIR:-${PWD}/target}
    echo "export LLVM_PROFILE_FILE='${dir}/tree-%p-%8m.profraw'"
    echo "export RUSTC_WRAPPER=/stub/cargo-llvm-cov"
    echo "export CARGO_LLVM_COV_TARGET_DIR=${dir}"
    ;;
  "nextest list") printf '%s\n' "${STUB_LISTING:-}" ;;
  "llvm-cov clean")
    # cargo refuses an untagged directory; cargo-llvm-cov says so as a
    # warning and exits 0 (#2070).
    if [[ -n ${STUB_REFUSE_CLEAN:-} ||
      (-n ${STUB_REFUSE_UNTAGGED:-} && ! -f ${CARGO_TARGET_DIR}/CACHEDIR.TAG) ]]; then
      echo "warning: process didn't exit successfully:" \\
        "\\`cargo clean\\` (exit status: 101)" >&2
    fi
    if [[ -n ${STUB_CLEAN_SECONDS:-} ]]; then
      sleep "${STUB_CLEAN_SECONDS}"
      echo "clean ended" >> "${STUB_LOG}"
    fi
    ;;
  *) ;;
esac
"""


class Rust:
    """A floored Rust tree beside a stand-in cargo and rustc (#1653)."""

    def __init__(
        self, row: Measured, rustc: support.Rustc, store: standins.Store
    ) -> None:
        """Plant the tree and the stubs, the stubs first on PATH."""
        self.row = row
        self.tree = row.plant({"Cargo.toml": "[workspace]\n"})
        stubs = row.tmp / "stubs"
        store.plant(stubs / "cargo", CARGO)
        rustc(stubs)
        self.log = row.tmp / "cargo.log"
        self.target = (
            self.tree / "target" / f"llvm-cov-target-{stand_in_digest()}" / "target"
        )
        row.monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")
        row.monkeypatch.setenv("STUB_LOG", str(self.log))
        row.monkeypatch.setenv("RUSTUP_TOOLCHAIN", "stable")

    def calls(self) -> list[str]:
        """Read cargo's log of calls.

        Returns:
            One line per call, empty when cargo was never called.

        """
        return self.log.read_text().splitlines() if self.log.exists() else []

    def call(self, argv: list[str], run: str = "run") -> ExecdError:
        """Call `measured` in the run named `run`.

        Returns:
            What exec was handed.

        """
        self.row.in_run(self.row.tmp / run)
        return reached(argv)

    def refused(self, argv: list[str], run: str = "run") -> int:
        """Call `measured` in the run named `run`, expecting no exec.

        Returns:
            Its status.

        """
        self.row.in_run(self.row.tmp / run)
        return launcher.ended(lambda: measured.main(argv))
