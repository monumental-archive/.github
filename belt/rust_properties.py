"""A repository's proptest properties, under the belt's seed (#1930).

`lint:rust-properties` (the gate, `lint`) and `audit:rust-properties`
(the nightly search, `audit`), one command, so the two read the lock
files the same way. Its first step, `proptests`, is what `audit_legs.py`
asks for the scheduled job (#2885).

#1332's and #1549's split, for Rust: a fixed seed in the gate, a drawn
one on the scheduled run. Unlike Hypothesis and fast-check, proptest
reads its seed from the environment (`PROPTEST_RNG_SEED`), so the belt
reaches it where the tests already run, the repository's own `test`
task: the belt's `[env]` sets the variable from `ORG_PROPERTY_SEED`,
`1` when that is unset, which is every gate run. The variable arrived
in proptest 1.7.0; an older proptest ignores it without a word, so a
gate holding it would draw a fresh seed on every run. That is the lint.
The measurements are docs/tooling-verdicts.md's proptest entry.

The audit draws a fresh seed (ORG_PROPERTY_SEED when set), prints it
before anything runs, and runs the repository's own `test` task under
it, with the repository's own case counts: a larger PROPTEST_CASES
aborts a correct test on proptest's fixed reject limit (measured on
edtf, docs/tooling-verdicts.md). A failure leaves proptest's minimal
failing input in the log; `ORG_PROPERTY_SEED=<n> mise run test`
reproduces it and writes proptest's line where the test's place puts
it: `<file>.proptest-regressions` beside a test under `tests/`,
`proptest-regressions/<the test's path under src>.txt` at the crate's
root for a test under `src/`. The line is committed with the fix. It is
a seed, not the input: every later run of that task, the gate's
included, replays it first while the test keeps its path and its
strategy, so an input that has to keep holding is a test of its own. A
Rust mutation run replays none (belt/mutants_rust.py, #3374). The
scheduled run never pushes.

The lock files read are every tracked `Cargo.lock` outside a vendor/
directory, with tomllib (through `decoded`): a `[[package]]` named
`proptest` is a lock of it. The command skips clean where none locks
proptest, no `Cargo.lock` tracked among those.

    belt rust-properties lint    red on a proptest below 1.7.0
    belt rust-properties audit   `mise run test` at a drawn seed

Exits 0 when clean or skipped, 1 on a finding or an unreadable lock
file, 2 on a usage error (a seed proptest would not read), and the
`test` task's own status when that fails.
"""

import argparse
import os
import re
import subprocess
from pathlib import Path, PurePosixPath

from belt import (
    decoded,
    findings,
    mise_tasks,
    property_seed,
    selections,
    workflow_command,
)
from belt.skipped import Skip, skipped

NAME = "proptest"
# The first release that reads PROPTEST_RNG_SEED: absent from
# src/test_runner/config.rs at v1.4.0, v1.5.0 and v1.6.0, present at
# v1.7.0 (read at each release tag, 2026-11-21).
MINIMUM = (1, 7, 0)
# A number of either is a u64 to the tool that reads it, 20 digits at most.
VERSION = re.compile(
    r"([0-9]{1,20})\.([0-9]{1,20})\.([0-9]{1,20})(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?"
)
# Every seed is below this: proptest takes a u64.
SEED_BOUND = 2**64


def vendored(path: str) -> bool:
    """Say whether a tracked path is under a vendor/ directory.

    Returns:
        True for `vendor/…` and `…/vendor/…`.

    """
    return "vendor" in PurePosixPath(path).parent.parts


def versions(path: Path) -> list[str]:
    """Read the proptest versions one lock file holds.

    Returns:
        Each locked proptest's version, in file order. A file that is
        not TOML, or a package entry of the wrong shape, raises
        decoded's UndecodableError, naming the field.

    """
    doc = decoded.toml_file(path)
    found: list[str] = []
    packages = decoded.as_array(doc.get("package", []), "[[package]]")
    for i, entry in enumerate(packages, 1):
        package = decoded.as_object(entry, f"[[package]] {i}")
        if package.get("name") == NAME:
            found.append(decoded.as_str(package.get("version"), f"{NAME} version"))
    return found


