"""Apply or drift-check the repository settings baseline across the org.

    belt repo-baseline check    # report drift, exit 1 if any
    belt repo-baseline apply    # PATCH every repository to the baseline

These are the per-repository toggles GitHub offers no org-level lever
for, in `settings/repo-baseline.json`. So is the merge queue:
`settings/merge-queue.json` is the one ruleset a repository carries
itself, because GitHub will not let an org ruleset hold it
(docs/rulesets.md). Run `check` any time; run `apply` after creating or
transferring a repository. Before #2191 this was
`settings/repo-baseline.sh`.

Every read goes through `probe`, because a bare `gh` failure is the
defect it replaces (#862). gh prints

    gh: Resource not accessible by personal access token (HTTP 403)

and nothing else: no endpoint, no repository, no permission. Measured
2026-08-24, that one line was the ENTIRE output of a dead
`audit:baseline-drift` leg, and learning which call produced it took a
workflow dispatch and three log reads. So a read that fails names what
it read, the endpoint, the grant it needs and what gh said. A read is
FOUND, ABSENT (gh's message carries the absence marker the caller
named: whether that is drift is the caller's call, since a branch with
no classic protection is clean and a repository with no publish
environment is not), or UNREAD, already reported. Never a silent skip:
a check that cannot read is not a repository that is clean (#290
finding 7). A body that is not the JSON shape the read expects is
UNREAD too, by name.

The two writes `apply` makes go through `write`, in the same shape: a
half-applied baseline that died on gh's one sentence is the same defect
wearing a different verb. A refused write is said and stops the apply.

Needs `gh` on PATH and `GH_TOKEN`; `check` also reads `PACKAGES_TOKEN`.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import difflib
import enum
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings, typed_std

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

ORG = "monumental-archive"
# The canon tree this module runs from: the baseline, the queue ruleset
# and the roster are read from it, never from the working directory.
CANON = Path(__file__).absolute().parent.parent
BASELINE = CANON / "settings" / "repo-baseline.json"
QUEUE = CANON / "settings" / "merge-queue.json"
APPLY = "run: belt repo-baseline apply"
UNTOUCHED = "%s unreadable, queue untouched"

# Named, not enumerated: a token that saw an empty list would pass a
# "nothing is selected" loop in silence (#290 finding 7). Each App is
# asked for by slug, so a missing one is as red as a narrowed one:
# tag-mint uninstalled and tag-mint scoped to a list fail the same
# releases.
APPS = ("renovate", "monumental-archive-tag-mint", "codecov")
INSTALLATIONS = "https://github.com/organizations/" + ORG + "/settings/installations"


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str


@dataclass(frozen=True)
class Answer:
    """What one `gh` call gave: its status, its output, its first complaint."""

    status: int
    body: str
    said: str


def gh(
    args: Sequence[str], *, stdin: str | None = None, token: str | None = None
) -> Answer:
    """Run one `gh` call, the token replaced when `token` is given.

    Returns:
        Its status, its standard output, and the first line of its
        standard error.

    """
    env = None if token is None else {**os.environ, "GH_TOKEN": token}
    sys.stdout.flush()
    done = subprocess.run(
        [typed_std.on_path("gh", env), *args],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    complaint = done.stderr.splitlines()
    return Answer(done.returncode, done.stdout, complaint[0] if complaint else "")


class Read(enum.Enum):
    """How a read went."""

    FOUND = enum.auto()
    ABSENT = enum.auto()
    UNREAD = enum.auto()


class Offer(enum.Enum):
    """Whether GitHub offers a repository the merge queue."""

    OFFERED = enum.auto()
    NOT_OFFERED = enum.auto()
    UNKNOWN = enum.auto()


class WriteRefusedError(RuntimeError):
    """A write `apply` makes was refused; its finding has been written."""


def raw(value: object) -> str:
    """Write a JSON value as `jq -r` prints it.

    Returns:
        A string as it stands, anything else as compact JSON.

    """
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def pretty(value: object) -> list[str]:
    """Write a JSON value as `jq -S` prints it.

    Returns:
        Its lines: keys sorted, two-space indent.

    """
    return json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False).splitlines()


def differences(want: list[str], have: list[str]) -> list[str]:
    """Name the lines two documents disagree on, as `diff` marks them.

    Returns:
        Each line only the baseline has as `<`, then each only the live
        object has as `>`, hunk by hunk, indented to sit under a finding.

    """
    lines: list[str] = []
    matcher = difflib.SequenceMatcher(a=want, b=have, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        lines.extend(f"       < {line}" for line in want[i1:i2])
        lines.extend(f"       > {line}" for line in have[j1:j2])
    return lines


def rule_type(rule: dict[str, object]) -> str:
    """Name a rule's type, the key the queue's rules are ordered by.

    Returns:
        Its `type`, as `jq -r` prints it.

    """
    return raw(rule.get("type"))


def queue_shape(ruleset: dict[str, object], where: str) -> dict[str, object]:
    """Reduce a merge-queue ruleset to what the baseline states.

    Both sides of the comparison pass through this, so key order and the
    fields GitHub adds (ids, timestamps, links) can never read as drift.

    Returns:
        name, target, enforcement, bypass_actors (none is empty),
        conditions, and the rules in type order.

    """
    rules = decoded.as_array(ruleset.get("rules"), f"{where}: rules")
    typed = [decoded.as_object(rule, f"{where}: a rule") for rule in rules]
    return {
        "name": ruleset.get("name"),
        "target": ruleset.get("target"),
        "enforcement": ruleset.get("enforcement"),
        "bypass_actors": ruleset.get("bypass_actors") or [],
        "conditions": ruleset.get("conditions"),
        "rules": sorted(typed, key=rule_type),
    }


def unshaped(what: str, endpoint: str, err: decoded.UndecodableError) -> None:
    """Say that a read's body is not the shape it should be."""
    findings.finding("", f"cannot read {what}", [f"endpoint: {endpoint}", str(err)])


