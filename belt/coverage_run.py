"""The run's measurement directory, its sweep, and the Rust environment.

`directory(env)` (#1667): one directory per `mise run`:
`org-coverage-<pid>` under the temporary directory, the pid being that
run's mise, so no earlier run's data can mix into it. The run is the
OUTERMOST mise this process descends from (#3459): a repository's `test`
starts the belt by `mise run belt -- measured`, a mise of its own, and
coverage:check, which reads what that measured, runs under the first.
Asked of `ps`, never of a variable mise's `[env]` sets: a mise started
inside a task first takes back every such variable (its `__MISE_DIFF`),
so the inner one would name a directory of its own. ORG_COVERAGE_RUN
stands where it is set: by the gate's jobs, which keep the directory
(#2049), and by `measured`, for every child of the command it runs.

`measures(env)` (#3952): whether this platform's run is the one measured.
The gate names each row's platform in ORG_GATE_PLATFORM. The platforms of
a test leg run the same tests on the same source, so MEASURED's rows alone
measure, and every other platform's run the suite plain. A run that names
none, a clone's or a job's with no platform to name, measures where it is.

`sweep(run)` (#1667): the runs that left a directory behind.

Nothing in mise runs "finally": a red `test` ends the run before
coverage:check reads, so a run's directory can outlive it. The first
`measured` call in a run, and every reader, removes the siblings of
this run's directory whose pid no process holds. A live pid is another
run in progress, whoever owns it, and is left. Only names of exactly
that shape are touched, and only when this run's own directory has
that shape too, so a directory named some other way is never swept.
In CI the directory is under the runner's temp, which the runner
discards. Liveness is coverage_owner.py's rule, in one place.

`overriding(values)`: variables set in this process's environment for
a block, and put back after, the one way a coverage command runs under
another task's name or a leg's setting (`refused`, and
coverage_measure.py's, coverage_adopt.py's and gate_shard.py's calls).

`rust_env()` (#1653): the Rust measurement's environment, which
`measured` and coverage_measure.py's rust leg share, so the directory
the suite is instrumented into and the one the leg reports from are
the same derivation, worked out once.

CARGO_TARGET_DIR is `<target_directory>/llvm-cov-target-<digest>/target`
(`target_directory` from `cargo metadata --no-deps`), and THEN what
`cargo llvm-cov show-env --sh` prints for it is added. The order is the
mechanism, probed on release-lab with cargo-llvm-cov 0.9.1: set first,
LLVM_PROFILE_FILE is under it and `cargo llvm-cov report` finds the
run; set after, the profiles go to the repository's own `target/` and
`report` fails.

It ends in `target` because nextest packs a build's target directory
under that name and no other (#3384): a packed build unpacked in the
directory's parent is where it was built, so a test finds the program
whose path its own build wrote into it (`env!("CARGO_BIN_EXE_<name>")`),
and `cargo llvm-cov report` reads it as it reads any build of the row's
own.

`--remap-path-prefix`, in `show_env()` and in `report()` (#3372): the build
records each source file by its path from the workspace root, the same
in every checkout, so every row names one file one way, coverage_merge.py
adds them, and coverage_measure.py leaves a crate out by its directory.
The report must carry the switch too: asked for without it, a remapped
build's report counts the test files, and with it, a plain build's is
empty, each with status 0 (probed with cargo-llvm-cov 0.9.4). So the
switch is spelled here alone, and every `report` command starts from
`report()`.

A directory of its own, never the plain build's: the instrumentation
rides RUSTC_WRAPPER, which cargo's fingerprint does not see, so in a
directory a plain `cargo test` built the run reuses uninstrumented
binaries and writes no profile (probed the same day; pgrx_test.py's
measured runs rest on the same fact, #1652).

And a directory of its own compiler (#1877): `<digest>` is
gate_cache_key.py's, 16 hex of the `rustc -vV` cargo builds with. It is
not what keeps the figure exact: `cargo llvm-cov report` reads every
workspace executable in the directory, and the first measured call in a
run cleans the workspace's own (`cargo llvm-cov clean --workspace`,
#2061), whatever renamed them, a compiler or a version bump. The digest
keeps the nightly `rust-branches` leg, whose one-shot command cleans its
own directory, away from the stable leg's executables when both run
side by side, and keeps each compiler's dependencies warm. Nothing
prunes an old one: the nightly leg may be measuring into its own beside
this.

Imported, never run; stdlib only.
"""

from __future__ import annotations

import contextlib
import os
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    cargo_workspace,
    coverage_owner,
    decoded,
    findings,
    gate_cache_key,
    pinned,
)

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

# Names each source file by its path from the workspace root, where the
# build and its report both carry it.
REMAP = "--remap-path-prefix"
# The shape of a run's directory, as `directory` names it.
PREFIX = "org-coverage-"
RUN_NAME = re.compile(rf"{PREFIX}[0-9]+")
# A process as `ps` lists it: its pid, its parent's, and its command, which
# a process can leave blank.
PROCESS = re.compile(r"\s*([0-9]+)\s+([0-9]+)\s*(.*)")
# What names the directory to a command's children, and in the gate.
VARIABLE = "ORG_COVERAGE_RUN"
REMEDY = (f"name the run's directory in {VARIABLE}, or install ps",)
# What names a gate row's platform, and the one whose rows measure: every
# repository's test leg has it (#3952).
PLATFORM = "ORG_GATE_PLATFORM"
MEASURED = "linux-x64"


