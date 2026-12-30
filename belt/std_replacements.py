"""The body of `audit:std-replacements`, run by its task (#3279).

Usage:
  belt std-replacements

No direct dependency of a Rust workspace that std or core now replaces,
by cargo-deny's `[bans.std-replacements]` check. No Cargo.lock tracked is
the skip.

audit:*, not lint:*: the list of replaced crates is upstream's
(github.com/embarkstudios/std-replacement-data), cloned while the check
runs and pinned by nothing, so a crate it gains fails unrelated work.
The gate runs offline and allows the finding (belt/deny_lint.py). Apart
from audit:deny too: that task is also a release's triage, and a
replaceable crate must never stop a release.

THE CHECK IS THE CANON'S, one table, the delivered
mise/deny-std-replacements.toml. It stands after the config every
cargo-deny task of the belt takes (belt/deny_config.py, #3861), so this one
judges every feature too, on the same targets. A repository's deny.toml
holds the lists of its tree alone, and none can turn the check off.

THE VERDICT IS READ FROM THE JSON, which cargo-deny writes to stderr,
and never from the exit status: cargo-deny logs a list it could not
fetch or load and exits 0 all the same (measured, 0.22.3). A diagnostic
of severity `error` with the check's own code is a finding on the
workspace's lock; one with another is lint:deny's to say. A `log` line of
level ERROR is a refusal, and so is a scan with no `summary` line:
nothing was judged.

ONE SCAN PER WORKSPACE, lint:deny's walk: every root is scanned past a
red one, and the task is red when any was.

Run in the repository's root, with cargo pinned and cargo-deny on
PATH; stdlib only.
"""

import argparse
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from belt import (
    decoded,
    deny_audit,
    deny_config,
    deny_lint,
    findings,
    pinned,
    tool_run,
    workflow_command,
)
from belt.skipped import Skip, skipped
from belt.tree import MISE

CHECK = MISE / "deny-std-replacements.toml"
SCAN = ("--format", "json", "check", "bans")
# What cargo-deny names the check's finding.
CODE = "replaced-in-std"


@dataclass(frozen=True)
class Scan:
    """What one run of cargo-deny wrote, as far as the verdict reads it."""

    found: tuple[str, ...]
    errors: tuple[str, ...]
    finished: bool


def line(source: bytes) -> tuple[object, dict[str, object]]:
    """Decode one line of cargo-deny's JSON.

    Returns:
        Its `type` and its `fields`.

    """
    entry = decoded.as_object(decoded.load_json(source), "the line")
    return entry.get("type"), decoded.as_object(entry.get("fields"), "fields")


def decode(output: bytes) -> Scan:
    """Decode cargo-deny's JSON, one object on each line.

    A line of another shape raises decoded's UndecodableError.

    Returns:
        The message of each diagnostic of severity `error` that names a
        replaced crate and of each log line of level ERROR, in order, and
        whether a summary came.

    """
    lines = [line(source) for source in decoded.lines(output)]

    def messages(kind: str, **wanted: str) -> tuple[str, ...]:
        return tuple(
            decoded.as_str(fields.get("message"), "fields.message")
            for each, fields in lines
            if each == kind and all(fields.get(k) == v for k, v in wanted.items())
        )

    return Scan(
        found=messages("diagnostic", severity="error", code=CODE),
        errors=messages("log", level="ERROR"),
        finished=any(kind == "summary" for kind, _ in lines),
    )


def judged(output: bytes, lock: str) -> tuple[str, ...]:
    """Read a scan's findings, where it judged anything.

    Returns:
        Each finding's message.

    Raises:
        findings.RefusedError: cargo-deny logged an error, wrote no
            summary, or wrote what is not its JSON; on `lock`.

    """
    try:
        scan = decode(output)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"the output is not cargo-deny's JSON: {err}", subject=lock
        ) from err
    if scan.errors:
        raise findings.RefusedError(
            "cargo-deny logged an error, so nothing was judged",
            [said for error in scan.errors for said in decoded.lines(error)],
            subject=lock,
        )
    if not scan.finished:
        raise findings.RefusedError(
            "cargo-deny wrote no summary: the scan did not finish", subject=lock
        )
    return scan.found


def audit_root(manifest: str, built: list[str], scratch: Path) -> bool:
    """Scan one workspace against the upstream list.

    A file beside it that is not lists alone is `deny_config.repository`'s
    refusal, a scan that judged nothing `judged`'s, and a cargo-deny that
    cannot be started `tool_run.unstarted`'s.

    Returns:
        True when no crate of it is replaced; False when one is, or
        cargo could not fetch the root, its words above.

    """
    document = deny_config.repository(manifest, built) + CHECK.read_bytes()
    config = deny_config.write(document, scratch / CHECK.name)
    on = ("--manifest-path", manifest)
    if deny_lint.run(pinned.toolchain("cargo"), "fetch", "--locked", "--quiet", *on):
        return False
    # The status is 0 for a list that was never read, so it is no verdict.
    command = [*deny_lint.DENY, *on, "--config", str(config), *SCAN]
    try:
        scan = subprocess.run(command, stderr=subprocess.PIPE)
    except OSError as err:
        tool_run.unstarted(err, deny_lint.DENY[0])
    lock = deny_config.beside(manifest, "Cargo.lock")
    found = judged(scan.stderr, lock)
    for message in found:
        findings.finding(lock, message)
    workflow_command.say(
        f"{findings.task_name()}: {lock}: {len(found)} replaced crate(s)"
    )
    return not found


def main(argv: list[str]) -> int:
    """Scan every workspace of the tree, past a red one.

    Returns:
        The walk's status, 0 when no Cargo.lock is tracked.

    """
    argparse.ArgumentParser(
        prog="belt std-replacements",
        description="Find the crates of each workspace std replaces",
    ).parse_args(argv)
    found = deny_audit.locks()
    if isinstance(found, Skip):
        return skipped(found.why)
    roots, built = deny_lint.workspaces(), deny_config.targets()
    with tempfile.TemporaryDirectory() as scratch:
        return deny_lint.walked(
            roots, lambda root: audit_root(root, built, Path(scratch))
        )
