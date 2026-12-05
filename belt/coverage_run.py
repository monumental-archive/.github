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
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from belt import coverage_owner, decoded, findings, gate_cache_key

# What the Rust environment asks cargo.
METADATA = ("cargo", "metadata", "--no-deps", "--format-version", "1", "--locked")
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


def output(argv: tuple[str, ...]) -> str:
    """Run a command, its stderr the caller's.

    Returns:
        What it printed.

    Raises:
        RustEnvError: it could not start, or it failed.

    """
    try:
        done = subprocess.run(
            argv,
            stdout=subprocess.PIPE,
            text=True,
            check=False,  # pragma: no mutate -- a None or absent check is False too
        )
    except OSError as err:
        sys.stderr.write(f"{argv[0]}: {err}\n")
        raise RustEnvError from err
    if done.returncode != 0:
        raise RustEnvError
    return done.stdout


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


def rust_env(label: str) -> dict[str, str]:
    """Derive the Rust measurement's environment, in the order it needs.

    Returns:
        CARGO_TARGET_DIR first, then what show-env prints for it.

    Raises:
        RustEnvError: a step failed; its reason is printed.

    """
    metadata = output(METADATA)
    try:
        answer = decoded.as_object(decoded.load_json(metadata), "cargo metadata")
    except decoded.UndecodableError as err:
        findings.finding("", str(err))
        raise RustEnvError from err
    found = answer.get("target_directory")
    target = found if isinstance(found, str) else ""
    if not target:
        named = os.environ.get("MISE_TASK_NAME")
        os.environ["MISE_TASK_NAME"] = label
        try:
            findings.finding(
                "",
                "cargo metadata named no target_directory — nowhere to measure"
                " Rust into",
            )
        finally:
            if named is None:
                del os.environ["MISE_TASK_NAME"]
            else:
                os.environ["MISE_TASK_NAME"] = named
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
        check=False,  # pragma: no mutate -- a None or absent check is False too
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