def write(what: str, grant: str, *args: str, stdin: str | None = None) -> None:
    """Make one write `apply` performs.

    Raises:
        WriteRefusedError: gh refused it; the finding has been written.

    """
    answer = gh(["api", *args], stdin=stdin)
    if answer.status == 0:
        return
    findings.finding(
        "",
        f"failed: {what}",
        [f"needs:   {grant}", f"gh said: {answer.said}"],
    )
    raise WriteRefusedError(what)


def probe(
    what: str, grant: str, absent: str, endpoint: str, *args: str
) -> tuple[Read, object]:
    """Read one endpoint, saying by name why it could not be read.

    Pass an empty `absent` when no failure is expected: nothing
    matches it, so every failure reports.

    Returns:
        How the read went, and the decoded body when it was found.

    """
    answer = gh(["api", endpoint, *args])
    if answer.status != 0:
        if absent and absent in answer.said:
            return Read.ABSENT, None
        findings.finding(
            "",
            f"cannot read {what}",
            [
                f"endpoint: {endpoint}",
                f"needs:    {grant}",
                f"gh said:  {answer.said}",
            ],
        )
        return Read.UNREAD, None
    try:
        return Read.FOUND, decoded.load_json(answer.body)
    except decoded.UndecodableError as err:
        unshaped(what, endpoint, err)
        return Read.UNREAD, None


def shaped[T](
    what: str, endpoint: str, body: object, shape: Callable[[object], T]
) -> T | None:
    """Narrow a found body to the shape its reader needs.

    Returns:
        The narrowed body, or None when it is not that shape (said).

    """
    try:
        return shape(body)
    except decoded.UndecodableError as err:
        unshaped(what, endpoint, err)
        return None


def listing() -> list[str] | None:
    """Read the org's repository names.

    REST, not `gh repo list`: that is GraphQL under the hood, and the
    fine-grained PAT the audit runs with supports only the REST API.
    This is the call that 403'd on 2026-08-24 and killed the leg
    saying nothing (#862), so it is attributed and fatal: with no
    population there is no check to run.

    Returns:
        The names, or None when they could not be read (said).

    """
    what = "the org's repository listing"
    endpoint = f"orgs/{ORG}/repos?per_page=100"
    read, body = probe(
        what,
        "an org owner's token — a fine-grained PAT scoped to SELECTED"
        " repositories is refused here",
        "",
        endpoint,
        "--paginate",
        "--slurp",
    )
    if read is not Read.FOUND:
        return None

    def names(pages: object) -> list[str]:
        return [
            decoded.as_str(decoded.as_object(repo, "a repository").get("name"), "name")
            for page in decoded.as_array(pages, "the pages")
            for repo in decoded.as_array(page, "a page")
        ]

    return shaped(what, endpoint, body, names)


