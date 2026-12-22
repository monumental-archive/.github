"""Drop zizmor's findings on the org signer's pins (#1152, #1340).

`audit:actions` runs zizmor online, and two of its audits report the
org signer's pins for facts that are true and are not defects:

- `stale-action-refs` (since zizmor 1.32) reports every `uses:` pinned
  to a commit that no tag points at. The signer is never tagged, by
  design: the SHA is its whole identity (`mise/pinact.yaml`).
- `ref-version-mismatch` reports a `# main` comment whenever the
  signer's `main` has moved past the pinned commit. `# main` says the
  commit is on `main`, not that it is `main`'s head; how far behind a
  pin may fall is Renovate's and the pin audit's question, not this one.

The exemption lives here, keyed on the signer's identity, because every
other place was measured or ruled out on #1152: a second comment on the
`uses:` line hides the reference from Renovate, a `zizmor.yml` ignore
for either rule hides a real third-party finding, and `file:line` rots.

A finding is dropped only when BOTH hold: its audit is one of those
two, and every reference it names belongs to the signer's repository.
Each audit carries its reference in a different location, as zizmor
1.32.0 emitted them on the canon: `stale-action-refs` in its Primary
location (`concrete.feature` is `owner/repo[/path]@ref`), and
`ref-version-mismatch` in its Hidden location, whose feature is the
whole job or step and whose `uses:` lines carry the reference (its
Primary feature is the comment, `main`). A finding that names no
reference is kept, so a change in zizmor's output reds rather than
hides.

Usage:
  belt zizmor-signer [<zizmor's arguments>...]

reads the tracked workflows (belt/selections.py), and with none says
it skipped; reads the signer's workflow from the canon's identity
(`signer-workflow`, belt/identity.py); and runs `zizmor --format=json
<arguments> <workflows>` once (#1955), its stderr passed through
unchanged, and decodes the finding array it writes to stdout.
Every finding zizmor did not ignore is read whole, the signer's too,
before any is judged: a finding not of zizmor's shape is refused, so
it can neither be dropped nor recorded. Each finding that remains
after the drop goes through
belt/findings.py: the subject is its first location's file, the
message `<ident>: <the first line of the feature of the first Primary
location, trimmed>` (the owner's ruling on #1955: `desc` is one text
per audit, so it is no identity; Hidden and Related locations are
context, and a finding with no Primary location is refused), the
detail its `desc`, its severity and each location as
`<file>:<line>: <annotation>`. The line is never in the subject or the
message, so an edit above a finding does not make it new. There is
no second, human-mode run: the records print the findings.

FAIL CLOSED ON BLINDNESS (#310 finding 3): without GH_TOKEN zizmor
silently degrades to offline, skipping every audit `audit:actions`
exists to run, and still exits 0. So no GH_TOKEN is a finding and 1
before zizmor runs, and zizmor's own offline-degradation line on stderr
is a finding and 1 after: a present but rejected token degrades the
same way, and only zizmor knows.

The exit status is zizmor's own: 0 when nothing remains (a run whose
findings were all the signer's is clean), its 10-14 by severity when
findings remain (1 when it said 0 and findings remain), and any other
status, zizmor failing, with no report read. The refusals exit 1, each
by name and a finding of its own, none of the report's (#1934): no
zizmor on PATH, a signer declaration naming no repository, and output
that is not zizmor's finding array, named by its place in that array
(`findings[<n>]`). A zizmor pin whose report moves turns the task red
until this moves with it.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass

from belt import decoded, findings, identity, selections
from belt.decoded import UndecodableError
from belt.skipped import Skip, skipped
from belt.typed_std import required

EXIT_REFUSED = 1
# zizmor's statuses for a run with findings, one per severity.
FINDINGS = range(10, 15)
# What zizmor prints on stderr when it has dropped to offline.
OFFLINE = b"running in offline mode"

# Each exempt audit, the location kind that carries its reference, and
# why the finding is true but not a defect on the signer.
AUDITS = {
    "stale-action-refs": (
        "Primary",
        "is never tagged by design, mise/pinact.yaml",
    ),
    "ref-version-mismatch": (
        "Hidden",
        "is pinned on `# main`, which names the branch, not its head",
    ),
}
# A `uses:` key at the start of a line, optionally a sequence item; a
# `uses:` inside a comment or prose is not a reference.
USES = re.compile(r"""^\s*(?:-\s+)?uses:\s*["']?([^\s"'#]+)""", re.MULTILINE)
# The `owner/repo` a reference or a workflow path begins with, in
# GitHub's grammar: an owner is letters, digits and hyphens, so a local
# `./` call and a `docker://` image name none.
REPOSITORY = re.compile(r"([A-Za-z0-9-]+/[A-Za-z0-9._-]+)(?:[/@]|\Z)")


def location_references(feature: str) -> list[str]:
    """Return the references one location's feature carries.

    Returns:
        The feature itself when it is a bare `owner/repo[/path]@ref`;
        otherwise the value of each `uses:` line in it that has an `@`.

    """
    text = feature.strip()
    if "@" in text and not any(c.isspace() for c in text):
        return [text]
    found = (required(m, 1) for m in USES.finditer(feature))
    return [ref for ref in found if "@" in ref]


def repository(reference: str) -> str | None:
    """Return the `owner/repo` a reference or a workflow path is in, lowercased.

    Returns:
        The repository, or None when it names no owner and repository.

    """
    named = REPOSITORY.match(reference)
    return required(named, 1).lower() if named else None


def signer_repository(workflow: str) -> str:
    """Return the signer's `owner/repo` from its declared workflow path.

    Returns:
        The repository the path begins with, lowercased.

    Raises:
        findings.RefusedError: the declaration names no owner and repository.

    """
    repo = repository(workflow)
    if repo is None:
        raise findings.RefusedError(
            f"signer-workflow {workflow!r} names no owner/repository"
        )
    return repo


@dataclass(frozen=True)
class Place:
    """One location of a finding, as the record reads it."""

    path: str  # the file
    line: str  # `<file>:<line>: <annotation>`
    kind: str  # Primary marks the location at fault; the rest are context
    feature: str  # the source the location covers


def place(item: object, where: str) -> Place:
    """Read one location: its file, line and annotation, kind and source.

    Returns:
        The location; zizmor's rows count from 0, its lines from 1.

    """
    location = decoded.as_object(item, where)
    symbolic = decoded.as_object(location.get("symbolic"), f"{where}: symbolic")
    key = decoded.as_object(symbolic.get("key"), f"{where}: symbolic.key")
    local = decoded.as_object(key.get("Local"), f"{where}: symbolic.key.Local")
    path = decoded.as_str(local.get("verbatim_path"), f"{where}: verbatim_path")
    note = decoded.as_str(symbolic.get("annotation"), f"{where}: annotation")
    concrete = decoded.as_object(location.get("concrete"), f"{where}: concrete")
    span = decoded.as_object(concrete.get("location"), f"{where}: location")
    start = decoded.as_object(span.get("start_point"), f"{where}: start_point")
    row = decoded.as_int(start.get("row"), f"{where}: start_point.row")
    feature = decoded.as_str(concrete.get("feature"), f"{where}: feature")
    kind = decoded.as_str(symbolic.get("kind"), f"{where}: symbolic.kind")
    return Place(path, f"{path}:{row + 1}: {note}", kind, feature)


@dataclass(frozen=True)
class Finding:
    """One finding zizmor did not ignore, read whole."""

    ident: str  # the audit's name as the report writes it
    desc: str  # one text per audit
    severity: str
    places: tuple[Place, ...]  # in zizmor's order
    primary: Place  # the first location zizmor marks at fault

    def references(self) -> list[str]:
        """Return the references the finding names, read where its audit puts them.

        Returns:
            The references in every location of the kind the finding's
            audit carries them in; empty for an audit not exempt here.

        """
        if self.ident not in AUDITS:
            return []
        kind = AUDITS[self.ident][0]
        return [
            ref
            for p in self.places
            if p.kind == kind
            for ref in location_references(p.feature)
        ]

    def on_signer(self, signer: str) -> bool:
        """Report whether the finding is an exempt audit on the signer.

        Returns:
            True only when the audit is exempt here and it names at
            least one reference, every one in the signer's repository.

        """
        refs = self.references()
        return bool(refs) and all(repository(ref) == signer for ref in refs)

    def message(self) -> str:
        """Write the finding's message (owner's ruling on #1955).

        zizmor's `desc` is one text per audit, so two findings of an
        audit in one file would read the same; the first line of the
        feature of its first Primary location, the source zizmor marks
        at fault, tells them apart. Hidden and Related locations are
        context.

        Returns:
            `<ident>: <the feature's first line, trimmed>`.

        """
        first = next(iter(self.primary.feature.splitlines()), "")
        return f"{self.ident}: {first.strip()}"

    def record(self) -> None:
        """Record the finding: its first location's file, its message, its detail."""
        findings.finding(
            self.places[0].path,
            self.message(),
            (self.desc, f"severity: {self.severity}", *(p.line for p in self.places)),
        )


def finding(item: object, where: str) -> Finding | None:
    """Read one finding whole, unless zizmor ignored it.

    Returns:
        The finding; None when zizmor marked it `ignored: true`.

    Raises:
        UndecodableError: the finding is not of the shape read here.

    """
    found = decoded.as_object(item, where)
    if found.get("ignored") is True:
        return None
    ident = decoded.as_str(found.get("ident"), f"{where}: ident")
    desc = decoded.as_str(found.get("desc"), f"{where}: desc")
    judged = decoded.as_object(found.get("determinations"), f"{where}: determinations")
    severity = decoded.as_str(judged.get("severity"), f"{where}: severity")
    listed = decoded.as_array(found.get("locations"), f"{where}: locations")
    if not listed:
        raise UndecodableError(f"{where}: locations is empty")
    places = tuple(place(p, f"{where}: locations[{at}]") for at, p in enumerate(listed))
    primary = next((p for p in places if p.kind == "Primary"), None)
    if primary is None:
        raise UndecodableError(f"{where}: no location is Primary")
    return Finding(ident, desc, severity, places, primary)


def read(stdout: bytes) -> list[Finding]:
    """Decode zizmor's array, every finding it did not ignore read whole.

    Output that is not zizmor's finding array ends in the reader's
    UndecodableError, naming the place that is not.

    Returns:
        The findings, in zizmor's order.

    """
    listed = decoded.as_array(decoded.load_json(stdout), "findings")
    read_all = (finding(f, f"findings[{at}]") for at, f in enumerate(listed))
    return [f for f in read_all if f is not None]


@dataclass(frozen=True)
class Ran:
    """What one zizmor run gave back."""

    status: int
    stdout: bytes
    stderr: bytes


def run_zizmor(args: list[str]) -> Ran:
    """Run zizmor once in its JSON mode.

    Returns:
        Its status, stdout and stderr.

    """
    ran = subprocess.run(["zizmor", "--format=json", *args], capture_output=True)
    return Ran(ran.returncode, ran.stdout, ran.stderr)


def judge(task: str, ran: Ran, signer: str) -> int:
    """Drop the signer's findings, record the rest.

    Returns:
        0 when nothing remains, zizmor's status when findings do, and
        EXIT_REFUSED when findings remain under a status that names none.

    Raises:
        findings.RefusedError: the report is not one read here, with
            zizmor's status in its words.

    """
    try:
        found = read(ran.stdout)
    except UndecodableError as err:
        raise findings.RefusedError(
            f"zizmor exited {ran.status}: the output is not zizmor's report: {err}",
            status=EXIT_REFUSED,
        ) from err
    dropped: Counter[str] = Counter()
    remain: list[Finding] = []
    for each in found:
        if each.on_signer(signer):
            dropped[each.ident] += 1
        else:
            remain.append(each)
    for audit, (_, why) in AUDITS.items():
        # On stdout before the records on stderr, so a log keeps the order.
        print(
            f"{task}: {dropped[audit]} {audit} finding(s) on the signer dropped"
            f" ({signer} {why})",
            flush=True,
        )
    for each in remain:
        each.record()
    if not remain:
        return 0
    idents = sorted({f.ident for f in remain})
    # The count, beside the records that say each one: not a finding of
    # its own, so on stdout with the dropped counts (#1934 rule 4).
    print(f"{task}: {len(remain)} finding(s) remain: {', '.join(idents)}")
    return ran.status if ran.status in FINDINGS else EXIT_REFUSED


def audited(signer: str, args: list[str]) -> int:
    """Run zizmor online, drop the signer's findings, record the rest.

    Returns:
        zizmor's status; 0 when nothing remains; EXIT_REFUSED when
        findings remain under a status that names none.

    Raises:
        findings.RefusedError: a blind run (no GH_TOKEN, or zizmor
            degraded to offline), no zizmor, or a report not read here.

    """
    if not os.environ.get("GH_TOKEN"):
        raise findings.RefusedError(
            "GH_TOKEN is unset — the offline run skips every",
            ["API-backed audit this task exists for; refusing to pass blind"],
        )
    try:
        ran = run_zizmor(args)
    except FileNotFoundError as err:
        raise findings.RefusedError("zizmor is not on PATH") from err
    sys.stderr.write(ran.stderr.decode(errors="replace"))
    sys.stderr.flush()
    if OFFLINE in ran.stderr:
        raise findings.RefusedError(
            "zizmor degraded to offline despite GH_TOKEN —",
            ["the online audits did not run; a green result would be blind"],
        )
    if ran.status != 0 and ran.status not in FINDINGS:
        return ran.status
    return judge(findings.task_name(), ran, signer)


def workflows() -> list[str] | Skip:
    """List the tracked workflows the command works on: its first step.

    Returns:
        The paths, or the skip where none is tracked.

    """
    return selections.selected("workflows") or Skip("no workflows")


def main(argv: list[str]) -> int:
    """Audit the tracked workflows online, the signer's pins exempt.

    Returns:
        What `audited` returns; 0 when there is no workflow. A signer
        declaration naming no repository is refused where it is read.

    """
    parser = argparse.ArgumentParser(
        prog="belt zizmor-signer",
        description="Drop zizmor's findings on the org signer's pins, record the rest",
    )
    # Every argument the parser does not name is zizmor's, in order.
    _, rest = parser.parse_known_args(argv)
    found = workflows()
    if isinstance(found, Skip):
        return skipped(found.why)
    signer = signer_repository(identity.field("signer-workflow"))
    return audited(signer, [*rest, *found])
