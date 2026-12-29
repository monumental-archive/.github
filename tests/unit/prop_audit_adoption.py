"""audit_adoption.py's walk, on orgs and answers nobody wrote (#3668).

The population is what stele prints and how it ends, the workflows what
`gh` answers for each member, the token and the org the environment's.
All are drawn. What `Walk.judge` decides of them is
prop_adoption_population.py's.

- V: each red is its own finding, and one never hides another: a member
  the walk could not read, a repository the roster lacks, one the listing
  lacks, a gap; and the walk is green where there is none.
- V: what the walk needs is asked for before anything is walked, and the
  first thing missing is said.
- R: whatever stele and `gh` answer, the walk ends 0 or 1 with a finding,
  never a traceback.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import (
    adoption_population,
    audit_adoption,
    decoded,
    findings,
    identity,
    launcher,
    pinned,
)
from belt.stele_findings import POLICY
from tests.support import answering, prop_gh
from tests.support import shared as support
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Callable

TASK = "audit:adoption"
OWNER = "example-org"
CANON = "canon"
REPO = st.sampled_from([CANON, "a", "b", "c-d", ".github"])
STUBS = sorted({
    name
    for names in (
        adoption_population.CI,
        adoption_population.DEPENDENCIES,
        adoption_population.DEEP_TESTS,
        adoption_population.RECORDS,
        adoption_population.PUBLIC_API,
        adoption_population.OWN_AUDITS,
    )
    for name in names
})


@dataclass
class World:
    """What answers the walk: git's index, stele, and gh for each member."""

    tracked: set[str]
    stele: answering.Answer
    # The members whose workflows gh lists, all of STUBS or none of them.
    full: dict[str, bool]
    # What gh gives for any member instead, where it is not None.
    garbled: answering.Answer | None = None

    def __call__(self, call: answering.Call) -> answering.Answer:
        """Answer one command.

        Returns:
            What the tool would give.

        """
        if call.program == "git":
            return answering.Answer(status=int(call.argv[-1] not in self.tracked))
        if call.program == "stele":
            return self.stele
        if self.garbled is not None:
            return self.garbled
        repo = call.argv[2].split("/")[2]
        if repo not in self.full:
            return answering.Answer(1, b"", b"gh: Not Found (HTTP 404)\n")
        names = STUBS if self.full[repo] else []
        return answering.Answer(out="".join(f"{n}\n" for n in names).encode())


def finding(lost: str | None) -> Callable[[str], str]:
    """Stand in for `pinned.tool` where one tool is not on PATH.

    Returns:
        What names every other tool by its own name.

    """

    def tool(name: str) -> str:
        if name == lost:
            raise findings.RefusedError(f"{name} is not on PATH")
        return name

    return tool


