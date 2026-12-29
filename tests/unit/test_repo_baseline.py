"""Tests for `belt repo-baseline`, against a stand-in forge (#1360, #2191).

The command reads every repository in the org and compares it with the
baseline, or writes each to it. Each row calls `main` in process with
`repo_baseline.gh` replaced by `Forge`: it answers each call from what
the row lays out, answers any other read the way the forge answers a
missing object, accepts any write, and records every call with the
token and input it carried. No row makes a live settings read or
write; the apply rows prove what would be written, never write it.

The clean org every row starts from is at the baseline the command
reads: the keys and labels in `settings/repo-baseline.json` and the
ruleset in `settings/merge-queue.json`, beside the package, with none of
the labels that file retires. Each of its repositories declares one
commit scope and carries its label. Its repositories are ROSTER, which
the rows' own tree tracks as its `slsa/policy.json`: the command runs
there, and `belt/roster.py` reconciles the listing against it, in
process. A row then changes one thing and asserts the command's own
words about it.

Each row carries the issue or pull request of the fix it holds, and
fails on its assertion with that fix's code reverted (#1360). The last
rows call the command's helpers alone, `gh` against a stand-in on PATH.
"""

from __future__ import annotations

import base64
import json
import os
import sys
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import commits, decoded, findings, launcher
from belt import repo_baseline as rb
from belt.stele_findings import POLICY
from belt.tree import ROOT
from tests.support import shared as support
from tests.support.answering import Answer, answering

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

ORG = "monumental-archive"
TASK = "repo-baseline"
APPLY = "run: belt repo-baseline apply"
# The repository a row changes, then the population: every repository
# the planted policy names, in its order.
REPO = ".github"
ROSTER = (REPO, "alpha", "beta")


def read_object(path: Path) -> dict[str, object]:
    """Read a tracked JSON document that holds one object.

    Returns:
        The object.

    """
    return decoded.as_object(decoded.load_json(path.read_bytes()), path.name)


class Baseline(NamedTuple):
    """What the command holds every repository to, from its own files."""

    settings: dict[str, object]
    labels: list[dict[str, object]]
    retired: list[str]
    queue: dict[str, object]
    queue_name: str


@pytest.fixture(scope="session")
def baseline() -> Baseline:
    """Read the two settings files the command reads.

    Returns:
        `settings/repo-baseline.json` split into its keys, its labels and
        the names it retires, and `settings/merge-queue.json` with its name.

    """
    whole = read_object(ROOT / "settings" / "repo-baseline.json")
    queue = read_object(ROOT / "settings" / "merge-queue.json")
    return Baseline(
        settings={
            k: v for k, v in whole.items() if k not in {"labels", "retired_labels"}
        },
        labels=[
            decoded.as_object(label, "a label")
            for label in decoded.as_array(whole["labels"], "labels")
        ],
        retired=[
            decoded.as_str(name, "a name")
            for name in decoded.as_array(whole["retired_labels"], "retired_labels")
        ],
        queue=queue,
        queue_name=decoded.as_str(queue["name"], "name"),
    )


@pytest.fixture(scope="session")
def tree(tmp_path_factory: pytest.TempPathFactory, track: support.Track) -> Path:
    """Track a policy whose population is ROSTER; no row writes to it.

    Returns:
        The tree the command runs in.

    """
    root = tmp_path_factory.mktemp("canon")
    members: list[object] = [{"repo": name} for name in ROSTER]
    population: dict[str, object] = {"repositories": members}
    policy: dict[str, object] = {"population": population}
    path = root / POLICY
    path.parent.mkdir()
    path.write_text(json.dumps(policy))
    track(root)
    return root


APPS = (
    "renovate",
    "monumental-archive-tag-mint",
    "monumental-archive-release",
    "monumental-archive-propose",
    "codecov",
)
LISTING = f"orgs/{ORG}/repos?per_page=100"
PACKAGES = f"orgs/{ORG}/packages?package_type=container&per_page=100"
INSTALLATIONS = f"orgs/{ORG}/installations?per_page=100"
PLAN = f"orgs/{ORG}"
RULESETS = f"repos/{ORG}/{REPO}/rulesets?includes_parents=false"
PUBLISH = f"repos/{ORG}/{REPO}/contents/.github/workflows/publish.yml"
ENVIRONMENTS = f"repos/{ORG}/{REPO}/environments?per_page=100"
ENVIRONMENT = f"repos/{ORG}/{REPO}/environments/publish"
ADMITS = f"{ENVIRONMENT}/deployment-branch-policies?per_page=100"
PROTECTION = f"repos/{ORG}/{REPO}/branches/main/protection"
OIDC = f"repos/{ORG}/{REPO}/actions/oidc/customization/sub"
HOLD = f"repos/{ORG}/{REPO}/labels/hold"
MISE = f"repos/{ORG}/{REPO}/contents/mise.toml"
AREA = f"repos/{ORG}/{REPO}/labels/area: core"
# The label the one scope every clean repository declares becomes.
CORE: dict[str, object] = {
    "name": "area: core",
    "color": "c5def5",
    "description": "The core part of this repository",
}

# The listing of the labels a repository has.
LABELS = f"repos/{ORG}/{REPO}/labels?per_page=100"
# A retired label, and the read of who wears it.
BUG = f"repos/{ORG}/{REPO}/labels/bug"
WORN = f"repos/{ORG}/{REPO}/issues?labels=bug&state=open&per_page=100"
NOT_FOUND = "gh: Not Found (HTTP 404)"
REFUSED = "gh: Resource not accessible by personal access token (HTTP 403)"
LAPSED = "carries the merge queue but GitHub no longer offers"
# gh's flags that take a value; the endpoint is the one bare argument.
VALUED = frozenset({"-X", "--method", "--input", "-F", "--jq"})


@dataclass(frozen=True)
class Call:
    """One call the command made, with what it carried."""

    token: str
    args: tuple[str, ...]
    stdin: bytes | None

    @property
    def method(self) -> str:
        """The call's method: GET unless it names one."""
        for flag in ("-X", "--method"):
            if flag in self.args:
                return self.args[self.args.index(flag) + 1]
        return "GET"

    @property
    def endpoint(self) -> str:
        """The call's one bare argument after `api`."""
        rest = list(self.args[1:])
        while rest:
            arg = rest.pop(0)
            if arg in VALUED:
                rest.pop(0)
            elif not arg.startswith("-"):
                return arg
        return ""


@dataclass
class Forge:
    """A clean org in memory, and the `gh` that serves it."""

    baseline: Baseline
    answers: dict[tuple[str, str], bytes] = field(default_factory=dict)
    refusals: dict[tuple[str, str], str] = field(default_factory=dict)
    printed: dict[tuple[str, str], bytes] = field(default_factory=dict)
    calls: list[Call] = field(default_factory=list)

    def __post_init__(self) -> None:
        """Serve every read a clean check makes."""
        self.answer(LISTING, [{"name": r} for r in ROSTER])
        for repo in ROSTER:
            self.settings(repo)
            for label in self.baseline.labels:
                name = decoded.as_str(label["name"], "a label's name")
                self.answer(f"repos/{ORG}/{repo}/labels/{name}", label)
            self.mise_toml(repo, '[env]\nORG_COMMIT_SCOPES = "core"\n')
            self.answer(f"repos/{ORG}/{repo}/labels/area: core", CORE)
            self.carries(repo, "area: core")
            self.answer(
                f"repos/{ORG}/{repo}/actions/oidc/customization/sub",
                {"use_immutable_subject": True},
            )
            self.answer(
                f"repos/{ORG}/{repo}/environments?per_page=100", {"environments": []}
            )
            self.refuse(
                f"repos/{ORG}/{repo}/branches/main/protection",
                "gh: Branch not protected (HTTP 404)",
            )
            self.answer(
                f"repos/{ORG}/{repo}/rulesets?includes_parents=false",
                [ruleset_row(7, self.baseline.queue_name)],
            )
            self.answer(f"repos/{ORG}/{repo}/rulesets/7", self.baseline.queue)
        self.answer(
            INSTALLATIONS,
            {
                "installations": [
                    {"app_slug": a, "repository_selection": "all"} for a in APPS
                ]
            },
        )
        self.answer(PACKAGES, [])
        self.plan("enterprise")

    def __call__(
        self,
        args: Sequence[str],
        *,
        stdin: bytes | None = None,
        token: str | None = None,
    ) -> rb.Answer:
        """Answer one `gh` call as the forge would.

        Returns:
            The call's answer: a served body, a refusal, the forge's
            404 for a read nothing serves, or an empty success for a
            write.

        """
        carried = os.environ.get("GH_TOKEN", "") if token is None else token
        call = Call(carried, tuple(args), stdin)
        self.calls.append(call)
        key = (call.method, call.endpoint)
        if key in self.refusals:
            return rb.Answer(1, b"", self.refusals[key])
        if key in self.printed:
            return rb.Answer(0, self.printed[key], "")
        if key in self.answers:
            body = self.answers[key]
            if "--slurp" in args:
                body = b"[" + body + b"]"
            return rb.Answer(0, body, "")
        if call.method == "GET":
            return rb.Answer(1, b"", NOT_FOUND)
        return rb.Answer(0, b"{}", "")

    def answer(self, endpoint: str, body: object, method: str = "GET") -> None:
        """Serve `body` as JSON for a call of `endpoint`."""
        self.serve(endpoint, json.dumps(body).encode(), method)

    def serve(self, endpoint: str, body: bytes, method: str = "GET") -> None:
        """Serve `body` as gh prints it for a call of `endpoint`."""
        self.refusals.pop((method, endpoint), None)
        self.answers[method, endpoint] = body

    def print_whole(self, endpoint: str, body: bytes) -> None:
        """Print `body` as gh's whole output for a GET of `endpoint`, pages and all.

        A body `serve` holds is one page, which `--slurp` wraps in a list.
        """
        self.printed["GET", endpoint] = body

    def refuse(self, endpoint: str, said: str, method: str = "GET") -> None:
        """Fail a call of `endpoint` with gh's one line `said`."""
        self.answers.pop((method, endpoint), None)
        self.refusals[method, endpoint] = said

    def settings(self, repo: str, **changed: object) -> None:
        """Serve `repo` at the baseline, public, with `changed` over it."""
        body: dict[str, object] = {
            **self.baseline.settings,
            "web_commit_signoff_required": True,
            "default_branch": "main",
            "visibility": "public",
        }
        self.answer(f"repos/{ORG}/{repo}", body | changed)

    def carries(self, repo: str, *others: str) -> None:
        """List `repo`'s labels: the baseline's, and `others` after them."""
        names = [label["name"] for label in self.baseline.labels]
        self.answer(
            f"repos/{ORG}/{repo}/labels?per_page=100",
            [{"name": name} for name in [*names, *others]],
        )

    def plan(self, name: str) -> None:
        """Serve the org with `name` as its plan."""
        self.answer(PLAN, {"login": ORG, "plan": {"name": name}})

    def publish_yml(self, repo: str, text: str) -> None:
        """Serve a publish.yml for `repo` the way the contents API does."""
        self.file(repo, ".github/workflows/publish.yml", text)

    def environments(self, **admitted: list[str] | None) -> None:
        """Serve the first repository's environments, and the refs each admits.

        None is an environment with no custom policy, for which GitHub
        serves no listing of refs.
        """
        restricted = {"protected_branches": False, "custom_branch_policies": True}
        rows = [
            {
                "name": name.replace("_", "-"),
                "deployment_branch_policy": None if refs is None else restricted,
            }
            for name, refs in admitted.items()
        ]
        self.answer(ENVIRONMENTS, {"environments": rows})
        for row, refs in zip(rows, admitted.values(), strict=True):
            if refs is not None:
                self.admits(str(row["name"]), refs)

    def admits(self, environment: str, refs: list[str]) -> None:
        """Serve the refs an environment admits, each policy numbered from 1."""
        policies = [
            dict(zip(("type", "name"), ref.split(), strict=True)) | {"id": number}
            for number, ref in enumerate(refs, start=1)
        ]
        self.answer(
            f"repos/{ORG}/{REPO}/environments/{environment}"
            "/deployment-branch-policies?per_page=100",
            {"branch_policies": policies},
        )

    def mise_toml(self, repo: str, text: str) -> None:
        """Serve a mise.toml for `repo` the way the contents API does."""
        self.file(repo, "mise.toml", text)

    def file(self, repo: str, path: str, text: str) -> None:
        """Serve one file of `repo` the way the contents API does."""
        encoded = base64.b64encode(text.encode()).decode()
        self.answer(f"repos/{ORG}/{repo}/contents/{path}", {"content": encoded})

    def touched(self, fragment: str) -> list[Call]:
        """Read back every call whose endpoint holds `fragment`.

        Returns:
            Those calls, in order.

        """
        return [c for c in self.calls if fragment in c.endpoint]

    def writes(self) -> list[tuple[str, str]]:
        """Read back every write, by method and endpoint.

        Returns:
            (method, endpoint) per write, in order.

        """
        return [(c.method, c.endpoint) for c in self.calls if c.method != "GET"]


