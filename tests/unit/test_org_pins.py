"""Table tests for audit:org-pins, `belt org-pins` (#2191).

Each row calls `main` in this process with `canon_lag.run` replaced by
`Forge`, a stand-in for GitHub: it answers the canon's tag listing, the
org's repository listing and each commit read from what the row lays
out, and makes each clone a real git tree of the files the row plants,
so the references are read from tracked files as on the runner. Every
call is recorded with the environment it carried. The canon is
`acme/.github` (a dot, so an unescaped pattern would over-match), the
roster a tracked `slsa/policy.json` in the row's own tree, which
tracks `security/identity.toml` as the canon does (#738). A refusal is
ended as the launcher ends it (`launcher.ended`), several at once a
group written in order (#2706).

Every row asserts the command's own words.
"""

from __future__ import annotations

import base64
import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import canon_lag, clock, findings, identity, launcher, org_pins, pinned
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from tests.support import standins

TASK = "audit:org-pins"
OWNER = "acme-org"
CANON = "acme/.github"
SHA = "0" * 40
TAGS = ["v1.0.0", "v1.1.0", "v1.2.0"]
LATEST = TAGS[-1]
HOUR = 3600
DAY = 24 * HOUR
# The moment the belt's clock is stopped at, and every commit is dated from.
NOW = datetime(2026, 12, 5, 12, tzinfo=UTC)


def references(version: str = LATEST) -> dict[str, str]:
    """Lay out a repository holding one reference on each surface.

    Returns:
        Its files: a workflow pin, a lefthook ref, a Renovate preset.

    """
    return {
        ".github/workflows/ci.yml": (
            "jobs:\n  gate:\n"
            f"    uses: {CANON}/.github/workflows/ci.yml@{SHA} # {version}\n"
        ),
        "lefthook.yml": (
            f"remotes:\n  - git_url: https://github.com/{CANON}\n    ref: {version}\n"
        ),
        "renovate.json": f'{{"extends": ["github>{CANON}#{version}"]}}\n',
    }


def called(line: str) -> str:
    """Write a workflow with one job holding a line.

    Returns:
        Its text.

    """
    return f"jobs:\n  gate:\n    {line}\n"