def walked(
    world: World, optout: str = "", lost: str | None = None, **env: str
) -> tuple[int, str, list[str]]:
    """Run the walk in a canon's checkout.

    Returns:
        Its status, its stdout, and each finding's first line.

    """
    given_env = {
        "GH_TOKEN": support.FAKE_CREDENTIAL,
        "GITHUB_REPOSITORY_OWNER": OWNER,
        "MISE_TASK_NAME": TASK,
        "ORG_FINDINGS": "",
    } | env
    with (
        tempfile.TemporaryDirectory() as top,
        contextlib.chdir(top),
        answering.answering(world, **given_env) as tools,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(identity, "ROOT", Path(top))
        patched.setattr(pinned, "tool", finding(lost))
        Path("security").mkdir()
        Path(identity.DECLARATION).write_text(f'repo = "{CANON}"\n')
        Path(audit_adoption.OPTOUT).write_text(optout)
        status = launcher.ended(lambda: audit_adoption.main([]))
    heads = [x for x in decoded.lines(tools.err) if not x.startswith("  ")]
    return status, tools.out, heads


CHECKOUT = {identity.DECLARATION, POLICY, audit_adoption.OPTOUT}


def population(members: list[str], undeclared: list[str], unlisted: list[str]) -> bytes:
    """Print a population of private members with no track and no release.

    Returns:
        The document.

    """
    return json.dumps({
        "members": [
            {"repo": r, "tracks": [], "visibility": "private", "releaseTags": False}
            for r in members
        ],
        "reconciliation": {"undeclared": undeclared, "unlisted": unlisted},
    }).encode()


NAMES = st.lists(st.sampled_from(["x", "y"]), max_size=2, unique=True)
# How a member answers: every workflow it owes, none of them, or unread.
MEMBERS = st.dictionaries(REPO, st.sampled_from([True, True, False, None]), min_size=1)


@given(
    members=MEMBERS,
    undeclared=NAMES,
    unlisted=NAMES,
    status=st.sampled_from([0, 1]),
    optout=st.booleans(),
)
def test_each_red_is_its_own_finding(
    *,
    members: dict[str, bool | None],
    undeclared: list[str],
    unlisted: list[str],
    status: int,
    optout: bool,
) -> None:
    """Blind, undeclared, unlisted, gaps, each once; else the counts."""
    printed = population([*members], undeclared, unlisted)
    full = {repo: held for repo, held in members.items() if held is not None}
    tracked = CHECKOUT if optout else CHECKOUT - {audit_adoption.OPTOUT}
    excused = "".join(
        f"{repo} {artifact} 2026-08-21 why\n"
        for repo, held in members.items()
        if not held
        for artifact in (
            "ci",
            "dependencies",
            "deep-tests",
            "records",
            "public-api",
            "own-audits",
        )
    )
    world = World(tracked, answering.Answer(status, printed), full)
    ended, out, heads = walked(world, excused)
    blind = [repo for repo, held in members.items() if held is None]
    want = []
    if blind:
        want.append(
            f"CANNOT_JUDGE — could not read .github/workflows in: {' '.join(blind)}"
        )
    if undeclared:
        want.append("in the org and NOT in the roster:")
    if unlisted:
        want.append("declared in the roster and NOT in the org listing:")
    if not optout and not all(full.values()):
        want.append("population gaps:")
    assert heads == [f"{TASK}: {head}" for head in want]
    checked = sum(4 if repo == CANON else 6 for repo in full)
    green = (
        f"{TASK}: {len(members)} roster repo(s), {checked} derived obligations,"
        " no silent gaps\n"
    )
    assert (ended, out) == ((1, "") if want else (0, green))


@given(
    tracked=st.sets(st.sampled_from(sorted(CHECKOUT))),
    lost=st.sampled_from([None, "gh", "stele"]),
    token=st.booleans(),
    owner=st.booleans(),
)
def test_what_the_walk_needs_is_asked_first(
    *, tracked: set[str], lost: str | None, token: bool, owner: bool
) -> None:
    """Off the canon a skip; else the first thing missing, and nothing walked."""
    world = World(
        tracked | {identity.DECLARATION} if token or owner else tracked,
        answering.Answer(out=population([CANON], [], [])),
        {CANON: True},
    )
    env = {
        "GH_TOKEN": support.FAKE_CREDENTIAL if token else "",
        "GITHUB_REPOSITORY_OWNER": OWNER if owner else "",
    }
    status, out, heads = walked(world, lost=lost, **env)
    if identity.DECLARATION not in world.tracked:
        assert (status, heads) == (0, [])
        assert out.endswith("not the canon, skipped\n")
        return
    if POLICY not in tracked:
        want = [f"{POLICY} missing — the roster IS the population,"]
    elif lost:
        want = [f"{lost} is not on PATH"]
    elif not token:
        want = ["GH_TOKEN is unset — CANNOT_JUDGE. The population"]
    elif not owner:
        want = [
            (
                "GITHUB_REPOSITORY_OWNER: audit:adoption walks an org the environment"
                " names (#579) — Actions sets it; a local run exports it"
            )
        ]
    else:
        want = []
    assert heads == [f"{TASK}: {line}" for line in want]
    assert (status, bool(out)) == (int(bool(want)), not want)


PRINTED = st.one_of(
    prop_gh.single(JSON),
    st.binary(max_size=20),
    st.just(population([CANON, "a"], [], [])),
)
LISTED = st.lists(st.sampled_from([*STUBS, "x.yml"]), max_size=8).map(
    lambda names: "".join(f"{n}\n" for n in names).encode()
)


# Whatever stele printed and however it ended; whatever gh answered.
@given(PRINTED, st.sampled_from([0, 0, 1, 4, 137]), prop_gh.answers(LISTED))
def test_any_answer_is_walked_or_refused(
    printed: bytes, status: int, listed: answering.Answer
) -> None:
    """Green only with no finding, and a stele that judged nothing is named."""
    garbled = answering.Answer(listed.status, listed.out, listed.err)
    world = World(CHECKOUT, answering.Answer(status, printed), {}, garbled)
    ended, out, heads = walked(world)
    assert (ended, bool(out)) == (int(bool(heads)), not heads)
    if status not in {audit_adoption.AGREED, audit_adoption.DISAGREED}:
        said = f"{TASK}: stele derive population exited {status} — CANNOT_JUDGE"
        assert heads == [said]