def outermost_mise() -> int | None:
    """Find the first mise of the ones this process runs under.

    Returns:
        Its pid; None for a process no mise started.

    Raises:
        findings.RefusedError: ps is not installed, failed, or listed
            what is no process.

    """
    asked = ["ps", "-axo", "pid=,ppid=,comm="]
    try:
        listed = subprocess.run(asked, stdout=subprocess.PIPE, check=True)
    except (OSError, subprocess.CalledProcessError) as err:
        raise findings.RefusedError(
            f"ps cannot say which mise this runs under: {err}",
            REMEDY,
        ) from err
    parents: dict[int, tuple[int, str]] = {}
    for line in decoded.lines(os.fsdecode(listed.stdout)):
        process = PROCESS.fullmatch(line)
        if process is None:
            raise findings.RefusedError(
                f"ps cannot say which mise this runs under: {line!r} is no process",
                REMEDY,
            )
        parents[int(process[1])] = (int(process[2]), process[3])
    found = None
    at = os.getpid()
    # Each process is taken from the list as it is passed: ps reads them one
    # after another, so a pid used again can name a child as its parent.
    while at in parents:
        parent, command = parents.pop(at)
        if Path(command).name == "mise":
            found = at
        at = parent
    return found


def directory(env: Mapping[str, str]) -> str | None:
    """Name this run's measurement directory.

    Returns:
        The directory; None where no run named one and no mise runs.

    """
    if named := env.get(VARIABLE):
        return named
    run = outermost_mise()
    return None if run is None else str(Path(tempfile.gettempdir(), f"{PREFIX}{run}"))


def measures(env: Mapping[str, str]) -> bool:
    """Say whether a run on this platform is measured (#3952).

    Returns:
        False on a platform the gate names that is not MEASURED.

    """
    return env.get(PLATFORM, MEASURED) == MEASURED


def sweep(run: str) -> None:
    """Remove the run directories next to `run` whose mise is gone."""
    here = Path(run)
    if not RUN_NAME.fullmatch(here.name):
        return
    for old in here.parent.glob(f"{PREFIX}*"):
        if (
            RUN_NAME.fullmatch(old.name)
            and old != here
            and not coverage_owner.live(str(old))
        ):
            shutil.rmtree(old, ignore_errors=True)


def exports(printed: bytes) -> dict[str, str]:
    """Read what `cargo llvm-cov show-env --sh` prints.

    Returns:
        Each exported variable's value by name.

    Raises:
        findings.RefusedError: it is not UTF-8, or not what a shell reads.

    """
    try:
        words = shlex.split(decoded.load_text(printed))
    except ValueError as err:
        raise findings.RefusedError(
            f"cargo llvm-cov show-env printed what no shell reads: {err}"
        ) from err
    parted = (word.partition("=") for word in words)
    return {name: value for name, given, value in parted if given}


def show_env() -> list[str]:
    """Spell what the Rust environment asks cargo, after its workspace.

    Returns:
        The command, its output for `exports`.

    """
    return [pinned.toolchain("cargo"), "llvm-cov", "show-env", "--sh", REMAP]


def report(tool: Sequence[str]) -> list[str]:
    """Begin the report of a build made under `show_env`'s environment.

    `tool` is how the caller starts cargo-llvm-cov: through cargo, or as
    the plugin itself.

    Returns:
        The command's head, for the caller's own arguments to follow.

    """
    return [*tool, "report", REMAP]


@contextlib.contextmanager
def overriding(values: Mapping[str, str]) -> Generator[None]:
    """Set variables in this process's environment, and put them back after.

    The children it starts meanwhile see them too.

    Yields:
        Nothing.

    """
    saved = {name: os.environ.get(name) for name in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def target_directory(document: dict[str, object]) -> Path:
    """Take the workspace's target directory from cargo's account of it.

    Returns:
        The directory.

    Raises:
        findings.RefusedError: cargo named none; what is no path refuses
            through its reader.

    """
    target = decoded.as_path(
        document.get("target_directory"), "cargo metadata's target_directory"
    )
    if target == Path():
        raise findings.RefusedError(
            "cargo metadata named no target_directory — nowhere to measure Rust into"
        )
    return target


def rust_env(*, subject: str = "") -> dict[str, str]:
    """Derive the Rust measurement's environment, in the order it needs.

    `subject` is what a refusal of its own concerns, where the caller
    names one.

    Returns:
        CARGO_TARGET_DIR first, then what show-env prints for it.

    Raises:
        findings.RefusedError: a step failed, named, with show-env's
            status when it was the step (#2675).

    """
    document = cargo_workspace.workspace()
    try:
        target = target_directory(document)
    except findings.RefusedError as err:
        raise findings.RefusedError(str(err), subject=subject) from err
    compiler = gate_cache_key.directory_digest(gate_cache_key.rustc_verbose())
    derived = {"CARGO_TARGET_DIR": f"{target}/llvm-cov-target-{compiler}/target"}
    asked = show_env()
    shown = subprocess.run(
        asked,
        stdout=subprocess.PIPE,
        env=os.environ | derived,
    )
    if shown.returncode != 0:
        raise findings.RefusedError(
            f"{pinned.spelled(asked)} exited {shown.returncode}",
            status=shown.returncode,
        )
    return derived | exports(shown.stdout)