def publish_entry(repo: str) -> Read:
    """Tell whether `repo` carries publish.yml as an ENTRY workflow.

    An entry is the tag-triggered caller stub; a reusable one is the
    canon's shared `workflow_call` workflow, which must not grow an
    environment. An unreadable publish.yml is never read as "no
    publish.yml": that once skipped the environment check for a
    repository whose token lacked the grant, a missing grant
    presenting as a clean repository. Nor as an entry: a body that
    does not decode once read as one, so check demanded a publish
    environment and apply created one (#1997).

    Returns:
        FOUND for an entry, ABSENT for none or a reusable one, UNREAD
        when it could not be read (said).

    """
    what = f"{repo}'s publish.yml"
    endpoint = f"repos/{ORG}/{repo}/contents/.github/workflows/publish.yml"
    read, body = probe(what, "Contents: read", "Not Found", endpoint)
    if read is not Read.FOUND:
        return read

    def content(found: object) -> str:
        return decoded.as_str(
            decoded.as_object(found, "the file").get("content"), "content"
        )

    encoded = shaped(what, endpoint, body, content)
    if encoded is None:
        return Read.UNREAD
    try:
        text = base64.b64decode("".join(encoded.split()), validate=True)
    except binascii.Error as err:
        findings.finding(
            "",
            f"cannot read {what}: publish.yml did not decode",
            [f"base64 said: {err}"],
        )
        return Read.UNREAD
    return Read.ABSENT if b"workflow_call" in text else Read.FOUND


def own_rulesets(repo: str) -> list[dict[str, object]] | None:
    """Read a repository's OWN rulesets.

    `includes_parents=false` asks for the repository's own; without
    it the org's come back and every repository reads as drift.

    Returns:
        Each ruleset's listing row, or None when unreadable (said).

    """
    what = f"{repo}'s own rulesets"
    endpoint = f"repos/{ORG}/{repo}/rulesets?includes_parents=false"
    read, body = probe(what, "Administration: read", "", endpoint)
    if read is not Read.FOUND:
        return None

    def rows(found: object) -> list[dict[str, object]]:
        return [
            decoded.as_object(row, "a ruleset")
            for row in decoded.as_array(found, "the rulesets")
        ]

    return shaped(what, endpoint, body, rows)


def load(path: Path) -> dict[str, object]:
    """Read one of the canon's settings files.

    Returns:
        Its object.

    """
    return decoded.as_object(decoded.load_json(path.read_bytes()), path.name)


class Baseline:
    """One run over the org: the baseline, and the reads both halves make."""

    def __init__(self) -> None:
        """Read the baseline, its labels and the queue ruleset."""
        baseline = load(BASELINE)
        # The baseline file holds two kinds of thing. Its scalar keys
        # are the repository object's own fields, sent by PATCH and
        # compared as they stand. `labels` is not a repository field
        # (GitHub's labels are their own objects under /labels), so it
        # is lifted out of both: the PATCH body never carries it, and
        # the key comparison never reads it.
        #
        # The labels are the ones a canon mechanism ACTS on, so a
        # repository without one has a control nobody can use: `hold`
        # is the veto on the scheduled security release (#1188), and a
        # veto that does not exist cannot be applied. Every repository
        # carries them, adopter or not. The `kind:` labels are what the
        # sessions act on: an issue's kind says who settled it, and a
        # repository missing one cannot be triaged by label.
        self.settings = {k: v for k, v in baseline.items() if k != "labels"}
        self.labels = [
            decoded.as_object(label, "a baseline label")
            for label in decoded.as_array(baseline["labels"], "labels")
        ]
        self.queue = load(QUEUE)
        self.queue_name = decoded.as_str(self.queue["name"], "merge-queue.json: name")
        self.plan: str | None = None
        self.plan_read = False

    def read_plan(self) -> None:
        """Read the org's plan, once.

        A body with no `.plan` (GitHub serves it to owners only) is
        unreadable, never "team".
        """
        self.plan_read = True
        endpoint = f"orgs/{ORG}"
        read, body = probe(
            "the org's plan",
            "an org owner's token — GitHub serves .plan to owners only",
            "",
            endpoint,
        )
        if read is not Read.FOUND:
            return
        plan = body.get("plan") if decoded.is_object(body) else None
        name = plan.get("name") if decoded.is_object(plan) else None
        if isinstance(name, str) and name:
            self.plan = name
            return
        findings.finding(
            "",
            "cannot read the org's plan",
            [
                f"endpoint: {endpoint}",
                "the body carries no .plan — GitHub serves it to owners only",
            ],
        )

    def queue_offered(self, visibility: str) -> Offer:
        """Tell whether GitHub offers a repository of `visibility` the queue.

        A public repository always; a private one only in an org on
        Enterprise Cloud (#2140). Both modes ask this, so a lapsed plan
        is caught by the same predicate that admitted the private
        repository. The plan is read, never assumed, the way visibility
        is: once per run, at the first repository that is not public, so
        an all-public org is never asked.

        Returns:
            OFFERED, NOT_OFFERED, or UNKNOWN when the plan is unreadable
            and the repository is not public.

        """
        if visibility == "public":
            return Offer.OFFERED
        if not self.plan_read:
            self.read_plan()
        if self.plan is None:
            return Offer.UNKNOWN
        return Offer.OFFERED if self.plan == "enterprise" else Offer.NOT_OFFERED


