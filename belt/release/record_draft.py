"""Turn a leftover draft release into the written record of why it exists.

    belt record-draft

#597; org canon, see docs/release.md, "A draft explains itself". A
package command since #2191.

A tag is immutable, so a release that dies before publishing spends its
version number and leaves a draft nothing ever cleans up. Four of them
had accumulated in the org before anyone counted, and the count was
wrong: thirty-two, because nobody could tell a burn from a release in
flight by looking. Deleting the draft was the old instruction and is
rejected: it destroys the only artifact of the failed attempt other
than run logs, which expire at 90 days, and this org derives burns from
run history. So the draft becomes the record instead.

Called from three places: the publish failure path (publish.yml's
burn-record job), the rehearsal path (`belt attach-publish`, in
process, where a dry-run leaves a draft ON PURPOSE and is otherwise
indistinguishable from a burn), and by hand for the backfill.
`belt audit-drafts` reads the marker this writes, so the marker is
stated once, here (`MARKER`). One other thing writes it: that audit's
own visibility probe (#604), which annotates its ephemeral draft at
CREATION rather than afterwards, because the whole point of annotating
it is to explain a probe that failed to be cleaned up.

INPUTS are environment variables, like every release step's:

  REPO           owner/name (default: GITHUB_REPOSITORY)
  TAG            the release tag, with its leading v
  KIND           burn | rehearsal
  RUN_URL        the run that burned or rehearsed it (optional but
                 wanted: it is the evidence; logs expire at 90 days,
                 this record does not)
  FIXED_FORWARD  the version that shipped the fix, when it is known.
                 It is NOT known at burn time (the fix has not been cut
                 yet), so the automatic path leaves it pending and a
                 maintainer completes it. audit:drafts deliberately
                 does not require it: an audit that goes red until a
                 human types something is red by default.
  REGISTRIES     one `<registry>=<job result>` line per job of the run
                 that publishes to a registry (#1280): the crates.io
                 and npm uploads and the image-tag jobs. A burn is not
                 a release, but the uploads run beside each other after
                 the commit point and cannot be taken back, so a run
                 that dies at one of them may already have shipped
                 another, and a record saying "nothing became public"
                 would then be false. A result is what GitHub reports
                 for the job: success, failure, cancelled, skipped, or
                 empty when the job is not in the run. Evidence of a
                 run, so it needs RUN_URL and KIND=burn.

Needs `gh` on PATH and a `GH_TOKEN` that may edit the release.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import os
from dataclasses import dataclass

from belt import decoded, findings
from belt.release import forge

# The marker every record opens with; audit:drafts reads it.
MARKER = "<!-- draft-record:"
KINDS = ("burn", "rehearsal")
PUBLIC = "success"
PARTIAL = ("failure", "cancelled")
NOT_RUN = ("skipped", "")


class RefusalError(ValueError):
    """An input the recorder will not act on: the text is the finding."""

    def __init__(self, message: str, subject: str = "") -> None:
        """Keep the finding's subject beside its message."""
        super().__init__(message)
        self.subject = subject


@dataclass(frozen=True)
class Draft:
    """What the record is about, and the evidence it cites."""

    repo: str
    tag: str
    kind: str
    run_url: str = ""
    fixed_forward: str = ""
    registries: str = ""


def checked(draft: Draft) -> None:
    """Refuse a draft the inputs do not name, or a kind of record not kept.

    Raises:
        RefusalError: REPO or TAG is unset, or KIND is neither kind.

    """
    if not draft.repo:
        msg = "REPO is unset"
        raise RefusalError(msg)
    if not draft.tag:
        msg = "TAG is unset"
        raise RefusalError(msg)
    if draft.kind not in KINDS:
        msg = f"KIND must be burn or rehearsal, got '{draft.kind}'"
        raise RefusalError(msg)


def became_public(draft: Draft) -> tuple[list[str], list[str]]:
    """Read what became public from the run's registry job results.

    Read before anything is read from the forge, so a malformed list
    never reaches a release. A success is public and stays public
    (neither registry takes a version back, and a tag is only applied
    once the release itself is out); a failure or a cancellation may
    have stopped part-way through an upload, and the record says
    exactly that rather than guessing either way.

    Returns:
        The registries that became public, and those that may be partly
        published, each in the list's order.

    Raises:
        RefusalError: the list is not evidence of a publish run, or a
            line is not `<registry>=<job result>` with a result GitHub
            reports.

    """
    public: list[str] = []
    partial: list[str] = []
    if not draft.registries:
        return public, partial
    if draft.kind != "burn" or not draft.run_url:
        msg = "REGISTRIES is evidence of a publish run: it needs KIND=burn and RUN_URL"
        raise RefusalError(msg)
    for line in draft.registries.splitlines():
        if not line:
            continue
        name, equals, result = line.rpartition("=")
        if not equals or not name:
            msg = f"REGISTRIES line '{line}' is not <registry>=<job result>"
            raise RefusalError(msg)
        if result == PUBLIC:
            public.append(name)
        elif result in PARTIAL:
            partial.append(name)
        elif result not in NOT_RUN:
            msg = (
                f"{name} has job result '{result}',"
                " not success, failure, cancelled, skipped or empty"
            )
            raise RefusalError(msg, "REGISTRIES")
    return public, partial