def stamp(seconds_ago: int) -> str:
    """Date a commit as GitHub does, `seconds_ago` before NOW.

    Returns:
        The ISO 8601 UTC date.

    """
    return (NOW - timedelta(seconds=seconds_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def commit(date: str) -> str:
    """Write the commit object GitHub answers, committed at `date`.

    Returns:
        Its JSON.

    """
    committer: dict[str, object] = {"date": date}
    inner: dict[str, object] = {"committer": committer}
    body: dict[str, object] = {"commit": inner}
    return json.dumps(body)


class Forge:
    """GitHub, as one row lays it out."""

    def __init__(self) -> None:
        """Start with the canon's three tags and nothing else."""
        self.tags = "".join(f"{SHA}\trefs/tags/{t}\n" for t in TAGS)
        self.tags_status = 0
        self.repos: dict[str, dict[str, str] | None] = {}
        self.listing: str | None = None
        self.listing_status = 0
        self.commits: dict[str, str] = {}
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def __call__(self, argv: Sequence[str], env: Mapping[str, str]) -> canon_lag.Done:
        """Answer one call.

        Returns:
            What GitHub would give.

        """
        self.calls.append((list(argv), dict(env)))
        if argv[:2] == ["git", "ls-remote"]:
            return canon_lag.Done(self.tags_status, self.tags.encode())
        if argv[:2] == ["git", "clone"]:
            return self.clone(argv[-2], Path(argv[-1]))
        endpoint = argv[2]
        if endpoint == f"orgs/{OWNER}/repos":
            page: list[object] = [{"name": name} for name in self.repos]
            pages: list[object] = [page]
            return canon_lag.Done(
                self.listing_status, (self.listing or json.dumps(pages)).encode()
            )
        tag = endpoint.removeprefix(f"repos/{CANON}/commits/")
        if tag in self.commits:
            return canon_lag.Done(0, self.commits[tag].encode())
        return canon_lag.Done(1, b"")

    def clone(self, url: str, dest: Path) -> canon_lag.Done:
        """Make `dest` a git tree of the repository's files.

        Returns:
            0, or 128 for a repository the token cannot read.

        """
        name = url.removeprefix(f"https://github.com/{OWNER}/").removesuffix(".git")
        files = self.repos[name]
        if files is None:
            return canon_lag.Done(128, b"")
        for rel, text in files.items():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            (dest / rel).write_text(text)
        for args in (("init", "-q"), ("add", "-A")):
            subprocess.run(
                ["git", "-C", str(dest), *args],
                env=support.environment(),
                capture_output=True,
                check=True,
            )
        return canon_lag.Done(0, b"")

    def dated(self, tag: str, seconds_ago: int) -> None:
        """Commit `tag` `seconds_ago` before NOW."""
        self.commits[tag] = commit(stamp(seconds_ago))


class Org:
    """A row's org, and how it runs the command against it."""

    def __init__(
        self,
        forge: Forge,
        tree: Path,
        track: support.Track,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Hold the forge and the canon tree the command runs in."""
        self.forge = forge
        self.tree = tree
        self.track = track
        self.capfd = capfd

    def repo(self, name: str, files: dict[str, str] | None) -> None:
        """Lay out one repository, or None for one the token cannot read."""
        self.forge.repos[name] = files

    def run(self, *, roster: list[str] | None = None) -> tuple[int, str, str]:
        """Run `belt org-pins` with the roster naming `roster` (the repos when None).

        Returns:
            Its status, stdout and stderr.

        """
        names = list(self.forge.repos) if roster is None else roster
        members: list[object] = [{"repo": n} for n in names]
        population: dict[str, object] = {"repositories": members}
        body: dict[str, object] = {"population": population}
        policy = self.tree / "slsa" / "policy.json"
        policy.parent.mkdir(exist_ok=True)
        policy.write_text(json.dumps(body))
        self.track(self.tree)
        status = launcher.ended(lambda: org_pins.main([]))
        out, err = self.capfd.readouterr()
        return status, out, err


@pytest.fixture
def forge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Forge:
    """Stand in for GitHub and stop the clock at NOW; the gh on PATH answers nothing.

    Returns:
        The row's forge.

    """
    gh = store.plant(tmp_path / "bin" / "gh", "#!/bin/sh\nexit 99\n")
    monkeypatch.setenv("PATH", f"{gh.parent}:{support.environment()['PATH']}")
    monkeypatch.setenv("GH_TOKEN", "the-token")
    monkeypatch.setenv("GITHUB_REPOSITORY_OWNER", OWNER)
    made = Forge()
    monkeypatch.setattr(canon_lag, "run", made)
    monkeypatch.setattr(clock, "now", lambda: NOW)
    return made


@pytest.fixture
def tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
) -> Path:
    """Make a canon tree and its identity, and stand in it as the task does.

    Returns:
        The tree the command runs in.

    """
    as_task(TASK)
    canon = tmp_path / "canon"
    (canon / "security").mkdir(parents=True)
    (canon / "security" / "identity.toml").write_text(
        'owner = "acme"\nrepo = ".github"\n'
    )
    made = tmp_path / "tree"
    (made / "security").mkdir(parents=True)
    (made / "security" / "identity.toml").write_text('owner = "acme"\n')
    track(made)
    monkeypatch.setattr(identity, "ROOT", canon)
    monkeypatch.chdir(made)
    return made


@pytest.fixture
def org(
    forge: Forge, tree: Path, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> Org:
    """Give each row a canon tree and a stand-in forge.

    Returns:
        The row's org.

    """
    return Org(forge, tree, track, capfd)


def red(said: str, *detail: str) -> str:
    """Render one finding as the writer prints it.

    Returns:
        Its lines.

    """
    return "".join([f"{TASK}: {said}\n", *(f"  {line}\n" for line in detail)])


STALE_PAST = (
    "Renovate should have bumped these within one bot cycle — check",
    "that repo's Renovate dashboard and default.json's first-party",
    "rules before bumping by hand (#133, #290, #310).",
)
UNMEASURED = (
    "no duration was measured — re-run before concluding anything",
    "about Renovate.",
)


# The clean walk and what it counts.


def test_every_reference_at_the_latest_tag_is_one_line(org: Org) -> None:
    """Three surfaces in each of two repositories, all current."""
    org.repo("alpha", references())
    org.repo("beta", references())
    assert org.run() == (
        0,
        f"{TASK}: 6 canon references across 2 repos, all at {LATEST}\n",
        "",
    )


def test_tags_sort_as_versions(org: Org) -> None:
    """v1.10.0 is newer than v1.9.0; an annotated tag's peel is no tag."""
    org.forge.tags = (
        f"{SHA}\trefs/tags/v1.10.0\n{SHA}\trefs/tags/v1.10.0^{{}}\n"
        f"{SHA}\trefs/tags/v1.9.0\n{SHA}\trefs/tags/release\n"
    )
    org.repo("alpha", references("v1.10.0"))
    status, out, _ = org.run()
    assert (status, out) == (
        0,
        f"{TASK}: 3 canon references across 1 repos, all at v1.10.0\n",
    )


def test_a_tree_that_is_not_the_canon_is_skipped(
    org: Org, track: support.Track, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No tracked security/identity.toml: the task's skip line, nothing read."""
    other = tmp_path / "other"
    other.mkdir()
    track(other)
    monkeypatch.chdir(other)
    assert org_pins.main([]) == 0
    assert org.capfd.readouterr() == (
        f"{TASK}: no tracked security/identity.toml, not the canon, skipped\n",
        "",
    )
    assert org.forge.calls == []


def test_an_untracked_declaration_is_no_canon(org: Org) -> None:
    """On disk and untracked, the declaration makes no canon: skipped (#2013)."""
    org.track(org.tree)
    subprocess.run(
        ["git", "rm", "-q", "--cached", "security/identity.toml"],
        cwd=org.tree,
        env=support.environment(),
        check=True,
    )
    assert org_pins.main([]) == 0
    assert org.capfd.readouterr().out == (
        f"{TASK}: no tracked security/identity.toml, not the canon, skipped\n"
    )


def test_no_tags_is_skipped(org: Org) -> None:
    """A canon that has never released has nothing to be behind."""
    org.forge.tags = ""
    org.repo("alpha", references())
    assert org.run() == (0, f"{TASK}: canon has no tags, skipped\n", "")
    assert [argv[1] for argv, _ in org.forge.calls] == ["ls-remote"]


def test_unlistable_tags_are_red(org: Org) -> None:
    """A tag listing git cannot make is not an empty one."""
    org.forge.tags_status = 128
    assert org.run() == (
        1,
        "",
        red(f"could not list the tags of https://github.com/{CANON}"),
    )


# The population.


def test_an_unlistable_org_is_red(org: Org) -> None:
    """A listing gh cannot make ends the walk, attributed."""
    org.repo("alpha", references())
    org.forge.listing_status = 1
    assert org.run() == (
        1,
        "",
        red(f"orgs/{OWNER}/repos could not be listed (gh exit 1)"),
    )


def test_unlistable_tags_and_org_are_both_said(org: Org) -> None:
    """The tags and the org's listing are read apart; neither hides the other."""
    org.forge.tags_status = 128
    org.forge.listing_status = 1
    assert org.run() == (
        1,
        "",
        red(f"could not list the tags of https://github.com/{CANON}")
        + red(f"orgs/{OWNER}/repos could not be listed (gh exit 1)"),
    )


def test_the_unread_listings_are_one_group(org: Org) -> None:
    """The group says what its refusals are, for a caller that is no launcher."""
    org.forge.tags_status = 128
    org.forge.listing_status = 1
    with pytest.RaisesGroup(findings.RefusedError, findings.RefusedError) as raised:
        org_pins.main([])
    assert raised.value.message == "the tags or the org cannot be read"


@pytest.mark.parametrize(
    ("listing", "why"),
    [
        pytest.param('{"name": "alpha"}', "the pages is not a list", id="not-pages"),
        pytest.param('[{"name": "alpha"}]', "a page is not a list", id="not-a-page"),
        pytest.param('[["alpha"]]', "a repository is not an object", id="not-a-repo"),
        pytest.param('[[{"name": 1}]]', "name is not a string", id="not-a-name"),
    ],
)
def test_an_undecodable_listing_is_red(listing: str, why: str, org: Org) -> None:
    """A listing that is not pages of repositories is unreadable, by name."""
    org.forge.listing = listing
    assert org.run(roster=["alpha"]) == (
        1,
        "",
        red(f"orgs/{OWNER}/repos is unreadable: {why}"),
    )


def test_a_listing_gh_cannot_make_is_the_one_refusal(org: Org) -> None:
    """The reader raises its words: no subject, status 1 (#2706)."""
    org.forge.listing_status = 4
    with pytest.raises(findings.RefusedError) as refused:
        org_pins.listing(OWNER, {})
    assert str(refused.value) == f"orgs/{OWNER}/repos could not be listed (gh exit 4)"
    assert (refused.value.subject, refused.value.status) == ("", 1)


def test_an_undecodable_listing_is_the_one_refusal(org: Org) -> None:
    """Not pages of repositories: refused with the loader's words (#2706)."""
    org.forge.listing = '{"name": "alpha"}'
    with pytest.raises(findings.RefusedError) as refused:
        org_pins.listing(OWNER, {})
    assert str(refused.value) == (
        f"orgs/{OWNER}/repos is unreadable: the pages is not a list"
    )
    assert (refused.value.subject, refused.value.status) == ("", 1)


def test_tags_git_cannot_list_are_the_one_refusal(org: Org) -> None:
    """A listing git cannot make is refused, never an empty one (#2706)."""
    org.forge.tags_status = 128
    with pytest.raises(findings.RefusedError) as refused:
        org_pins.tagged(CANON, {})
    assert (
        str(refused.value) == f"could not list the tags of https://github.com/{CANON}"
    )
    assert (refused.value.subject, refused.value.status) == ("", 1)


def test_a_missing_part_is_a_group_of_refusals(
    org: Org, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No token and no org: one refusal each, in order, raised together (#2706)."""
    assert org.tree.is_dir()
    monkeypatch.setenv("GH_TOKEN", "")
    monkeypatch.delenv("GITHUB_REPOSITORY_OWNER")
    with pytest.RaisesGroup(findings.RefusedError, findings.RefusedError) as raised:
        org_pins.setting()
    assert raised.value.message == "what the walk needs"
    said = [str(refusal) for refusal in raised.value.exceptions]
    assert said == [
        "GH_TOKEN is unset — CANNOT_JUDGE. This walk lists,",
        (
            "GITHUB_REPOSITORY_OWNER unset — audit:org-pins walks an org the"
            " environment names (#579) — Actions sets it; a local run exports it"
        ),
    ]


def test_a_missing_identity_is_the_last_of_the_group(
    org: Org, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The identity's refusal joins the token's, unset here, in the one group."""
    assert org.tree.is_dir()
    monkeypatch.delenv("GH_TOKEN")
    monkeypatch.setattr(identity, "ROOT", tmp_path / "bare")
    with pytest.RaisesGroup(findings.RefusedError, identity.IdentityError) as raised:
        org_pins.setting()
    assert raised.value.message == "what the walk needs"
    assert str(raised.value.exceptions[0]) == (
        "GH_TOKEN is unset — CANNOT_JUDGE. This walk lists,"
    )


def test_an_unseen_repository_is_red_before_any_clone(org: Org) -> None:
    """The listing is reconciled BY NAME against the roster (#680)."""
    org.repo("alpha", references())
    status, out, err = org.run(roster=["alpha", "beta"])
    assert (status, out) == (1, "")
    assert err == (
        f"{TASK}: beta: in the roster, not visible to this token — an unseen"
        " repository is unchecked, not clean\n"
    )
    assert not [argv for argv, _ in org.forge.calls if argv[1] == "clone"]


def test_an_unreadable_roster_is_refused(org: Org) -> None:
    """An empty roster refuses with the roster's own status."""
    org.repo("alpha", references())
    assert org.run(roster=[]) == (
        2,
        "",
        red(
            "slsa/policy.json names no repositories — an empty roster",
            "reconciles against nothing.",
        ),
    )


# Each clone.


def test_an_unreadable_repository_is_cannot_judge(org: Org) -> None:
    """A failed clone is about the token, not the repository (#692)."""
    org.repo("alpha", None)
    org.repo("beta", references())
    org.repo("gamma", None)
    assert org.run() == (
        1,
        "",
        red(
            "CANNOT_JUDGE — the token could not read: alpha gamma",
            "This is a statement about the credential, NOT a finding against",
            "those repositories: the walk never saw them, so it knows nothing",
            "about their canon references. Red because unknown is not clean",
            "(#266). Grant the token Contents: read on every member of the",
            "population — a private member needs it (#692).",
        ),
    )


def test_a_repository_with_no_reference_is_red(org: Org) -> None:
    """Every org repo pins the canon by construction (scaffold/)."""
    org.repo("alpha", references())
    org.repo("beta", {"README.md": f"uses: {CANON}/x@{SHA} # {LATEST}\n"})
    org.repo("gamma", {})
    assert org.run() == (
        1,
        "",
        red(
            "cloned clean and carry no canon reference:"
            " beta(no canon references) gamma(no canon references)",
            "Every org repo pins the canon by construction (scaffold/), so",
            "zero references means the repo — or this extraction — is broken.",
        ),
    )


def test_a_file_the_reader_refuses_is_a_finding_of_its_own(org: Org) -> None:
    """One red finding names the file; the next repository is still judged (#3482)."""
    org.repo("alpha", references() | {"sub/bad.yml": "jobs: [\n"})
    org.repo("beta", references("v1.1.0"))
    org.forge.dated(LATEST, 2 * DAY)
    stale = " ".join(f"beta/{f}:v1.1.0" for f in references())
    status, out, err = org.run()
    assert (status, out) == (1, "")
    refused, judged = err.split(f"{TASK}: references behind", maxsplit=1)
    assert refused.startswith(f"{TASK}: alpha/sub/bad.yml: Error: bad file")
    assert refused.endswith(
        "  No canon reference of alpha was judged in this run.\n"
        "  lint:canon-pins refuses the file there too (#3482).\n"
    )
    assert f"{TASK}: references behind{judged}" == red(
        f"references behind canon {LATEST} for over 24h: {stale}", *STALE_PAST
    )


def test_every_clone_finding_is_said_in_one_run(org: Org) -> None:
    """An unreadable clone hides neither a bare repository nor a stale one."""
    org.repo("alpha", None)
    org.repo("beta", {})
    org.repo("gamma", references("v1.1.0"))
    org.forge.dated(LATEST, 2 * DAY)
    stale = " ".join(f"gamma/{f}:v1.1.0" for f in references())
    status, out, err = org.run()
    assert (status, out) == (1, "")
    assert err == (
        red(
            "CANNOT_JUDGE — the token could not read: alpha",
            "This is a statement about the credential, NOT a finding against",
            "those repositories: the walk never saw them, so it knows nothing",
            "about their canon references. Red because unknown is not clean",
            "(#266). Grant the token Contents: read on every member of the",
            "population — a private member needs it (#692).",
        )
        + red(
            "cloned clean and carry no canon reference: beta(no canon references)",
            "Every org repo pins the canon by construction (scaffold/), so",
            "zero references means the repo — or this extraction — is broken.",
        )
        + red(f"references behind canon {LATEST} for over 24h: {stale}", *STALE_PAST)
    )


@pytest.mark.parametrize(
    ("files", "count"),
    [
        pytest.param(
            {"a.yml": called(f"name: a # uses: {CANON}/x@{SHA} # v0.1.0")},
            0,
            id="commented-uses",
        ),
        pytest.param(
            {"a.yml": called(f"uses: acme/Xgithub/x@{SHA} # v0.1.0")},
            0,
            id="dot-is-literal",
        ),
        pytest.param(
            {"a.yaml": called(f"uses:\t{CANON}/x@{SHA} # {LATEST} # v0.1.0")},
            1,
            id="one-version-a-pin",
        ),
        pytest.param(
            {"a.yml": called(f"x: {CANON}/x # {LATEST}")}, 0, id="no-uses-no-reference"
        ),
        pytest.param({"a.yml": "ref: v0.1.0\n"}, 0, id="ref-without-the-canon"),
        pytest.param(
            {"a.yml": f"url: https://github.com/{CANON}\n  # ref: v0.1.0\nref: main\n"},
            0,
            id="only-a-ref-line-with-a-tag",
        ),
        pytest.param(
            {"vendor/a.yml": called(f"uses: {CANON}/x@{SHA} # v0.1.0")},
            0,
            id="vendor-aside",
        ),
        pytest.param(
            {"vendor/renovate.json": f"github>{CANON}#v0.1.0"}, 0, id="vendor-preset"
        ),
        pytest.param(
            {"a.json": f"github>{CANON}#v0.1.0"}, 0, id="preset-only-in-renovate"
        ),
        pytest.param(
            {"sub/renovate.json": f"github>{CANON}#{LATEST}"}, 1, id="nested-renovate"
        ),
        pytest.param(
            {".github/renovate.json": f"github>{CANON}#{LATEST} " * 2},
            2,
            id="each-preset",
        ),
        pytest.param(
            {"a/renovate.json": "github>acme/Xgithub#v0.1.0"},
            0,
            id="preset-dot-literal",
        ),
    ],
)
def test_the_references_are_canon_lags_patterns(
    files: dict[str, str], count: int, org: Org
) -> None:
    """Only what canon_lag counts is counted; all at the latest is clean."""
    org.repo("alpha", references() | files)
    status, out, _ = org.run()
    assert (status, out) == (
        0,
        f"{TASK}: {3 + count} canon references across 1 repos, all at {LATEST}\n",
    )


def test_the_token_reaches_git_by_the_environment_only(org: Org) -> None:
    """The extraheader rides GIT_CONFIG_*, never argv or a remote."""
    org.repo("alpha", references())
    org.run()
    basic = base64.b64encode(b"x-access-token:the-token").decode()
    for argv, env in org.forge.calls:
        assert not [a for a in argv if "the-token" in a or basic in a]
        assert env["GIT_CONFIG_COUNT"] == "1"
        assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader"
        assert env["GIT_CONFIG_VALUE_0"] == f"AUTHORIZATION: basic {basic}"
    assert [argv[:2] for argv, _ in org.forge.calls] == [
        ["git", "ls-remote"],
        [pinned.tool("gh"), "api"],
        ["git", "clone"],
    ]
    assert org.forge.calls[0][0][2:] == [
        "--tags",
        f"https://github.com/{CANON}",
        "v[0-9]*",
    ]
    assert org.forge.calls[1][0][2:] == [f"orgs/{OWNER}/repos", "--paginate", "--slurp"]
    assert org.forge.calls[2][0][2:-1] == [
        "-q",
        "--depth",
        "1",
        f"https://github.com/{OWNER}/alpha.git",
    ]


# Staleness and its grace.


def test_a_stale_reference_inside_the_grace_is_the_window(org: Org) -> None:
    """The clock starts at the earliest tag newer than the reference."""
    org.repo("alpha", references())
    org.repo("beta", references("v1.1.0"))
    org.forge.dated(LATEST, 2 * HOUR)
    stale = " ".join(f"beta/{f}:v1.1.0" for f in references())
    window = (
        f"{TASK}: post-release window — canon at {LATEST}, 6 references across"
        f" 2 repos, stale for 2h: {stale}\n"
        "  hosted Renovate polls roughly hourly; the bump lands in one bot\n"
        "  cycle (#227, #310). Red only past the 24h grace.\n"
    )
    assert org.run() == (
        0,
        window,
        "",
    )


def test_the_window_names_the_oldest_age(org: Org) -> None:
    """Two stale versions: each timed by its own successor, the oldest said."""
    org.repo("alpha", references("v1.0.0"))
    org.repo("beta", references("v1.1.0"))
    org.forge.dated("v1.1.0", 5 * HOUR)
    org.forge.dated(LATEST, HOUR)
    status, out, _ = org.run()
    assert status == 0
    assert ", stale for 5h: alpha/" in out


@pytest.mark.parametrize(
    ("ago", "status"),
    [
        pytest.param(DAY - 1, 0, id="a-second-inside"),
        pytest.param(DAY, 1, id="the-grace-itself"),
    ],
)
def test_the_grace_is_24_hours(ago: int, status: int, org: Org) -> None:
    """Red from the 24th hour's exact second."""
    org.repo("alpha", references("v1.1.0"))
    org.forge.dated(LATEST, ago)
    assert org.run()[0] == status


def test_a_stale_reference_past_the_grace_is_red(org: Org) -> None:
    """Renovate should have bumped it within one bot cycle."""
    org.repo("alpha", references("v1.1.0"))
    org.forge.dated(LATEST, 2 * DAY)
    stale = " ".join(f"alpha/{f}:v1.1.0" for f in references())
    assert org.run() == (
        1,
        "",
        red(f"references behind canon {LATEST} for over 24h: {stale}", *STALE_PAST),
    )


def test_one_version_past_the_grace_reds_the_rest(org: Org) -> None:
    """One version past the grace is red; only its references are named."""
    org.repo("alpha", references("v1.0.0"))
    org.repo("beta", references("v1.1.0"))
    org.forge.dated("v1.1.0", 2 * DAY)
    org.forge.dated(LATEST, HOUR)
    stale = " ".join(f"alpha/{f}:v1.0.0" for f in references())
    assert org.run() == (
        1,
        "",
        red(f"references behind canon {LATEST} for over 24h: {stale}", *STALE_PAST),
    )


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        pytest.param(None, "", id="lookup-fails"),
        pytest.param(
            "not json", ": Expecting value: line 1 column 1 (char 0)", id="not-json"
        ),
        pytest.param(
            '{"commit": {}}', ": commit.committer is not an object", id="no-committer"
        ),
        pytest.param(
            '{"commit": {"committer": {"date": "yesterday"}}}',
            ": commit.committer.date: time data 'yesterday' does not match"
            " format '%Y-%m-%dT%H:%M:%SZ'",
            id="not-a-date",
        ),
    ],
)
def test_an_unknown_age_fails_closed(answer: str | None, reason: str, org: Org) -> None:
    """Unknown staleness is not fresh, and is never said as over 24h (#2321).

    An answer that does not read carries the reader's reason (#1676).
    """
    org.repo("alpha", references("v1.1.0"))
    if answer is not None:
        org.forge.commits[LATEST] = answer
    status, out, err = org.run()
    assert (status, out) == (1, "")
    assert err == red(
        "staleness not measured for: v1.1.0(age lookup failed:"
        f" repos/{CANON}/commits/{LATEST}{reason})",
        *UNMEASURED,
    )
    assert "over 24h" not in err


def test_an_age_ahead_of_the_clock_fails_closed(org: Org) -> None:
    """A tag dated tomorrow gives no age: not measured, never fresh."""
    org.repo("alpha", references("v1.1.0"))
    org.forge.dated(LATEST, -DAY)
    assert org.run() == (
        1,
        "",
        red(
            "staleness not measured for: v1.1.0(age lookup failed:"
            f" repos/{CANON}/commits/{LATEST})",
            *UNMEASURED,
        ),
    )


def test_a_version_the_canon_never_tagged_fails_closed(org: Org) -> None:
    """No successor can be found for a version not in the tags."""
    org.repo("alpha", references("v0.9.0"))
    assert org.run() == (
        1,
        "",
        red(
            "staleness not measured for: v0.9.0(no successor tag resolved)",
            *UNMEASURED,
        ),
    )
    assert not [argv for argv, _ in org.forge.calls if argv[1] == "api"][1:]


def test_every_unmeasured_version_is_said_in_version_order(org: Org) -> None:
    """v0.9.0 before v0.10.0, as `sort -V` orders them, each its own word."""
    org.repo("alpha", references("v0.10.0"))
    org.repo("beta", references("v0.9.0"))
    assert org.run() == (
        1,
        "",
        red(
            "staleness not measured for: v0.9.0(no successor tag resolved)"
            " v0.10.0(no successor tag resolved)",
            *UNMEASURED,
        ),
    )


def test_past_and_unmeasured_are_both_said(org: Org) -> None:
    """A version past the grace and one not measured: each its own finding."""
    org.repo("alpha", references("v1.1.0"))
    org.repo("beta", references("v0.9.0"))
    org.forge.dated(LATEST, 2 * DAY)
    stale = " ".join(f"alpha/{f}:v1.1.0" for f in references())
    assert org.run() == (
        1,
        "",
        red(f"references behind canon {LATEST} for over 24h: {stale}", *STALE_PAST)
        + red(
            "staleness not measured for: v0.9.0(no successor tag resolved)",
            *UNMEASURED,
        ),
    )


# What the walk needs before it starts.


def test_no_gh_is_red(
    org: Org, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The walk lists and reads through gh."""
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "git-only"))
    assert launcher.ended(lambda: org_pins.main([])) == 1
    assert org.capfd.readouterr() == ("", red("gh is not on PATH", pinned.FIX))


def test_no_token_is_cannot_judge(org: Org, monkeypatch: pytest.MonkeyPatch) -> None:
    """A tokenless run would print findings about repositories it never saw."""
    monkeypatch.setenv("GH_TOKEN", "")
    assert launcher.ended(lambda: org_pins.main([])) == 1
    assert org.capfd.readouterr() == (
        "",
        red(
            "GH_TOKEN is unset — CANNOT_JUDGE. This walk lists,",
            "clones and reads tags for every member of the population, and a",
            "private member is invisible without a credential. A tokenless run",
            "would clone what it can and print the rest as findings against",
            "repositories it never saw (#692).",
        ),
    )
    assert org.forge.calls == []


def test_no_owner_is_red(org: Org, monkeypatch: pytest.MonkeyPatch) -> None:
    """The org walked is the one the environment names (#579)."""
    monkeypatch.delenv("GITHUB_REPOSITORY_OWNER")
    assert launcher.ended(lambda: org_pins.main([])) == 1
    assert org.capfd.readouterr() == (
        "",
        red(
            "GITHUB_REPOSITORY_OWNER unset — audit:org-pins walks an org the"
            " environment names (#579) — Actions sets it; a local run exports it"
        ),
    )


def test_no_identity_is_red(
    org: Org, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The canon is named by its identity declaration, never a default."""
    monkeypatch.setattr(identity, "ROOT", tmp_path / "bare")
    assert launcher.ended(lambda: org_pins.main([])) == 1
    declaration = tmp_path / "bare" / "security" / "identity.toml"
    assert org.capfd.readouterr() == (
        "",
        red(
            f"{declaration} missing — a tree carrying the belt owes the identity"
            " declaration (#579)"
        ),
    )


def test_every_missing_part_is_said_in_one_run(
    org: Org, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No gh, token, owner or identity: four findings, one red."""
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "git-only"))
    monkeypatch.setenv("GH_TOKEN", "")
    monkeypatch.delenv("GITHUB_REPOSITORY_OWNER")
    monkeypatch.setattr(identity, "ROOT", tmp_path / "bare")
    assert launcher.ended(lambda: org_pins.main([])) == 1
    declaration = tmp_path / "bare" / "security" / "identity.toml"
    assert org.capfd.readouterr() == (
        "",
        red("gh is not on PATH", pinned.FIX)
        + red(
            "GH_TOKEN is unset — CANNOT_JUDGE. This walk lists,",
            "clones and reads tags for every member of the population, and a",
            "private member is invisible without a credential. A tokenless run",
            "would clone what it can and print the rest as findings against",
            "repositories it never saw (#692).",
        )
        + red(
            "GITHUB_REPOSITORY_OWNER unset — audit:org-pins walks an org the"
            " environment names (#579) — Actions sets it; a local run exports it"
        )
        + red(
            f"{declaration} missing — a tree carrying the belt owes the identity"
            " declaration (#579)"
        ),
    )
    assert org.forge.calls == []


def test_an_argument_is_a_usage_error(org: Org) -> None:
    """The command takes none."""
    with pytest.raises(SystemExit) as raised:
        org_pins.main(["extra"])
    assert raised.value.code == support.USAGE
    assert "unrecognized arguments: extra" in org.capfd.readouterr().err


# The two calls the forge stands in for.


def test_authenticated_keeps_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The header is added to the process's environment, not in place of it."""
    monkeypatch.setenv("KEPT", "yes")
    env = org_pins.authenticated("t")
    assert env["KEPT"] == "yes"
    assert (
        env["GIT_CONFIG_VALUE_0"]
        == "AUTHORIZATION: basic " + base64.b64encode(b"x-access-token:t").decode()
    )


def test_a_token_of_any_bytes_is_sent_as_they_are() -> None:
    """The environment's bytes, though they are not UTF-8 (#3667)."""
    env = org_pins.authenticated("t\udcff")
    header = env["GIT_CONFIG_VALUE_0"].removeprefix("AUTHORIZATION: basic ")
    assert base64.b64decode(header) == b"x-access-token:t\xff"
