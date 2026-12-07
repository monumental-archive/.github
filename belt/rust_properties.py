"""A repository's proptest properties, under the belt's seed (#1930).

`lint:rust-properties` (the gate, `lint`) and `audit:rust-properties`
(the nightly search, `audit`), and the one answer to "is proptest
locked" that `audit_legs.py` asks for the scheduled job: the three read
lock files the same way, so they cannot disagree.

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
reproduces it and writes proptest's line into the
*.proptest-regressions file beside the test, which is committed with
the fix and replayed first by every later run, the gate's included.
The scheduled run never pushes.

The lock files read are every tracked `Cargo.lock` outside a vendor/
directory, with tomllib (through `decoded`): a `[[package]]` named
`proptest` is a lock of it. The task file skips clean before this
command where no `Cargo.lock` is tracked; this command skips clean
where none locks proptest.

    belt rust-properties lint    red on a proptest below 1.7.0
    belt rust-properties audit   `mise run test` at a drawn seed

Exits 0 when clean or skipped, 1 on a finding or an unreadable lock
file, 2 on a usage error (a seed proptest would not read), and the
`test` task's own status when that fails.
"""

import argparse
import os
import posixpath
import random
import re
import shutil
import subprocess
from pathlib import Path

from belt import decoded, findings, mise_tasks, selections

EXIT_USAGE = 2
NAME = "proptest"
# The first release that reads PROPTEST_RNG_SEED: absent from
# src/test_runner/config.rs at v1.4.0, v1.5.0 and v1.6.0, present at
# v1.7.0 (read at each release tag, 2026-11-21).
MINIMUM = (1, 7, 0)
LOCKFILE = "Cargo.lock"
VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$")
SEED = re.compile(r"^[0-9]+$")
SEED_BITS = 64


def vendored(path: str) -> bool:
    """Say whether a tracked path is under a vendor/ directory.

    Returns:
        True for `vendor/…` and `…/vendor/…`.

    """
    return "vendor" in path.split("/")[:-1]


def lockfiles(tracked: list[str]) -> list[str]:
    """Pick the lock files read from a tracked-file list.

    Returns:
        Every `Cargo.lock` outside a vendor/ directory, in order.

    """
    return [p for p in tracked if posixpath.basename(p) == LOCKFILE and not vendored(p)]


def versions(path: Path) -> list[str]:
    """Read the proptest versions one lock file holds.

    Returns:
        Each locked proptest's version, in file order. A file that is
        not TOML, or a package entry of the wrong shape, raises
        decoded's UndecodableError, naming the field.

    """
    doc = decoded.load_toml(path.read_bytes())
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
        except decoded.UndecodableError as err:
            unreadable.append(f"{name}: {err}")
        except OSError as err:
            unreadable.append(str(err))
    return pins, unreadable


def locks_proptest(root: Path, tracked: list[str]) -> bool:
    """Answer audit_legs.py: does a tracked lock file lock proptest.

    A lock file that will not decode answers True: the job then runs,
    and its task names the defect, as an unparsable floor is left to
    the job's task.

    Returns:
        True when one does, or one cannot be read.

    """
    pins, unreadable = locked(root, lockfiles(tracked))
    return bool(pins or unreadable)


def below_minimum(version: str) -> bool:
    """Say whether a proptest version predates PROPTEST_RNG_SEED.

    A pre-release of 1.7.0 is below it; a version that is no semver is
    below it too, since nothing says it reads the seed.

    Returns:
        True when it is below 1.7.0.

    """
    match = VERSION.match(version)
    if match is None:
        return True
    core = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    return core < MINIMUM or (core == MINIMUM and match.group(4) is not None)


def seed(given: str | None) -> int | None:
    """Choose the run's seed.

    Returns:
        The given seed, or 64 random bits where none is given; None
        where the given one is not a seed proptest reads (a u64).

    """
    if not given:
        return random.getrandbits(SEED_BITS)
    if not SEED.match(given) or int(given) >= 1 << SEED_BITS:
        return None
    return int(given)


LABELS = {"lint": "lint:rust-properties", "audit": "audit:rust-properties"}
SLOW = (
    "proptest below 1.7.0 ignores PROPTEST_RNG_SEED,"
    " so the gate's seed never reaches it:"
)
UPDATE = "update proptest to 1.7.0 or later (cargo update -p proptest)"


def lint(label: str, pins: list[tuple[str, str]]) -> int:
    """Red each proptest below 1.7.0; name each pin that reads the seed.

    Returns:
        1 when one is below, else 0.

    """
    low = [f"{n}: {NAME} {v} is below 1.7.0" for n, v in pins if below_minimum(v)]
    if low:
        findings.finding("", SLOW, [*low, UPDATE])
        return 1
    for name, version in pins:
        print(f"{label}: {name}: {NAME} {version}, reads the belt's seed")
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
        defined = shutil.which("mise") is not None and "test" in mise_tasks.tasks()
    except mise_tasks.MiseUnanswerableError as err:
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
        cannot list the tasks, 2 on a seed proptest would not read,
        either of those or both said before anything runs.

    """
    runnable = defines_test_task(pins)
    given = os.environ.get("ORG_PROPERTY_SEED")
    chosen = seed(given)
    if chosen is None:
        findings.finding(
            "", f"ORG_PROPERTY_SEED must be an integer from 0 to 2^64-1, got '{given}'"
        )
        return EXIT_USAGE
    if not runnable:
        return 1
    print(f"{label}: seed {chosen} (reproduce: ORG_PROPERTY_SEED={chosen})", flush=True)
    status = subprocess.run(
        ["mise", "run", "test"],
        env=os.environ | {"ORG_PROPERTY_SEED": str(chosen)},
    ).returncode
    if status != 0:
        findings.finding(
            "",
            f"seed {chosen} — ORG_PROPERTY_SEED={chosen} mise run test"
            " reproduces it and",
            [
                (
                    "writes proptest's line into the *.proptest-regressions file"
                    " beside the test;"
                ),
                (
                    "commit that line with the fix, and every run, the gate's"
                    " included, replays it first"
                ),
            ],
        )
    return status


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    profile: str


def main(argv: list[str]) -> int:
    """Read the tracked lock files and run one profile.

    Returns:
        The exit status.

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
    pins, unreadable = locked(Path.cwd(), lockfiles(selections.selected("cargo-locks")))
    red = 0
    if unreadable:
        findings.finding("", "a tracked Cargo.lock could not be read:", unreadable)
        red = 1
    if not pins:
        if not red:
            print(f"{label}: no tracked Cargo.lock locks proptest, skipped")
        return red
    status = lint(label, pins) if args.profile == "lint" else audit(label, pins)
    return status or red