def ruleset_row(ruleset: int, name: str) -> dict[str, object]:
    """Write one row of a repository's rulesets listing.

    Returns:
        The row, as the listing carries it.

    """
    return {
        "id": ruleset,
        "name": name,
        "target": "branch",
        "enforcement": "active",
        "source_type": "Repository",
    }


@dataclass(frozen=True)
class Run:
    """What one run said and how it ended."""

    status: int
    out: str
    err: str


class Org:
    """A row's forge, and how it runs the command against it."""

    def __init__(self, baseline: Baseline, capfd: pytest.CaptureFixture[str]) -> None:
        """Start from the clean org."""
        self.forge = Forge(baseline)
        self.capfd = capfd

    def run(self, *argv: str) -> Run:
        """Run `belt repo-baseline <argv>` in process, against the forge.

        Returns:
            Its status and what it printed.

        """
        status = launcher.ended(lambda: rb.main(list(argv)))
        out, err = self.capfd.readouterr()
        return Run(status, out, err)

    def check(self) -> Run:
        """Run the check.

        Returns:
            Its status and what it printed.

        """
        return self.run("check")

    def apply(self) -> Run:
        """Run the apply.

        Returns:
            Its status and what it printed.

        """
        return self.run("apply")


@pytest.fixture
def org(
    baseline: Baseline,
    tree: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> Org:
    """Give each row a clean org, served in place of the forge.

    The row runs from the tree that tracks the roster, as the task runs
    from the repository (belt/repo_baseline.py reconcile).

    Returns:
        The row's org.

    """
    as_task(TASK)
    monkeypatch.chdir(tree)
    monkeypatch.setenv("GH_TOKEN", "audit-token")
    monkeypatch.setenv("PACKAGES_TOKEN", "packages-token")
    # The launcher names the command in sys.argv; the row gets it back.
    monkeypatch.setattr(sys, "argv", sys.argv)
    monkeypatch.setattr(findings, "_count", [0])
    made = Org(baseline, capfd)
    monkeypatch.setattr(rb, "gh", made.forge)
    return made


def drifted(done: Run, said: str) -> None:
    """Assert the run said `said` on stderr and ended on drift."""
    assert said in done.err, done.err
    assert done.status == 1, done.out + done.err
    assert "no drift" not in done.out


def cannot_read(what: str, endpoint: str, *rest: str) -> str:
    """Write the finding an unshaped read gives.

    Returns:
        Its lines.

    """
    return "".join(
        f"{line}\n"
        for line in (
            f"{TASK}: cannot read {what}",
            f"  endpoint: {endpoint}",
            *(f"  {r}" for r in rest),
        )
    )


def refused(what: str, endpoint: str, grant: str, said: str = REFUSED) -> str:
    """Write the finding a refused read gives.

    Returns:
        Its lines.

    """
    return cannot_read(what, endpoint, f"needs:    {grant}", f"gh said:  {said}")


# The clean org, and what a check reads.


def test_a_clean_check_says_what_it_checked(org: Org, baseline: Baseline) -> None:
    """A clean run names its coverage; silence is no proof (#311).

    A check that exited 0 printing nothing could not be told apart
    from one that checked nothing.
    """
    done = org.check()
    assert done.status == 0, done.out + done.err
    assert not done.err
    assert done.out == (
        f"repo-baseline: {len(ROSTER)} repos checked"
        f" ({len(baseline.settings)} baseline keys + labels"
        f" ({len(baseline.labels)}, one per declared scope and no other area;"
        f" {len(baseline.retired)} retired)"
        " + OIDC sub + signoff + environments +"
        " classic branch protection + own rulesets each, plus org packages and"
        " 5 App installations), no drift\n"
    )


def test_the_listing_is_read_over_rest(org: Org) -> None:
    """The population is read from the REST API, never `gh repo list` (#30).

    `gh repo list` is GraphQL, and the audit's fine-grained token
    supports only REST: the listing 401'd and the check ran on
    nothing.
    """
    org.check()
    args = [c.args for c in org.forge.calls]
    assert ("api", LISTING, "--paginate", "--slurp") in args
    assert all(a[0] == "api" for a in args), args


def test_packages_are_read_with_the_packages_token(org: Org) -> None:
    """The container listing carries PACKAGES_TOKEN, not the audit token (#194).

    The org's packages API needs a classic token with read:packages;
    the audit token is a fine-grained one scoped to an environment,
    and cannot read them.
    """
    org.check()
    tokens = [c.token for c in org.forge.calls if c.endpoint == PACKAGES]
    assert tokens == ["packages-token"]
    others = {c.token for c in org.forge.calls if c.endpoint != PACKAGES}
    assert others == {"audit-token"}


def test_an_unset_packages_token_is_sent_empty(
    org: Org, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no PACKAGES_TOKEN the audit token is never sent in its place."""
    monkeypatch.delenv("PACKAGES_TOKEN")
    org.check()
    tokens = [c.token for c in org.forge.calls if c.endpoint == PACKAGES]
    assert tokens == [""]


def test_a_launched_check_names_its_findings_by_the_command(
    baseline: Baseline,
    tree: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Off mise the findings name the command, as the workflow step runs it.

    org-settings.yml's baseline-drift step names no task, so the finding
    writer falls back to the command the launcher was given.
    """
    monkeypatch.chdir(tree)
    forge = Forge(baseline)
    forge.settings(REPO, has_wiki=True)
    monkeypatch.setattr(rb, "gh", forge)
    monkeypatch.setattr(sys, "argv", ["pytest"])
    status = launcher.launch(["repo-baseline", "check"])
    err = capfd.readouterr().err
    assert status == 1
    assert f"repo-baseline: {REPO}.has_wiki = true (baseline: false)\n" in err


# The population.


def test_a_refused_listing_says_which_call_and_what_it_needs(org: Org) -> None:
    """One line of gh's was the whole output of a dead audit leg (#862).

    Under `set -e` the first refused read killed the run with
    `gh: Resource not accessible by personal access token (HTTP
    403)` and nothing to say which call it answered.
    """
    org.forge.refuse(LISTING, REFUSED)
    done = org.check()
    assert done.status == 1
    assert done.err == (
        refused(
            "the org's repository listing",
            LISTING,
            "an org owner's token — a fine-grained PAT scoped to SELECTED"
            " repositories is refused here",
        )
        + f"{TASK}: nothing was checked — the population is unreadable.\n"
    )
    assert not done.out


def test_a_refused_listing_applies_nothing(org: Org) -> None:
    """The apply stops at the same refusal, having written nothing."""
    org.forge.refuse(LISTING, REFUSED)
    done = org.apply()
    assert done.status == 1
    assert f"{TASK}: nothing was checked — the population is unreadable.\n" in done.err
    assert org.forge.writes() == []


def test_a_listing_that_is_not_json_is_unreadable(org: Org) -> None:
    """A body gh printed that is not JSON is a named read failure."""
    org.forge.serve(LISTING, b"not json")
    done = org.check()
    assert done.status == 1
    assert done.err == (
        cannot_read(
            "the org's repository listing",
            LISTING,
            "Expecting value: line 1 column 2 (char 1)",
        )
        + f"{TASK}: nothing was checked — the population is unreadable.\n"
    )


@pytest.mark.parametrize(
    ("page", "reason"),
    [
        pytest.param([{"id": 1}], "name is not a string", id="no-name"),
        pytest.param([1], "a repository is not an object", id="not-an-object"),
        pytest.param({"a": 1}, "a page is not a list", id="page-not-a-list"),
    ],
)
def test_a_listing_page_that_is_not_repositories_is_unreadable(
    org: Org, page: object, reason: str
) -> None:
    """A repository the listing does not name is not a population."""
    org.forge.answer(LISTING, page)
    done = org.check()
    assert done.status == 1
    assert done.err == (
        cannot_read("the org's repository listing", LISTING, reason)
        + f"{TASK}: nothing was checked — the population is unreadable.\n"
    )


def test_a_listing_that_is_not_pages_is_unreadable(org: Org) -> None:
    """Output that is not the list of pages `--slurp` prints is refused by name."""
    org.forge.print_whole(LISTING, b"{}")
    done = org.check()
    assert done.status == 1
    assert done.err == (
        cannot_read("the org's repository listing", LISTING, "the pages is not a list")
        + f"{TASK}: nothing was checked — the population is unreadable.\n"
    )


def test_an_unseen_repository_is_red_by_name(org: Org) -> None:
    """A narrowed token's listing is reconciled against the roster (#680).

    A token that sees fewer repositories than exist made the walk exit
    0 with nothing checked (#290 finding 7).
    """
    org.forge.answer(LISTING, [{"name": r} for r in ROSTER[1:]])
    done = org.check()
    assert done.status == 1
    assert (
        f"{TASK}: {REPO}: in the roster, not visible to this token — an unseen"
        " repository is unchecked, not clean\n"
    ) in done.err
    assert org.forge.touched(f"repos/{ORG}/") == []


# The repository object.


def test_a_refused_repository_read_drifts_and_moves_on(org: Org) -> None:
    """Every check reads the repository; unreadable is drift, not a pass."""
    org.forge.refuse(f"repos/{ORG}/{REPO}", REFUSED)
    done = org.check()
    drifted(
        done,
        refused(f"{REPO}'s settings", f"repos/{ORG}/{REPO}", "Administration: read"),
    )
    assert org.forge.touched(f"repos/{ORG}/{REPO}/") == []
    assert org.forge.touched(f"repos/{ORG}/{ROSTER[1]}/labels/")


def test_a_repository_that_is_not_an_object_drifts(org: Org) -> None:
    """A repository body that is a list is unreadable by name."""
    org.forge.answer(f"repos/{ORG}/{REPO}", [])
    drifted(
        org.check(),
        cannot_read(
            f"{REPO}'s settings",
            f"repos/{ORG}/{REPO}",
            "the repository is not an object",
        ),
    )


def test_a_setting_off_the_baseline_drifts(org: Org) -> None:
    """Each baseline key is compared as `jq -r` prints it."""
    org.forge.settings(REPO, has_wiki=True, squash_merge_commit_title="COMMIT")
    done = org.check()
    drifted(done, f"{TASK}: {REPO}.has_wiki = true (baseline: false)\n")
    assert (
        f"{TASK}: {REPO}.squash_merge_commit_title = COMMIT (baseline: PR_TITLE)\n"
    ) in done.err


def test_a_missing_setting_reads_as_null(org: Org, baseline: Baseline) -> None:
    """A key the forge does not return is null, never the baseline's."""
    body: dict[str, object] = {
        k: v for k, v in baseline.settings.items() if k != "allow_auto_merge"
    }
    body |= {"web_commit_signoff_required": True, "default_branch": "main"}
    body["visibility"] = "public"
    org.forge.answer(f"repos/{ORG}/{REPO}", body)
    drifted(org.check(), f"{TASK}: {REPO}.allow_auto_merge = null (baseline: true)\n")


def test_a_repo_without_signoff_drifts(org: Org) -> None:
    """Enforced at the org, so the baseline stopped PATCHing it; check reads it."""
    org.forge.settings(REPO, web_commit_signoff_required=False)
    drifted(
        org.check(),
        f"{TASK}: {REPO} web commit signoff is false (org enforcement regressed?)\n",
    )


# Labels.


def test_a_missing_label_drifts(org: Org) -> None:
    """A repository with no `hold` label has a veto nobody can apply (#1188)."""
    org.forge.refuse(HOLD, NOT_FOUND)
    drifted(org.check(), f"{TASK}: {REPO} has no hold label — {APPLY}\n")


def test_a_label_off_the_baseline_drifts_and_shows_the_difference(
    org: Org, baseline: Baseline
) -> None:
    """The description tells a maintainer what applying the label stops."""
    hold = baseline.labels[0]
    org.forge.answer(HOLD, hold | {"color": "000000", "id": 3})
    done = org.check()
    drifted(done, f"{TASK}: {REPO}'s hold label is not the baseline's\n  — {APPLY}\n")
    assert done.out == (
        f'       <   "color": "{hold["color"]}",\n       >   "color": "000000",\n'
    )


def test_a_refused_label_read_drifts(org: Org) -> None:
    """A label the token cannot read is drift, never present or absent."""
    org.forge.refuse(HOLD, REFUSED)
    done = org.check()
    drifted(done, refused(f"{REPO}'s hold label", HOLD, "Issues: read"))
    assert "has no hold label" not in done.err


def test_every_missing_label_is_named(org: Org, baseline: Baseline) -> None:
    """One missing label does not end the walk over the others."""
    org.forge.refuse(HOLD, NOT_FOUND)
    second = decoded.as_str(baseline.labels[1]["name"], "a label's name")
    org.forge.refuse(f"repos/{ORG}/{REPO}/labels/{second}", NOT_FOUND)
    done = org.check()
    drifted(done, f"{TASK}: {REPO} has no hold label — {APPLY}\n")
    assert f"{TASK}: {REPO} has no {second} label — {APPLY}\n" in done.err


def test_an_unreadable_label_does_not_end_the_walk(
    org: Org, baseline: Baseline
) -> None:
    """A label the token cannot read is drift, and the next is still read."""
    org.forge.refuse(HOLD, REFUSED)
    second = decoded.as_str(baseline.labels[1]["name"], "a label's name")
    org.forge.refuse(f"repos/{ORG}/{REPO}/labels/{second}", NOT_FOUND)
    drifted(org.check(), f"{TASK}: {REPO} has no {second} label — {APPLY}\n")


def test_a_label_that_is_not_an_object_drifts(org: Org) -> None:
    """A label body that is a list is unreadable by name."""
    org.forge.answer(HOLD, [])
    drifted(
        org.check(),
        cannot_read(f"{REPO}'s hold label", HOLD, "the label is not an object"),
    )


def test_the_baseline_holds_the_four_labels_3312_added(baseline: Baseline) -> None:
    """A watch has a kind, Renovate's freeze exists, and a record reads two.

    `.bestpractices.json` answers `small_tasks` by the open issues that
    wear `good first issue` and `help wanted` (#3312).
    """
    held = {label["name"] for label in baseline.labels}
    added = {"kind: standing", "stop-updating", "good first issue", "help wanted"}
    assert added <= held


# The retired labels: the ones a machine made and nobody chose (#3312).


def test_a_retired_label_a_repository_still_has_is_a_finding_in_check(
    org: Org,
) -> None:
    """Each is named, in whatever case the repository spells it."""
    org.forge.carries(REPO, "area: core", "Bug", "wontfix")
    done = org.check()
    assert done.status == 1, done.out + done.err
    assert done.err == (
        f"{TASK}: {REPO} still has the retired Bug label — {APPLY}\n"
        f"{TASK}: {REPO} still has the retired wontfix label — {APPLY}\n"
    )


def test_a_refused_label_listing_drifts(org: Org) -> None:
    """Labels the token cannot list are not labels that are gone."""
    org.forge.refuse(LABELS, REFUSED)
    done = org.check()
    assert done.status == 1, done.out + done.err
    assert done.err == refused(f"{REPO}'s labels", LABELS, "Issues: read")


@pytest.mark.parametrize(
    ("pages", "said"),
    [
        pytest.param(b"{}", "the pages is not a list", id="pages"),
        pytest.param(b"[{}]", "a page is not a list", id="page"),
        pytest.param(b"[[1]]", "a label is not an object", id="label"),
        pytest.param(b"[[{}]]", "name is not a string", id="name"),
    ],
)
def test_a_label_listing_that_is_not_one_is_unreadable(
    org: Org, pages: bytes, said: str
) -> None:
    """A body of another shape is refused by name."""
    org.forge.print_whole(LABELS, pages)
    done = org.check()
    assert done.status == 1, done.out + done.err
    assert done.err == cannot_read(f"{REPO}'s labels", LABELS, said)


def test_the_labels_a_repository_has_are_listed_once(org: Org) -> None:
    """Every page is read, in one call, and no unwanted label by its name."""
    org.check()
    assert [c.args for c in org.forge.calls if c.endpoint == LABELS] == [
        ("api", LABELS, "--paginate", "--slurp")
    ]
    assert org.forge.touched(BUG) == []


def test_a_label_of_the_repository_itself_is_left_alone(org: Org) -> None:
    """A label neither the baseline's nor an area is its own, in both modes."""
    org.forge.carries(REPO, "area: core", "subject: maps", "area")
    done = org.check()
    assert done.status == 0, done.out + done.err
    assert applied(org) == [f"applied: {r}" for r in ROSTER]
    assert org.forge.touched("maps") == []
    assert "DELETE" not in {method for method, _ in org.forge.writes()}


def test_a_block_label_is_not_the_baselines_and_is_not_read(org: Org) -> None:
    """A block is its link: the label is held neither present nor absent (#3440)."""
    name = "blocked by: alpha"
    org.forge.carries(REPO, "area: core", name)
    done = org.check()
    assert done.status == 0, done.out + done.err
    assert not done.err
    assert org.forge.touched(f"/labels/{name}") == []


# The areas: the shared three, and one per scope the repository declares.


def test_the_baseline_names_the_shared_areas(baseline: Baseline) -> None:
    """Every repository has the three, in the colour a scope's area has."""
    shared = [
        (label["name"], label["color"])
        for label in baseline.labels
        if str(label["name"]).startswith("area: ")
    ]
    assert shared == [
        ("area: release", rb.AREA_COLOR),
        ("area: tooling", rb.AREA_COLOR),
        ("area: testing", rb.AREA_COLOR),
    ]


def test_a_missing_area_label_is_a_finding_in_check(org: Org) -> None:
    """A declared scope with no label is drift, as a baseline label is (#3214)."""
    org.forge.refuse(AREA, NOT_FOUND)
    done = org.check()
    drifted(done, f"{TASK}: {REPO} has no area: core label — {APPLY}\n")
    assert done.err.count("\n") == 1, done.err


def test_an_area_label_whose_scope_is_not_declared_is_a_finding_in_check(
    org: Org,
) -> None:
    """A label outlived its scope, and nothing looked for it (#3570)."""
    org.forge.carries(REPO, "area: canon", "area: core", "Area: Deps")
    done = org.check()
    assert done.status == 1, done.out + done.err
    assert done.err == (
        f"{TASK}: {REPO} still has the stale area: canon label — {APPLY}\n"
        f"{TASK}: {REPO} still has the stale Area: Deps label — {APPLY}\n"
    )


def test_an_area_label_in_another_case_is_its_scopes(org: Org) -> None:
    """GitHub tells no two names apart by case, so neither mode does.

    Read as stale, the declared scope's one label would be deleted.
    """
    org.forge.carries(REPO, "Area: Core")
    done = org.check()
    assert done.status == 0, done.out + done.err
    applied(org)
    assert "DELETE" not in {method for method, _ in org.forge.writes()}


def test_with_the_scopes_unreadable_only_a_retired_label_is_judged(org: Org) -> None:
    """No area is stale on a guess, and none is deleted (#3570)."""
    org.forge.refuse(MISE, REFUSED)
    org.forge.carries(REPO, "area: core", "area: deps", "bug")
    done = org.check()
    assert done.status == 1, done.out + done.err
    assert done.err == (
        refused(f"{REPO}'s mise.toml", MISE, "Contents: read")
        + f"{TASK}: {REPO} still has the retired bug label — {APPLY}\n"
    )
    unread(org)
    assert "DELETE" not in {method for method, _ in org.forge.writes()}


def test_an_area_label_off_its_scope_drifts(org: Org) -> None:
    """A label a person made by hand in other words is not the scope's."""
    org.forge.answer(AREA, CORE | {"description": "the parser"})
    done = org.check()
    drifted(done, f"{TASK}: {REPO}'s area: core label is not the baseline's\n")
    assert done.out == (
        f'       <   "description": "{CORE["description"]}",\n'
        '       >   "description": "the parser",\n'
    )


NO_SCOPES = f"{REPO} declares no commit scopes: the shared areas only"


def no_mise_toml(forge: Forge) -> None:
    """Take the first repository's mise.toml away."""
    forge.refuse(MISE, NOT_FOUND)


def no_env(forge: Forge) -> None:
    """Give the first repository a mise.toml with no [env]."""
    forge.mise_toml(REPO, '[tools]\nnode = "26"\n')


def no_list(forge: Forge) -> None:
    """Give the first repository a mise.toml whose [env] declares no scopes."""
    forge.mise_toml(REPO, '[env]\nOTHER = "core"\n')


@pytest.mark.parametrize("before", [no_mise_toml, no_env, no_list])
def test_a_repository_with_no_scopes_gets_the_shared_areas_only_and_says_so(
    org: Org, baseline: Baseline, before: Callable[[Forge], None]
) -> None:
    """Declaring no parts is an answer, said in one line in both modes (#3214)."""
    before(org.forge)
    org.forge.carries(REPO)
    done = org.check()
    assert done.status == 0, done.out + done.err
    assert done.out.splitlines()[0] == NO_SCOPES
    assert done.out.count("declares no commit scopes") == 1
    assert org.forge.touched(AREA) == []
    assert applied(org)[:2] == [NO_SCOPES, f"applied: {REPO}"]
    assert [
        endpoint
        for _, endpoint in org.forge.writes()
        if endpoint.startswith(f"repos/{ORG}/{REPO}/labels")
    ] == [f"repos/{ORG}/{REPO}/labels/{label['name']}" for label in baseline.labels]


def test_a_scope_the_commit_lint_refuses_is_refused_here_in_the_same_words(
    org: Org,
) -> None:
    """One reader, one refusal; the baseline's own labels are still held (#3214)."""
    org.forge.mise_toml(REPO, "[env]\nORG_COMMIT_SCOPES = 'core,Emit'\n")
    org.forge.refuse(HOLD, NOT_FOUND)
    with pytest.raises(findings.RefusedError) as lint:
        commits.composed("", "core,Emit")
    done = org.check()
    drifted(done, f"{TASK}: {REPO} has no hold label — {APPLY}\n")
    assert done.err.startswith(
        f"{TASK}: {REPO}'s mise.toml: {lint.value}\n  {lint.value.detail[0]}\n"
    )
    assert org.forge.touched(AREA) == []


@pytest.mark.parametrize(
    ("text", "said"),
    [
        pytest.param("env = 1\n", "env is not an object", id="env"),
        pytest.param(
            "[env]\nORG_COMMIT_SCOPES = false\n",
            "ORG_COMMIT_SCOPES is not a string",
            id="list",
        ),
        pytest.param(
            "[env\n",
            "Expected ']' at the end of a table declaration (at line 1, column 5)",
            id="toml",
        ),
    ],
)
def test_a_mise_toml_that_does_not_decode_is_not_no_scopes(
    org: Org, text: str, said: str
) -> None:
    """A mise.toml that is not one is a finding, never "declares none"."""
    org.forge.mise_toml(REPO, text)
    done = org.check()
    drifted(done, f"{TASK}: {REPO}'s mise.toml: {said}\n")
    assert "declares no commit scopes" not in done.out


def test_a_refused_mise_toml_read_is_not_no_scopes(org: Org) -> None:
    """A 403 is drift by name, and says nothing of the scopes (#862)."""
    org.forge.refuse(MISE, REFUSED)
    done = org.check()
    drifted(done, refused(f"{REPO}'s mise.toml", MISE, "Contents: read"))
    assert not done.out


def test_a_mise_toml_whose_content_is_not_base64_is_unreadable(org: Org) -> None:
    """The file named is the one read, not publish.yml."""
    org.forge.answer(MISE, {"content": "@not base64@"})
    drifted(
        org.check(),
        f"{TASK}: cannot read {REPO}'s mise.toml: mise.toml did not decode\n"
        "  base64 said: Only base64 data is allowed\n",
    )


def test_a_scope_that_is_a_shared_area_is_that_area(org: Org) -> None:
    """A repository whose scope is `testing` has one label, the baseline's."""
    org.forge.mise_toml(REPO, '[env]\nORG_COMMIT_SCOPES = "testing,core"\n')
    done = org.check()
    assert done.status == 0, done.out + done.err
    assert len(org.forge.touched(f"repos/{ORG}/{REPO}/labels/area: testing")) == 1


def test_a_canon_scope_left_out_of_the_list_has_no_area(org: Org) -> None:
    """The commit lint allows `deps` unlisted; no label comes of it (#3292)."""
    org.forge.mise_toml(REPO, '[env]\nORG_COMMIT_SCOPES = "core"\n')
    done = org.check()
    assert done.status == 0, done.out + done.err
    assert len(org.forge.touched(AREA)) == 1
    assert not org.forge.touched(f"repos/{ORG}/{REPO}/labels/area: deps")


# OIDC.


def test_a_mutable_oidc_subject_drifts(org: Org) -> None:
    """The immutable sub claim survives a rename or transfer."""
    org.forge.answer(OIDC, {"use_immutable_subject": False})
    drifted(org.check(), f"{TASK}: {REPO} OIDC sub claim is not immutable (false)\n")


def test_a_refused_oidc_read_drifts(org: Org) -> None:
    """The customisation unread is drift by name."""
    org.forge.refuse(OIDC, REFUSED)
    drifted(
        org.check(),
        refused(f"{REPO}'s OIDC subject customisation", OIDC, "Administration: read"),
    )


def test_an_oidc_body_that_is_not_an_object_drifts(org: Org) -> None:
    """A customisation body that is a list is unreadable by name."""
    org.forge.answer(OIDC, [])
    drifted(
        org.check(),
        cannot_read(
            f"{REPO}'s OIDC subject customisation",
            OIDC,
            "the customisation is not an object",
        ),
    )


# The environments.


def environments_file(
    monkeypatch: pytest.MonkeyPatch, root: Path, body: object
) -> None:
    """Have the command read `body` as settings/environments.json."""
    path = root / "environments.json"
    path.write_text(json.dumps(body))
    monkeypatch.setattr(rb, "ENVIRONMENTS", path)


@pytest.mark.parametrize(
    ("body", "said"),
    [
        pytest.param({"audit": 1}, "audit is not a list", id="no list"),
        pytest.param(
            {"audit": [1]}, "a policy of audit is not an object", id="no object"
        ),
    ],
)
def test_a_misshapen_environments_file_is_refused_by_name(
    org: Org,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    body: object,
    said: str,
) -> None:
    """The canon's own file is read before anything is asked of the forge."""
    environments_file(monkeypatch, tmp_path, body)
    done = org.check()
    assert done.status == 1
    assert done.err == f"{TASK}: environments.json: {said}\n"
    assert org.forge.calls == []


def test_every_ref_the_baseline_admits_is_named(
    org: Org, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """In one order, whatever the file's."""
    tags = {"type": "tag", "name": "v*"}
    main = {"type": "branch", "name": "main"}
    environments_file(monkeypatch, tmp_path, {"audit": [tags, main]})
    org.forge.environments(audit=["branch main"])
    drifted(org.check(), "  admits:   branch main\n  baseline: branch main, tag v*\n")


def test_a_reusable_publish_yml_needs_no_environment(org: Org) -> None:
    """A `workflow_call` publish.yml is the canon's shared one, not an entry.

    The probe matched the canon's reusable publish.yml and demanded
    an environment of the repository that publishes nothing.
    """
    org.forge.publish_yml(REPO, "on:\n  workflow_call:\n    inputs: {}\n")
    done = org.check()
    assert done.status == 0, done.out + done.err
    assert org.forge.touched("environments/publish") == []


@pytest.mark.parametrize(
    "written",
    [
        pytest.param('on:\n  "workflow_call":\n    inputs: {}\n', id="quoted key"),
        pytest.param('on: "workflow\\x5fcall"\n', id="escaped string"),
        pytest.param("on: [workflow_dispatch, workflow_call]\n", id="list"),
    ],
)
def test_workflow_call_in_any_spelling_is_reusable(org: Org, written: str) -> None:
    """The event is what `on` holds once parsed, however it is written (#3483)."""
    org.forge.publish_yml(REPO, written)
    done = org.check()
    assert done.status == 0, done.out + done.err
    assert org.forge.touched("environments/publish") == []


@pytest.mark.parametrize(
    "written",
    [
        pytest.param(
            "# never workflow_call\non:\n  push:\n    tags: ['v*']\n", id="above"
        ),
        pytest.param("on: push # not workflow_call\n", id="beside"),
    ],
)
def test_workflow_call_in_a_comment_is_still_an_entry(org: Org, written: str) -> None:
    """A comment names no event: read as one, it skipped the environment (#3483)."""
    org.forge.publish_yml(REPO, written)
    drifted(
        org.check(),
        f"{TASK}: {REPO} has publish.yml but no publish environment — {rb.APPLY}\n",
    )


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        pytest.param(b"on: [workflow_call\n", "", id="not YAML"),
        pytest.param(b"- push\n", "the document is not an object", id="a list"),
        pytest.param(
            b"on: \xff\n", "not UTF-8: byte 4 cannot be decoded", id="not UTF-8"
        ),
    ],
)
def test_a_publish_yml_the_parser_refuses_is_unreadable(
    org: Org, body: bytes, reason: str
) -> None:
    """Neither an entry nor reusable: said by name, and no environment is asked for."""
    org.forge.answer(PUBLISH, {"content": base64.b64encode(body).decode()})
    done = org.check()
    drifted(done, cannot_read(f"{REPO}'s publish.yml", PUBLISH))
    assert f"  {reason}" in done.err
    assert "has publish.yml but no publish environment" not in done.err
    assert org.forge.touched("environments/publish") == []


def test_an_entry_publish_yml_without_an_environment_drifts(org: Org) -> None:
    """The other half: a tag-triggered caller stub does need one."""
    org.forge.publish_yml(REPO, "on:\n  push:\n    tags: ['v*']\n")
    drifted(
        org.check(),
        f"{TASK}: {REPO} has publish.yml but no publish environment — {rb.APPLY}\n",
    )


# Every environment at the refs settings/environments.json gives it.
RESTRICTED = {
    "audit": ["branch main"],
    "publish": ["tag v*"],
    "source_attest": ["branch main"],
}


def test_every_environment_at_its_refs_is_clean(org: Org) -> None:
    """An entry with its environment, and the rest."""
    entry(org.forge)
    org.forge.environments(**RESTRICTED)
    done = org.check()
    assert done.status == 0, done.out + done.err


@pytest.mark.parametrize(
    ("name", "refs", "admits", "wanted"),
    [
        pytest.param("audit", None, "every ref", "branch main", id="no policy"),
        pytest.param("audit", [], "", "branch main", id="no ref"),
        pytest.param(
            "publish", ["branch main"], "branch main", "tag v*", id="another ref"
        ),
        pytest.param(
            "publish", ["branch v*"], "branch v*", "tag v*", id="a branch for a tag"
        ),
        pytest.param(
            "source-attest",
            ["tag v*", "branch main"],
            "branch main, tag v*",
            "branch main",
            id="one too many",
        ),
    ],
)
def test_an_environment_at_other_refs_drifts(
    org: Org, name: str, refs: list[str] | None, admits: str, wanted: str
) -> None:
    """With no policy a secret in it is readable from any branch (#3543)."""
    org.forge.environments(**{name: refs})
    done = org.check()
    assert done.status == 1
    assert done.err == (
        f"{TASK}: {REPO}'s {name} environment admits other refs — {rb.APPLY}\n"
        f"  admits:   {admits}\n"
        f"  baseline: {wanted}\n"
    )


def test_protected_branches_are_no_stated_refs(org: Org) -> None:
    """The other policy GitHub has names no ref, and serves no listing."""
    policy = {"protected_branches": True, "custom_branch_policies": False}
    org.forge.answer(
        ENVIRONMENTS,
        {"environments": [{"name": "audit", "deployment_branch_policy": policy}]},
    )
    drifted(org.check(), "  admits:   every ref\n")
    assert org.forge.touched("deployment-branch-policies") == []


def test_an_environment_the_baseline_does_not_name_drifts(org: Org) -> None:
    """GitHub creates one for any job that names one; the next is judged too."""
    org.forge.environments(staging=["branch main"], audit=None)
    done = org.check()
    assert done.status == 1
    assert done.err == (
        f"{TASK}: {REPO} has an environment the baseline does not name: staging\n"
        "  add its refs to settings/environments.json, or delete it\n"
        f"{TASK}: {REPO}'s audit environment admits other refs — {rb.APPLY}\n"
        "  admits:   every ref\n"
        "  baseline: branch main\n"
    )


def test_a_refused_environments_read_drifts(org: Org) -> None:
    """Environments the token cannot read are drift, never absent (#862)."""
    entry(org.forge)
    org.forge.refuse(ENVIRONMENTS, REFUSED)
    done = org.check()
    drifted(done, refused(f"{REPO}'s environments", ENVIRONMENTS, "Actions: read"))
    assert "but no" not in done.err


def test_a_refused_read_of_the_refs_drifts(org: Org) -> None:
    """Refs that cannot be read are said so, never called other refs."""
    org.forge.environments(publish=["tag v*"])
    org.forge.refuse(ADMITS, REFUSED)
    done = org.check()
    assert done.status == 1
    assert done.err == refused(
        f"the refs {REPO}'s publish environment admits", ADMITS, "Actions: read"
    )


@pytest.mark.parametrize(
    ("body", "said"),
    [
        pytest.param([], "the listing is not an object", id="a list"),
        pytest.param({}, "environments is not a list", id="no list"),
        pytest.param(
            {"environments": [1]}, "an environment is not an object", id="no object"
        ),
        pytest.param({"environments": [{}]}, "name is not a string", id="no name"),
    ],
)
def test_a_misshapen_environments_listing_is_unreadable(
    org: Org, body: object, said: str
) -> None:
    """A body of another shape is refused by name."""
    org.forge.answer(ENVIRONMENTS, body)
    drifted(org.check(), cannot_read(f"{REPO}'s environments", ENVIRONMENTS, said))


@pytest.mark.parametrize(
    ("body", "said"),
    [
        pytest.param([], "the listing is not an object", id="a list"),
        pytest.param({}, "branch_policies is not a list", id="no list"),
        pytest.param(
            {"branch_policies": [1]}, "a policy is not an object", id="no object"
        ),
    ],
)
def test_a_misshapen_listing_of_refs_is_unreadable(
    org: Org, body: object, said: str
) -> None:
    """A body of another shape is refused by name."""
    org.forge.environments(publish=["tag v*"])
    org.forge.answer(ADMITS, body)
    drifted(
        org.check(),
        cannot_read(f"the refs {REPO}'s publish environment admits", ADMITS, said),
    )


def test_a_refused_publish_yml_read_drifts(org: Org) -> None:
    """A 403 is not "no publish.yml": that skipped the environment check (#862)."""
    org.forge.refuse(PUBLISH, REFUSED)
    done = org.check()
    drifted(done, refused(f"{REPO}'s publish.yml", PUBLISH, "Contents: read"))
    assert org.forge.touched("environments/publish") == []


def test_an_undecodable_publish_yml_is_unreadable(org: Org) -> None:
    """A publish.yml that does not decode is unreadable, not an entry (#1997).

    The decode was unchecked inside a function whose status both
    callers read in a condition, where bash suspends `set -e`: a
    failed `base64 -d` printed its error and returned 0, "entry
    workflow", so check read the repository as one that needs a
    publish environment and apply created one.
    """
    org.forge.answer(PUBLISH, {"content": "@not base64@"})
    done = org.check()
    drifted(
        done,
        f"{TASK}: cannot read {REPO}'s publish.yml: publish.yml did not decode\n"
        "  base64 said: Only base64 data is allowed\n",
    )
    assert "has publish.yml but no publish environment" not in done.err
    assert org.forge.touched("environments/publish") == []


def test_a_publish_yml_without_content_is_unreadable(org: Org) -> None:
    """A contents body with no `content` is unreadable by name."""
    org.forge.answer(PUBLISH, {"name": "publish.yml"})
    drifted(
        org.check(),
        cannot_read(f"{REPO}'s publish.yml", PUBLISH, "content is not a string"),
    )


def test_a_publish_yml_that_is_not_an_object_is_unreadable(org: Org) -> None:
    """A contents body that is a list is unreadable by name."""
    org.forge.answer(PUBLISH, [])
    drifted(
        org.check(),
        cannot_read(f"{REPO}'s publish.yml", PUBLISH, "the file is not an object"),
    )


def test_a_publish_yml_split_over_lines_decodes(org: Org) -> None:
    """The contents API wraps its base64 at 60 columns; the wrap is not data.

    The 60th column falls inside `workflow_call`, so the word is read
    only when the wrapped lines are joined with nothing between them.
    """
    text = "#" * 30 + "\non:\n  workflow_call:\n" + "# padding\n" * 20
    encoded = base64.b64encode(text.encode()).decode()
    wrapped = "\n".join(encoded[i : i + 60] for i in range(0, len(encoded), 60))
    org.forge.answer(PUBLISH, {"content": wrapped + "\n"})
    done = org.check()
    assert done.status == 0, done.out + done.err


# Classic branch protection.


def test_classic_protection_drifts_with_its_contexts(org: Org) -> None:
    """Classic protection blocked iiif-server's PR #119 on dead contexts (#761)."""
    org.forge.answer(
        PROTECTION,
        {
            "required_status_checks": {
                "contexts": ["ci", "build"],
                "checks": [{"context": "ci"}, {"context": "lint"}],
            }
        },
    )
    drifted(
        org.check(),
        f"{TASK}: {REPO} has CLASSIC branch protection on main\n"
        "  required contexts: build, ci, lint\n"
        "  delete it in Settings -> Branches. The org rulesets are\n"
        "  the enforcement; a context no workflow reports blocks\n"
        "  every PR with nothing able to satisfy it (#761).\n",
    )


def test_classic_protection_with_no_contexts_says_none(org: Org) -> None:
    """A protection requiring nothing is still classic protection."""
    org.forge.answer(PROTECTION, {"url": "x"})
    drifted(
        org.check(),
        f"{TASK}: {REPO} has CLASSIC branch protection on main\n"
        "  required contexts: (none)\n",
    )


def test_classic_protection_is_read_on_the_default_branch(org: Org) -> None:
    """The branch is the repository's default, never assumed `main`."""
    org.forge.settings(REPO, default_branch="trunk")
    org.check()
    assert org.forge.touched(f"repos/{ORG}/{REPO}/branches/")[0].endpoint == (
        f"repos/{ORG}/{REPO}/branches/trunk/protection"
    )


def test_a_refused_protection_read_drifts(org: Org) -> None:
    """Only gh's "Branch not protected" is absence; a 403 is not."""
    org.forge.refuse(PROTECTION, REFUSED)
    drifted(
        org.check(),
        refused(
            f"{REPO}'s classic branch protection", PROTECTION, "Administration: read"
        ),
    )


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        pytest.param(
            {"required_status_checks": {"contexts": "ci"}},
            "contexts is not a list",
            id="contexts",
        ),
        pytest.param(
            {"required_status_checks": {"checks": "ci"}},
            "checks is not a list",
            id="checks",
        ),
        pytest.param(
            {"required_status_checks": {"checks": ["ci"]}},
            "a check is not an object",
            id="a-check",
        ),
        pytest.param(
            {"required_status_checks": "ci"},
            "required_status_checks is not an object",
            id="required",
        ),
        pytest.param([], "the protection is not an object", id="protection"),
    ],
)
def test_a_protection_with_unshaped_checks_drifts(
    org: Org, body: object, reason: str
) -> None:
    """A protection body that is not the shape GitHub serves is unreadable."""
    org.forge.answer(PROTECTION, body)
    drifted(
        org.check(),
        cannot_read(f"{REPO}'s classic branch protection", PROTECTION, reason),
    )


