"""citations.py, on documents, orgs and answers nobody wrote (#3668).

The documents are the canon's prose; the repositories, their tags and
the runs that answer are GitHub's. All are drawn.

- V: every release and every run the documents cite is resolved, however
  the citation is written and whatever follows it; each that names
  nothing is red by name, and a run with none is green with both counts.
- V: an input that is missing is said, each one, before anything is asked.
- R: whatever `gh` and git answer, a read gives its list or the one
  refusal, never a traceback.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import citations, decoded, launcher
from tests.support import answering, prop_gh

if TYPE_CHECKING:
    from collections.abc import Iterable

TASK = "audit:citations"
OWNER = "example-org"
# GitHub's alphabet for a repository. One can prefix or end another.
REPO = st.sampled_from(["a", "a-b", "b", ".github", "a.b"]) | st.from_regex(
    r"[A-Za-z0-9._-]{1,6}", fullmatch=True
)
NUMBER = st.integers(0, 12)


def version(major: int, minor: int, patch: int) -> str:
    """Write a release's version.

    Returns:
        The tag.

    """
    return f"v{major}.{minor}.{patch}"


VERSION = st.builds(version, NUMBER, NUMBER, NUMBER)
FORMS = (
    "{repo}@{ver}",
    f"{OWNER}/{{repo}}@{{ver}}",
    f"https://github.com/{OWNER}/{{repo}}@{{ver}}",
    "{repo} {ver}",
    f"https://github.com/{OWNER}/{{repo}}/releases/tag/{{ver}}",
)
# What a citation is written after and before, and prose that cites nothing.
BEFORE = st.sampled_from(["", "`", "(", "see ", "- "])
AFTER = st.sampled_from(["\n", "`, it", ") and", " ", ". "])
PROSE = st.sampled_from([
    "",
    "# A title\n",
    "golangci-lint v2.1.0\n",
    f"https://github.com/{OWNER}/a/actions\n",
    "https://github.com/other/a/actions/runs/7\n",
])


# What only looks like a citation: a longer name that ends in the
# repository's, another owner's repository, another host.
NEARLY = (
    "another-{repo}@{ver}",
    "a_longer.{repo} {ver}",
    "other/{repo}@{ver}",
    f"x{OWNER}/{{repo}}@{{ver}}",
    f"https://notgithub.com/{OWNER}/{{repo}}/releases/tag/{{ver}}",
    f"https://notgithub.com/{OWNER}/{{repo}}/actions/runs/7",
)


class Org(NamedTuple):
    """What GitHub holds, and what the documents cite of it."""

    repos: list[str]
    tags: dict[str, set[str]]
    runs: set[tuple[str, str]]
    cited: set[tuple[str, str]]
    linked: set[tuple[str, str]]
    texts: list[bytes]


RUN = st.tuples(REPO, st.from_regex(r"[0-9]{1,5}", fullmatch=True))


@st.composite
def orgs(draw: st.DrawFn) -> Org:
    """Draw an org, and documents that cite what it has and what it has not.

    Returns:
        The org.

    """
    repos = draw(st.lists(REPO, min_size=1, max_size=4, unique=True))
    tags = {repo: draw(st.sets(VERSION, max_size=3)) for repo in repos}
    runs = draw(st.sets(RUN, max_size=3))
    real = sorted((repo, tag) for repo, held in tags.items() for tag in held)
    pair = st.tuples(st.sampled_from(repos), VERSION)
    cited = draw(st.lists(st.sampled_from(real) | pair if real else pair, max_size=4))
    linked = draw(
        st.lists(st.sampled_from(sorted(runs)) | RUN if runs else RUN, max_size=3)
    )
    written = [
        draw(st.sampled_from(FORMS)).format(repo=repo, ver=ver) for repo, ver in cited
    ]
    written += [
        f"https://github.com/{OWNER}/{repo}/actions/runs/{ident}"
        for repo, ident in linked
    ]
    written += [
        draw(st.sampled_from(NEARLY)).format(repo=repo, ver=ver)
        for repo, ver in draw(st.lists(pair, max_size=2))
    ]
    pieces = [f"{draw(BEFORE)}{one}{draw(AFTER)}\n" for one in written]
    pieces += draw(st.lists(PROSE, max_size=2))
    order = draw(st.permutations(pieces))
    cut = draw(st.integers(0, len(order)))
    texts = [
        "".join(some).encode() + draw(st.sampled_from([b"", b"\xff\n"]))
        for some in (order[:cut], order[cut:])
    ]
    return Org(repos, tags, runs, {*cited}, {*linked}, texts)


def lines(each: Iterable[str]) -> bytes:
    """Print one name a line.

    Returns:
        The output.

    """
    return "".join(f"{one}\n" for one in each).encode()


class World:
    """GitHub, and a tree that tracks some documents."""

    def __init__(
        self, org: Org, *, docs: list[str], canon: bool = True, listed: int = 0
    ) -> None:
        """Lay it out; `listed` is how the org's listing ends."""
        self.org = org
        self.docs = docs
        self.canon = canon
        self.listed = listed

    def __call__(self, call: answering.Call) -> answering.Answer:
        """Answer one command.

        Returns:
            What git or gh would give.

        """
        if "ls-files" in call.argv:
            if "-z" not in call.argv:
                return answering.Answer(status=int(not self.canon))
            held = [
                d for d in self.docs if call.argv[-1] == "docs" or d.endswith(".md")
            ]
            return answering.Answer(out="".join(f"{d}\0" for d in held).encode())
        if "ls-remote" in call.argv:
            tags = self.org.tags[call.argv[-2].rpartition("/")[2]]
            peeled = [f"{t}^{{}}" for t in tags]
            return answering.Answer(
                out=lines(f"{'0' * 40}\trefs/tags/{t}" for t in [*tags, *peeled])
            )
        if call.argv[2] == f"orgs/{OWNER}/repos":
            return answering.Answer(self.listed, lines(self.org.repos))
        _, _, repo, _, _, ident = call.argv[2].split("/")
        return answering.Answer(status=int((repo, ident) not in self.org.runs))