class Apply(Baseline):
    """The apply half: every repository written to the baseline."""

    def apply(self, repo: str) -> None:
        """PATCH one repository to the baseline and say what was applied.

        A refused write raises `write`'s WriteRefusedError, already said.
        """
        write(
            f"{repo}: settings baseline PATCH",
            "Administration: write",
            "-X",
            "PATCH",
            f"repos/{ORG}/{repo}",
            "--input",
            "-",
            stdin=json.dumps(self.settings, separators=(",", ":"), ensure_ascii=False),
        )
        self.apply_labels(repo)
        # Immutable OIDC subject claims: the sub claim carries the
        # numeric repository and owner ids alongside the names, so a
        # token still identifies its origin after a rename or transfer.
        # GitHub says new repositories get this from 2026-07-15 and that
        # renames adopt it too, but a rename measured on 2026-08-09 left
        # the flag false, so it is set explicitly. Safe to change at any
        # point: the format appears in Fulcio OID .24 (Token Subject),
        # while --signer-workflow and --signer-digest pin OIDs .9 and
        # .10, which are unaffected.
        write(
            f"{repo}: immutable OIDC subject claim",
            "Administration: write",
            f"repos/{ORG}/{repo}/actions/oidc/customization/sub",
            "--method",
            "PUT",
            "-F",
            "use_default=true",
            "-F",
            "use_immutable_subject=true",
        )
        # The `publish` environment is a repository object, one of the
        # three irreducibly caller-side pieces of the release design, and
        # both registries' trusted-publisher configs name it. The PUT is
        # idempotent and creates it bare: an environment gate mid-release
        # would pause between publish and attest, the one place a pause
        # is unsafe. An unreadable publish.yml stops the apply for this
        # repository rather than guessing either way.
        entry = publish_entry(repo)
        if entry is Read.UNREAD:
            print(f"applied: {repo} (settings and OIDC only — publish.yml unreadable)")
            return
        if entry is Read.FOUND:
            write(
                f"{repo}: create the publish environment",
                "Administration: write",
                "-X",
                "PUT",
                f"repos/{ORG}/{repo}/environments/publish",
            )
        print(self.apply_queue(repo))

    def apply_labels(self, repo: str) -> None:
        """Create each baseline label when absent, set it to the baseline when present.

        A read that fails for any reason but absence writes nothing: a
        POST on a guess would 422 over a label that was there all along.
        """
        for label in self.labels:
            name = raw(label.get("name"))
            endpoint = f"repos/{ORG}/{repo}/labels/{name}"
            body = json.dumps(label, separators=(",", ":"), ensure_ascii=False)
            read, _ = probe(
                f"{repo}'s {name} label", "Issues: read", "Not Found", endpoint
            )
            if read is Read.FOUND:
                write(
                    f"{repo}: update the {name} label",
                    "Issues: write",
                    "-X",
                    "PATCH",
                    endpoint,
                    "--input",
                    "-",
                    stdin=body,
                )
            elif read is Read.ABSENT:
                write(
                    f"{repo}: create the {name} label",
                    "Issues: write",
                    "-X",
                    "POST",
                    f"repos/{ORG}/{repo}/labels",
                    "--input",
                    "-",
                    stdin=body,
                )

    def apply_queue(self, repo: str) -> str:
        """Write the merge-queue ruleset where GitHub offers it the queue.

        Offered is read from the visibility and the org's plan, never
        assumed; either unreadable, and no ruleset is written on a guess.

        Returns:
            The line that says what was applied.

        """
        endpoint = f"repos/{ORG}/{repo}"
        what = f"{repo}'s visibility"
        read, body = probe(what, "Metadata: read", "", endpoint)

        def visibility(found: object) -> str:
            return raw(decoded.as_object(found, "the repository").get("visibility"))

        seen = shaped(what, endpoint, body, visibility) if read is Read.FOUND else None
        if seen is None:
            return f"applied: {repo} (settings only — {UNTOUCHED % 'visibility'})"
        offered = self.queue_offered(seen)
        if offered is Offer.UNKNOWN:
            return f"applied: {repo} (settings only — {UNTOUCHED % 'org plan'})"
        if offered is Offer.NOT_OFFERED:
            return (
                f"applied: {repo} (no merge queue — GitHub offers none to a {seen}"
                f" repository on plan {self.plan})"
            )
        rows = own_rulesets(repo)
        if rows is None:
            return f"applied: {repo} (settings only — {UNTOUCHED % 'rulesets'})"
        ids = [
            raw(row.get("id"))
            for row in rows
            if row.get("name") == self.queue_name and row.get("id") is not None
        ]
        if ids:
            write(
                f"{repo}: update the {self.queue_name} ruleset",
                "Administration: write",
                "-X",
                "PUT",
                f"repos/{ORG}/{repo}/rulesets/{ids[0]}",
                "--input",
                str(QUEUE),
            )
        else:
            write(
                f"{repo}: create the {self.queue_name} ruleset",
                "Administration: write",
                "-X",
                "POST",
                f"repos/{ORG}/{repo}/rulesets",
                "--input",
                str(QUEUE),
            )
        return f"applied: {repo}"