# A repository's own rulesets and the merge queue.


def missing(queue_name: str) -> str:
    """Write the finding's text for a repository without the queue ruleset.

    Returns:
        The text after the repository's name.

    """
    return f"has no {queue_name} ruleset, so its pull requests"


def test_an_own_ruleset_drifts_with_what_it_is(org: Org, baseline: Baseline) -> None:
    """protect-main required five contexts from a deleted pipeline (#876)."""
    org.forge.answer(
        RULESETS, [ruleset_row(7, baseline.queue_name), ruleset_row(9, "protect")]
    )
    drifted(
        org.check(),
        f"{TASK}: {REPO} carries its OWN ruleset 'protect'\n"
        "  target branch, enforcement active, source Repository\n"
        "  delete it in Settings -> Rules. The org rules are the\n"
        "  enforcement (docs/rulesets.md); a repo's own is either\n"
        "  redundant with them or contradicts them (#876).\n",
    )


def test_a_ruleset_row_with_no_name_is_passed_over(
    org: Org, baseline: Baseline
) -> None:
    """A row with no name, as `@tsv` printed it empty, is not a ruleset."""
    org.forge.answer(
        RULESETS,
        [ruleset_row(7, baseline.queue_name), {"id": 8}, {"id": 9, "name": ""}],
    )
    done = org.check()
    assert done.status == 0, done.out + done.err


