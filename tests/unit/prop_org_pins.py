"""org_pins.py's walk, on organisations nobody wrote down (#3667).

The properties of `test_org_pins.py`'s fixed rows. What comes from outside
is the environment, the canon's identity, the org's listing, the canon's
tags and their ages, and each repository's tree. git and gh are answered
here; a tree's YAML is read by the belt's own yq.

- The token reaches git as the bytes the environment holds, in one header
  and beside everything the environment had.
- A listing is its names in order, or a refusal that names the endpoint.
- What the walk needs is said together, one refusal for each part missing.
- The walk is green exactly where every repository was read, has a
  reference, and none has been stale for a day; else each kind of finding
  is one, naming the repositories it is about.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import base64
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import canon_lag, clock, decoded, findings, identity, org_pins
from belt.stele_findings import POLICY
from tests.support import git_lists, prop_gh
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.outcome import outcome, words
from tests.support.prop_json import JSON

OWNER = "acme-org"
CANON = "acme/.github"
SHA = "0" * 40
NAME = st.from_regex(r"[a-z]{1,4}", fullmatch=True)
# A variable's value holds any byte but a NUL, one that is no UTF-8 among them.
VALUE = st.binary(max_size=8).filter(lambda held: b"\0" not in held).map(os.fsdecode)
VARIABLE = st.from_regex(r"[A-Z]{3,9}", fullmatch=True)


@given(VALUE, st.dictionaries(VARIABLE, VALUE, max_size=3))
@example("\udcff", {})
def test_the_token_is_a_header_beside_the_environment(
    token: str, environ: dict[str, str]
) -> None:
    """The three variables git reads it by, and the rest as it was."""
    with pytest.MonkeyPatch.context() as patched:
        for name in list(os.environ):
            patched.delenv(name)
        for name, value in environ.items():
            patched.setenv(name, value)
        env = org_pins.authenticated(token)
    header = env.pop("GIT_CONFIG_VALUE_0")
    assert (env.pop("GIT_CONFIG_COUNT"), env.pop("GIT_CONFIG_KEY_0")) == (
        "1",
        "http.https://github.com/.extraheader",
    )
    assert env == environ
    sent = base64.b64decode(header.removeprefix("AUTHORIZATION: basic "))
    assert sent == b"x-access-token:" + os.fsencode(token)


ROW: st.SearchStrategy[object] = st.fixed_dictionaries(
    {"name": st.text()}, optional={"private": JSON}
)
LISTED: st.SearchStrategy[bytes] = st.one_of(
    prop_gh.paged(st.lists(ROW, max_size=4)),
    prop_gh.paged(st.lists(ROW | JSON, max_size=3)),
    prop_gh.single(JSON),
)


def listed(out: bytes) -> list[str] | None:
    """Read the names of a listing that is one.

    Returns:
        The names; None where it is no array of pages of named rows.

    """
    pages = outcome(lambda: decoded.load_json(out))
    if not decoded.is_array(pages) or not all(map(decoded.is_array, pages)):
        return None
    names = [
        row.get("name") if decoded.is_object(row) else None
        for page in pages
        for row in decoded.as_array(page, "a page")
    ]
    return names if decoded.is_strings(names) else None


@given(prop_gh.answers(LISTED))
def test_a_listing_is_its_names(answer: Answer) -> None:
    """Every page's, in order, or the refusal that names the endpoint."""
    with answering(lambda _call: answer) as tools:
        names = outcome(lambda: org_pins.listing(OWNER, {"GH_TOKEN": "x"}))
    assert [call.env for call in tools.calls] == [{"GH_TOKEN": "x"}]
    expected = None if answer.status else listed(answer.out)
    if isinstance(names, findings.RefusedError):
        assert str(names).startswith(f"orgs/{OWNER}/repos ")
        assert expected is None
    else:
        assert names == expected


