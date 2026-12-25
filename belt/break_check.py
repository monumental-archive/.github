"""A pull request's title against what the change breaks (#1906).

Usage:
  belt break-check

The whole body of `break:check`, which the gate's test leg runs on a
pull request ("The title declares what the change breaks", ci.yml). A
tree that tracks no Cargo.toml, with no compatibility record in it or
in its base, is its skip, said before the title is read (#2706).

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

THE DECLARATION is the release engine's to read, so it is asked:
`stele derive commit` is handed the title, a blank line and the body,
as the pull request states them, and the change is declared breaking
when it answers `breaking=true` (#3221). No rule of what a header or a
footer is stands here. A title that is not conventional declares
nothing, whatever its body holds, since the engine reads no footer
under one. A belt with no stele, and a stele that fails, are red by
name. Declared, nothing is measured. `PR_TITLE` (unset is red by name)
and `PR_BODY` come from the environment, as the gate step sets them.

THE BASE IS HEAD^1. The gate checks out the pull request's merge
commit, whose first parent is the commit the change lands on; the
event's `base.sha` can lag it. A HEAD without exactly two parents is
red by name. The base tree is `git archive HEAD^1`, in a scratch
directory outside the checkout.

THE POPULATION is belt/rust_api.py's, shared with audit:semver, read
for the base and for the head: a crate is judged when it may be
published (`publish` is not false) and has a library target.

A COMPATIBILITY RECORD is a tracked file whose name contains
`.snapshot.`: one promise a line, whatever wrote it
(belt/stele_derive.py). A line ends at LF, CR or CRLF, as the engine
reads it, and an empty one is no promise. A repository with a record and
no Cargo.toml is held to its records, and cargo is not asked for.

EVERY MEASUREMENT IS MADE BEFORE THE VERDICT — the belt's two
measurements of a crate's public surface, then the records:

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
  - each record the change touches: each line of the base's that the
    head's lacks, and a record the head no longer tracks. An added line,
    a new record and a new order are not. The question is whether this
    change lost a line; whether the release did is the engine's
    (`stele derive`, `--compat-record`).

Run in the repository's root, with git and stele on PATH, and cargo
where a Cargo.toml is tracked; stdlib only.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    archives,
    cargo_workspace,
    decoded,
    findings,
    inputs,
    rust_api,
    selections,
    stele_derive,
    stele_findings,
    tracked,
)
from belt.rust_task import NO_CARGO
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Sequence

LABEL = "break:check"
REMEDY = (
    "red — the change breaks what the base offered and the title does not"
    " say so: declare it in the TITLE (type(scope)!: …) or with a"
    " 'BREAKING CHANGE: ' footer in the BODY, and the release notes then"
    " list it"
)
UNMEASURED = (
    "red — a crate above could not be measured, and an unmeasured crate is never a pass"
)
# cargo-semver-checks' statuses: no break, and a break.
CLEAN = 0
BROKEN = 100
MERGE_PARENTS = 2


def declared(title: str, body: str) -> bool:
    """Ask stele whether the squash commit will declare a break.

    The message is written byte for byte as the pull request states it:
    a carriage return in the body is the engine's to read (#2457).

    Returns:
        True when stele reads the message as breaking.

    Raises:
        findings.RefusedError: there is no stele on PATH, or it failed:
            its status and its own words.

    """
    if shutil.which("stele") is None:
        raise findings.RefusedError(stele_findings.NO_STELE)
    with tempfile.NamedTemporaryFile() as message:
        message.write(os.fsencode(f"{title}\n\n{body}"))
        message.flush()
        done = subprocess.run(
            ["stele", "derive", "commit", "--message-file", message.name],
            capture_output=True,
        )
    if done.returncode != 0:
        raise findings.RefusedError(
            f"stele derive commit exited {done.returncode}",
            os.fsdecode(done.stderr).splitlines(),
            status=done.returncode,
        )
    return b"breaking=true" in done.stdout.splitlines()


def say(line: str) -> None:
    """Print one of the task's lines, before any command's own output."""
    print(f"{LABEL}: {line}", flush=True)


def parents() -> int:
    """Count HEAD's parents.

    Returns:
        The number of parents of HEAD.

    """
    command = ["rev-list", "--parents", "-n", "1", "HEAD"]
    return len(tracked.answer("read HEAD's parents", command).split()) - 1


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


@dataclass
class Verdict:
    """What the measurements found, said once every one is made.

    It opens on the crates the head no longer judges, the first breaks.
    """

    breaks: list[tuple[str, str]]
    unmeasured: list[tuple[str, str]] = field(default_factory=list)
    said: list[str] = field(default_factory=list)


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
            "cargo-semver-checks",
            "check-release",
            "-p",
            name,
            "--baseline-rev",
            "HEAD^1",
            "--release-type",
            "minor",
        ],
        env={**os.environ, "CARGO_TARGET_DIR": str(target)},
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


def shown(name: str) -> bytes:
    """Read a file as a commit holds it.

    Returns:
        Its content.

    """
    return tracked.answer(f"read {name}", ["show", name])


def recorded() -> bool:
    """Say whether the head or its base holds a compatibility record.

    Returns:
        True when either does: a record the change removed is held too.

    """
    command = ["ls-files", "--with-tree=HEAD^1", "--", stele_derive.RECORDS]
    return bool(tracked.answer("list the head's and the base's records", command))


def snapshots(verdict: Verdict) -> None:
    """Hold each compatibility record the change touches to the base's."""
    command = [
        "diff-tree",
        "-r",
        "--no-renames",
        "--name-status",
        "-z",
        "HEAD^1",
        "HEAD",
        "--",
        stele_derive.RECORDS,
    ]
    # git's listing is each record's status, then its name.
    touched = iter(
        tracked.split(tracked.answer("compare the records with the base's", command))
    )
    for status in touched:
        snapshot = next(touched)
        if status == "A":
            verdict.said.append(f"{snapshot}: new, nothing to break")
            continue
        if status == "D":
            verdict.breaks.append((snapshot, "tracked in the base and not in the head"))
            continue
        # The bytes' lines, as the engine ends them: a str's end at \f and \v too.
        kept = set(shown(f"HEAD:{snapshot}").splitlines())
        lost = [
            os.fsdecode(line)
            for line in shown(f"HEAD^1:{snapshot}").splitlines()
            if line and line not in kept
        ]
        verdict.breaks += [(snapshot, f"lost {line}") for line in lost]
        if not lost:
            verdict.said.append(f"{snapshot}: every line of the base kept")