def test_a_nameless_row_does_not_end_the_walk(org: Org, baseline: Baseline) -> None:
    """A row passed over is only that row: the next is still judged."""
    org.forge.answer(
        RULESETS,
        [{"id": 8}, ruleset_row(7, baseline.queue_name), ruleset_row(9, "protect")],
    )
    drifted(org.check(), f"{TASK}: {REPO} carries its OWN ruleset 'protect'\n")


def test_a_rulesets_row_that_is_not_an_object_drifts(org: Org) -> None:
    """A listing row that is not an object is unreadable by name."""
    org.forge.answer(RULESETS, [1])
    drifted(
        org.check(),
        cannot_read(f"{REPO}'s own rulesets", RULESETS, "a ruleset is not an object"),
    )


def test_a_queue_off_the_baseline_drifts_and_shows_the_difference(
    org: Org, baseline: Baseline
) -> None:
    """The queue ruleset is compared on what merge-queue.json states."""
    org.forge.answer(
        f"repos/{ORG}/{REPO}/rulesets/7", baseline.queue | {"enforcement": "evaluate"}
    )
    done = org.check()
    drifted(
        done,
        f"{TASK}: {REPO}'s {baseline.queue_name} ruleset is not the baseline's\n"
        f"  (settings/merge-queue.json) — {APPLY}\n",
    )
    assert done.out == (
        f'       <   "enforcement": "{baseline.queue["enforcement"]}",\n'
        '       >   "enforcement": "evaluate",\n'
    )