def explained(draft: Draft, public: list[str], partial: list[str]) -> str:
    """Say why the draft exists, following the evidence.

    Two burns, and they are not the same claim. A record that asserts a
    failed run for a tag that never had one is a fabricated citation,
    the shape audit:citations exists to catch, so the sentence follows
    the evidence rather than the other way round. And a run that died
    after a registry upload is a third claim: the release never
    published, but something did, and a stranger reading the record
    must learn what (#1280).

    Returns:
        The headline, a blank line, and the explanation.

    """
    tag = draft.tag
    if draft.kind == "rehearsal":
        return (
            "**Rehearsal — deliberately left unpublished.**\n\n"
            f"`{tag}` was published with `dry-run: true`. The evidence bundle"
            " was attached and the release was left a draft on purpose. The tag"
            " is immutable all the same, so the version number is spent."
        )
    if public or partial:
        listed = "".join(
            [f"- {name}\n" for name in public]
            + [f"- {name}: may be partly published\n" for name in partial]
        )
        explain = (
            f"`{tag}` was tagged, and its publish run failed after these"
            " became public, and they remain:\n\n"
            f"{listed}\n"
            "Tags are immutable, so this version number is spent: the"
            " release never published, and nothing more can ship under it."
        )
    else:
        if draft.run_url:
            explain = (
                f"`{tag}` was tagged, and its publish run failed before anything"
                " became public."
            )
        else:
            explain = (
                f"`{tag}` was tagged and never published; no publish run for it"
                " survives in the record."
            )
        explain += (
            " Tags are immutable, so this version number is"
            " spent: nothing shipped under it and nothing can."
        )
    explain += " This draft is the record of that, not a release in flight."
    return f"**Burned version — never released.**\n\n{explain}"


def written(draft: Draft, public: list[str], partial: list[str], now: str) -> str:
    """Write the record that goes above the draft's notes.

    Returns:
        The marker, the explanation, the cited run and the dates, and
        the rule that separates them from the notes below.

    """
    label = "Burned by" if draft.kind == "burn" else "Rehearsed by"
    cited = draft.run_url or "no run recorded — written from the release history"
    lines = [
        f"{MARKER} {draft.kind} -->",
        explained(draft, public, partial),
        "",
        f"- {label}: {cited}",
        f"- Recorded: {now}",
    ]
    if draft.kind == "burn":
        fixed = (
            draft.fixed_forward
            or "pending — no fix had been cut when this record was written"
        )
        lines.append(f"- Fixed forward in: {fixed}")
    return "\n".join(lines) + "\n\n---\n\n"


def release_state(draft: Draft) -> tuple[bool, str]:
    """Read from the forge whether the release is a draft, and its notes.

    Returns:
        Whether it is a draft, and its notes without trailing newlines.

    Raises:
        RefusalError: no release answered, or the answer is not one,
            saying what the reader refused.

    """
    read = forge.gh(
        "release", "view", draft.tag, "--repo", draft.repo, "--json", "isDraft,body"
    )
    unread = f"no release at {draft.repo}@{draft.tag}, or it could not be read"
    if read.returncode != 0:
        raise RefusalError(unread)
    try:
        release = decoded.as_object(decoded.load_json(read.stdout), "gh's answer")
        body = forge.output(decoded.as_str(release.get("body", ""), "its body"))
    except decoded.UndecodableError as err:
        msg = f"{unread}: {err}"
        raise RefusalError(msg) from err
    is_draft = release.get("isDraft")
    if not isinstance(is_draft, bool):
        msg = f"{unread}: its isDraft is not true or false"
        raise RefusalError(msg)
    return is_draft, body


def record(draft: Draft) -> int:
    """Write the record onto the draft, unless it needs none.

    A read that fails is never read as "no record yet": that would
    write a second record onto an annotated draft, or annotate a
    release that has already published. Same degraded-forge discipline
    as the audits.

    Returns:
        The exit status: 0 when the draft carries its record (written
        now or already), or the release is published.

    """
    try:
        checked(draft)
        public, partial = became_public(draft)
        is_draft, body = release_state(draft)
    except RefusalError as err:
        findings.finding(err.subject, str(err))
        return 1
    where = f"{draft.repo}@{draft.tag}"
    if not is_draft:
        print(
            f"record-draft: {where} is published — a published release is its"
            " own record, nothing to annotate"
        )
        return 0
    if MARKER in body:
        print(f"record-draft: {where} already carries a record, leaving it")
        return 0
    now = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    notes = written(draft, public, partial, now) + body
    edit = forge.gh(
        "release",
        "edit",
        draft.tag,
        "--repo",
        draft.repo,
        "--notes-file",
        "-",
        stdin=notes.encode(),
    )
    if edit.returncode != 0:
        findings.finding("", f"could not write the record onto {where}")
        return edit.returncode
    print(f"record-draft: recorded {draft.kind} on {where}")
    return 0


def main(argv: list[str]) -> int:
    """Record the draft the environment names.

    Returns:
        The exit status.

    """
    argparse.ArgumentParser(
        prog="belt record-draft", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    # An unset input reads as empty, as a step's unset variable does.
    env = collections.defaultdict(str, os.environ)
    return record(
        Draft(
            repo=env["REPO"] or env["GITHUB_REPOSITORY"],
            tag=env["TAG"],
            kind=env["KIND"],
            run_url=env["RUN_URL"],
            fixed_forward=env["FIXED_FORWARD"],
            registries=env["REGISTRIES"],
        )
    )
