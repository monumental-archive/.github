"""audit_drafts.py, on any org the forge describes.

The properties of `test_audit_drafts.py`'s fixed rows (#3649):

- V: the walk covers the repositories neither archived nor forked, in
  the listing's order, and names as unexplained exactly the drafts past
  the grace that carry no record; a listing that cannot be read is named
  and hides no other repository's drafts.
- V: a probe the token cannot make, or cannot see, ends the walk before
  any repository is read, and one left behind is said by name.
- R: any listing, its times among them, is read or refused in the belt's
  words, never with another exception.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import datetime as dt
import json
from dataclasses import dataclass, field
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import audit_drafts, clock, decoded, findings
from tests.support import answering, git_lists, prop_gh
from tests.support.ended import Ended, ended
from tests.support.prop_json import JSON

TASK = "audit:drafts"
OWNER = "example"
PROBED = "example/canon"
CREATED = b"HTTP/2.0 201 Created\r\n\r\n4242\n"
RECORD = "<!-- draft-record: burn -->\nwhy"
HOUR = 3600
# The moment the belt's clock is stopped at: only an age from it is judged.
NOW = dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.UTC)
# Hours since a release was made, the day's grace among them.
HOURS = st.integers(0, 9000)
NAME = st.from_regex(r"[a-z][a-z0-9.-]{0,8}", fullmatch=True)


class Release(NamedTuple):
    """One drawn release."""

    tag: str
    draft: bool
    hours: int
    notes: str | None

    @property
    def unexplained(self) -> bool:
        """Whether the walk has to name it."""
        recorded = self.notes is not None and "<!-- draft-record:" in self.notes
        return self.draft and not recorded and self.hours > audit_drafts.GRACE / HOUR


class Repository(NamedTuple):
    """One drawn repository, and its releases; None where they are unreadable."""

    name: str
    # What the listing says of it; None where it says nothing.
    archived: bool | None
    fork: bool | None
    releases: list[Release] | None

    @property
    def walked(self) -> bool:
        """Whether the walk covers it."""
        return not self.archived and not self.fork

    def row(self) -> dict[str, object]:
        """Write it as the org's listing does.

        Returns:
            One row.

        """
        said = {"archived": self.archived, "fork": self.fork}
        return {"name": self.name, **{k: v for k, v in said.items() if v is not None}}


RELEASE = st.builds(
    Release,
    tag=NAME,
    draft=st.booleans(),
    hours=HOURS,
    notes=st.sampled_from([None, "", "notes", RECORD]),
)
SAID = st.sampled_from([None, True, False, False])
REPOSITORIES = st.lists(
    st.builds(Repository, NAME, SAID, SAID, st.none() | st.lists(RELEASE, max_size=4)),
    max_size=4,
    unique_by=lambda repository: repository.name,
)


@dataclass
class Forge:
    """GitHub for one walk: the org drawn, and the probe while it lives."""

    org: list[Repository]
    # What the token may do with the probe, and with the org's listing.
    makes: bool = True
    sees: bool = True
    deletes: bool = True
    lists: bool = True
    # Whether git tracks the canon's declaration.
    canon: bool = True
    probe: str | None = None
    read: list[str] = field(default_factory=list[str])

    def rows(self, endpoint: str) -> list[object] | None:
        """List a repository's releases, or the org's repositories.

        Returns:
            The rows; None where the forge fails.

        """
        self.read.append(endpoint)
        if endpoint == f"orgs/{OWNER}/repos":
            rows: list[object] = [each.row() for each in self.org]
            return rows if self.lists else None
        name = endpoint.removeprefix(f"repos/{OWNER}/").removesuffix("/releases")
        repository = next((each for each in self.org if each.name == name), None)
        rows = []
        if self.probe is not None and endpoint == f"repos/{PROBED}/releases":
            made = NOW.isoformat()
            seen = {"tag_name": self.probe, "draft": True, "created_at": made}
            rows = [seen] if self.sees else []
        if repository is None:
            return rows
        if repository.releases is None:
            return None
        return [
            *rows,
            *(
                {
                    "tag_name": release.tag,
                    "draft": release.draft,
                    "created_at": (NOW - dt.timedelta(hours=release.hours)).isoformat(),
                    "body": release.notes,
                }
                for release in repository.releases
            ),
        ]

    def answer(self, call: answering.Call) -> answering.Answer:
        """Answer one call; git says whether the tree is the canon's.

        Returns:
            The answer.

        """
        match call.argv:
            case ["git", *_]:
                return git_lists.holds(call, tracked=self.canon)
            case ["gh", "api", "-X", "DELETE", _]:
                self.probe = None if self.deletes else self.probe
                return answering.Answer(0 if self.deletes else 1)
            case ["gh", "api", _, "-X", "POST", "-f", tag, *_]:
                if not self.makes:
                    return answering.Answer(1, b"HTTP/2.0 403 Forbidden\r\n\r\n")
                self.probe = tag.removeprefix("tag_name=")
                return answering.Answer(0, CREATED)
            case ["gh", "api", endpoint, "--paginate", "--slurp"]:
                rows = self.rows(endpoint)
                if rows is None:
                    return answering.Answer(1)
                return answering.Answer(0, json.dumps([rows]).encode())
            case _:
                pytest.fail(f"asked something else: {call.argv}")


def walked(forge: Forge, owner: str | None = OWNER, repo: str | None = PROBED) -> Ended:
    """Run the audit over a forge, its clock stopped and its waits taken out.

    Returns:
        How it ended.

    """
    with (
        pytest.MonkeyPatch.context() as patched,
        answering.answering(forge.answer),
    ):
        patched.setattr(audit_drafts, "PAUSE", 0.0)
        patched.setattr(clock, "now", lambda: NOW)
        for name, value in (
            ("GITHUB_REPOSITORY_OWNER", owner),
            ("GITHUB_REPOSITORY", repo),
        ):
            if value is None:
                patched.delenv(name, raising=False)
            else:
                patched.setenv(name, value)
        return ended(TASK, lambda: audit_drafts.main([]))


# V: exactly the drafts nobody can explain are named.
@given(REPOSITORIES)
# A whole number of days, and the grace itself, to the second (#4016).
@example([
    Repository("a", None, None, [Release("v1", draft=True, hours=552, notes="")])
])
@example([Repository("a", None, None, [Release("v1", draft=True, hours=24, notes="")])])
def test_the_unexplained_drafts_are_named(org: list[Repository]) -> None:
    """Every one of every readable repository, and each unreadable one."""
    # A canon that cannot be listed shows no probe: the next property's.
    org = [
        repo._replace(releases=repo.releases or []) if repo.name == "canon" else repo
        for repo in org
    ]
    said = walked(Forge(org))
    covered = [repo for repo in org if repo.walked]
    if not covered:
        assert said.status == 1
        assert "named zero repositories" in said.err
        return
    unread = [repo.name for repo in covered if repo.releases is None]
    drafts = [
        (repo.name, release)
        for repo in covered
        for release in repo.releases or []
        if release.draft
    ]
    unexplained = [
        f"  {name}@{release.tag} — draft for {release.hours // 24}d, no draft-record"
        for name, release in drafts
        if release.unexplained
    ]
    lines = decoded.lines(said.err)
    assert [line for line in lines if "no draft-record" in line] == unexplained
    assert [line for line in lines if "unreadable is never clean" in line] == [
        f"{TASK}: could not list {name}'s releases — unreadable is never clean"
        for name in unread
    ]
    if unread or unexplained:
        assert said.status == 1
        return
    assert said.status == 0
    recorded = sum(release.notes == RECORD for _, release in drafts)
    assert said.out == (
        f"{TASK}: visibility proven in {PROBED}, {len(covered)} repo(s) walked,"
        f" {len(drafts)} draft(s): {recorded} recorded,"
        f" {len(drafts) - recorded} in flight\n"
    )


# V: no count is given by a token that did not prove it sees drafts.
@given(org=REPOSITORIES, makes=st.booleans(), sees=st.booleans(), deletes=st.booleans())
def test_an_unproven_token_reads_nothing(
    *, org: list[Repository], makes: bool, sees: bool, deletes: bool
) -> None:
    """Refused before the org is listed, whichever part of the probe fails."""
    org = [repo for repo in org if repo.name != "canon"]
    forge = Forge(org, makes=makes, sees=sees, deletes=deletes)
    said = walked(forge)
    proven = makes and sees and deletes
    assert (f"orgs/{OWNER}/repos" in forge.read) == proven
    if proven:
        return
    assert (said.status, said.out) == (1, "")
    assert ("draft visibility is unproven" in said.err) == (not makes)
    assert ("this token cannot see draft releases" in said.err) == (makes and not sees)
    left = makes and not deletes
    assert (f"gh api -X DELETE repos/{PROBED}/releases/4242" in said.err) == left


# V: an org that cannot be listed is no audit, and no clean one.
@given(REPOSITORIES)
def test_an_org_that_cannot_be_listed_is_refused(org: list[Repository]) -> None:
    """Whatever it holds, no count is given."""
    said = walked(Forge([r for r in org if r.name != "canon"], lists=False))
    assert (said.status, said.out) == (1, "")
    assert "no population, no audit" in said.err


# V: each input that is not there is named, all of them in one run.
@given(*[st.sampled_from([None, "", PROBED])] * 2)
def test_each_missing_input_is_named(owner: str | None, repo: str | None) -> None:
    """A walk only where both are given."""
    forge = Forge([])
    said = walked(forge, owner, repo)
    assert ("GITHUB_REPOSITORY_OWNER: " in said.err) == (not owner)
    assert ("GITHUB_REPOSITORY: Actions sets it" in said.err) == (not repo)
    assert said.status == 1
    assert bool(forge.read) == bool(owner and repo)


# V: a tree that is not the canon's is skipped, whatever the org holds.
@given(REPOSITORIES)
def test_another_tree_is_skipped(org: list[Repository]) -> None:
    """In words, with nothing asked of the forge."""
    forge = Forge(org, canon=False)
    said = walked(forge)
    assert said.status == 0
    assert "not the canon" in said.out
    assert forge.read == []


# V: archived and forked repositories are out, whatever else is said.
@given(st.lists(st.dictionaries(st.sampled_from(["name", "archived", "fork"]), JSON)))
def test_the_population_is_read_or_refused(rows: list[dict[str, object]]) -> None:
    """The names in order, or the reader's refusal of one that has none."""
    covered = [
        row
        for row in rows
        if row.get("archived") is not True and row.get("fork") is not True
    ]
    names = [row.get("name") for row in covered]
    if all(isinstance(name, str) for name in names):
        assert audit_drafts.walked(rows, OWNER) == names
        return
    with pytest.raises(findings.RefusedError, match=f"^{OWNER} is not a string$"):
        audit_drafts.walked(rows, OWNER)


