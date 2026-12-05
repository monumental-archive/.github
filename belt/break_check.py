"""A pull request's title against what the change breaks (#1906).

Usage:
  belt break-check

The body of `break:check`, which the gate's test leg runs on a pull
request ("The title declares what the change breaks", ci.yml). The
task keeps its guard (a tracked Cargo.toml), its skip message and the
call; everything after the guard is here.

WHY. A release's number comes from its commit types, and a commit's
type is its pull request's title. edtf#289 removed the `pg14` feature
under `feat(postgres): drop Postgres 14`, its body said "This is not
breaking", and the Release PR proposed v1.4.0 where cargo's rules say
2.0.0. `audit:semver` saw it days later, on a schedule, somewhere that
cannot refuse a merge. So each pull request is measured against its
own base, and a break its title and body do not declare is red on the
pull request, where editing the title is the remedy. A release's
number is the largest claim in its range: if every merged change
declares its own break, the number is right.

THE DECLARATION is read the way the release engine will read the
squash commit: the title is the subject, the body follows. A change is
declared breaking when the title's header carries `!` right before its
`: ` (`type!:` or `type(scope)!:`), as stele's `internal/convcommit`
reads §13; or when `squash_message.breaking` (#1924) finds a
`BREAKING CHANGE` or `BREAKING-CHANGE` footer in the body, read line by
line as stele reads §10. tests/test_break_check.py runs the belt's
stele over the same messages and asserts it files exactly these under
"Breaking". Declared, nothing is measured. `PR_TITLE` (unset is red by
name) and `PR_BODY` come from the environment, as the gate step sets
them.

THE BASE IS HEAD^1. The gate checks out the pull request's merge
commit, whose first parent is the commit the change lands on; the
event's `base.sha` can lag it. A HEAD without exactly two parents is
red by name. The base tree is `git archive HEAD^1`, in a scratch
directory outside the checkout.

THE POPULATION is belt/rust_api.py's, shared with audit:semver, read
for the base and for the head: a crate is judged when it may be
published (`publish` is not false) and has a library target.

EVERY MEASUREMENT IS MADE BEFORE THE VERDICT — the belt's two
measurements of a public surface:

  - a judged crate in the base and not in the head: a break;
  - a judged crate in the head and not in the base: new, nothing to
    break;
  - an ordinary crate in both: cargo-semver-checks against HEAD^1 at
    `--release-type minor`, which measures breaks, not additions, and
    whatever the crate's version (measured, docs/tooling-verdicts.md).
    Exit 0 is no break, 100 is a break, anything else is "could not be
    measured" — red, never a pass. CARGO_TARGET_DIR is outside the
    checkout: inside it, the tool's own baseline clone under `target/`
    makes the second run's package ambiguous (measured);
  - a pgrx crate in both: each `[features]` key of the base that the
    head lacks — its Rust API is not built (2.5 minutes per major); an
    extension's contract is the features it is built with and its SQL;
  - each `schema.snapshot.sql` tracked in the base: each line the head's
    lacks, and a file the head no longer tracks. An added line is not.

Run in the repository's root, with git and cargo on PATH; stdlib only.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    archives,
    decoded,
    findings,
    rust_api,
    squash_message,
    tracked,
    typed_std,
)
from belt.rust_task import NO_CARGO

if TYPE_CHECKING:
    from collections.abc import Sequence

LABEL = "break:check"
UNSET = (
    "PR_TITLE is unset — the gate step sets it from the pull request, and"
    " without it there is no declaration to hold"
)
REMEDY = (
    "red — the change breaks what the base offered and the title does not"
    " say so: declare it in the TITLE (type(scope)!: …) or with a"
    " 'BREAKING CHANGE: ' footer in the BODY, and the release notes then"
    " list it"
)
UNMEASURED = (
    "red — a crate above could not be measured, and an unmeasured crate is never a pass"
)
METADATA = ("metadata", "--no-deps", "--format-version", "1", "--locked")
SNAPSHOT = "schema.snapshot.sql"
# cargo-semver-checks' statuses: no break, and a break.
CLEAN = 0
BROKEN = 100
MERGE_PARENTS = 2


def declared(title: str, body: str) -> bool:
    """Read a title and body as the squash commit stele will read.

    Returns:
        True when the header carries `!` or the body a breaking footer.

    """
    prefix, colon, _ = title.partition(": ")
    if colon and prefix.endswith("!"):
        return True
    return bool(squash_message.breaking(body.replace("\r", "")))


def say(line: str) -> None:
    """Print one of the task's lines, before any command's own output."""
    print(f"{LABEL}: {line}", flush=True)


def git(*args: str) -> bytes:
    """Run git in the checkout, reading what it prints.

    Returns:
        Its standard output.

    """
    return subprocess.run(
        [typed_std.on_path("git"), *args], capture_output=True, check=True
    ).stdout


def parents() -> int:
    """Count HEAD's parents.

    Returns:
        The number of parents of HEAD.

    """
    return len(git("rev-list", "--parents", "-n", "1", "HEAD").split()) - 1


def cargo_metadata(cargo: str, where: Path | None) -> tuple[int, object]:
    """Read cargo's account of the workspace at `where`.

    Returns:
        cargo's status, and the decoded document when it is 0.

    """
    done = subprocess.run(
        [cargo, *METADATA],
        cwd=where,
        stdout=subprocess.PIPE,
        check=False,  # pragma: no mutate -- a None or absent check is False too
    )
    if done.returncode != 0:
        return done.returncode, None
    return 0, decoded.load_json(done.stdout)


def features(document: object, crate: str) -> list[str]:
    """Take a workspace member's `[features]` keys, as `jq keys` lists them.

    Returns:
        The keys, sorted; none when no member has that name.

    """
    raw = decoded.as_object(document, "the metadata")
    members = set(decoded.as_array(raw.get("workspace_members", []), "members"))
    keys: list[str] = []
    for index, value in enumerate(decoded.as_array(raw.get("packages"), "packages")):
        package = decoded.as_object(value, f"packages[{index}]")
        if package.get("name") == crate and package.get("id") in members:
            keys += sorted(decoded.as_object(package.get("features", {}), crate))
    return keys


def judged(members: Sequence[rust_api.Member]) -> set[str]:
    """Name the members whose API is judged.

    Returns:
        Each member that may be published and has a library target.

    """
    return {m.name for m in members if m.where != "none" and m.library}


class Verdict:
    """What the measurements found, said once every one is made."""

    def __init__(self) -> None:
        """Start with nothing found."""
        self.breaks: list[tuple[str, str]] = []
        self.unmeasured: list[tuple[str, str]] = []
        self.said: list[str] = []


def measure(
    member: rust_api.Member,
    base: tuple[object, set[str]],
    head: object,
    verdict: Verdict,
    target: Path,
) -> None:
    """Measure one member of the head against the base."""
    name = member.name
    if member.where == "none":
        verdict.said.append(f"{name}: publish = false, not judged")
        return
    if not member.library:
        verdict.said.append(f"{name}: no library target, not judged")
        return
    base_document, judged_base = base
    if name not in judged_base:
        verdict.said.append(f"{name}: new, nothing to break")
        return
    if member.majors:
        kept = set(features(head, name))
        lost = [f for f in features(base_document, name) if f not in kept]
        verdict.breaks += [(name, f"feature {feature} removed") for feature in lost]
        if not lost:
            verdict.said.append(f"{name}: every feature of the base kept")
        return
    say(f"measuring {name} against HEAD^1")
    status = subprocess.run(
        [
            typed_std.on_path("cargo-semver-checks"),
            "check-release",
            "-p",
            name,
            "--baseline-rev",
            "HEAD^1",
            "--release-type",
            "minor",
        ],
        env={**os.environ, "CARGO_TARGET_DIR": str(target)},
        check=False,  # pragma: no mutate -- a None or absent check is False too
    ).returncode
    if status == CLEAN:
        verdict.said.append(f"{name}: no break")
    elif status == BROKEN:
        verdict.breaks.append((name, "cargo-semver-checks measured a break (above)"))
    else:
        verdict.unmeasured.append((
            name,
            f"could not be measured (cargo-semver-checks exited {status})",
        ))


def lines(text: bytes) -> list[str]:
    """Split a file into its lines, as awk reads records.

    Returns:
        Each line, without its newline.

    """
    split = os.fsdecode(text).split("\n")
    return split if split[-1] else split[:-1]


def snapshots(verdict: Verdict) -> None:
    """Hold each schema snapshot the base tracks to the head's."""
    listed = lines(git("ls-tree", "-r", "--name-only", "HEAD^1"))
    for snapshot in listed:
        if snapshot != SNAPSHOT and not snapshot.endswith(f"/{SNAPSHOT}"):
            continue
        if not tracked.has(snapshot):
            verdict.breaks.append((snapshot, "tracked in the base and not in the head"))
            continue
        kept = set(lines(git("show", f"HEAD:{snapshot}")))
        lost = [
            line
            for line in lines(git("show", f"HEAD^1:{snapshot}"))
            if line and line not in kept
        ]
        verdict.breaks += [(snapshot, f"lost {line}") for line in lost]
        if not lost:
            verdict.said.append(f"{snapshot}: every line of the base kept")


