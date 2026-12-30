"""Apply or drift-check the repository settings baseline across the org.

    belt repo-baseline check    # report drift, exit 1 if any
    belt repo-baseline apply    # PATCH every repository to the baseline

These are the per-repository toggles GitHub offers no org-level lever
for, in `settings/repo-baseline.json`. So is the merge queue:
`settings/merge-queue.json` is the one ruleset a repository carries
itself, because GitHub will not let an org ruleset hold it
(docs/rulesets.md). So are the environments: `settings/environments.json`
names each one the org uses and the refs it admits, because a secret in
an environment with no branch policy is readable from any branch
(#3543). So are the labels: every repository carries the ones
the baseline names, and an `area:` label for each commit scope its own
mise.toml declares (#3214). Two sorts are taken back: the labels a
machine made and nobody chose, retired by name (#3312), and an `area:`
label whose scope is no longer declared, which is stale (#3570). `apply`
deletes each that no open issue or pull request wears. Run `check` any
time; run `apply` after creating or transferring a repository, and after
one declares, renames or drops a scope.
Before #2191 this was `settings/repo-baseline.sh`.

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
no classic protection is clean and an entry publish.yml with no publish
environment is not), or UNREAD, already reported. Never a silent skip:
a check that cannot read is not a repository that is clean (#290
finding 7). A body that is not the JSON shape the read expects is
UNREAD too, by name.

Every write `apply` makes goes through `write`, in the same shape: a
half-applied baseline that died on gh's one sentence is the same defect
wearing a different verb. A refused write is said and stops the apply.

Needs `gh` on PATH and `GH_TOKEN`; `check` also reads `PACKAGES_TOKEN`.
"""

from __future__ import annotations

import argparse
import base64
import difflib
import enum
import functools
import json
import os
import subprocess
import urllib.parse
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from belt import (
    commit_scopes,
    decoded,
    findings,
    pinned,
    roster,
    workflow_command,
    workflow_yaml,
)
from belt.tree import ROOT

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

ORG = "monumental-archive"
# The baseline, the environments and the queue ruleset are delivered
# files, read beside the package (belt/tree.py); the roster is asked of
# the repository the task runs in (reconcile).
BASELINE = ROOT / "settings" / "repo-baseline.json"
ENVIRONMENTS = ROOT / "settings" / "environments.json"
QUEUE = ROOT / "settings" / "merge-queue.json"
APPLY = "run: belt repo-baseline apply"
UNTOUCHED = "%s unreadable, queue untouched"
# What an `area:` label's name starts with: the prefix is the baseline's,
# so a repository has none but the shared three and its scopes' (#3570).
AREA = "area: "
# One colour for every `area:` label, the shared three's in BASELINE too.
AREA_COLOR = "c5def5"

# The environment a repository that publishes has: the registries' trusted
# publishers name it.
PUBLISHING = "publish"

# Named, not enumerated: a token that saw an empty list would pass a
# "nothing is selected" loop in silence (#290 finding 7). Each App is
# asked for by slug, so a missing one is as red as a narrowed one:
# tag-mint uninstalled and tag-mint scoped to a list fail the same
# releases.
APPS = (
    "renovate",
    "monumental-archive-tag-mint",
    "monumental-archive-release",
    "monumental-archive-propose",
    "codecov",
)
INSTALLATIONS = "https://github.com/organizations/" + ORG + "/settings/installations"


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str


@dataclass(frozen=True)
class Answer:
    """What one `gh` call gave: its status, its output, its first complaint."""

    status: int
    body: bytes
    said: str


def gh(
    args: Sequence[str], *, stdin: bytes | None = None, token: str | None = None
) -> Answer:
    """Run one `gh` call, the token replaced when `token` is given.

    Returns:
        Its status, its standard output as gh wrote it, and the first
        line of its standard error. A call that holds a NUL, as a name GitHub
        answered with may, starts no process: a failure, with Python's words
        in gh's place.

    """
    env = None if token is None else {**os.environ, "GH_TOKEN": token}
    try:
        done = subprocess.run(
            [pinned.tool("gh"), *args], input=stdin, capture_output=True, env=env
        )
    except ValueError as err:
        return Answer(1, b"", str(err))
    complaint = decoded.lines(decoded.shown_text(done.stderr))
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


def raw(value: object) -> str:
    """Write a JSON value as `jq -r` prints it.

    Returns:
        A string as it stands, anything else as compact JSON.

    """
    if isinstance(value, str):
        return value
    return json.dumps(
        value,
        ensure_ascii=False,  # pragma: no mutate -- None is as false
    )


