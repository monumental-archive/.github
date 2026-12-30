"""Claim a coverage build directory for one measurement run (#2062).

A coverage build directory belongs to the checkout; a measurement run
belongs to a process. Two `mise run`s measuring at once in one checkout
get separate run directories (`org-coverage-<pid>`, coverage_run.py)
but the same `CARGO_TARGET_DIR` (coverage_run.py; each pgrx
major's in pgrx_test.py). Each run's first call cleans that directory,
so without an owner one run deletes what the other is measuring and
both read a figure from a directory neither owns.

`claim(target, run)` holds `<target>/.org-coverage-owner.lock`
(belt/locked.py) and reads `<target>/.org-coverage-owner`. Absent, naming
this run, or naming a run that is not live: it writes this run's
directory into the file. Naming another live run: it refuses, naming that
run, and writes nothing. The caller claims before it cleans, so the
refusal ends the call before anything is cleaned or built.

Liveness is the sweep's rule (coverage_run.py), here in one place: a
run directory named `org-coverage-<pid>` is live while it exists and
that pid is a running process; any other name (the gate's
`ORG_COVERAGE_RUN`, one run per job machine) is live while it
exists. A claim restored inside a cached `target` therefore names this
job's own directory or an absent one: never a refusal in CI.

There is no release step. A claim lapses when its run ends, because
liveness is read at the next claim; nothing has to run "finally",
which mise cannot do. Nor does any process hold the lock for the run:
a run spans processes (`test`, then `coverage:check`), and the lock
covers only the read and the write of one claim.

A claim also leaves cargo's `CACHEDIR.TAG` in the directory (#2070).
Cargo writes the tag only into a build directory it creates itself,
and `cargo clean` refuses one without it; the claim makes the
directory before cargo first builds there, so without the tag every
later clean of it was refused. A restored cache that holds such an
untagged directory is tagged at its next claim.

`clean(target, env)` runs `cargo llvm-cov clean --workspace` in the
claimed directory, as `CARGO_TARGET_DIR`, and refuses when the clean did
not happen. cargo-llvm-cov reports a `cargo clean` that failed only as a
warning and exits 0, so the stale workspace executables the clean exists
to remove (#2061) stayed and joined the figure with zero hits: edtf's
release measured 72% on a suite that holds its 90% floor.

The clean removes the workspace's incremental data too, which no report
reads and which makes rebuilding its crates a matter of seconds (#3477),
and cargo-llvm-cov 0.9.4 has no flag that keeps it. So `clean` sets each
profile directory's `incremental` aside for the length of the clean, as
`incremental.kept`, and puts it back whether the clean passed or not. A
run killed in between leaves an `incremental.kept`, and the next clean
removes it.

Imported, never run; stdlib only.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings, locked, pinned, workflow_command

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping

OWNER = ".org-coverage-owner"
LOCK = ".org-coverage-owner.lock"
# The name coverage_run.py gives a run of its own `mise run`.
PID_NAMED = re.compile(r"org-coverage-([0-9]+)")
# The tag cargo writes into a build directory it creates, byte for byte
# (cargo 1.97); `cargo clean` reads the signature line.
TAG = "CACHEDIR.TAG"
SIGNATURE = "Signature: 8a477f597d28d172789f06886806bc55"
TAG_TEXT = (
    f"{SIGNATURE}\n"
    "# This file is a cache directory tag created by cargo.\n"
    "# For information about cache directory tags see https://bford.info/cachedir/\n"
)
# How cargo-llvm-cov 0.9.1 reports a cargo it ran that failed: a warning,
# and its own exit status 0.
FAILED = "warning: process didn't exit successfully:"
# The file cargo locks a profile directory with, where one is: `<profile>/`,
# and `<triple>/<profile>/` for a build that names its target.
PROFILE_LOCKS = ("*/.cargo-lock", "*/*/.cargo-lock")


def live(run: str) -> bool:
    """Say whether a run directory is a run in progress.

    Returns:
        False when no run is named, when the directory is gone, or when
        it is `org-coverage-<pid>` and no process holds that pid, as none
        holds one past the system's type; True otherwise. A pid another
        user holds is live, as `ps -p` reads it in the sweep.

    """
    path = Path(run)
    if not run or not path.is_dir():
        return False
    named = PID_NAMED.fullmatch(path.name)
    if named is None:
        return True
    try:
        os.kill(int(named.group(1)), 0)
    except ProcessLookupError, OverflowError:
        return False
    except PermissionError:
        return True
    return True


def tag(target: Path) -> None:
    """Leave cargo's cache directory tag in `target`, unless it holds one."""
    path = target / TAG
    # Compared as bytes: what is there need be no text.
    signed = [SIGNATURE.encode()]
    if path.is_file() and decoded.lines(path.read_bytes())[:1] == signed:
        return
    path.write_text(TAG_TEXT)