def workspaces(cargo: str, scratch: Path) -> tuple[int, object, object]:
    """Read cargo's account of the head and of HEAD^1's tree.

    The base tree is `git archive HEAD^1`, in the scratch directory.

    Returns:
        cargo's status, then the base's document (None when the base
        has no Cargo.toml) and the head's.

    """
    base = scratch / "base"  # pragma: no mutate -- a scratch name only this reads
    base.mkdir()
    archives.extract(git("archive", "HEAD^1"), base)
    status, head = cargo_metadata(cargo, None)
    if status != 0 or not (base / "Cargo.toml").is_file():
        return status, None, head
    status, base_document = cargo_metadata(cargo, base)
    return status, base_document, head


def say_verdict(verdict: Verdict) -> int:
    """Say every verdict, then each finding and its remedy.

    Returns:
        1 when a crate broke or was not measured, else 0.

    """
    for line in verdict.said:
        say(line)
    for subject, message in [*verdict.unmeasured, *verdict.breaks]:
        findings.finding(subject, message)
    if verdict.breaks:
        findings.finding("", REMEDY)
    if verdict.unmeasured:
        findings.finding("", UNMEASURED)
    if verdict.breaks or verdict.unmeasured:
        return 1
    if not verdict.said:
        say("no crate or schema snapshot to hold")
    return 0


