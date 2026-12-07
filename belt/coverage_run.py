"""The run's measurement directory, its sweep, and the Rust environment.

`sweep <run directory>` (#1667): the belt's `[env]` names one directory
per `mise run`, as ORG_COVERAGE_RUN: `org-coverage-<pid>` under the
temporary directory, the pid being that run's mise. Every task of the
run and every child of those tasks sees the same one, with no exec at
load, and no earlier run's data can mix into it.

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

`rust-env <label>` (#1653): the Rust measurement's environment, which
`measured` and coverage_measure.py's rust leg share, so the directory
the suite is instrumented into and the one the leg reports from are
the same derivation, worked out once. It prints the exports for a
shell caller to evaluate; `measured` takes them in process.

CARGO_TARGET_DIR is `<target_directory>/llvm-cov-target-<digest>`
(`target_directory` from `cargo metadata --no-deps`), and THEN what
`cargo llvm-cov show-env --sh` prints for it is added. The order is the
mechanism, probed on release-lab with cargo-llvm-cov 0.9.1: set first,
LLVM_PROFILE_FILE is under it and `cargo llvm-cov report` finds the
run; set after, the profiles go to the repository's own `target/` and
`report` fails.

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
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from belt import cargo_workspace, coverage_owner, decoded, findings, gate_cache_key

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping

# What the Rust environment asks cargo, after its workspace.
SHOW_ENV = ("cargo", "llvm-cov", "show-env", "--sh")
# The shape of a run's directory: the belt's `[env]` names it so.
RUN_NAME = re.compile(r"org-coverage-[0-9]+")


def sweep(run: str) -> None:
    """Remove the run directories next to `run` whose mise is gone."""
    here = Path(run)
    if not RUN_NAME.fullmatch(here.name):
        return
    for old in here.parent.glob("org-coverage-*"):
        if (
            RUN_NAME.fullmatch(old.name)
            and old != here
            and not coverage_owner.live(str(old))
        ):
            shutil.rmtree(old, ignore_errors=True)


class RustEnvError(Exception):
    """The Rust environment could not be derived; the reason is printed."""


def exports(text: str) -> dict[str, str]:
    """Read what `cargo llvm-cov show-env --sh` prints.

    Returns:
        Each exported variable's value by name.

    """
    found: dict[str, str] = {}
    for line in text.splitlines():
        for word in shlex.split(line):
            name, eq, value = word.partition("=")
            if eq:
                found[name] = value
    return found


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


def refused(label: str, message: str) -> None:
    """Say a finding as the task named `label`, whatever task is running."""
    with overriding({"MISE_TASK_NAME": label}):
        findings.finding("", message)


def rust_env(label: str) -> dict[str, str]:
    """Derive the Rust measurement's environment, in the order it needs.

    Returns:
        CARGO_TARGET_DIR first, then what show-env prints for it.

    Raises:
        RustEnvError: a step failed; its reason is printed.

    """
    try:
        document = cargo_workspace.workspace("cargo")
    except OSError as err:
        sys.stderr.write(f"cargo: {err}\n")
        raise RustEnvError from err
    try:
        target = decoded.as_str(
            document.get("target_directory"), "cargo metadata's target_directory"
        )
    except decoded.UndecodableError as err:
        refused(label, str(err))
        raise RustEnvError from err
    if not target:
        refused(
            label,
            "cargo metadata named no target_directory — nowhere to measure Rust into",
        )
        raise RustEnvError
    try:
        compiler = gate_cache_key.directory_digest(gate_cache_key.rustc_verbose())
    except (OSError, ValueError) as err:
        findings.finding("", str(err))
        raise RustEnvError from err
    derived = {"CARGO_TARGET_DIR": f"{target}/llvm-cov-target-{compiler}"}
    shown = subprocess.run(
        SHOW_ENV,
        stdout=subprocess.PIPE,
        text=True,
        env=os.environ | derived,
    )
    if shown.returncode != 0:
        raise RustEnvError
    return derived | exports(shown.stdout)


class Args(argparse.Namespace):
    """The arguments, each typed as parsed."""

    command: str
    run: str
    label: str


def main(argv: list[str]) -> int:
    """Sweep a run's stale siblings, or print the Rust environment's exports.

    Returns:
        0; for `rust-env`, 1 when the environment could not be derived.

    """
    parser = argparse.ArgumentParser(
        prog="belt coverage-run", description=__doc__.splitlines()[0]
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sweeping = sub.add_parser("sweep", help="remove the run directories of runs gone")
    sweeping.add_argument("run", help="this run's directory (ORG_COVERAGE_RUN)")
    rusting = sub.add_parser("rust-env", help="print the Rust measurement's exports")
    rusting.add_argument("label", help="the caller's name, for a finding")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    if args.command == "sweep":
        sweep(args.run)
        return 0
    try:
        derived = rust_env(args.label)
    except RustEnvError:
        return 1
    for name, value in derived.items():
        print(f"export {name}={shlex.quote(value)}")
    return 0