@given(
    st.none() | VALUE,
    st.none() | VALUE,
    st.sampled_from(["", os.defpath]),
    st.sampled_from([
        'owner = "acme"\nrepo = ".github"\n',
        'owner = "acme"\n',
        'owner = ""\nrepo = ".github"\n',
        "owner = 1\n",
        "not toml",
    ]),
)
def test_every_part_missing_is_said(
    token: str | None, owner: str | None, path: str, declared: str
) -> None:
    """One refusal for each of gh, the token, the org and the canon."""
    environ = {
        name: value
        for name, value in (("GH_TOKEN", token), ("GITHUB_REPOSITORY_OWNER", owner))
        if value is not None
    }
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        (root / "security").mkdir()
        (root / identity.DECLARATION).write_text(declared)
        (root / "gh").write_text("")
        (root / "gh").chmod(0o755)
        with pytest.MonkeyPatch.context() as patched:
            patched.setattr(identity, "ROOT", root)
            patched.setenv("PATH", f"{path}:{root}" if path else "")
            for name, value in environ.items():
                patched.setenv(name, value)
            refused = words(org_pins.setting)
            read = None if refused else org_pins.setting()
    whole = declared.count("acme") and declared.count(".github")
    assert len(refused) == [bool(path), bool(token), bool(owner), bool(whole)].count(
        False
    )
    if read is not None:
        assert (read.token, read.owner, read.canon) == (token, owner, CANON)


# --- The walk.

TAGS = ["v1.0.0", "v1.2.0", "v1.10.0"]
# The moment the belt's clock is stopped at: only an age from it is judged.
NOW = datetime(2026, 12, 5, 12, tzinfo=UTC)


@dataclass(frozen=True)
class Repo:
    """One repository: whether it clones, and what its files hold."""

    clones: bool
    workflow: list[str]
    lefthook: str | None
    preset: str | None
    broken: bool

    @property
    def versions(self) -> list[str]:
        """The version of each canon reference its files hold."""
        others = [version for version in (self.lefthook, self.preset) if version]
        return [*self.workflow, *others]

    def files(self) -> dict[str, str]:
        """Write its tree.

        Returns:
            Each tracked file's text, one a canon reference is no part of too.

        """
        jobs = "".join(
            f"  j{at}:\n    uses: {CANON}/.github/workflows/ci.yml@{SHA} # {version}\n"
            for at, version in enumerate(self.workflow)
        )
        files = {
            "README.md": f"{CANON} v0.0.1\n",
            "other.yaml": "ref: v0.0.1\n",
            ".github/workflows/ci.yml": f"on: push\njobs:\n{jobs or '  a: {}\n'}",
        }
        if self.lefthook:
            files["lefthook.yml"] = (
                f"remotes:\n  - git_url: https://github.com/{CANON}\n"
                f"    ref: {self.lefthook}\n"
            )
        if self.preset:
            files["renovate.json"] = f'{{"extends": ["github>{CANON}#{self.preset}"]}}'
        if self.broken:
            files["broken.yml"] = "a: [\n"
        return files


VERSION = st.sampled_from([*TAGS, *[TAGS[-1]] * 4, "v0.9.0"])
REPO = st.builds(
    Repo,
    st.sampled_from([True, True, True, False]),
    st.lists(VERSION, max_size=2),
    st.none() | VERSION,
    st.none() | VERSION,
    st.sampled_from([False, False, False, True]),
)


@dataclass(frozen=True)
class Org:
    """The canon's tags with their ages, the org's repositories, and what fails."""

    tags: list[str]
    # Seconds since each tag's commit; None where the lookup fails.
    ages: dict[str, int | None]
    repos: dict[str, Repo]
    rostered: set[str]
    # Of `tags` and `listing`, the ones that cannot be read.
    unread: set[str]

    def __call__(self, call: Call) -> Answer:
        """Answer the walk's git and gh.

        Returns:
            What each gives.

        """
        if call.program == "gh":
            return self.asked(call.argv[2])
        if call.argv[1] == "ls-remote":
            lines = "".join(f"{SHA}\trefs/tags/{tag}\n" for tag in self.tags)
            return Answer(128 if "tags" in self.unread else 0, lines.encode())
        if call.argv[1] == "clone":
            url, where = call.argv[-2:]
            repo = self.repos[url.rpartition("/")[2].removesuffix(".git")]
            for name, text in repo.files().items():
                path = Path(where) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
            return Answer(0 if repo.clones else 128)
        if "--literal-pathspecs" in call.argv:
            return git_lists.holds(call, tracked=True)
        root = Path(call.argv[call.argv.index("-C") + 1])
        kind = {".yml", ".yaml"} if "*.yml" in call.argv else {".json"}
        names = [
            str(path.relative_to(root))
            for path in sorted(root.rglob("*"))
            if path.suffix in kind
        ]
        return git_lists.listed(call, names)

    def asked(self, endpoint: str) -> Answer:
        """Answer the listing, or the commit a tag names.

        Returns:
            gh's answer.

        """
        if endpoint == f"orgs/{OWNER}/repos":
            page = [{"name": name} for name in self.repos]
            failed = "listing" in self.unread
            return Answer(1 if failed else 0, json.dumps([page]).encode())
        ago = self.ages[endpoint.rpartition("/")[2]]
        if ago is None:
            return Answer(1)
        date = (NOW - timedelta(seconds=ago)).strftime(canon_lag.STAMP)
        commit = {"commit": {"committer": {"date": date}}}
        return Answer(0, json.dumps(commit).encode())

    def judged(self, version: str) -> str:
        """Judge one version a repository names, against the canon's tags.

        Returns:
            `current`, `graced`, `past` or `unmeasured`.

        """
        if version == self.tags[-1]:
            return "current"
        if version not in self.tags:
            return "unmeasured"
        ago = self.ages[self.tags[self.tags.index(version) + 1]]
        if ago is None:
            return "unmeasured"
        return "past" if ago >= canon_lag.GRACE else "graced"