def _take(target: Path, run: str) -> str | None:
    """Take `target` for `run` under its lock, unless another live run holds it.

    Returns:
        None when the claim is this run's; else the live run holding it.

    """
    target.mkdir(parents=True, exist_ok=True)
    owner = target / OWNER
    with locked.exclusive(target / LOCK):
        held = decoded.text_file(owner).strip() if owner.exists() else run
        if held != run and live(held):
            return held
        tag(target)
        owner.write_text(f"{run}\n")
    return None


def claim(target: Path, run: str) -> None:
    """Claim `target` for `run`, refused while another live run holds it.

    Raises:
        findings.RefusedError: the claim failed or another live run
            holds the directory, named (#2675).

    """
    try:
        held = _take(target, run)
    except (OSError, decoded.UnreadableError) as err:
        raise findings.RefusedError(f"could not claim {target}: {err}") from err
    if held is not None:
        raise findings.RefusedError(
            f"{target} is being measured by another run ({held}); wait for it to finish"
        )


@contextlib.contextmanager
def _incremental_aside(target: Path) -> Generator[None]:
    """Keep each profile directory's incremental data out of a clean's reach.

    Yields:
        Nothing.

    """
    moved: list[tuple[Path, Path]] = []
    try:
        for lock in [one for places in PROFILE_LOCKS for one in target.glob(places)]:
            data = lock.with_name("incremental")
            kept = lock.with_name("incremental.kept")
            if kept.exists():
                shutil.rmtree(kept)
            if data.exists():
                data.rename(kept)
                moved.append((kept, data))
        yield
    finally:
        for kept, data in moved:
            kept.rename(data)


def clean(target: Path, env: Mapping[str, str]) -> None:
    """Clean the workspace out of `target`, refused when cargo refused or failed it.

    `env` is cargo's environment, `target` its CARGO_TARGET_DIR. The
    workspace's incremental data stays.

    Raises:
        findings.RefusedError: cargo-llvm-cov exited non-zero (its status,
            its words above), or reported the clean's failure as a
            warning (#2675); or the incremental data could not be set
            aside or put back.

    """
    asked = [pinned.toolchain("cargo"), "llvm-cov", "clean", "--workspace"]
    try:
        with _incremental_aside(target):
            done = subprocess.run(
                asked,
                stderr=subprocess.PIPE,
                env={**env, "CARGO_TARGET_DIR": str(target)},
            )
    except OSError as err:
        raise findings.RefusedError(f"could not clean {target}: {err}") from err
    said = decoded.shown_text(done.stderr)
    workflow_command.say_lines(said, stream=sys.stderr)
    if done.returncode != 0:
        raise findings.RefusedError(
            f"{pinned.spelled(asked)} exited {done.returncode}", status=done.returncode
        )
    if any(line.startswith(FAILED) for line in decoded.lines(said)):
        raise findings.RefusedError(
            f"the workspace clean of {target} did not"
            " happen — its old executables would join the figure with zero"
            " hits (#2061): cargo-llvm-cov reported the failure above as a"
            " warning"
        )
