"""The public API of every published crate against crates.io (#1341).

Usage:
  belt semver-audit

The whole body of `audit:semver`, judging each crate on its own terms.
No tracked Cargo.toml is its skip, said before any tool is asked for
(#2706).

ONE RUN OVER THE WORKSPACE COULD NOT JUDGE TWO KINDS OF CRATE, and each
made the leg red by construction:

  - a pgrx extension: cargo-semver-checks' default enables every
    feature at once, and pgrx refuses more than one `pgNN` ("Multiple
    `pg$VERSION` features found", edtf, run 43884069155);
  - a crate with no published baseline: publishable on purpose and not
    uploaded yet ("lab-core not found in registry", release-lab, run
    43886371474) — every crate before its first publish is in it.

So the population is cargo's own account of the workspace, read
through belt/rust_api.py, shared with break:check (#1906), and each
crate gets one verdict per thing that can be judged:

  - `publish` false (cargo reports `[]`): not published, skipped;
  - `publish` naming registries but not crates.io: not judged, said so;
  - no library target: no API to judge, said so. Asked of `-p` alone,
    the tool refuses a bin-only or proc-macro crate with an error,
    which would make every workspace with a CLI red;
  - otherwise the crates.io sparse index is asked FIRST, at
    belt/crates_index.py's URL, the one rule it shares with the crates
    publisher (#1383). A 200 is a baseline and the crate is judged; a
    404 is a definite "never published" and the crate is named as not
    judged; ANYTHING ELSE — a throttle, a 5xx, no answer — is red. A
    lookup that failed is never a skip: it would pass a crate nobody
    judged.

AN ORDINARY CRATE is judged with the tool's own feature heuristic. A
PGRX CRATE is judged once per declared major, with that `pgNN` and
nothing else (`--only-explicit-features`): its other features are not
enabled, because they cannot be combined safely by rule. Extend this
when a pgrx crate ships a feature that changes its API.

THE POSTGRES every judgment builds with is provisioned once, and only
when the workspace has an extension: belt/pgrx_env.py's `provision`
checks every major's pin and names the default major, which an
ordinary crate's judgment compiles an extension at if it reaches one,
its ICU headers checked first (#1940). A failed provisioning reds the
extensions' majors, and the crates after it are still judged. Each
judgment runs through rust_task.py's `at_major`, with its own major's
ICU headers and Postgres (#1774, #1940), so one major's never reaches
the next.

Every crate is judged before this exits: a red crate does not stop the
next one. It ends with one line per verdict and exits 1 if any is red.
No crate, major or feature name is written here.

Run in the repository's root, with cargo, curl and the belt on PATH;
stdlib only.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess

from belt import (
    cargo_workspace,
    crates_index,
    findings,
    pgrx_env,
    rust_api,
    rust_task,
    selections,
)
from belt.rust_task import NO_CARGO
from belt.skipped import Skip, skipped

LABEL = "audit:semver"
JUDGE = ("cargo-semver-checks", "check-release", "-p")
FOUND = "200"
ABSENT = "404"


def say(line: str) -> None:
    """Print one of the task's lines, before any command's own output."""
    print(f"{LABEL}: {line}", flush=True)


def index_status(crate: str) -> str:
    """Ask the crates.io sparse index for a crate's record.

    curl's own exit is not the verdict: the status is. No answer at all
    writes 000, which is red like every status but 200 and 404.

    Returns:
        The HTTP status curl wrote, `000` when it wrote none.

    """
    done = subprocess.run(
        [
            "curl",
            "--silent",
            "--output",
            os.devnull,
            "--write-out",
            "%{http_code}",
            "--retry",
            "3",
            "--max-time",
            "30",
            crates_index.index_url(crate),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    return done.stdout or "000"


class Postgres:
    """The workspace's Postgres, provisioned once for every judgment."""

    def __init__(self, members: list[rust_api.Member]) -> None:
        """Provision when an extension is among the members (#1940)."""
        self.prepared: dict[str, str] = {}
        self.default: str | None = None
        self.provisioned = True
        if any(m.majors for m in members):
            try:
                self.default = pgrx_env.provision(os.environ)
                self.prepared = pgrx_env.sdk(os.environ)
            except findings.RefusedError as refused:
                refused.write()
                self.provisioned = False  # pragma: no mutate -- a flag only ever tested for truth: None reads as False does
        # A missing pin reds the ordinary crates and the extensions are
        # still judged.
        self.default_icu = self.default is None or self.icu(self.default)

    def icu(self, majors: str) -> bool:
        """Check every major has its ICU headers pinned, before a compile.

        Returns:
            True when pgrx_env.py's ICU check passes.

        """
        try:
            pgrx_env.icu_check(majors, {**os.environ, **self.prepared})
        except findings.RefusedError as refused:
            refused.write()
            return False
        return True

    def judge(self, major: str | None, crate: str, *flags: str) -> bool:
        """Judge one crate at one major, in a shell holding that major's.

        Returns:
            True when cargo-semver-checks judged it clean.

        """
        argv = [*JUDGE, crate, *flags]
        return rust_task.at_major(major, argv, self.prepared) == 0