def test_the_queue_ignores_order_and_forge_fields(org: Org, baseline: Baseline) -> None:
    """Rule order and GitHub's own fields are not drift."""
    rules = decoded.as_array(baseline.queue["rules"], "rules")
    served = baseline.queue | {
        "id": 7,
        "created_at": "2026-12-04T00:00:00Z",
        "rules": list(reversed(rules)),
    }
    org.forge.answer(f"repos/{ORG}/{REPO}/rulesets/7", served)
    done = org.check()
    assert done.status == 0, done.out + done.err


@pytest.mark.parametrize(
    ("changed", "want", "have"),
    [
        pytest.param(
            {"name": "queue"},
            lambda queue: f'  "name": "{queue["name"]}",',
            '  "name": "queue",',
            id="name",
        ),
        pytest.param(
            {"target": "tag"},
            lambda queue: f'  "target": "{queue["target"]}"',
            '  "target": "tag"',
            id="target",
        ),
        pytest.param(
            {"bypass_actors": [1]},
            lambda _: '  "bypass_actors": [],',
            '  "bypass_actors": [\n       >     1\n       >   ],',
            id="bypass-actors",
        ),
        pytest.param(
            {"conditions": {}},
            lambda _: '  "conditions": {',
            '  "conditions": {},',
            id="conditions",
        ),
        pytest.param(
            {"rules": []},
            lambda _: '  "rules": [',
            '  "rules": [],',
            id="rules",
        ),
    ],
)
def test_each_stated_field_of_the_queue_is_compared(
    org: Org,
    changed: dict[str, object],
    want: Callable[[dict[str, object]], str],
    have: str,
    baseline: Baseline,
) -> None:
    """Each field merge-queue.json states is held, under its own name.

    A row's `want`, the baseline's line, is made from its queue.
    """
    queue = baseline.queue
    org.forge.answer(f"repos/{ORG}/{REPO}/rulesets/7", queue | changed)
    done = org.check()
    drifted(
        done, f"{TASK}: {REPO}'s {baseline.queue_name} ruleset is not the baseline's\n"
    )
    assert f"       < {want(queue)}\n" in done.out, done.out
    assert f"       > {have}\n" in done.out, done.out


def test_the_queue_ignores_key_order_within_a_field(
    org: Org, baseline: Baseline
) -> None:
    """GitHub's key order inside a field is not drift: keys are sorted."""
    conditions = decoded.as_object(baseline.queue["conditions"], "conditions")
    ref_name = decoded.as_object(conditions["ref_name"], "ref_name")
    turned = {"ref_name": dict(reversed(ref_name.items()))}
    org.forge.answer(
        f"repos/{ORG}/{REPO}/rulesets/7", baseline.queue | {"conditions": turned}
    )
    done = org.check()
    assert done.status == 0, done.out + done.err


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        pytest.param(lambda _: [], "the ruleset is not an object", id="not-an-object"),
        pytest.param(
            lambda queue: queue | {"rules": [1]},
            "the ruleset: a rule is not an object",
            id="a-rule",
        ),
    ],
)
def test_a_queue_that_is_not_a_ruleset_drifts(
    org: Org,
    body: Callable[[dict[str, object]], object],
    reason: str,
    baseline: Baseline,
) -> None:
    """A ruleset body that is not the shape GitHub serves is unreadable.

    A row's body is made from the baseline's queue.
    """
    endpoint = f"repos/{ORG}/{REPO}/rulesets/7"
    org.forge.answer(endpoint, body(baseline.queue))
    drifted(
        org.check(),
        cannot_read(f"{REPO}'s {baseline.queue_name} ruleset", endpoint, reason),
    )


def test_a_refused_queue_read_drifts(org: Org, baseline: Baseline) -> None:
    """The listing carries no rules, so the ruleset is read whole, or drift."""
    endpoint = f"repos/{ORG}/{REPO}/rulesets/7"
    org.forge.refuse(endpoint, REFUSED)
    drifted(
        org.check(),
        refused(
            f"{REPO}'s {baseline.queue_name} ruleset", endpoint, "Administration: read"
        ),
    )


def test_a_queue_without_rules_drifts(org: Org, baseline: Baseline) -> None:
    """A ruleset body with no rules list is unreadable by name."""
    endpoint = f"repos/{ORG}/{REPO}/rulesets/7"
    org.forge.answer(endpoint, {"name": baseline.queue_name})
    drifted(
        org.check(),
        cannot_read(
            f"{REPO}'s {baseline.queue_name} ruleset",
            endpoint,
            "the ruleset: rules is not a list",
        ),
    )


def test_a_refused_rulesets_read_drifts(org: Org, baseline: Baseline) -> None:
    """The listing unread is drift, never "no own rulesets"."""
    org.forge.refuse(RULESETS, REFUSED)
    done = org.check()
    drifted(done, refused(f"{REPO}'s own rulesets", RULESETS, "Administration: read"))
    assert missing(baseline.queue_name) not in done.err


def test_an_unparsable_rulesets_body_is_not_clean(org: Org) -> None:
    """A repository's own rulesets served as an object, not a list.

    The repository is private on a plan that offers it no queue: a
    repository offered one with no rows read still drifts on its
    missing merge-queue ruleset, which would hide the unparsable body
    behind a finding about something else.
    """
    org.forge.plan("team")
    org.forge.settings(REPO, visibility="private")
    org.forge.answer(RULESETS, {"a": 1})
    drifted(
        org.check(),
        cannot_read(f"{REPO}'s own rulesets", RULESETS, "the rulesets is not a list"),
    )


def test_a_private_repo_on_enterprise_with_the_queue_is_clean(org: Org) -> None:
    """The hand-made ruleset on monumental-archive is the baseline's."""
    org.forge.settings(REPO, visibility="private")
    done = org.check()
    assert done.status == 0, done.out + done.err
    assert "no drift" in done.out


def test_a_private_repo_on_enterprise_without_the_queue_drifts(
    org: Org, baseline: Baseline
) -> None:
    """Offered the queue, so its absence is the missing-ruleset finding."""
    org.forge.settings(REPO, visibility="private")
    org.forge.answer(RULESETS, [])
    drifted(
        org.check(),
        f"{TASK}: {REPO} {missing(baseline.queue_name)}\n"
        f"  still need a rebase to merge — {APPLY}\n",
    )


def test_a_private_repo_on_team_carrying_the_queue_drifts(org: Org) -> None:
    """The plan lapsed: the queue is still there, and nothing can merge (#2140)."""
    org.forge.plan("team")
    org.forge.settings(REPO, visibility="private")
    done = org.check()
    drifted(
        done,
        f"{TASK}: {REPO} {LAPSED}\n"
        "  it one (private, plan team): its pull requests cannot\n"
        "  merge until the ruleset is deleted in Settings -> Rules.\n",
    )
    assert "carries its OWN ruleset" not in done.err
    assert org.forge.touched(f"repos/{ORG}/{REPO}/rulesets/7") == []