class Check(Baseline):
    """The check half: every repository compared with the baseline."""

    def __init__(self) -> None:
        """Start with nothing drifted."""
        super().__init__()
        self.drift = False

    def red(self, message: str, detail: Sequence[str] = ()) -> None:
        """Report one drift."""
        findings.finding("", message, detail)
        self.drift = True

    def check(self, repo: str) -> None:
        """Compare one repository with the baseline, reporting each drift."""
        endpoint = f"repos/{ORG}/{repo}"
        what = f"{repo}'s settings"
        read, body = probe(what, "Administration: read", "", endpoint)

        def repository(found: object) -> dict[str, object]:
            return decoded.as_object(found, "the repository")

        actual = (
            shaped(what, endpoint, body, repository) if read is Read.FOUND else None
        )
        # Every check below reads this body, so an unreadable repository
        # skips to the next one: counted as drift, never passed over.
        if actual is None:
            self.drift = True
            return
        for key, want in sorted(self.settings.items()):
            have = raw(actual.get(key))
            if have != raw(want):
                self.red(f"{repo}.{key} = {have} (baseline: {raw(want)})")
        self.check_labels(repo)
        self.check_oidc(repo)
        self.check_publish(repo)
        # Web-UI commit signoff is enforced at the org level, and once it
        # is, the repos API refuses the key outright (422 on PATCH, even
        # to the enforced value), so it cannot live in the baseline JSON.
        # Asserted here instead: if the org setting regresses, this reds.
        signoff = actual.get("web_commit_signoff_required")
        if signoff is not True:
            regressed = "(org enforcement regressed?)"
            self.red(f"{repo} web commit signoff is {raw(signoff)} {regressed}")
        self.check_protection(repo, raw(actual.get("default_branch")))
        self.check_rulesets(repo, raw(actual.get("visibility")))

    def check_labels(self, repo: str) -> None:
        """Hold each baseline label: absent is drift, and so is another colour.

        The description is what tells a maintainer what applying the
        label stops, so it is compared too.
        """
        for label in self.labels:
            name = raw(label.get("name"))
            endpoint = f"repos/{ORG}/{repo}/labels/{name}"
            what = f"{repo}'s {name} label"
            read, body = probe(what, "Issues: read", "Not Found", endpoint)
            if read is Read.ABSENT:
                self.red(f"{repo} has no {name} label — {APPLY}")
                continue

            def stated(found: object) -> dict[str, object]:
                live = decoded.as_object(found, "the label")
                return {k: live.get(k) for k in ("name", "color", "description")}

            have = shaped(what, endpoint, body, stated) if read is Read.FOUND else None
            if have is None:
                self.drift = True
                continue
            want = pretty({k: label.get(k) for k in ("name", "color", "description")})
            if want != pretty(have):
                self.red(f"{repo}'s {name} label is not the baseline's", [f"— {APPLY}"])
                print("\n".join(differences(want, pretty(have))))

    def check_oidc(self, repo: str) -> None:
        """Hold the OIDC sub claim to immutable."""
        endpoint = f"repos/{ORG}/{repo}/actions/oidc/customization/sub"
        what = f"{repo}'s OIDC subject customisation"
        read, body = probe(what, "Administration: read", "", endpoint)

        def customisation(found: object) -> dict[str, object]:
            return decoded.as_object(found, "the customisation")

        sub = (
            shaped(what, endpoint, body, customisation) if read is Read.FOUND else None
        )
        if sub is None:
            self.drift = True
            return
        flag = sub.get("use_immutable_subject")
        if flag is not True:
            self.red(f"{repo} OIDC sub claim is not immutable ({raw(flag)})")

    def check_publish(self, repo: str) -> None:
        """Hold a repository with an entry publish.yml to a publish environment.

        Two reads, two absences, and they mean opposite things: no
        publish.yml is clean, no publish environment under one is drift.
        Neither may be inferred from a failed read (#862).
        """
        entry = publish_entry(repo)
        if entry is Read.UNREAD:
            self.drift = True
            return
        if entry is Read.ABSENT:
            return
        read, _ = probe(
            f"{repo}'s publish environment",
            "Administration: read",
            "Not Found",
            f"repos/{ORG}/{repo}/environments/publish",
        )
        if read is Read.ABSENT:
            self.red(f"{repo} has publish.yml but no publish environment")
        elif read is Read.UNREAD:
            self.drift = True

    def check_protection(self, repo: str, branch: str) -> None:
        """Report CLASSIC branch protection on the default branch (#761).

        A different API object from the org rulesets, so it survives a
        transfer and the import-time ruleset sweep cannot see it.
        Measured 2026-08-21: iiif-server arrived requiring five contexts
        from its deleted pipeline, and its PR #119 sat BLOCKED with every
        ruleset rule satisfied. Not the branch object's `protected` flag:
        that is true on every repository here because the ORG RULESETS
        make it true, while `/branches/main/protection` 404s.

        Reported, never deleted: the org rulesets are the enforcement
        (docs/rulesets.md), so classic protection is always redundant
        with them or contradicting them, and the remedy is the settings
        page.
        """
        endpoint = f"repos/{ORG}/{repo}/branches/{branch}/protection"
        what = f"{repo}'s classic branch protection"
        read, body = probe(
            what, "Administration: read", "Branch not protected", endpoint
        )
        if read is Read.ABSENT:
            return

        def contexts(found: object) -> str:
            # Both shapes: `contexts` is the legacy list and `checks` the
            # app-aware one, and a protection can carry either.
            checks = decoded.as_object(found, "the protection").get(
                "required_status_checks"
            )
            required = decoded.as_object(checks or {}, "required_status_checks")
            named = [
                raw(c)
                for c in decoded.as_array(required.get("contexts") or [], "contexts")
            ]
            named += [
                raw(decoded.as_object(c, "a check").get("context"))
                for c in decoded.as_array(required.get("checks") or [], "checks")
            ]
            return ", ".join(sorted(set(named)))

        listed = shaped(what, endpoint, body, contexts) if read is Read.FOUND else None
        if listed is None:
            self.drift = True
            return
        self.red(
            f"{repo} has CLASSIC branch protection on {branch}",
            [
                f"required contexts: {listed or '(none)'}",
                "delete it in Settings -> Branches. The org rulesets are",
                "the enforcement; a context no workflow reports blocks",
                "every PR with nothing able to satisfy it (#761).",
            ],
        )

    def check_rulesets(self, repo: str, visibility: str) -> None:
        """Report a repository's OWN rulesets, the merge queue excepted (#876).

        The sibling of classic protection, and the one that actually
        blocked iiif-server: `protect-main` required five contexts from
        the pipeline the import was deleting (#671). Whatever comes back
        is reported as it stands, source and all: a value this has not
        heard of is a finding, not something to drop.

        One own ruleset is the baseline rather than drift: the merge
        queue. A repository GitHub offers the queue must hold exactly the
        one in merge-queue.json. One it does not offer it that still
        carries it has pull requests that cannot merge (#2140). With the
        plan unreadable a private repository is drift, never passed over.
        Reported, never deleted, like its two siblings (#761, #751).
        """
        offered = self.queue_offered(visibility)
        rows = own_rulesets(repo)
        if rows is None:
            self.drift = True
            return
        queue_seen = False
        for row in rows:
            name = raw(row.get("name"))
            if row.get("name") is None or not name:
                continue
            if name != self.queue_name:
                self.red(
                    f"{repo} carries its OWN ruleset '{name}'",
                    [
                        (
                            f"target {raw(row.get('target'))},"
                            f" enforcement {raw(row.get('enforcement'))},"
                            f" source {raw(row.get('source_type'))}"
                        ),
                        "delete it in Settings -> Rules. The org rules are the",
                        "enforcement (docs/rulesets.md); a repo's own is either",
                        "redundant with them or contradicts them (#876).",
                    ],
                )
            elif offered is Offer.NOT_OFFERED:
                self.red(
                    f"{repo} carries the merge queue but GitHub no longer offers",
                    [
                        (
                            f"it one ({visibility}, plan {self.plan}): its pull"
                            " requests cannot"
                        ),
                        "merge until the ruleset is deleted in Settings -> Rules.",
                    ],
                )
            elif offered is Offer.OFFERED:
                queue_seen = True
                self.check_queue(repo, raw(row.get("id")))
        if offered is Offer.OFFERED and not queue_seen:
            self.red(
                f"{repo} has no {self.queue_name} ruleset, so its pull requests",
                [f"still need a rebase to merge — {APPLY}"],
            )
        if offered is Offer.UNKNOWN:
            self.red(
                f"cannot tell whether GitHub offers {repo} the merge queue",
                [f"({visibility}, org plan unreadable)"],
            )

    def check_queue(self, repo: str, ruleset: str) -> None:
        """Hold a repository's merge-queue ruleset to merge-queue.json.

        The listing carries no rules, so the ruleset is read whole.
        """
        endpoint = f"repos/{ORG}/{repo}/rulesets/{ruleset}"
        what = f"{repo}'s {self.queue_name} ruleset"
        read, body = probe(what, "Administration: read", "", endpoint)

        def shape(found: object) -> dict[str, object]:
            return queue_shape(decoded.as_object(found, "the ruleset"), "the ruleset")

        have = shaped(what, endpoint, body, shape) if read is Read.FOUND else None
        if have is None:
            self.drift = True
            return
        want = pretty(queue_shape(self.queue, QUEUE.name))
        if want != pretty(have):
            self.red(
                f"{repo}'s {self.queue_name} ruleset is not the baseline's",
                [f"(settings/merge-queue.json) — {APPLY}"],
            )
            print("\n".join(differences(want, pretty(have))))

    def check_apps(self) -> None:
        """Hold every App installation to all repositories (#751).

        The org's grant model is all-repositories, for every
        installation and every org secret alike: an arriving repository
        is granted them by arriving, and no import carries a tick step
        (Carl, 2026-08-21). A regression is caught here, on a Monday,
        rather than at a transferred repository's first release, where
        it presented as `GET /repos/…/installation` 404 followed by
        `Token is not set` (#757). Check only, by ruling: a script that
        silently widens a third party's reach is the wrong kind of
        convenient.

        No pagination: this endpoint answers with an OBJECT. Unreadable
        is drift that reports THAT and nothing else: three "not
        installed" lines nothing measured would be a check that invents
        findings.
        """
        endpoint = f"orgs/{ORG}/installations?per_page=100"
        what = "the org's App installations"
        read, body = probe(
            what, "an org owner's token (check AUDIT_TOKEN)", "", endpoint
        )

        def selections(found: object) -> dict[str, str]:
            listed = decoded.as_object(found, "the installations").get("installations")
            installs = [
                decoded.as_object(i, "an installation")
                for i in decoded.as_array(listed, "installations")
            ]
            return {
                raw(i.get("app_slug")): raw(i.get("repository_selection"))
                for i in reversed(installs)
            }

        selected = (
            shaped(what, endpoint, body, selections) if read is Read.FOUND else None
        )
        if selected is None:
            self.drift = True
            return
        for app in APPS:
            selection = selected.get(app)
            if selection is None:
                self.red(
                    f"App {app} is not installed on the org",
                    ["install it across all repositories:", INSTALLATIONS],
                )
            elif selection != "all":
                self.red(
                    f"App {app} installation is '{selection}', not 'all'",
                    [
                        "set it back to All repositories:",
                        INSTALLATIONS,
                        "A selected installation strands every repo off the list —",
                        "its first release dies on an unreadable 404 (#757).",
                    ],
                )

    def check_packages(self) -> None:
        """Hold every container package of a public repository to public.

        Check only, and not by choice: the Packages REST API offers GET,
        DELETE and restore, and no way to SET visibility. A package
        pushed to GHCR is PRIVATE by default, even from a public
        repository, and a private image cannot be pulled by a consumer,
        verified by a stranger or seen by Scorecard.

        Its own credential, deliberately: fine-grained PATs offer no
        Packages permission (measured 2026-08-12), so PACKAGES_TOKEN is a
        classic PAT holding read:packages and nothing else. Unreadable is
        drift, never a silent skip: a check that quietly does nothing
        manufactures the impression of coverage.
        """
        endpoint = f"orgs/{ORG}/packages?package_type=container&per_page=100"
        answer = gh(
            ["api", endpoint, "--paginate", "--slurp"],
            token=os.environ.get("PACKAGES_TOKEN", ""),
        )
        if answer.status != 0:
            self.red(
                "cannot read org packages (is PACKAGES_TOKEN set, with read:packages?)"
            )
            return

        def packages(text: object) -> list[tuple[str, str, object]]:
            found: list[tuple[str, str, object]] = []
            body = decoded.load_json(decoded.as_str(text, "the body"))
            for page in decoded.as_array(body, "the pages"):
                for raw_package in decoded.as_array(page, "a page"):
                    package = decoded.as_object(raw_package, "a package")
                    repository = package.get("repository")
                    private = (
                        decoded.as_object(repository, "its repository").get("private")
                        if repository is not None
                        else None
                    )
                    found.append((
                        raw(package.get("name")),
                        raw(package.get("visibility")),
                        private,
                    ))
            return found

        listed = shaped("org packages", endpoint, answer.body, packages)
        if listed is None:
            self.drift = True
            return
        for name, visibility, private in listed:
            # Only a repository the API says is public: a package with no
            # repository, or no `private`, is not judged public.
            if private is False and visibility != "public":
                self.red(
                    f"package {name} is {visibility}, but its repository is public",
                    ["fix in the package settings — no API sets this"],
                )


