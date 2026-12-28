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
`ORG_GATE_COVERAGE_RUN`, one run per job machine) is live while it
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
directory before cargo first builds there, so without the tag a
`cargo clean --target-dir` of it is refused. A restored cache that
holds such an untagged directory is tagged at its next claim.

`clean(target, env)` removes what an earlier build of the workspace
left in the claimed directory: `cargo llvm-cov report` reads every
executable there that is named after a workspace package or one of its
targets, so one this run does not overwrite (a version bump renames
them all) joins the figure with zero hits (#2061), and a profile left
there adds its own. A profile directory of cargo's is one that holds
its `.cargo-lock`. In each, the units of a workspace package go, both
as cargo 1.100 lays them out (`build/<package>/<hash>/`) and as an
earlier one does (`build/<package>-<hash>/`, `.fingerprint/` alike),
and so does each file named after a package or a target, beside them,
in `deps` and in `examples`. The dependencies stay, and so does what
cargo keeps under `incremental` (#3477): no report reads it, and it is
what makes rebuilding the workspace's own crates seconds. `cargo
llvm-cov clean --workspace` removes it with the rest, and has no flag
that keeps it.

Imported, never run; stdlib only.
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from belt import cargo_workspace, decoded, findings, locked

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Self

OWNER = ".org-coverage-owner"
LOCK = ".org-coverage-owner.lock"
# The name the belt's `[env]` gives a run of its own `mise run`.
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
# The file cargo locks each of its profile directories with.
CARGO_LOCK = ".cargo-lock"
# Where a profile directory holds a package's units, by its name.
UNITS = (".fingerprint", "build")
# Where a profile directory holds a target's files, by its name.
OUTPUTS = ("", "deps", "examples")
# What cargo-llvm-cov reads a run from: the profiles, and their merge, which
# it falls back to where there are none.
PROFILES = ("*.profraw", "*.profdata")
# The hash cargo ends a unit's name with.
HASH = re.compile(r"-[0-9a-f]{16}\Z")


def live(run: str) -> bool:
    """Say whether a run directory is a run in progress.

    Returns:
        False when no run is named, when the directory is gone, or when
        it is `org-coverage-<pid>` and no process holds that pid; True
        otherwise. A pid another user holds is live, as `ps -p` reads
        it in the sweep.

    """
    path = Path(run)
    if not run or not path.is_dir():
        return False
    named = PID_NAMED.fullmatch(path.name)
    if named is None:
        return True
    try:
        os.kill(int(named.group(1)), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def tag(target: Path) -> None:
    """Leave cargo's cache directory tag in `target`, unless it holds one."""
    path = target / TAG
    if path.is_file():
        first = path.read_text(errors="replace").partition("\n")[0]
        if first == SIGNATURE:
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
    except OSError as err:
        raise findings.RefusedError(f"could not claim {target}: {err}") from err
    if held is not None:
        raise findings.RefusedError(
            f"{target} is being measured by another run ({held}); wait for it to finish"
        )


def _crate(name: str) -> str:
    """Read the crate a file or a directory of cargo's is named after.

    Returns:
        The name as rustc spells it, with no extension and no hash.

    """
    return HASH.sub("", name.partition(".")[0]).replace("-", "_")


def _name(value: dict[str, object], what: str) -> str:
    """Read the crate name of a package or a target in cargo's metadata.

    Returns:
        The name as rustc spells it.

    """
    return _crate(decoded.as_str(value.get("name"), f"{what}'s name"))


def _objects(value: object, what: str) -> list[dict[str, object]]:
    """Read a list of packages or of targets in cargo's metadata.

    Returns:
        Its objects.

    """
    return [
        decoded.as_object(one, f"one of {what}")
        for one in decoded.as_array(value, what)
    ]


@dataclass(frozen=True)
class _Workspace:
    """What cargo names the workspace's own files after, as rustc spells it."""

    packages: frozenset[str]
    files: frozenset[str]

    @classmethod
    def of(cls, document: Mapping[str, object]) -> Self:
        """Read the names from cargo's metadata.

        Returns:
            Its packages, and its packages and targets with and without
            a library's `lib`.

        """
        packages = _objects(document.get("packages"), "cargo metadata's packages")
        owned = frozenset(_name(package, "a package") for package in packages)
        crates = owned | {
            _name(target, "a target")
            for package in packages
            for target in _objects(package.get("targets"), "a package's targets")
        }
        return cls(owned, crates | {f"lib{crate}" for crate in crates})

    def units(self, profile: Path) -> list[Path]:
        """List the directories a profile directory holds its packages' units in.

        Returns:
            Each one, for either of cargo's layouts.

        """
        return [
            one
            for name in UNITS
            for one in (profile / name).glob("*")
            if _crate(one.name) in self.packages
        ]

    def outputs(self, profile: Path) -> list[Path]:
        """List the files a profile directory holds beside its units.

        Returns:
            Each one named after a package or a target.

        """
        return [
            one
            for name in OUTPUTS
            for one in (profile / name).glob("*")
            if _crate(one.name) in self.files and not one.is_dir()
        ]


def clean(target: Path, env: Mapping[str, str]) -> None:
    """Remove the workspace's own files from `target`, but its incremental data.

    `env` is the environment the build is given, in which cargo is asked
    what the workspace holds.

    Raises:
        findings.RefusedError: cargo named no workspace, or a file could
            not be removed: a stale one would join the figure (#2061).

    """
    own = _Workspace.of(cargo_workspace.workspace(env=env))
    profiles = [lock.parent for lock in target.rglob(CARGO_LOCK)]
    try:
        for unit in [one for profile in profiles for one in own.units(profile)]:
            shutil.rmtree(unit)
        for old in [one for profile in profiles for one in own.outputs(profile)]:
            old.unlink()
        for old in [one for pattern in PROFILES for one in target.glob(pattern)]:
            old.unlink()
    except OSError as err:
        raise findings.RefusedError(f"could not clean {target}: {err}") from err