def test_a_private_repo_on_team_without_the_queue_is_clean(org: Org) -> None:
    """Not offered the queue, and not carrying it: nothing to say."""
    org.forge.plan("team")
    org.forge.settings(REPO, visibility="private")
    org.forge.answer(RULESETS, [])
    done = org.check()
    assert done.status == 0, done.out + done.err


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"login": ORG}, id="no-plan"),
        pytest.param([], id="not-an-object"),
        pytest.param({"plan": []}, id="plan-not-an-object"),
        pytest.param({"plan": {"name": ""}}, id="blank-name"),
        pytest.param({"plan": {"name": 5}}, id="name-not-a-string"),
    ],
)
def test_an_org_body_without_a_plan_is_not_clean(org: Org, body: object) -> None:
    """A body with no `.plan` name is unreadable, never read as Team.

    GitHub serves the plan to owners only, so a narrower token gets
    the org without it.
    """
    org.forge.answer(PLAN, body)
    org.forge.settings(REPO, visibility="private")
    done = org.check()
    drifted(
        done,
        f"{TASK}: cannot read the org's plan\n"
        f"  endpoint: {PLAN}\n"
        "  the body carries no .plan — GitHub serves it to owners only\n",
    )
    assert (
        f"{TASK}: cannot tell whether GitHub offers {REPO} the merge queue\n"
        "  (private, org plan unreadable)\n"
    ) in done.err
    assert LAPSED not in done.err
    assert org.forge.touched(f"repos/{ORG}/{REPO}/rulesets/7") == []


def test_a_refused_plan_read_is_not_clean(org: Org) -> None:
    """A refused read of the org is unreadable too, and asked once."""
    org.forge.refuse(PLAN, NOT_FOUND)
    for repo in ROSTER:
        org.forge.settings(repo, visibility="private")
        org.forge.answer(f"repos/{ORG}/{repo}/rulesets?includes_parents=false", [])
    done = org.check()
    drifted(
        done,
        refused(
            "the org's plan",
            PLAN,
            "an org owner's token — GitHub serves .plan to owners only",
            NOT_FOUND,
        ),
    )
    assert len([c for c in org.forge.calls if c.endpoint == PLAN]) == 1


def test_a_public_repo_is_unaffected_by_the_plan(org: Org, baseline: Baseline) -> None:
    """Public repositories carry the queue whatever the plan, read or not."""
    org.forge.answer(PLAN, {"login": ORG})
    done = org.check()
    assert done.status == 0, done.out + done.err
    assert [c for c in org.forge.calls if c.endpoint == PLAN] == []
    org.forge.answer(RULESETS, [])
    drifted(org.check(), f"{TASK}: {REPO} {missing(baseline.queue_name)}\n")


# App installations.


def test_an_app_not_installed_drifts(org: Org) -> None:
    """A missing App is as red as a narrowed one (#751)."""
    org.forge.answer(
        INSTALLATIONS,
        {"installations": [{"app_slug": "renovate", "repository_selection": "all"}]},
    )
    done = org.check()
    drifted(
        done,
        f"{TASK}: App codecov is not installed on the org\n"
        "  install it across all repositories:\n"
        f"  https://github.com/organizations/{ORG}/settings/installations\n",
    )
    assert "App monumental-archive-tag-mint is not installed" in done.err


def test_a_selected_installation_drifts(org: Org) -> None:
    """A selected installation strands every repository off its list (#757)."""
    org.forge.answer(
        INSTALLATIONS,
        {
            "installations": [
                {
                    "app_slug": a,
                    "repository_selection": "selected" if a == "codecov" else "all",
                }
                for a in APPS
            ]
        },
    )
    drifted(
        org.check(),
        f"{TASK}: App codecov installation is 'selected', not 'all'\n"
        "  set it back to All repositories:\n"
        f"  https://github.com/organizations/{ORG}/settings/installations\n"
        "  A selected installation strands every repo off the list —\n"
        "  its first release dies on an unreadable 404 (#757).\n",
    )


def test_a_refused_installations_read_says_only_that(org: Org) -> None:
    """Unread is drift by name, never three "not installed" nothing measured."""
    org.forge.refuse(INSTALLATIONS, REFUSED)
    done = org.check()
    drifted(
        done,
        refused(
            "the org's App installations",
            INSTALLATIONS,
            "an org owner's token (check AUDIT_TOKEN)",
        ),
    )
    assert "not installed" not in done.err


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        pytest.param({"total_count": 0}, "installations is not a list", id="no-list"),
        pytest.param([], "the installations is not an object", id="not-an-object"),
        pytest.param(
            {"installations": [1]}, "an installation is not an object", id="an-entry"
        ),
    ],
)
def test_an_installations_body_without_its_list_drifts(
    org: Org, body: object, reason: str
) -> None:
    """An installations body that is not the shape GitHub serves is unreadable."""
    org.forge.answer(INSTALLATIONS, body)
    drifted(
        org.check(), cannot_read("the org's App installations", INSTALLATIONS, reason)
    )


# Container packages.


def test_a_private_package_of_a_public_repository_drifts(org: Org) -> None:
    """A private image cannot be pulled, verified or seen by Scorecard."""
    org.forge.answer(
        PACKAGES,
        [
            {"name": "img", "visibility": "private", "repository": {"private": False}},
            {"name": "ok", "visibility": "public", "repository": {"private": False}},
            {"name": "own", "visibility": "private", "repository": {"private": True}},
            {"name": "loose", "visibility": "private"},
        ],
    )
    done = org.check()
    drifted(
        done,
        f"{TASK}: package img is private, but its repository is public\n"
        "  fix in the package settings — no API sets this\n",
    )
    assert "package ok" not in done.err
    assert "package own" not in done.err
    assert "package loose" not in done.err


def test_a_refused_packages_read_drifts(org: Org) -> None:
    """A check that quietly does nothing manufactures the impression of coverage."""
    org.forge.refuse(PACKAGES, REFUSED)
    drifted(
        org.check(),
        f"{TASK}: cannot read org packages (is PACKAGES_TOKEN set,"
        " with read:packages?)\n",
    )


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        pytest.param({"a": 1}, "a page is not a list", id="page"),
        pytest.param([1], "a package is not an object", id="package"),
        pytest.param(
            [{"name": "img", "repository": 1}],
            "its repository is not an object",
            id="repository",
        ),
    ],
)
def test_an_unparsable_packages_body_is_not_clean(
    org: Org, body: object, reason: str
) -> None:
    """The org's packages served in a shape GitHub does not serve."""
    org.forge.answer(PACKAGES, body)
    drifted(org.check(), cannot_read("org packages", PACKAGES, reason))


def test_packages_that_are_not_pages_are_not_clean(org: Org) -> None:
    """Output that is not the list of pages `--slurp` prints is refused by name."""
    org.forge.print_whole(PACKAGES, b"{}")
    drifted(
        org.check(), cannot_read("org packages", PACKAGES, "the pages is not a list")
    )


def test_packages_are_read_every_page_at_once(org: Org) -> None:
    """The container listing is paginated and slurped, as the listing is."""
    org.check()
    asked = [c.args for c in org.forge.calls if c.endpoint == PACKAGES]
    assert asked == [("api", PACKAGES, "--paginate", "--slurp")]


def test_a_packages_body_that_is_not_json_is_not_clean(org: Org) -> None:
    """A body that is not JSON is unreadable by name."""
    org.forge.serve(PACKAGES, b"not json")
    done = org.check()
    drifted(done, f"{TASK}: cannot read org packages\n  endpoint: {PACKAGES}\n")


# The command line.


@pytest.mark.parametrize("argv", [[], ["sync"]])
def test_a_mode_that_is_not_one_is_a_usage_error(org: Org, argv: list[str]) -> None:
    """Only check and apply run; anything else reads nothing."""
    with pytest.raises(SystemExit) as stopped:
        rb.main(argv)
    assert stopped.value.code == support.USAGE
    assert "usage: belt repo-baseline [-h] {check,apply}" in org.capfd.readouterr().err
    assert org.forge.calls == []


# The canon's own settings files.


def settings_file(tmp_path: Path, name: str, body: object) -> Path:
    """Write one settings file under its own name.

    Returns:
        Its path.

    """
    path = tmp_path / name
    path.write_text(json.dumps(body))
    return path


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        pytest.param([], "repo-baseline.json is not an object", id="not-an-object"),
        pytest.param({"labels": 1}, "labels is not a list", id="labels"),
        pytest.param({"labels": [1]}, "a baseline label is not an object", id="label"),
        pytest.param(
            {"labels": [], "retired_labels": 1},
            "retired_labels is not a list",
            id="retired-labels",
        ),
        pytest.param(
            {"labels": [], "retired_labels": [1]},
            "a retired label is not a string",
            id="retired-label",
        ),
    ],
)
def test_a_baseline_that_is_not_one_is_refused_by_name(
    org: Org,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    body: object,
    reason: str,
) -> None:
    """The baseline file is read before any repository, and refused by name."""
    path = settings_file(tmp_path, "repo-baseline.json", body)
    monkeypatch.setattr(rb, "BASELINE", path)
    done = org.check()
    assert (done.status, done.out, done.err) == (1, "", f"{TASK}: {reason}\n")
    assert org.forge.calls == []


def test_a_queue_file_without_a_name_is_refused_by_name(
    org: Org,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    baseline: Baseline,
) -> None:
    """The queue's name is what a repository's own ruleset is matched by."""
    path = settings_file(tmp_path, "merge-queue.json", baseline.queue | {"name": 1})
    monkeypatch.setattr(rb, "QUEUE", path)
    done = org.check()
    assert (done.status, done.out, done.err) == (
        1,
        "",
        f"{TASK}: merge-queue.json: name is not a string\n",
    )


def test_a_queue_file_without_rules_is_refused_by_name(
    org: Org,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    baseline: Baseline,
) -> None:
    """The baseline's own ruleset is shaped as the live one is, and named."""
    path = settings_file(tmp_path, "merge-queue.json", {"name": baseline.queue_name})
    monkeypatch.setattr(rb, "QUEUE", path)
    done = org.check()
    assert (done.status, done.out, done.err) == (
        1,
        "",
        f"{TASK}: merge-queue.json: rules is not a list\n",
    )


# The apply half.


def applied(org: Org) -> list[str]:
    """Run the apply and read its lines.

    Returns:
        What it printed, line by line.

    """
    done = org.apply()
    assert done.status == 0, done.out + done.err
    return done.out.splitlines()


def unread(org: Org) -> list[str]:
    """Run the apply where a read failed, and read its lines.

    A read that failed checked nothing, so the run ends red, as
    production ends it (#2690).

    Returns:
        What it printed, line by line.

    """
    done = org.apply()
    assert done.status == 1, done.out + done.err
    return done.out.splitlines()


def test_a_clean_apply_writes_the_baseline_to_every_repository(
    org: Org, baseline: Baseline
) -> None:
    """Settings, labels, OIDC and the queue, in that order, per repository."""
    assert applied(org) == [f"applied: {r}" for r in ROSTER]
    label_writes = [
        ("PATCH", f"repos/{ORG}/{REPO}/labels/{label['name']}")
        for label in [*baseline.labels, CORE]
    ]
    assert org.forge.writes()[: 3 + len(label_writes)] == [
        ("PATCH", f"repos/{ORG}/{REPO}"),
        *label_writes,
        ("PUT", OIDC),
        ("PUT", f"repos/{ORG}/{REPO}/rulesets/7"),
    ]
    assert all(c.args[0] == "api" for c in org.forge.calls), org.forge.calls
    patch = next(c for c in org.forge.calls if c.method == "PATCH")
    assert decoded.load_json(patch.stdin or b"") == baseline.settings
    assert patch.args[-2:] == ("--input", "-")
    hold = next(
        c for c in org.forge.calls if c.method == "PATCH" and c.endpoint == HOLD
    )
    assert hold.args == ("api", "-X", "PATCH", HOLD, "--input", "-")
    assert decoded.load_json(hold.stdin or b"") == baseline.labels[0]
    oidc = next(c for c in org.forge.calls if c.endpoint == OIDC)
    assert oidc.args[-4:] == (
        "-F",
        "use_default=true",
        "-F",
        "use_immutable_subject=true",
    )
    queue = next(
        c for c in org.forge.calls if c.method == "PUT" and "rulesets" in c.endpoint
    )
    assert queue.args[-2:] == ("--input", str(ROOT / "settings" / "merge-queue.json"))
    assert org.forge.touched("environments/publish") == []