def pretty(value: object) -> list[str]:
    """Write a JSON value as `jq -S` prints it.

    Returns:
        Its lines: keys sorted, two-space indent.

    """
    return decoded.lines(
        json.dumps(
            value,
            sort_keys=True,
            indent=2,
            ensure_ascii=False,  # pragma: no mutate -- None is as false
        )
    )


def differences(want: list[str], have: list[str]) -> list[str]:
    """Name the lines two documents disagree on, as `diff` marks them.

    Returns:
        Each line only the baseline has as `<`, then each only the live
        object has as `>`, hunk by hunk, indented to sit under a finding.

    """
    lines: list[str] = []
    matcher = difflib.SequenceMatcher(
        a=want,
        b=have,
        autojunk=False,  # pragma: no mutate -- None is as false
    )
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


def write(what: str, grant: str, *args: str, stdin: bytes | None = None) -> None:
    """Make one write `apply` performs.

    Raises:
        findings.RefusedError: gh refused it, naming the write, the grant
            it needs and what gh said.

    """
    answer = gh(["api", *args], stdin=stdin)
    if answer.status == 0:
        return
    raise findings.RefusedError(
        f"failed: {what}", [f"needs:   {grant}", f"gh said: {answer.said}"]
    )


def probe(
    what: str, grant: str, endpoint: str, *args: str, absent: str | None = None
) -> tuple[Read, object]:
    """Read one endpoint, saying by name why it could not be read.

    `absent` is the words gh says when the object is not there; with
    none, no failure is expected and every failure reports.

    Returns:
        How the read went, and the decoded body when it was found.

    """
    answer = gh(["api", endpoint, *args])
    if answer.status != 0:
        if absent is not None and absent in answer.said:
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
    what: str,
    grant: str,
    endpoint: str,
    shape: Callable[[object], T],
    *args: str,
    absent: str | None = None,
) -> tuple[Read, T | None]:
    """Read one endpoint as `probe` does, its body narrowed by `shape`.

    Returns:
        How the read went, and the narrowed body when it was found. A
        body that is not the shape `shape` needs is UNREAD (said).

    """
    read, body = probe(what, grant, endpoint, *args, absent=absent)
    if read is not Read.FOUND:
        return read, None
    try:
        return read, shape(body)
    except decoded.UndecodableError as err:
        unshaped(what, endpoint, err)
        return Read.UNREAD, None


def rows(pages: object, what: str) -> list[dict[str, object]]:
    """Read the rows of a listing `gh --paginate --slurp` gave.

    Returns:
        Every page's rows, in order, each held to be an object; `what`
        names the one that is not.

    """
    return [
        decoded.as_object(row, what)
        for page in decoded.as_array(pages, "the pages")
        for row in decoded.as_array(page, "a page")
    ]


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

    def names(pages: object) -> list[str]:
        return [
            decoded.as_str(repo.get("name"), "name")
            for repo in rows(pages, "a repository")
        ]

    _, listed = shaped(
        "the org's repository listing",
        "an org owner's token — a fine-grained PAT scoped to SELECTED"
        " repositories is refused here",
        f"orgs/{ORG}/repos?per_page=100",
        names,
        "--paginate",
        "--slurp",
    )
    return listed


def file_bytes(repo: str, path: str) -> tuple[Read, bytes | None]:
    """Read one file of a repository, from its default branch.

    Returns:
        How the read went, and the file's bytes when it was found. A
        body that carries no base64 is UNREAD (said).

    """
    name = PurePosixPath(path).name
    what = f"{repo}'s {name}"

    def content(found: object) -> str:
        return decoded.as_str(
            decoded.as_object(found, "the file").get("content"), "content"
        )

    read, encoded = shaped(
        what,
        "Contents: read",
        f"repos/{ORG}/{repo}/contents/{path}",
        content,
        absent="Not Found",
    )
    if encoded is None:
        return read, None
    try:
        return read, base64.b64decode("".join(encoded.split()), validate=True)
    except ValueError as err:
        findings.finding(
            "", f"cannot read {what}: {name} did not decode", [f"base64 said: {err}"]
        )
        return Read.UNREAD, None


def declared_scopes(repo: str) -> list[str] | None:
    """Read the commit scopes a repository declares in its mise.toml.

    No mise.toml, or one that sets no ORG_COMMIT_SCOPES, declares none.
    One that cannot be read, or a list the commit lint would refuse, is
    never read as "no scopes".

    Returns:
        The scopes, or None when they could not be read (said).

    """
    read, source = file_bytes(repo, "mise.toml")
    if read is Read.ABSENT:
        return []
    if source is None:
        return None
    try:
        env = decoded.as_object(decoded.load_toml(source).get("env", {}), "env")
        listed = decoded.as_str(env.get(commit_scopes.NAME, ""), commit_scopes.NAME)
        return commit_scopes.declared(listed)
    except findings.RefusedError as err:
        findings.finding(f"{repo}'s mise.toml", str(err), err.detail)
        return None