def ordinary(crate: str, postgres: Postgres) -> tuple[str, bool]:
    """Judge an ordinary crate at the workspace's default major.

    Returns:
        Its verdict, and whether it is red.

    """
    if not postgres.default_icu:
        missing = (
            f"no ICU headers pinned for pg{postgres.default}, the workspace's"
            " default major (above), red"
        )
        return f"{crate}: {missing}", True
    say(f"judging {crate}")
    if postgres.judge(postgres.default, crate):
        return f"{crate}: judged clean", False
    return f"{crate}: judged red", True


def extension(member: rust_api.Member, postgres: Postgres) -> list[tuple[str, bool]]:
    """Judge a pgrx crate at each major it declares, with that `pgNN` only.

    Returns:
        One verdict per major, and whether each is red.

    """
    crate = member.name
    majors = [str(major) for major in member.majors]
    # A missing pin reds this crate's majors and the crates after it are
    # still judged.
    icu = not postgres.provisioned or postgres.icu(",".join(majors))
    verdicts: list[tuple[str, bool]] = []
    for major in majors:
        at = f"{crate} at pg{major}"
        if not postgres.provisioned:
            verdicts.append((f"{at}: no Postgres could be provisioned, red", True))
            continue
        if not icu:
            verdicts.append((
                f"{at}: no ICU headers pinned for every major (above), red",
                True,
            ))
            continue
        say(f"judging {at}")
        flags = ("--only-explicit-features", "--features", f"pg{major}")
        if postgres.judge(major, crate, *flags):
            verdicts.append((f"{at}: judged clean", False))
        else:
            verdicts.append((f"{at}: judged red", True))
    return verdicts


def baseline(crate: str) -> tuple[str, bool] | None:
    """Ask the index whether a crate has a published baseline to judge against.

    Returns:
        None when it has one; else the verdict, and whether it is red.

    """
    code = index_status(crate)
    if code == FOUND:
        return None
    if code == ABSENT:
        return f"{crate}: no published baseline on crates.io, not judged", False
    return f"{crate}: could not read the crates.io index (HTTP {code})", True


def verdicts_of(member: rust_api.Member, postgres: Postgres) -> list[tuple[str, bool]]:
    """Give one crate its verdicts, asking the index when it is judged.

    Returns:
        Each verdict, and whether it is red.

    """
    crate = member.name
    if member.where == "none":
        return [(f"{crate}: publish = false, skipped", False)]
    if member.where != "any":
        elsewhere = f"published to {member.where}, not crates.io, not judged"
        return [(f"{crate}: {elsewhere}", False)]
    if not member.library:
        return [(f"{crate}: no library target, no API to judge, not judged", False)]
    unjudged = baseline(crate)
    if unjudged is not None:
        return [unjudged]
    if member.majors:
        return extension(member, postgres)
    return [ordinary(crate, postgres)]


def manifests() -> list[str] | Skip:
    """List the tracked Cargo.tomls the command works on: its first step.

    Returns:
        The paths, or the skip where none is tracked.

    """
    return selections.selected("cargo-manifests") or Skip("no Cargo.toml tracked")


def main(argv: list[str]) -> int:
    """Judge every published crate's API against its latest release.

    A workspace cargo cannot read ends the command at the launcher,
    with cargo's own status (#2444).

    Returns:
        0 when skipped, or every judged crate is clean.

    Raises:
        findings.RefusedError: cargo is missing, or a crate is red.

    """
    argparse.ArgumentParser(
        prog="belt semver-audit",
        description="Judge each published crate's API against crates.io",
    ).parse_args(argv)
    found = manifests()
    if isinstance(found, Skip):
        return skipped(found.why)
    if shutil.which("cargo") is None:
        raise findings.RefusedError(NO_CARGO)
    members = rust_api.population(cargo_workspace.workspace())
    postgres = Postgres(members)
    verdicts = [v for m in members for v in verdicts_of(m, postgres)]
    if not verdicts:
        return skipped("no crate in the workspace")
    for line, _ in verdicts:
        say(line)
    if any(red for _, red in verdicts):
        raise findings.RefusedError(
            "red — every crate above was judged; fix the API or bump the major"
        )
    return 0