def test_an_absent_label_is_created(org: Org, baseline: Baseline) -> None:
    """A label the forge does not have is POSTed with the baseline's body."""
    org.forge.refuse(HOLD, NOT_FOUND)
    applied(org)
    posts = [c for c in org.forge.calls if c.method == "POST"]
    assert [c.args for c in posts] == [
        ("api", "-X", "POST", f"repos/{ORG}/{REPO}/labels", "--input", "-")
    ]
    assert decoded.load_json(posts[0].stdin or b"") == baseline.labels[0]


def test_a_declared_scope_becomes_an_area_label(org: Org) -> None:
    """The first apply creates it; one that finds it updates it (#3214)."""
    org.forge.refuse(AREA, NOT_FOUND)
    applied(org)
    org.forge.answer(AREA, CORE | {"color": "000000"})
    applied(org)
    written = [
        (c.method, c.endpoint, decoded.load_json(c.stdin or b""))
        for c in org.forge.calls
        if c.method != "GET" and b"area: core" in (c.stdin or b"")
        if c.endpoint.startswith(f"repos/{ORG}/{REPO}/")
    ]
    assert written == [
        ("POST", f"repos/{ORG}/{REPO}/labels", CORE),
        ("PATCH", AREA, CORE),
    ]


def test_unreadable_scopes_stop_the_repository_there(org: Org) -> None:
    """No label is written on a guess, and the next repository is applied."""
    org.forge.refuse(MISE, REFUSED)
    lines = unread(org)
    assert lines[:2] == [
        f"applied: {REPO} (settings only — commit scopes unreadable)",
        f"applied: {ROSTER[1]}",
    ]
    assert [w for w in org.forge.writes() if f"/{REPO}" in w[1]] == [
        ("PATCH", f"repos/{ORG}/{REPO}")
    ]


def test_an_unreadable_label_is_not_written(org: Org) -> None:
    """A POST on a guess would 422 over a label that was there all along."""
    org.forge.refuse(HOLD, REFUSED)
    done = org.apply()
    assert done.status == 1
    assert refused(f"{REPO}'s hold label", HOLD, "Issues: read") in done.err
    assert ("PATCH", HOLD) not in org.forge.writes()
    assert ("POST", f"repos/{ORG}/{REPO}/labels") not in org.forge.writes()


def test_apply_deletes_a_retired_label_nobody_wears(org: Org) -> None:
    """One nobody chose goes, and the repository is applied on (#3312)."""
    unworn(org.forge)
    assert applied(org) == [f"applied: {r}" for r in ROSTER]
    assert [c.args for c in org.forge.calls if c.method == "DELETE"] == [
        ("api", "-X", "DELETE", BUG)
    ]
    assert [c.args for c in org.forge.calls if c.endpoint == WORN] == [
        ("api", WORN, "--paginate", "--slurp")
    ]


def test_apply_leaves_a_retired_label_an_open_issue_wears_and_names_the_issue(
    org: Org,
) -> None:
    """What an open issue says by label is not taken from it (#3312).

    The next retired label is still deleted.
    """
    later = f"repos/{ORG}/{REPO}/labels/wontfix"
    org.forge.carries(REPO, "area: core", "bug", "wontfix")
    org.forge.answer(WORN, [{"number": 27}, {"number": 31, "pull_request": {}}])
    org.forge.answer(WORN.replace("=bug&", "=wontfix&"), [])
    assert applied(org)[:2] == [
        f"left: {REPO}'s retired bug label, worn by #27, #31",
        f"applied: {REPO}",
    ]
    assert [w for w in org.forge.writes() if w[0] == "DELETE"] == [("DELETE", later)]


DEPS_WORN = WORN.replace("=bug&", "=area%3A%20deps&")


def test_apply_deletes_an_area_label_whose_scope_is_not_declared(org: Org) -> None:
    """One nobody wears goes, and it alone (#3570)."""
    org.forge.carries(REPO, "area: core", "area: deps", "subject: maps")
    org.forge.answer(DEPS_WORN, [])
    assert applied(org) == [f"applied: {r}" for r in ROSTER]
    assert [c.args for c in org.forge.calls if c.method == "DELETE"] == [
        ("api", "-X", "DELETE", f"repos/{ORG}/{REPO}/labels/area%3A%20deps")
    ]


def test_apply_leaves_a_stale_area_label_an_open_issue_wears(org: Org) -> None:
    """The issue is named, and the label is still there for it (#3570)."""
    org.forge.carries(REPO, "area: core", "area: deps")
    org.forge.answer(DEPS_WORN, [{"number": 498}])
    assert applied(org)[:2] == [
        f"left: {REPO}'s stale area: deps label, worn by #498",
        f"applied: {REPO}",
    ]
    assert "DELETE" not in {method for method, _ in org.forge.writes()}


def test_apply_deletes_nothing_where_the_labels_cannot_be_listed(org: Org) -> None:
    """The refusal is the finding, and the rest is still applied (#3570)."""
    org.forge.refuse(LABELS, REFUSED)
    done = org.apply()
    assert done.status == 1, done.out + done.err
    assert done.err == refused(f"{REPO}'s labels", LABELS, "Issues: read")
    assert done.out.splitlines() == [f"applied: {r}" for r in ROSTER]
    assert "DELETE" not in {method for method, _ in org.forge.writes()}


def test_a_label_name_is_quoted_in_the_path_it_is_deleted_by(org: Org) -> None:
    """Sent as it is, `area: a/b#c` would name another label (#3570)."""
    org.forge.carries(REPO, "area: core", "area: a/b#c")
    org.forge.answer(WORN.replace("=bug&", "=area%3A%20a/b%23c&"), [])
    applied(org)
    assert [w for w in org.forge.writes() if w[0] == "DELETE"] == [
        ("DELETE", f"repos/{ORG}/{REPO}/labels/area%3A%20a/b%23c")
    ]


def test_a_retired_label_whose_wearers_cannot_be_read_is_not_deleted(
    org: Org,
) -> None:
    """Unread is not unworn, and the next retired label is still deleted."""
    later = f"repos/{ORG}/{REPO}/labels/wontfix"
    org.forge.carries(REPO, "area: core", "bug", "wontfix")
    org.forge.refuse(WORN, REFUSED)
    org.forge.answer(WORN.replace("=bug&", "=wontfix&"), [])
    done = org.apply()
    assert done.status == 1, done.out + done.err
    assert done.err == refused(f"what wears {REPO}'s bug label", WORN, "Issues: read")
    assert [w for w in org.forge.writes() if w[0] == "DELETE"] == [("DELETE", later)]


def test_a_label_name_is_quoted_in_the_wearers_query(org: Org) -> None:
    """A value put in a query is encoded: gh sends it as it is given (#3312)."""
    org.forge.answer(WORN.replace("=bug&", "=two%20words&"), [{"number": 27}])
    assert rb.wearers(REPO, "two words") == [27]


@pytest.mark.parametrize(
    ("pages", "said"),
    [
        pytest.param(b"{}", "the pages is not a list", id="pages"),
        pytest.param(b"[{}]", "a page is not a list", id="page"),
        pytest.param(b"[[1]]", "an issue is not an object", id="issue"),
        pytest.param(b"[[{}]]", "number is not an integer", id="number"),
    ],
)
def test_a_wearers_listing_that_is_not_one_is_unreadable(
    org: Org, pages: bytes, said: str
) -> None:
    """A body of another shape is refused by name, and nothing is deleted."""
    unworn(org.forge)
    org.forge.print_whole(WORN, pages)
    done = org.apply()
    assert done.status == 1, done.out + done.err
    assert done.err == cannot_read(f"what wears {REPO}'s bug label", WORN, said)
    assert ("DELETE", BUG) not in org.forge.writes()


def environment_writes(org: Org) -> list[tuple[str, str, object]]:
    """Read back every write to an environment of the first repository.

    Returns:
        (method, the endpoint below `environments/`, the body) per write.

    """
    return [
        (
            c.method,
            c.endpoint.partition("/environments/")[2],
            None if c.stdin is None else decoded.load_json(c.stdin),
        )
        for c in org.forge.touched(f"{REPO}/environments/")
        if c.method != "GET"
    ]


CUSTOM = {
    "deployment_branch_policy": {
        "protected_branches": False,
        "custom_branch_policies": True,
    }
}


def test_an_entry_publish_yml_gets_its_environment(org: Org) -> None:
    """It is created restricted, and admits the baseline's ref."""
    entry(org.forge)
    org.forge.admits("publish", [])
    assert applied(org)[0] == f"applied: {REPO}"
    assert environment_writes(org) == [
        ("PUT", "publish", CUSTOM),
        (
            "POST",
            "publish/deployment-branch-policies",
            {"type": "tag", "name": "v*"},
        ),
    ]
    calls = org.forge.touched(f"{REPO}/environments/publish")
    assert [c.args for c in calls if c.method != "GET"] == [
        ("api", "-X", "PUT", ENVIRONMENT, "--input", "-"),
        (
            "api",
            "-X",
            "POST",
            f"{ENVIRONMENT}/deployment-branch-policies",
            "--input",
            "-",
        ),
    ]


def test_an_environment_there_is_brought_to_its_refs(org: Org) -> None:
    """The ref it lacks is added, every other taken away; an unnamed one is left."""
    org.forge.environments(audit=["tag v*", "branch dev"], staging=None)
    assert applied(org)[0] == f"applied: {REPO}"
    assert environment_writes(org) == [
        ("PUT", "audit", CUSTOM),
        (
            "POST",
            "audit/deployment-branch-policies",
            {"type": "branch", "name": "main"},
        ),
        ("DELETE", "audit/deployment-branch-policies/1", None),
        ("DELETE", "audit/deployment-branch-policies/2", None),
    ]


@pytest.mark.parametrize("endpoint", [ENVIRONMENTS, ADMITS])
def test_unreadable_environments_stop_the_repository_there(
    org: Org, endpoint: str
) -> None:
    """The listing or the refs: nothing is written on a guess."""
    entry(org.forge)
    org.forge.environments(publish=[], source_attest=["branch main"])
    org.forge.refuse(endpoint, REFUSED)
    lines = unread(org)
    assert lines[0] == (
        f"applied: {REPO} (settings and OIDC only — environments unreadable)"
    )
    assert org.forge.touched(f"repos/{ORG}/{REPO}/rulesets") == []
    assert org.forge.touched("environments/source-attest") == []
    assert lines[1] == f"applied: {ROSTER[1]}"


def test_a_reusable_publish_yml_gets_no_environment(org: Org) -> None:
    """The canon's own publish.yml is reusable, and the canon publishes nothing."""
    org.forge.publish_yml(REPO, "on:\n  workflow_call:\n")
    applied(org)
    assert org.forge.touched("environments/publish") == []


def test_an_unreadable_publish_yml_stops_the_repository_there(org: Org) -> None:
    """Creating the environment where none belongs is a change nobody asked for."""
    org.forge.refuse(PUBLISH, REFUSED)
    lines = unread(org)
    assert lines[0] == (
        f"applied: {REPO} (settings and OIDC only — publish.yml unreadable)"
    )
    assert org.forge.touched(f"repos/{ORG}/{REPO}/rulesets") == []
    assert lines[1] == f"applied: {ROSTER[1]}"


def test_an_unreadable_visibility_leaves_the_queue(org: Org) -> None:
    """The queue is written only where it is known to be offered."""
    org.forge.refuse(f"repos/{ORG}/{REPO}", REFUSED)
    done = org.apply()
    assert done.status == 1
    assert done.err == refused(
        f"{REPO}'s visibility", f"repos/{ORG}/{REPO}", "Metadata: read"
    )
    assert done.out.splitlines()[0] == (
        f"applied: {REPO} (settings only — visibility unreadable, queue untouched)"
    )
    assert org.forge.touched(f"repos/{ORG}/{REPO}/rulesets") == []


def test_a_public_repository_gets_the_queue_whatever_the_plan(org: Org) -> None:
    """Public is offered the queue; the plan is never asked."""
    org.forge.plan("team")
    applied(org)
    assert ("PUT", f"repos/{ORG}/{REPO}/rulesets/7") in org.forge.writes()
    assert [c for c in org.forge.calls if c.endpoint == PLAN] == []