# The grace's own edge beside the whole range: drawn from that alone, it is rare.
AGO = st.integers(0, 40 * canon_lag.GRACE) | st.sampled_from([
    canon_lag.GRACE - 1,
    canon_lag.GRACE,
])
AGES = st.fixed_dictionaries(dict.fromkeys(TAGS, st.none() | AGO))
ORG = st.builds(
    Org,
    st.just(TAGS) | st.sampled_from([[], TAGS[:1], TAGS[1:]]),
    AGES,
    st.dictionaries(NAME, REPO, min_size=1, max_size=3),
    st.just(set[str]()) | st.sets(NAME, max_size=1),
    st.sampled_from([*[set[str]()] * 5, {"tags"}, {"listing"}, {"tags", "listing"}]),
)


@given(ORG, st.sampled_from([0, 0, 0, 1]))
def test_each_kind_of_finding_names_its_repositories(org: Org, canon: int) -> None:
    """Green, or one finding of each kind for the repositories it is about."""
    members = [{"repo": name} for name in {*org.repos, *org.rostered}]
    policy = {"population": {"repositories": members}}

    def answer(call: Call) -> Answer:
        if call.argv[-1] == identity.DECLARATION:
            return git_lists.holds(call, tracked=not canon)
        return org(call)

    environ = {"GH_TOKEN": "x", "GITHUB_REPOSITORY_OWNER": OWNER}
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
        answering(answer, real=["yq"], **environ),
    ):
        root = Path(scratch)
        for name, text in (
            (identity.DECLARATION, 'owner = "acme"\nrepo = ".github"\n'),
            (POLICY, json.dumps(policy)),
        ):
            (root / name).parent.mkdir()
            (root / name).write_text(text)
        patched.setattr(identity, "ROOT", root)
        patched.setattr(clock, "now", lambda: NOW)
        patched.chdir(root)
        status, out, err = ended("t", lambda: org_pins.main([]))
    if canon or not (org.tags or "tags" in org.unread):
        assert (status, err) == (0, "")
        assert out.endswith(", skipped\n")
        return
    if org.unread:
        said = {
            "tags": f"t: could not list the tags of https://github.com/{CANON}",
            "listing": f"t: orgs/{OWNER}/repos could not be listed (gh exit 1)",
        }
        assert status == 1
        assert decoded.lines(err) == [said[part] for part in said if part in org.unread]
        return
    unseen = org.rostered - org.repos.keys()
    if unseen:
        assert status == 1
        assert err.startswith(f"t: {unseen.pop()}: in the roster, not visible")
        return
    heads = [line for line in decoded.lines(err) if not line.startswith("  ")]
    read = {
        name: repo
        for name, repo in org.repos.items()
        if repo.clones and not repo.broken
    }
    judged = {org.judged(v) for repo in read.values() for v in repo.versions}
    expected = [
        *(["CANNOT_JUDGE"] if any(not r.clones for r in org.repos.values()) else []),
        *(
            f"{name}/broken.yml: "
            for name, repo in org.repos.items()
            if repo.clones and repo.broken
        ),
        *(["cloned clean and"] if any(not r.versions for r in read.values()) else []),
        *(["references behind canon"] if "past" in judged else []),
        *(["staleness not measured for"] if "unmeasured" in judged else []),
    ]
    assert len(heads) == len(expected), err
    for line, start in zip(heads, expected, strict=True):
        assert line.startswith(f"t: {start}")
    assert status == (1 if expected else 0)
    assert ("post-release window" in out) == (
        "graced" in judged and not judged & {"past", "unmeasured"}
    )