STAMP = st.one_of(
    st.datetimes().map(dt.datetime.isoformat),
    st.datetimes(timezones=st.just(dt.UTC)).map(dt.datetime.isoformat),
    st.dates().map(dt.date.isoformat),
    st.text(max_size=20),
)
ROW: st.SearchStrategy[object] = st.fixed_dictionaries(
    {},
    optional={
        "tag_name": st.just("v1.0.0") | JSON,
        "created_at": STAMP | JSON,
        "draft": st.booleans() | JSON,
        "body": st.just(RECORD) | JSON,
    },
)
FIRST_DAY: list[object] = [{"tag_name": "v1.0.0", "created_at": "0001-01-01"}]


# R: any listing is releases, or the belt's refusal.
@given(st.lists(ROW | JSON, max_size=3), st.data())
@example(FIRST_DAY, None)
def test_any_listing_is_read_or_refused(
    rows: list[object], data: st.DataObject | None
) -> None:
    """A time no clock can hold among them."""
    printed = prop_gh.paged(st.just(rows))
    answer = (
        data.draw(prop_gh.answers(printed))
        if data
        else answering.Answer(0, json.dumps([rows]).encode())
    )
    with answering.answering(lambda _: answer):
        try:
            read = audit_drafts.releases("org/repo")
        except findings.RefusedError as refused:
            said = str(refused)
        else:
            assert answer.status == 0
            assert all(isinstance(release.created, int) for release in read)
            return
    assert said