def judge(cargo: str, scratch: Path) -> int:
    """Measure the head against HEAD^1, and say the verdict.

    Returns:
        0 when nothing broke undeclared and every crate was measured;
        cargo's own status when it cannot read a workspace.

    """
    status, base_document, head = workspaces(cargo, scratch)
    if status != 0:
        return status
    base_members = [] if base_document is None else rust_api.population(base_document)
    head_members = rust_api.population(head)
    judged_base, judged_head = judged(base_members), judged(head_members)
    verdict = Verdict()
    # In the base's own order, so the verdict reads the same every run.
    verdict.breaks = [
        (m.name, "judged in the base and not in the head — crate removed or renamed")
        for m in base_members
        if m.name in judged_base and m.name not in judged_head
    ]
    for member in head_members:
        measure(
            member,
            (base_document, judged_base),
            head,
            verdict,
            scratch / "target",  # pragma: no mutate -- a scratch name only cargo reads
        )
    snapshots(verdict)
    return say_verdict(verdict)


def main(argv: list[str]) -> int:
    """Hold the pull request in the environment to what it breaks.

    Returns:
        0 when declared, or nothing broke undeclared; 1 when red; cargo's
        own status when it cannot read a workspace.

    """
    argparse.ArgumentParser(
        prog="belt break-check",
        description="Hold a pull request's title to what the change breaks",
    ).parse_args(argv)
    title = os.environ.get("PR_TITLE")
    if title is None:
        findings.finding("", UNSET)
        return 1
    body = os.environ.get(
        "PR_BODY",
        "",  # pragma: no mutate -- an unset body declares nothing; nor does XXXX
    )
    if declared(title, body):
        say("declared breaking, nothing to hold")
        return 0
    count = parents()
    if count != MERGE_PARENTS:
        findings.finding(
            "",
            f"HEAD has {count} parent(s), not 2 — the gate checks out the pull"
            " request's merge commit, whose first parent is the base it is"
            " measured against",
        )
        return 1
    cargo = shutil.which("cargo")
    if cargo is None:
        findings.finding("", NO_CARGO)
        return 1
    with tempfile.TemporaryDirectory() as scratch:
        return judge(cargo, Path(scratch))