def publish_entry(repo: str) -> Read:
    """Tell whether `repo` carries publish.yml as an ENTRY workflow.

    An entry is the tag-triggered caller stub; a reusable one is the
    canon's shared workflow, whose `on` holds `workflow_call`, which must
    not grow an environment. An unreadable publish.yml is never read as "no
    publish.yml": that once skipped the environment check for a
    repository whose token lacked the grant, a missing grant
    presenting as a clean repository. Nor as an entry: a body that
    does not decode once read as one, so check demanded a publish
    environment and apply created one (#1997).

    Returns:
        FOUND for an entry, ABSENT for none or a reusable one, UNREAD
        when it could not be read (said).

    """
    path = ".github/workflows/publish.yml"
    what = f"{repo}'s publish.yml"
    read, source = file_bytes(repo, path)
    if source is None:
        return read
    try:
        events = workflow_yaml.events(workflow_yaml.load_document(source))
    except decoded.UndecodableError as err:
        unshaped(what, f"repos/{ORG}/{repo}/contents/{path}", err)
        return Read.UNREAD
    return Read.ABSENT if "workflow_call" in events else Read.FOUND


def ref_named(policy: dict[str, object]) -> str:
    """Name the ref a deployment branch policy admits, its kind with it.

    Returns:
        `branch main` or `tag v*`: a branch and a tag may share a name.

    """
    return f"{raw(policy.get('type'))} {raw(policy.get('name'))}"


def environments(repo: str) -> dict[str, bool] | None:
    """List a repository's environments.

    Returns:
        Each one's name, and whether it states the refs it admits (a
        custom branch policy); None when they could not be read (said).

    """

    def stated(found: object) -> dict[str, bool]:
        listed = decoded.as_object(found, "the listing").get("environments")
        return {
            decoded.as_str(row.get("name"), "name"): decoded.is_object(
                policy := row.get("deployment_branch_policy")
            )
            and policy.get("custom_branch_policies") is True
            for row in (
                decoded.as_object(environment, "an environment")
                for environment in decoded.as_array(listed, "environments")
            )
        }

    _, found = shaped(
        f"{repo}'s environments",
        "Actions: read",
        f"repos/{ORG}/{repo}/environments?per_page=100",
        stated,
    )
    return found


def admitted(repo: str, environment: str) -> dict[str, str] | None:
    """Read the refs an environment's custom branch policy admits.

    Returns:
        Each ref as `ref_named` names it, and the id of the policy that
        admits it; None when they could not be read (said).

    """

    def refs(found: object) -> dict[str, str]:
        listed = decoded.as_object(found, "the listing").get("branch_policies")
        policies = [
            decoded.as_object(policy, "a policy")
            for policy in decoded.as_array(listed, "branch_policies")
        ]
        return {ref_named(policy): raw(policy.get("id")) for policy in policies}

    _, found = shaped(
        f"the refs {repo}'s {environment} environment admits",
        "Actions: read",
        f"repos/{ORG}/{repo}/environments/{environment}"
        "/deployment-branch-policies?per_page=100",
        refs,
    )
    return found


def own_rulesets(repo: str) -> list[dict[str, object]] | None:
    """Read a repository's OWN rulesets.

    `includes_parents=false` asks for the repository's own; without
    it the org's come back and every repository reads as drift.

    Returns:
        Each ruleset's listing row, or None when unreadable (said).

    """

    def rows(found: object) -> list[dict[str, object]]:
        return [
            decoded.as_object(row, "a ruleset")
            for row in decoded.as_array(found, "the rulesets")
        ]

    _, listed = shaped(
        f"{repo}'s own rulesets",
        "Administration: read",
        f"repos/{ORG}/{repo}/rulesets?includes_parents=false",
        rows,
    )
    return listed


def plan_name(org: object) -> str:
    """Read the plan's name from the org's body.

    A body with no `.plan` (GitHub serves it to owners only) is
    unreadable, never "team".

    Returns:
        The name.

    Raises:
        UndecodableError: the body names no plan.

    """
    plan = org.get("plan") if decoded.is_object(org) else None
    name = plan.get("name") if decoded.is_object(plan) else None
    if isinstance(name, str) and name:
        return name
    raise decoded.UndecodableError(
        "the body carries no .plan — GitHub serves it to owners only"
    )