def locked(root: Path, files: list[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """Read every proptest the lock files hold.

    Returns:
        (file, version) for each, in the order given, and a line naming
        each file that would not read or decode.

    """
    pins: list[tuple[str, str]] = []
    unreadable: list[str] = []
    for name in files:
        try:
            pins += [(name, v) for v in versions(root / name)]
        except decoded.UnreadableError as err:
            unreadable.append(str(err))
        except decoded.UndecodableError as err:
            unreadable.append(f"{name}: {err}")
    return pins, unreadable


def proptests() -> tuple[list[tuple[str, str]], list[str]] | Skip:
    """Read every proptest the tree locks: the command's first step.

    A lock file that will not read is no skip: the command names it.

    Returns:
        What `locked` reads, or the skip where every tracked Cargo.lock
        outside a vendor/ reads and none locks proptest.

    """
    files = [f for f in selections.selected("cargo-locks") if not vendored(f)]
    pins, unreadable = locked(Path.cwd(), files)
    if pins or unreadable:
        return pins, unreadable
    return Skip("no tracked Cargo.lock locks proptest")


def below_minimum(version: str) -> bool:
    """Say whether a proptest version predates PROPTEST_RNG_SEED.

    A pre-release of 1.7.0 is below it; a version that is no semver is
    below it too, since nothing says it reads the seed.

    Returns:
        True when it is below 1.7.0.

    """
    match = VERSION.fullmatch(version)
    if match is None:
        return True
    core = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    return core < MINIMUM or (core == MINIMUM and match.group(4) is not None)


LABELS = {"lint": "lint:rust-properties", "audit": "audit:rust-properties"}
SLOW = (
    "proptest below 1.7.0 ignores PROPTEST_RNG_SEED,"
    " so the gate's seed never reaches it:"
)
UPDATE = "update proptest to 1.7.0 or later (cargo update -p proptest)"


def lint(label: str, pins: list[tuple[str, str]]) -> int:
    """Red each proptest below 1.7.0; name each pin that reads the seed.

    Returns:
        0, every pin reading the seed.

    Raises:
        findings.RefusedError: a pin is below 1.7.0, each named.

    """
    low = [f"{n}: {NAME} {v} is below 1.7.0" for n, v in pins if below_minimum(v)]
    if low:
        raise findings.RefusedError(SLOW, [*low, UPDATE])
    for name, version in pins:
        workflow_command.say(
            f"{label}: {name}: {NAME} {version}, reads the belt's seed"
        )
    return 0


def defines_test_task(pins: list[tuple[str, str]]) -> bool:
    """Say whether a `test` task is there to run the properties.

    They run inside the repository's own `test` task: with none,
    nothing runs them, and a green audit would say nothing.

    Returns:
        True when mise lists one; False with the reason recorded, no
        such task or a mise that cannot list the tasks.

    """
    try:
        defined = "test" in mise_tasks.tasks()
    except findings.RefusedError as err:
        findings.finding("", str(err))
        return False
    if not defined:
        files = " ".join(sorted({name for name, _ in pins}))
        findings.finding(
            "",
            f"{files} locks proptest, but the repository defines no test task —",
            [
                (
                    "nothing runs its properties; the gate's and this run's"
                    " seed reach proptest through mise run test"
                )
            ],
        )
    return defined


def audit(label: str, pins: list[tuple[str, str]]) -> int:
    """Run the repository's `test` task at a drawn seed, printed first.

    Returns:
        The `test` task's status; 1 with no `test` task or a mise that
        cannot list the tasks, said before anything runs. A malformed
        seed is a refusal.

    """
    seed = property_seed.read(os.environ, SEED_BOUND)
    if not defines_test_task(pins):
        return 1
    workflow_command.say(f"{label}: seed {seed} (reproduce: ORG_PROPERTY_SEED={seed})")
    # The task asks git about the repository itself, and its `measured` gives
    # the tests git's variables naming none (belt/no_repository.py, #3943).
    status = subprocess.run(
        ["mise", "run", "test"],
        env=os.environ | {"ORG_PROPERTY_SEED": str(seed)},
    ).returncode
    if status != 0:
        findings.finding(
            "",
            f"seed {seed} — ORG_PROPERTY_SEED={seed} mise run test reproduces it and",
            [
                (
                    "writes proptest's line into <file>.proptest-regressions"
                    " beside a test under tests/,"
                ),
                (
                    "or proptest-regressions/<the test's path under src>.txt at"
                    " the crate's root for a test under src/;"
                ),
                (
                    "commit that line with the fix: it is a seed, and every"
                    " `test` run, the gate's included, replays it first"
                ),
                (
                    "while the test keeps its path and its strategy; an input"
                    " that has to keep holding is a test of its own"
                ),
            ],
        )
    return status


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    profile: str


def main(argv: list[str]) -> int:
    """Read the tracked lock files and run one profile.

    A lock file that will not read is a finding, which the launcher
    reds (#2280), and the profile still runs over the others.

    Returns:
        The profile's status; 1 where no lock file that reads locks
        proptest.

    """
    parser = argparse.ArgumentParser(
        prog="belt rust-properties", description="Hold proptest to the belt's seed"
    )
    parser.add_argument("profile", choices=("lint", "audit"))
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    label = LABELS[args.profile]
    # The task this reports for, where mise named none (#1934).
    os.environ.setdefault("MISE_TASK_NAME", label)
    found = proptests()
    if isinstance(found, Skip):
        return skipped(found.why)
    pins, unreadable = found
    if unreadable:
        findings.finding("", "a tracked Cargo.lock could not be read:", unreadable)
    if not pins:
        return 1
    return lint(label, pins) if args.profile == "lint" else audit(label, pins)