def walked(world: World, texts: list[bytes], **env: str) -> tuple[int, str, str]:
    """Run the command over the documents.

    Returns:
        Its status, stdout and stderr.

    """
    with (
        tempfile.TemporaryDirectory() as top,
        contextlib.chdir(top),
        answering.answering(
            world, MISE_TASK_NAME=TASK, ORG_FINDINGS="", **env
        ) as tools,
    ):
        Path("docs").mkdir()
        for name, text in zip(world.docs, texts, strict=False):
            Path(name).write_bytes(text)
        status = launcher.ended(lambda: citations.main([]))
    return status, tools.out, tools.err


@given(orgs())
def test_each_citation_that_resolves_to_nothing_is_named(org: Org) -> None:
    """Releases, then runs, each sorted; green when every one resolves."""
    world = World(org, docs=["docs/a.md", "docs/b.md"])
    status, out, err = walked(world, org.texts, GITHUB_REPOSITORY_OWNER=OWNER)
    gone = [
        f"cited in docs/ as an org release, but no such tag in {repo}: {ver}"
        for repo, ver in sorted(org.cited)
        if ver not in org.tags[repo]
    ]
    urls = sorted(
        f"github.com/{OWNER}/{repo}/actions/runs/{ident}"
        for repo, ident in org.linked - org.runs
    )
    gone += [f"run URL cited in docs/ does not resolve: https://{u}" for u in urls]
    if not gone:
        assert (status, err) == (0, "")
        assert out == (
            f"{TASK}: 2 doc(s) walked, {len(org.cited)} org release citation(s)"
            f" and {len(org.linked)} run URL(s) all resolve\n"
        )
        return
    assert (status, out) == (1, "")
    said = decoded.lines(err)
    assert said[0] == f"{TASK}: citations that resolve to nothing:"
    assert said[1:-2] == [f"  {line}" for line in gone]


NOWHERE = Org(["a"], {"a": set()}, set(), set(), set(), [])
DOCS: st.SearchStrategy[list[str]] = st.sampled_from([
    list[str](),
    ["docs/a.txt"],
    ["docs/a.md"],
])


class Start(NamedTuple):
    """What a run finds before it walks anything."""

    docs: list[str]
    canon: bool
    gh: bool
    owner: bool
    # How the org's listing ends, and whether it names nothing.
    listed: int
    empty: bool


START = st.builds(
    Start,
    DOCS,
    st.booleans(),
    st.booleans(),
    st.booleans(),
    st.integers(0, 2),
    st.booleans(),
)


@given(START)
def test_what_is_missing_is_said_before_the_walk(start: Start) -> None:
    """Each missing input, all at once; then a listing that is no org."""
    org = NOWHERE._replace(repos=[]) if start.empty else NOWHERE
    status, out, err = walked(
        World(org, docs=start.docs, canon=start.canon, listed=start.listed),
        [b"none\n"],
        GITHUB_REPOSITORY_OWNER=OWNER if start.owner else "",
        **({} if start.gh else {"PATH": ""}),
    )
    if not start.canon:
        assert (status, err) == (0, "")
        assert (
            out == f"{TASK}: no tracked {citations.IDENTITY}, not the canon, skipped\n"
        )
        return
    missing = []
    if not start.docs:
        missing.append("on the canon, and the input this leg walks is missing: docs/")
    elif start.docs == ["docs/a.txt"]:
        missing.append("on the canon, and docs/ holds no tracked markdown —")
    if not start.gh:
        missing.append("gh is not on PATH")
    if not start.owner:
        missing.append(citations.OWNER_UNSET)
    if not missing and start.listed:
        missing.append("could not enumerate org repos — nothing was resolved")
    elif not missing and start.empty:
        missing.append("the org listing named zero repositories — the walk is")
    said = [line for line in decoded.lines(err) if not line.startswith("  ")]
    assert said == [f"{TASK}: {line}" for line in missing]
    assert (status, bool(out)) == (int(bool(missing)), not missing)


NAMES = st.lists(REPO, max_size=4)


# Whatever the two tools answer, torn and garbled among them.
@given(prop_gh.answers(NAMES.map(lines)))
def test_a_read_gives_its_answer_or_the_refusal(answer: answering.Answer) -> None:
    """A listing that failed is None, or no tags; one not UTF-8 is refused."""

    def served(_call: answering.Call) -> answering.Answer:
        return answering.Answer(answer.status, answer.out, answer.err)

    net = citations.Network()
    with answering.answering(served) as tools:
        assert net.run_resolves(OWNER, "a", "7") == (answer.status == 0)
        try:
            answer.out.decode()
        except UnicodeDecodeError:
            if answer.status == 0:
                with pytest.raises(decoded.UndecodableError):
                    net.org_repos(OWNER)
            with pytest.raises(decoded.UndecodableError):
                net.repo_tags(OWNER, "a")
            return
        repos = net.org_repos(OWNER)
        tags = net.repo_tags(OWNER, "a")
    assert (repos is None) == (answer.status != 0)
    assert all(repos or ["a"])
    assert all(citations.TAG_REF.search(f"refs/tags/{tag}") for tag in tags)
    assert tools.programs() == ["gh", "gh", "git"]