def load(path: Path) -> dict[str, object]:
    """Read one of the canon's settings files.

    Returns:
        Its object.

    """
    return decoded.as_object(decoded.json_file(path), path.name)


class Baseline:
    """One run over the org: the baseline, and the reads both halves make."""

    def __init__(self) -> None:
        """Read the baseline, its labels and the queue ruleset."""
        baseline = load(BASELINE)
        # The baseline file holds two kinds of thing. Its scalar keys
        # are the repository object's own fields, sent by PATCH and
        # compared as they stand. `labels` and `retired_labels` are not
        # repository fields (GitHub's labels are their own objects under
        # /labels), so they are lifted out of both: the PATCH body never
        # carries them, and the key comparison never reads them.
        #
        # `hold` and `red-check` are ones a canon mechanism ACTS on, so a
        # repository without one has a control nobody can use: `hold`
        # is the veto on the scheduled security release (#1188), and a
        # veto that does not exist cannot be applied. Every repository
        # carries them, adopter or not. The `kind:` labels are what the
        # sessions act on: an issue's kind says who settled it, and a
        # repository missing one cannot be triaged by label. The three
        # `area:` labels are the parts every repository has; its own
        # parts are its declared scopes (`labels_for`).
        #
        # A retired label is one a machine made and nobody chose (#3312).
        # Two that GitHub makes are held instead, `good first issue` and
        # `help wanted`: `.bestpractices.json` answers by them.
        # Any other label is a repository's own and is left alone, but for
        # an `area:` one, whose prefix is the baseline's (`stale_labels`).
        self.settings = {
            k: v for k, v in baseline.items() if k not in {"labels", "retired_labels"}
        }
        self.labels = [
            decoded.as_object(label, "a baseline label")
            for label in decoded.as_array(baseline.get("labels"), "labels")
        ]
        self.retired = [
            decoded.as_str(name, "a retired label")
            for name in decoded.as_array(
                baseline.get("retired_labels"), "retired_labels"
            )
        ]
        # Each environment's policies, as GitHub takes them, by the ref
        # each admits.
        self.environments = {
            name: {
                ref_named(policy): policy
                for policy in (
                    decoded.as_object(row, f"{ENVIRONMENTS.name}: a policy of {name}")
                    for row in decoded.as_array(rows, f"{ENVIRONMENTS.name}: {name}")
                )
            }
            for name, rows in load(ENVIRONMENTS).items()
        }
        self.queue = load(QUEUE)
        self.queue_name = decoded.as_str(
            self.queue.get("name"), "merge-queue.json: name"
        )

    def labels_for(self, repo: str) -> list[dict[str, object]] | None:
        """List the labels a repository carries, one per name.

        The baseline's, and an `area:` label for each scope it
        declares. A scope the baseline already names an area for is that
        area: one label, in the baseline's words.

        Returns:
            The labels, or None when its scopes could not be read (said).

        """
        scopes = declared_scopes(repo)
        if scopes is None:
            return None
        if not scopes:
            workflow_command.say(
                f"{repo} declares no commit scopes: the shared areas only"
            )
        labels = {raw(label.get("name")): label for label in self.labels}
        for scope in scopes:
            name = f"{AREA}{scope}"
            area: dict[str, object] = {
                "name": name,
                "color": AREA_COLOR,
                "description": f"The {scope} part of this repository",
            }
            labels.setdefault(name, area)
        return list(labels.values())

    def stale_labels(
        self, repo: str, labels: list[dict[str, object]] | None
    ) -> dict[str, str]:
        """Name the labels a repository has and should not (#3312, #3570).

        One is retired when the baseline retires its name, and stale when
        it is an `area:` label and not one of `labels`, what `labels_for`
        gave. With None, its scopes unread, no area is judged. Names are
        compared as GitHub compares them, in any case: `area: Core` is
        the label the scope `core` has.

        Returns:
            Each one's sort by its name, `retired` or `stale`, in the
            listing's order; none where the listing could not be read
            (said).

        """

        def names(pages: object) -> list[str]:
            return [
                decoded.as_str(label.get("name"), "name")
                for label in rows(pages, "a label")
            ]

        _, listed = shaped(
            f"{repo}'s labels",
            "Issues: read",
            f"repos/{ORG}/{repo}/labels?per_page=100",
            names,
            "--paginate",
            "--slurp",
        )
        retired = {name.lower() for name in self.retired}
        held = {raw(label.get("name")).lower() for label in labels or []}
        stale: dict[str, str] = {}
        for name in listed or []:
            same = name.lower()
            if same in retired:
                stale[name] = "retired"
            elif labels is not None and same.startswith(AREA) and same not in held:
                stale[name] = "stale"
        return stale

    @functools.cached_property
    def plan(self) -> str | None:
        """Read the org's plan, once.

        Returns:
            Its name, or None when it could not be read (said).

        """
        _, name = shaped(
            "the org's plan",
            "an org owner's token — GitHub serves .plan to owners only",
            f"orgs/{ORG}",
            plan_name,
        )
        return name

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
        if self.plan is None:
            return Offer.UNKNOWN
        return Offer.OFFERED if self.plan == "enterprise" else Offer.NOT_OFFERED