def workspaces(scratch: Path) -> tuple[object, object]:
    """Read cargo's account of the head and of HEAD^1's tree.

    The base tree is `git archive HEAD^1`, in the scratch directory. A
    read that fails ends the command at the launcher (#2444).

    Returns:
        The base's document (None when the base has no Cargo.toml) and
        the head's.

    """
    base = scratch / "base"  # pragma: no mutate -- a scratch name only this reads
    base.mkdir()
    command = ["archive", "--format=tar.gz", "HEAD^1"]
    archives.extract(tracked.answer("archive the base", command), base)
    head = cargo_workspace.workspace()
    if not (base / "Cargo.toml").is_file():
        return None, head
    return cargo_workspace.workspace(cwd=base), head


def say_verdict(verdict: Verdict) -> None:
    """Say every verdict, then each refusal and its remedy.

    Raises:
        ExceptionGroup: a crate broke or was not measured; one
            `findings.RefusedError` per crate, then each remedy.

    """
    for line in verdict.said:
        say(line)
    refused = [
        findings.RefusedError(message, subject=subject)
        for subject, message in [*verdict.unmeasured, *verdict.breaks]
    ]
    if verdict.breaks:
        refused.append(findings.RefusedError(REMEDY))
    if verdict.unmeasured:
        refused.append(findings.RefusedError(UNMEASURED))
    if refused:
        raise ExceptionGroup("the change breaks or was not measured", refused)
    if not verdict.said:
        say("no crate or changed record to hold")


def crates(scratch: Path) -> Verdict:
    """Measure the head's crates against HEAD^1's.

    A workspace cargo cannot read ends the command at the launcher,
    with cargo's own status (#2444).

    Returns:
        What the measurements found.

    """
    base_document, head = workspaces(scratch)
    base_members = [] if base_document is None else rust_api.population(base_document)
    head_members = rust_api.population(head)
    judged_base, judged_head = judged(base_members), judged(head_members)
    # In the base's own order, so the verdict reads the same every run.
    verdict = Verdict([
        (m.name, "judged in the base and not in the head — crate removed or renamed")
        for m in base_members
        if m.name in judged_base and m.name not in judged_head
    ])
    for member in head_members:
        measure(
            member,
            (base_document, judged_base),
            head,
            verdict,
            scratch / "target",  # pragma: no mutate -- a scratch name only cargo reads
        )
    return verdict


def main(argv: list[str]) -> int:
    """Hold the pull request in the environment to what it breaks.

    No tracked Cargo.toml and no compatibility record is the skip. Then
    stele reads the title and body: a declared break ends the run before
    anything is measured. A HEAD that is not a merge commit and a
    missing cargo, which only a tracked Cargo.toml asks for, are each
    named, both in one run. PR_TITLE unset ends the command in the
    reader's refusal.

    Returns:
        0 when skipped, declared, or nothing broke undeclared.

    Raises:
        ExceptionGroup: HEAD is not a merge commit or cargo is missing,
            each said; or `say_verdict`'s refusals.

    """
    argparse.ArgumentParser(
        prog="belt break-check",
        description="Hold a pull request's title to what the change breaks",
    ).parse_args(argv)
    rust = selections.selected("cargo-manifests")
    if not rust and not recorded():
        return skipped("no Cargo.toml or compatibility record tracked")
    title = inputs.stated(
        "PR_TITLE",
        "the gate step sets it from the pull request, and without it there is"
        " no declaration to hold",
    )
    if declared(title, os.environ.get("PR_BODY", "")):
        say("declared breaking, nothing to hold")
        return 0
    count = parents()
    refused: list[findings.RefusedError] = []
    if count != MERGE_PARENTS:
        refused.append(
            findings.RefusedError(
                f"HEAD has {count} parent(s), not 2 — the gate checks out the pull"
                " request's merge commit, whose first parent is the base it is"
                " measured against"
            )
        )
    if rust and shutil.which("cargo") is None:
        refused.append(findings.RefusedError(NO_CARGO))
    if refused:
        raise ExceptionGroup("HEAD or cargo cannot be measured", refused)
    with tempfile.TemporaryDirectory() as scratch:
        verdict = crates(Path(scratch)) if rust else Verdict([])
    snapshots(verdict)
    say_verdict(verdict)
    return 0