def reconcile(names: list[str]) -> int:
    """Reconcile the listing BY NAME against the roster (#680).

    Refuses to claim from a blind read (#290 finding 7): a token that
    sees an empty or partial population runs the checks zero or few
    times and exits 0 with no output, a clean check indistinguishable
    from no check. The roster is slsa/assert-policy.json's, so a
    narrowed AUDIT_TOKEN selection is red with the unseen names, and an
    import edits the roster and nothing here. Asked from the canon's
    top, by the path git tracks it under (#2013).

    Returns:
        mise/roster-reconcile.sh's status: 0 when the sets are equal.

    """
    sys.stdout.flush()
    sys.stderr.flush()
    return subprocess.run(
        [
            str(CANON / "mise" / "roster-reconcile.sh"),
            "repo-baseline",
            "slsa/assert-policy.json",
        ],
        input="".join(f"{name}\n" for name in names),
        cwd=CANON,
        text=True,
        check=False,
    ).returncode


def covered(baseline: Check, repos: int) -> str:
    """Say what a clean check covered (#310 finding 2).

    The population guard makes a silent pass sound, but a reader of a
    green Monday audit should not have to reason their way to what was
    checked.

    Returns:
        The line.

    """
    return (
        f"repo-baseline: {repos} repos checked ({len(baseline.settings)} baseline keys"
        f" + labels ({len(baseline.labels)}) + OIDC sub + signoff + publish env"
        " + classic branch protection + own rulesets each, plus org"
        f" packages and {len(APPS)} App installations), no drift"
    )


def main(argv: list[str]) -> int:
    """Apply the baseline to every repository, or check each against it.

    Returns:
        0 when applied, or checked with no drift; 1 on drift, an
        unreadable population or a refused write; the roster
        reconciliation's own status when it refuses the listing.

    """
    parser = argparse.ArgumentParser(
        prog="repo-baseline",
        description="Apply or drift-check the repository settings baseline",
    )
    parser.add_argument("mode", choices=("check", "apply"))
    mode = parser.parse_args(argv, namespace=Args()).mode
    baseline = Apply() if mode == "apply" else Check()
    names = listing()
    if names is None:
        findings.finding("", "nothing was checked — the population is unreadable.")
        return 1
    status = reconcile(names)
    if status != 0:
        return status
    if isinstance(baseline, Apply):
        try:
            for repo in names:
                baseline.apply(repo)
        except WriteRefusedError:
            return 1
        return 0
    for repo in names:
        baseline.check(repo)
    baseline.check_apps()
    baseline.check_packages()
    if baseline.drift:
        return 1
    print(covered(baseline, len(names)))
    return 0