def apply_labels(repo: str, labels: list[dict[str, object]]) -> None:
    """Create each label when absent, set it as stated when present.

    A read that fails for any reason but absence writes nothing: a
    POST on a guess would 422 over a label that was there all along.
    """
    for label in labels:
        name = raw(label.get("name"))
        endpoint = f"repos/{ORG}/{repo}/labels/{name}"
        body = json.dumps(label).encode()
        read, _ = probe(
            f"{repo}'s {name} label", "Issues: read", endpoint, absent="Not Found"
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


def wearers(repo: str, name: str) -> list[int] | None:
    """Read which open issues and pull requests wear a label.

    GitHub's issues listing holds both. The name is quoted, as any value
    put in a query is: gh sends the query as it is given.

    Returns:
        Their numbers, or None when they could not be read (said).

    """

    def numbers(pages: object) -> list[int]:
        return [
            decoded.as_int(issue.get("number"), "number")
            for issue in rows(pages, "an issue")
        ]

    _, worn = shaped(
        f"what wears {repo}'s {name} label",
        "Issues: read",
        f"repos/{ORG}/{repo}/issues?labels={urllib.parse.quote(name)}"
        "&state=open&per_page=100",
        numbers,
        "--paginate",
        "--slurp",
    )
    return worn


def retire_labels(repo: str, stale: dict[str, str]) -> None:
    """Delete each label of `stale_labels` that nothing open wears (#3312).

    One that is worn is left, and each number that wears it is named:
    deleting it would take from an open issue what nothing else says of
    it yet. Where the wearers could not be read, nothing is deleted. The
    name is quoted in the path: an `area:` label a person made may hold
    a `#` or a `?`, which would end the path at another label's name.
    """
    for name, sort in stale.items():
        worn = wearers(repo, name)
        if worn is None:
            continue
        if worn:
            numbers = ", ".join(f"#{number}" for number in worn)
            workflow_command.say(
                f"left: {repo}'s {sort} {name} label, worn by {numbers}"
            )
            continue
        write(
            f"{repo}: delete the {sort} {name} label",
            "Issues: write",
            "-X",
            "DELETE",
            f"repos/{ORG}/{repo}/labels/{urllib.parse.quote(name)}",
        )


class Apply(Baseline):
    """The apply half: every repository written to the baseline."""

    def apply(self, repo: str) -> None:
        """PATCH one repository to the baseline and say what was applied.

        A refused write raises `write`'s findings.RefusedError.
        """
        write(
            f"{repo}: settings baseline PATCH",
            "Administration: write",
            "-X",
            "PATCH",
            f"repos/{ORG}/{repo}",
            "--input",
            "-",
            stdin=json.dumps(self.settings).encode(),
        )
        # Unreadable scopes stop the apply for this repository here, as
        # an unreadable publish.yml does below.
        labels = self.labels_for(repo)
        if labels is None:
            workflow_command.say(
                f"applied: {repo} (settings only — commit scopes unreadable)"
            )
            return
        apply_labels(repo, labels)
        retire_labels(repo, self.stale_labels(repo, labels))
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
        # An environment is a repository object, one of the three
        # irreducibly caller-side pieces of the release design. An
        # unreadable publish.yml, or listing, stops the apply for this
        # repository rather than guessing either way.
        entry = publish_entry(repo)
        if entry is Read.UNREAD:
            workflow_command.say(
                f"applied: {repo} (settings and OIDC only — publish.yml unreadable)"
            )
            return
        live = environments(repo)
        if live is None or not all(
            self.apply_environment(repo, name)
            for name in self.environments
            if name in live or (name == PUBLISHING and entry is Read.FOUND)
        ):
            workflow_command.say(
                f"applied: {repo} (settings and OIDC only — environments unreadable)"
            )
            return
        workflow_command.say(self.apply_queue(repo))

    def apply_environment(self, repo: str, name: str) -> bool:
        """Create an environment, or have the one there admit the baseline's refs.

        The PUT is idempotent and asks for no reviewer and no wait: a gate
        mid-release would pause between publish and attest, the one place
        a pause is unsafe.

        Returns:
            False when the refs it admits could not be read (said).

        """
        where = f"repos/{ORG}/{repo}/environments/{name}"
        refs_alone = {"protected_branches": False, "custom_branch_policies": True}
        restricted: dict[str, object] = {"deployment_branch_policy": refs_alone}
        write(
            f"{repo}: restrict the {name} environment",
            "Administration: write",
            "-X",
            "PUT",
            where,
            "--input",
            "-",
            stdin=json.dumps(restricted).encode(),
        )
        have = admitted(repo, name)
        if have is None:
            return False
        want = self.environments[name]
        for ref, policy in want.items():
            if ref not in have:
                write(
                    f"{repo}: admit {ref} to the {name} environment",
                    "Administration: write",
                    "-X",
                    "POST",
                    f"{where}/deployment-branch-policies",
                    "--input",
                    "-",
                    stdin=json.dumps(policy).encode(),
                )
        for ref, number in have.items():
            if ref not in want:
                write(
                    f"{repo}: stop admitting {ref} to the {name} environment",
                    "Administration: write",
                    "-X",
                    "DELETE",
                    f"{where}/deployment-branch-policies/{number}",
                )
        return True

    def apply_queue(self, repo: str) -> str:
        """Write the merge-queue ruleset where GitHub offers it the queue.

        Offered is read from the visibility and the org's plan, never
        assumed; either unreadable, and no ruleset is written on a guess.

        Returns:
            The line that says what was applied.

        """

        def visibility(found: object) -> str:
            return raw(decoded.as_object(found, "the repository").get("visibility"))

        _, seen = shaped(
            f"{repo}'s visibility", "Metadata: read", f"repos/{ORG}/{repo}", visibility
        )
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


def check_oidc(repo: str) -> None:
    """Hold the OIDC sub claim to immutable."""

    def customization(found: object) -> dict[str, object]:
        return decoded.as_object(found, "the customisation")

    _, sub = shaped(
        f"{repo}'s OIDC subject customisation",
        "Administration: read",
        f"repos/{ORG}/{repo}/actions/oidc/customization/sub",
        customization,
    )
    if sub is None:
        return
    flag = sub.get("use_immutable_subject")
    if flag is not True:
        findings.finding("", f"{repo} OIDC sub claim is not immutable ({raw(flag)})")


def check_protection(repo: str, branch: str) -> None:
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

    def contexts(found: object) -> str:
        # Both shapes: `contexts` is the legacy list and `checks` the
        # app-aware one, and a protection can carry either.
        checks = decoded.as_object(found, "the protection").get(
            "required_status_checks"
        )
        required = decoded.as_object(checks or {}, "required_status_checks")
        named = [
            raw(c) for c in decoded.as_array(required.get("contexts") or [], "contexts")
        ]
        named += [
            raw(decoded.as_object(c, "a check").get("context"))
            for c in decoded.as_array(required.get("checks") or [], "checks")
        ]
        return ", ".join(sorted(set(named)))

    _, listed = shaped(
        f"{repo}'s classic branch protection",
        "Administration: read",
        f"repos/{ORG}/{repo}/branches/{branch}/protection",
        contexts,
        absent="Branch not protected",
    )
    if listed is None:
        return
    findings.finding(
        "",
        f"{repo} has CLASSIC branch protection on {branch}",
        [
            f"required contexts: {listed or '(none)'}",
            "delete it in Settings -> Branches. The org rulesets are",
            "the enforcement; a context no workflow reports blocks",
            "every PR with nothing able to satisfy it (#761).",
        ],
    )


def check_apps() -> None:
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

    def selections(found: object) -> dict[str, str]:
        listed = decoded.as_object(found, "the installations").get("installations")
        installs = [
            decoded.as_object(i, "an installation")
            for i in decoded.as_array(listed, "installations")
        ]
        return {
            raw(i.get("app_slug")): raw(i.get("repository_selection")) for i in installs
        }

    _, selected = shaped(
        "the org's App installations",
        "an org owner's token (check AUDIT_TOKEN)",
        f"orgs/{ORG}/installations?per_page=100",
        selections,
    )
    if selected is None:
        return
    for app in APPS:
        selection = selected.get(app)
        if selection is None:
            findings.finding(
                "",
                f"App {app} is not installed on the org",
                ["install it across all repositories:", INSTALLATIONS],
            )
        elif selection != "all":
            findings.finding(
                "",
                f"App {app} installation is '{selection}', not 'all'",
                [
                    "set it back to All repositories:",
                    INSTALLATIONS,
                    "A selected installation strands every repo off the list —",
                    "its first release dies on an unreadable 404 (#757).",
                ],
            )


def check_packages() -> None:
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
        findings.finding(
            "", "cannot read org packages (is PACKAGES_TOKEN set, with read:packages?)"
        )
        return

    def packages(body: object) -> list[tuple[str, str, object]]:
        found: list[tuple[str, str, object]] = []
        for package in rows(body, "a package"):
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

    try:
        listed = packages(decoded.load_json(answer.body))
    except decoded.UndecodableError as err:
        unshaped("org packages", endpoint, err)
        return
    for name, visibility, private in listed:
        # Only a repository the API says is public: a package with no
        # repository, or no `private`, is not judged public.
        if private is False and visibility != "public":
            findings.finding(
                "",
                f"package {name} is {visibility}, but its repository is public",
                ["fix in the package settings — no API sets this"],
            )


def check_labels(repo: str, labels: list[dict[str, object]]) -> None:
    """Hold each label it carries: absent is drift, and so is another colour.

    The description is what tells a maintainer what applying the label
    stops, so it is compared too.
    """

    def stated(found: object) -> dict[str, object]:
        live = decoded.as_object(found, "the label")
        return {k: live.get(k) for k in ("name", "color", "description")}

    for label in labels:
        name = raw(label.get("name"))
        endpoint = f"repos/{ORG}/{repo}/labels/{name}"
        what = f"{repo}'s {name} label"
        read, have = shaped(what, "Issues: read", endpoint, stated, absent="Not Found")
        if read is Read.ABSENT:
            findings.finding("", f"{repo} has no {name} label — {APPLY}")
        if have is None:
            continue
        want = pretty({k: label.get(k) for k in ("name", "color", "description")})
        if want != pretty(have):
            findings.finding(
                "", f"{repo}'s {name} label is not the baseline's", [f"— {APPLY}"]
            )
            for line in differences(want, pretty(have)):
                workflow_command.say(line)


class Check(Baseline):
    """The check half: every repository compared with the baseline.

    Drift is a finding, and so is every read that failed (`probe`), so
    a check keeps no verdict of its own: `main` asks whether one was
    written.
    """

    def check(self, repo: str) -> None:
        """Compare one repository with the baseline, reporting each drift."""

        def repository(found: object) -> dict[str, object]:
            return decoded.as_object(found, "the repository")

        _, actual = shaped(
            f"{repo}'s settings",
            "Administration: read",
            f"repos/{ORG}/{repo}",
            repository,
        )
        # Every check below reads this body, so an unreadable repository
        # skips to the next one: a finding of the read's, never passed over.
        if actual is None:
            return
        for key, want in sorted(self.settings.items()):
            have = raw(actual.get(key))
            if have != raw(want):
                findings.finding("", f"{repo}.{key} = {have} (baseline: {raw(want)})")
        # Where its scopes could not be read, the baseline's own labels are
        # still held.
        labels = self.labels_for(repo)
        check_labels(repo, labels or self.labels)
        for name, sort in self.stale_labels(repo, labels).items():
            findings.finding("", f"{repo} still has the {sort} {name} label — {APPLY}")
        check_oidc(repo)
        self.check_environments(repo)
        # Web-UI commit signoff is enforced at the org level, and once it
        # is, the repos API refuses the key outright (422 on PATCH, even
        # to the enforced value), so it cannot live in the baseline JSON.
        # Asserted here instead: if the org setting regresses, this reds.
        signoff = actual.get("web_commit_signoff_required")
        if signoff is not True:
            findings.finding(
                "",
                f"{repo} web commit signoff is {raw(signoff)}"
                " (org enforcement regressed?)",
            )
        check_protection(repo, raw(actual.get("default_branch")))
        self.check_rulesets(repo, raw(actual.get("visibility")))

    def check_environments(self, repo: str) -> None:
        """Hold each environment to the refs the baseline admits (#3543).

        GitHub creates an environment, with no policy, for the first job
        that names one, so any that is there is judged: one the baseline
        does not name has no decided refs, and is drift. One that is
        absent is drift only under an entry publish.yml. Neither may be
        inferred from a failed read (#862).
        """
        entry = publish_entry(repo)
        live = environments(repo)
        if live is None:
            return
        if entry is Read.FOUND and PUBLISHING not in live:
            findings.finding(
                "", f"{repo} has publish.yml but no {PUBLISHING} environment — {APPLY}"
            )
        for name, custom in live.items():
            want = self.environments.get(name)
            if want is None:
                findings.finding(
                    "",
                    f"{repo} has an environment the baseline does not name: {name}",
                    ["add its refs to settings/environments.json, or delete it"],
                )
                continue
            have = admitted(repo, name) if custom else {}
            if have is not None and sorted(have) != sorted(want):
                live_refs = ", ".join(sorted(have)) if custom else "every ref"
                findings.finding(
                    "",
                    f"{repo}'s {name} environment admits other refs — {APPLY}",
                    [f"admits:   {live_refs}", f"baseline: {', '.join(sorted(want))}"],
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
            return
        for row in rows:
            name = raw(row.get("name"))
            if row.get("name") is None or not name:
                continue
            if name != self.queue_name:
                findings.finding(
                    "",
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
                findings.finding(
                    "",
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
                self.check_queue(repo, raw(row.get("id")))
        held = any(row.get("name") == self.queue_name for row in rows)
        if offered is Offer.OFFERED and not held:
            findings.finding(
                "",
                f"{repo} has no {self.queue_name} ruleset, so its pull requests",
                [f"still need a rebase to merge — {APPLY}"],
            )
        if offered is Offer.UNKNOWN:
            findings.finding(
                "",
                f"cannot tell whether GitHub offers {repo} the merge queue",
                [f"({visibility}, org plan unreadable)"],
            )

    def check_queue(self, repo: str, ruleset: str) -> None:
        """Hold a repository's merge-queue ruleset to merge-queue.json.

        The listing carries no rules, so the ruleset is read whole.
        """

        def shape(found: object) -> dict[str, object]:
            return queue_shape(decoded.as_object(found, "the ruleset"), "the ruleset")

        _, have = shaped(
            f"{repo}'s {self.queue_name} ruleset",
            "Administration: read",
            f"repos/{ORG}/{repo}/rulesets/{ruleset}",
            shape,
        )
        if have is None:
            return
        want = pretty(queue_shape(self.queue, QUEUE.name))
        if want != pretty(have):
            findings.finding(
                "",
                f"{repo}'s {self.queue_name} ruleset is not the baseline's",
                [f"(settings/merge-queue.json) — {APPLY}"],
            )
            for line in differences(want, pretty(have)):
                workflow_command.say(line)


def reconcile(names: list[str]) -> int:
    """Reconcile the listing BY NAME against the roster (#680).

    Refuses to claim from a blind read (#290 finding 7): a token that
    sees an empty or partial population runs the checks zero or few
    times and exits 0 with no output, a clean check indistinguishable
    from no check. The roster is slsa/policy.json's, so a
    narrowed AUDIT_TOKEN selection is red with the unseen names, and an
    import edits the roster and nothing here. Asked of the repository
    the task runs in, by the path git tracks it under (#2013), as
    belt/org_pins.py asks it.

    Returns:
        belt/roster.py's status: 0 when the sets are equal.

    """
    return roster.reconcile(names, Path.cwd())


def covered(baseline: Baseline, repos: int) -> str:
    """Say what a clean check covered (#310 finding 2).

    The population guard makes a silent pass sound, but a reader of a
    green Monday audit should not have to reason their way to what was
    checked.

    Returns:
        The line.

    """
    return (
        f"repo-baseline: {repos} repos checked ({len(baseline.settings)} baseline keys"
        f" + labels ({len(baseline.labels)}, one per declared scope and no other area;"
        f" {len(baseline.retired)} retired)"
        " + OIDC sub + signoff + environments"
        " + classic branch protection + own rulesets each, plus org"
        f" packages and {len(APPS)} App installations), no drift"
    )


def main(argv: list[str]) -> int:
    """Apply the baseline to every repository, or check each against it.

    Returns:
        0 when applied, or checked with no drift; 1 on drift; the
        roster reconciliation's own status when it refuses the listing.

    Raises:
        findings.RefusedError: the population is unreadable (after
            `listing` said why).

    """
    parser = argparse.ArgumentParser(
        prog="belt repo-baseline",
        description=__doc__.splitlines()[0],
    )
    parser.add_argument("mode", choices=("check", "apply"))
    mode = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- Args only types the fields the parser sets; a bare Namespace holds the same
    ).mode
    baseline = Apply() if mode == "apply" else Check()
    names = listing()
    if names is None:
        raise findings.RefusedError(
            "nothing was checked — the population is unreadable."
        )
    status = reconcile(names)
    if status != 0:
        return status
    if isinstance(baseline, Apply):
        for repo in names:
            baseline.apply(repo)
        return 0
    before = findings.written()
    for repo in names:
        baseline.check(repo)
    check_apps()
    check_packages()
    if findings.written() > before:
        return 1
    workflow_command.say(covered(baseline, len(names)))
    return 0