def test_an_unshaped_visibility_leaves_the_queue(org: Org) -> None:
    """A repository body that is not an object is unreadable by name."""
    org.forge.answer(f"repos/{ORG}/{REPO}", [])
    done = org.apply()
    assert done.status == 1
    assert (
        cannot_read(
            f"{REPO}'s visibility",
            f"repos/{ORG}/{REPO}",
            "the repository is not an object",
        )
        in done.err
    )
    assert done.out.splitlines()[0] == (
        f"applied: {REPO} (settings only — visibility unreadable, queue untouched)"
    )


def test_an_unreadable_plan_leaves_a_private_queue(org: Org) -> None:
    """A private repository with the plan unread gets no ruleset on a guess."""
    org.forge.refuse(PLAN, REFUSED)
    org.forge.settings(REPO, visibility="private")
    lines = unread(org)
    assert lines[0] == (
        f"applied: {REPO} (settings only — org plan unreadable, queue untouched)"
    )
    assert org.forge.touched(f"repos/{ORG}/{REPO}/rulesets") == []


def test_a_private_repository_on_team_gets_no_queue(org: Org) -> None:
    """GitHub offers no queue to a private repository off Enterprise Cloud."""
    org.forge.plan("team")
    org.forge.settings(REPO, visibility="private")
    lines = applied(org)
    assert lines[0] == (
        f"applied: {REPO} (no merge queue — GitHub offers none to a private"
        " repository on plan team)"
    )
    assert org.forge.touched(f"repos/{ORG}/{REPO}/rulesets") == []


def test_an_unreadable_rulesets_listing_leaves_the_queue(org: Org) -> None:
    """Which write the queue needs is unknown, so neither is made."""
    org.forge.refuse(RULESETS, REFUSED)
    lines = unread(org)
    assert lines[0] == (
        f"applied: {REPO} (settings only — rulesets unreadable, queue untouched)"
    )
    assert [w for w in org.forge.writes() if "rulesets" in w[1] and REPO in w[1]] == []


def test_a_missing_queue_is_created(org: Org, baseline: Baseline) -> None:
    """No queue ruleset of its own, so the baseline's is POSTed."""
    org.forge.answer(
        RULESETS, [ruleset_row(9, "protect"), {"name": baseline.queue_name}]
    )
    applied(org)
    posts = [c.args for c in org.forge.calls if c.method == "POST"]
    assert posts == [
        (
            "api",
            "-X",
            "POST",
            f"repos/{ORG}/{REPO}/rulesets",
            "--input",
            str(ROOT / "settings" / "merge-queue.json"),
        )
    ]
    assert ("PUT", f"repos/{ORG}/{REPO}/rulesets/9") not in org.forge.writes()


def entry(forge: Forge) -> None:
    """Give the first repository an entry publish.yml."""
    forge.publish_yml(REPO, "on:\n  push:\n    tags: ['v*']\n")


def other_refs(forge: Forge) -> None:
    """Have the first repository's publish environment admit a branch alone."""
    forge.environments(publish=["branch dev"])


def missing_hold(forge: Forge) -> None:
    """Take the first repository's hold label away."""
    forge.refuse(HOLD, NOT_FOUND)


def unworn(forge: Forge) -> None:
    """Give the first repository a retired label nobody wears."""
    forge.carries(REPO, "area: core", "bug")
    forge.answer(WORN, [])


def no_queue(forge: Forge) -> None:
    """Take the first repository's queue ruleset away."""
    forge.answer(RULESETS, [])


class Write(NamedTuple):
    """One write `apply` makes, and how its refusal names it."""

    method: str
    endpoint: str
    what: str  # `{queue}` is the queue ruleset's name
    grant: str


@pytest.mark.parametrize(
    ("before", "write"),
    [
        pytest.param(
            None,
            Write("PATCH", HOLD, f"{REPO}: update the hold label", "Issues: write"),
            id="label-update",
        ),
        pytest.param(
            missing_hold,
            Write(
                "POST",
                f"repos/{ORG}/{REPO}/labels",
                f"{REPO}: create the hold label",
                "Issues: write",
            ),
            id="label-create",
        ),
        pytest.param(
            unworn,
            Write(
                "DELETE",
                BUG,
                f"{REPO}: delete the retired bug label",
                "Issues: write",
            ),
            id="label-delete",
        ),
        pytest.param(
            None,
            Write(
                "PUT",
                OIDC,
                f"{REPO}: immutable OIDC subject claim",
                "Administration: write",
            ),
            id="oidc",
        ),
        pytest.param(
            entry,
            Write(
                "PUT",
                ENVIRONMENT,
                f"{REPO}: restrict the publish environment",
                "Administration: write",
            ),
            id="environment",
        ),
        pytest.param(
            other_refs,
            Write(
                "POST",
                f"{ENVIRONMENT}/deployment-branch-policies",
                f"{REPO}: admit tag v* to the publish environment",
                "Administration: write",
            ),
            id="environment-admit",
        ),
        pytest.param(
            other_refs,
            Write(
                "DELETE",
                f"{ENVIRONMENT}/deployment-branch-policies/1",
                f"{REPO}: stop admitting branch dev to the publish environment",
                "Administration: write",
            ),
            id="environment-stop",
        ),
        pytest.param(
            None,
            Write(
                "PUT",
                f"repos/{ORG}/{REPO}/rulesets/7",
                f"{REPO}: update the {{queue}} ruleset",
                "Administration: write",
            ),
            id="queue-update",
        ),
        pytest.param(
            no_queue,
            Write(
                "POST",
                f"repos/{ORG}/{REPO}/rulesets",
                f"{REPO}: create the {{queue}} ruleset",
                "Administration: write",
            ),
            id="queue-create",
        ),
    ],
)
def test_each_refused_write_says_what_it_was_and_needs(
    org: Org,
    before: Callable[[Forge], None] | None,
    write: Write,
    baseline: Baseline,
) -> None:
    """Every write `apply` makes is named when refused, and stops the apply."""
    if before is not None:
        before(org.forge)
    org.forge.refuse(write.endpoint, REFUSED, method=write.method)
    done = org.apply()
    assert done.status == 1
    assert done.err == (
        f"{TASK}: failed: {write.what.format(queue=baseline.queue_name)}\n"
        f"  needs:   {write.grant}\n"
        f"  gh said: {REFUSED}\n"
    )
    assert org.forge.writes()[-1] == (write.method, write.endpoint)


def test_a_refused_write_stops_the_apply_by_name(org: Org) -> None:
    """A half-applied baseline that died on gh's one sentence (#862)."""
    org.forge.refuse(f"repos/{ORG}/{REPO}", REFUSED, method="PATCH")
    done = org.apply()
    assert done.status == 1
    assert done.err == (
        f"{TASK}: failed: {REPO}: settings baseline PATCH\n"
        "  needs:   Administration: write\n"
        f"  gh said: {REFUSED}\n"
    )
    assert not done.out
    assert org.forge.writes() == [("PATCH", f"repos/{ORG}/{REPO}")]


# The real `gh`.


def test_gh_runs_the_cli_with_the_token_it_is_given(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The call's status, output and first complaint; the token replaced."""
    stub = tmp_path / "gh"
    stub.write_text(
        "#!/bin/sh\n"
        'printf "%s|%s|" "${GH_TOKEN-unset}" "$*"\n'
        "cat\n"
        "echo first >&2\n"
        "echo second >&2\n"
        "exit 3\n"
    )
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GH_TOKEN", "audit-token")
    other = "other"
    assert rb.gh(["api", "x"], stdin=b"in") == rb.Answer(
        3, b"audit-token|api x|in", "first"
    )
    assert rb.gh(["api", "y"], stdin=b"", token=other) == rb.Answer(
        3, b"other|api y|", "first"
    )


def test_gh_says_nothing_when_nothing_complained(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A silent success has no complaint."""
    stub = tmp_path / "gh"
    stub.write_text("#!/bin/sh\nprintf ok\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    assert rb.gh(["api", "x"]) == rb.Answer(0, b"ok", "")


def test_what_was_said_is_out_before_gh_runs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    flushed: Callable[[], support.Flushed],
) -> None:
    """A long run's lines are read as it goes, in order with its findings."""
    stub = tmp_path / "gh"
    stub.write_text("#!/bin/sh\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    out = flushed()
    print("applied: alpha")
    rb.gh(["api", "x"])
    assert out.at == ["applied: alpha\n"]


# The other helpers alone.


def test_the_queue_rules_are_ordered_by_type() -> None:
    """Rules compare in type order, and a null bypass list is an empty one."""
    ruleset: dict[str, object] = {
        "bypass_actors": None,
        "rules": [{"type": "b"}, {"type": "a"}],
    }
    assert rb.queue_shape(ruleset, "x") == {
        "name": None,
        "target": None,
        "enforcement": None,
        "bypass_actors": [],
        "conditions": None,
        "rules": [{"type": "a"}, {"type": "b"}],
    }


def test_a_difference_lists_both_sides_hunk_by_hunk() -> None:
    """As `diff` marks them: the baseline's `<` lines, then the forge's `>`."""
    assert rb.differences(["a", "b", "c", "d"], ["a", "B", "c", "D", "e"]) == [
        "       < b",
        "       > B",
        "       < d",
        "       > D",
        "       > e",
    ]


def test_a_difference_is_exact_however_long_the_documents() -> None:
    """No line is junk: a line common in a long document is still matched."""
    common = ["  same,"] * 250
    assert rb.differences(["  a,", *common], [*common, "  a,"]) == [
        "       <   a,",
        "       >   a,",
    ]


def test_a_document_is_written_as_jq_s_prints_it() -> None:
    """Keys sorted, two-space indent, UTF-8 left as it is."""
    assert rb.pretty({"b": "é", "a": [1]}) == [
        "{",
        '  "a": [',
        "    1",
        "  ],",
        '  "b": "é"',
        "}",
    ]


def test_a_value_is_written_as_jq_prints_it() -> None:
    """Strings bare, everything else as compact JSON."""
    assert [rb.raw(v) for v in ("x", True, None, 3, ["é"])] == [
        "x",
        "true",
        "null",
        "3",
        '["é"]',
    ]


def test_a_settings_file_that_does_not_decode_carries_its_path(tmp_path: Path) -> None:
    """The settings file is the subject, by its path (#3116)."""
    path = tmp_path / "baseline.json"
    path.write_text('{"a": ')
    with pytest.raises(decoded.UndecodableError) as caught:
        rb.load(path)
    assert (caught.value.subject, str(caught.value)) == (
        str(path),
        "Expecting value: line 1 column 7 (char 6)",
    )


def test_gh_s_words_of_any_bytes_are_said() -> None:
    """A complaint that is not UTF-8 is shown with its bytes escaped (#3667)."""
    with answering(lambda _call: Answer(1, b"", b"gh: \xff (HTTP 502)\n")):
        assert rb.gh(["api", "x"]) == rb.Answer(1, b"", "gh: \\xff (HTTP 502)")


def test_a_name_no_process_can_be_given_is_a_read_that_failed() -> None:
    """A NUL in a name GitHub answered with is said, never a traceback (#3667)."""
    with answering(support.answers_none) as tools:
        read = rb.probe("a label", "Issues: read", "labels/a\0", absent="Not Found")
        answer = rb.gh(["api", "labels/a\0"])
    assert read == (rb.Read.UNREAD, None)
    assert answer == rb.Answer(1, b"", "embedded null byte")
    assert "  gh said:  embedded null byte\n" in tools.err


def test_content_that_is_no_base64_is_unread() -> None:
    """A character base64 has none of is unread, as a bad length is (#3667)."""
    body = json.dumps({"content": "\x80"}).encode()
    with answering(lambda _call: Answer(0, body)):
        assert rb.file_bytes("alpha", "mise.toml") == (rb.Read.UNREAD, None)


def test_a_line_break_inside_a_value_ends_no_line() -> None:
    """U+0085 is written as it is, inside the one line of its string (#3667)."""
    assert rb.pretty(["a\x85b"]) == ["[", '  "a\x85b"', "]"]


@pytest.mark.parametrize(
    ("name", "content", "said"),
    [
        ("BASELINE", {"retired_labels": []}, "labels is not a list"),
        ("BASELINE", {"labels": []}, "retired_labels is not a list"),
        ("QUEUE", {}, "merge-queue.json: name is not a string"),
    ],
)
def test_a_settings_file_without_a_key_is_refused(
    name: str,
    content: dict[str, object],
    said: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The key is named, in place of a KeyError (#3667)."""
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(content))
    monkeypatch.setattr(rb, name, path)
    with pytest.raises(decoded.UndecodableError, match=f"^{said}$"):
        rb.Baseline()
