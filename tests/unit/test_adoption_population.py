"""Table tests for the adoption obligations (#693, #1379).

These are the REGRESSION net, not the evidence. The evidence for #693
is the live walk recorded on the pull request: before it,
monumental-archive — a declared EXCLUSION — needed four written opt-out
rows; after it, it needs none.

The population itself is stele's (`stele derive population`,
stele#388), and the rows that drove roster shapes through this file —
tracks absent versus empty, null tracks, the roster's refusals, the
listing's default predicate, reconciliation by name — moved with it
and live in stele's own suite (#1379 names each). What stays here is
the canon's half: which house workflows a member owes, read off the
document stele prints, and the refusals of a document this reader
cannot derive from.

Every refusal is checked for the FIELD NAME in its message, not merely
for a nonzero exit: a refusal nobody can act on sends the reader to the
wrong file.
"""

import json
from typing import TYPE_CHECKING

import pytest

from belt import adoption_population as ap
from belt import findings
from belt.stele_findings import SCHEMA

if TYPE_CHECKING:
    from collections.abc import Sequence

EVERY = ["build", "source", "dependency"]
# The canon's own repository name, as main() is handed it from
# security/identity.toml. Members here are named for their role, so
# the canon's is `canon`.
CANON = "canon"
# The five subject stubs every member but the canon owes (#1858).
SUBJECTS = ["dependencies", "deep-tests", "records", "public-api", "own-audits"]
STUBS = {f"{s}.yml" for s in SUBJECTS}


def member(
    repo: str = "canon",
    *,
    tracks: list[str] | None = None,
    visibility: str = "public",
    tagged: bool = False,
) -> dict[str, object]:
    """Build one member in the shape `stele derive population` prints.

    Returns:
        The member object: tracks resolved, as stele prints them.

    """
    return {
        "repo": repo,
        "tracks": EVERY if tracks is None else tracks,
        "tracksDeclared": tracks is not None,
        "exclusion": tracks == [],
        "visibility": visibility,
        "releaseTags": tagged,
    }


def document(
    *members: object,
    schema: object = SCHEMA,
    undeclared: Sequence[object] = (),
    unlisted: Sequence[object] = (),
) -> dict[str, object]:
    """Wrap members in the population document.

    Returns:
        The document, reconciliation as given (empty by default).

    """
    return {
        "schema": schema,
        "owner": "example-org",
        "declared": True,
        "members": list(members),
        "reconciliation": {
            "undeclared": list(undeclared),
            "unlisted": list(unlisted),
            "unexercised": [],
        },
    }


# What a declared membership makes applicable, and what it does not.
def names(m: dict[str, object]) -> list[str]:
    """Return just the artifact names a member owes.

    Returns:
        The owed artifact names, in derivation order.

    """
    return [name for name, _ in ap.obligations(ap.Member.of(m, "m"), CANON)]


def unmet(m: dict[str, object], present: set[str]) -> list[str]:
    """Name each owed artifact no present workflow satisfies.

    audit:adoption's own test: an artifact is met when any one of
    its names is a file in the member's .github/workflows.

    Returns:
        The unmet artifact names, in derivation order.

    """
    owed = ap.obligations(ap.Member.of(m, "m"), CANON)
    return [name for name, names in owed if not present & set(names)]


def test_public_full_member_owes_everything() -> None:
    """A public, tagged member on every track owes the whole set."""
    expected = [
        "ci",
        *SUBJECTS,
        "scorecard",
        "dependency-review",
        "source-attest",
        "release",
        "publish",
    ]
    assert names(member("app", tagged=True)) == expected


def test_every_track_owes_source_attest_and_an_exclusion_does_not() -> None:
    """Resolved tracks decide it: every track holds source, [] does not."""
    assert "source-attest" in names(member())
    assert "source-attest" not in names(member(tracks=[]))


def test_private_drops_only_the_impossible() -> None:
    """Privacy removes what cannot run, and nothing else."""
    owed = names(member(visibility="private"))
    assert "ci" in owed
    assert "records" in owed
    assert "scorecard" not in owed
    assert "dependency-review" not in owed


def test_exclusion_still_owes_the_hygiene_that_asks_no_track_question() -> None:
    """An exclusion narrows EVIDENCE, and evidence only (stele#181)."""
    expected = ["ci", *SUBJECTS, "scorecard", "dependency-review"]
    assert names(member("app", tracks=[])) == expected


def test_the_private_exclusion_owes_the_gate_and_the_subjects() -> None:
    """monumental-archive's live shape: four opt-out rows before, none after."""
    expected = ["ci", *SUBJECTS]
    private = member("app", tracks=[], visibility="private")
    assert names(private) == expected


def test_source_only_member_owes_source_attest() -> None:
    """A member bearing SOURCE owes the source chain's evidence."""
    assert "source-attest" in names(member(tracks=["source"]))


def test_build_only_member_does_not_owe_source_attest() -> None:
    """A member off the SOURCE track owes no source evidence, and no row."""
    assert "source-attest" not in names(member(tracks=["build"]))


def test_tags_add_the_release_machinery_whatever_the_tracks() -> None:
    """A tag is an act, not a claim: a released repo owes it (#510)."""
    owed = names(member(tracks=[], visibility="private", tagged=True))
    assert "release" in owed
    assert "publish" in owed


def test_untagged_owes_neither() -> None:
    """A repository that never released owes no release machinery."""
    owed = names(member())
    assert "release" not in owed
    assert "publish" not in owed


def test_alternate_names_are_offered() -> None:
    """The canon's self-* variants and gate.yml satisfy the same obligations."""
    owed = dict(ap.obligations(ap.Member.of(member(tagged=True), "m"), CANON))
    assert "gate.yml" in owed["ci"]
    assert "self-release.yml" in owed["release"]
    assert "self-dependency-review.yml" in owed["dependency-review"]
    assert "self-dependencies.yml" in owed["dependencies"]
    assert "self-deep-tests.yml" in owed["deep-tests"]
    assert "self-records.yml" in owed["records"]


def test_the_retired_stub_alone_names_the_five() -> None:
    """A member still on the single audit stub owes all five (#1858)."""
    app = member("app", tracks=[], visibility="private")
    assert unmet(app, {"ci.yml", "audit.yml"}) == SUBJECTS


def test_the_five_stubs_pass() -> None:
    """A member carrying the five subject stubs owes nothing more."""
    app = member("app", tracks=[], visibility="private")
    assert unmet(app, {"ci.yml", *STUBS}) == []


def test_a_set_missing_records_names_it() -> None:
    """Four of the five: the one missing is named, and only it."""
    app = member("app", tracks=[], visibility="private")
    present = {"ci.yml", *STUBS} - {"records.yml"}
    expected = ["records"]
    assert unmet(app, present) == expected


def test_the_canon_passes_on_its_three_self_callers() -> None:
    """The canon's identity owes three subjects, met by self-* (#1858)."""
    canon = member(CANON, tracks=[], visibility="private")
    present = {
        "gate.yml",
        "self-dependencies.yml",
        "self-deep-tests.yml",
        "self-records.yml",
    }
    assert unmet(canon, present) == []
    assert "public-api" not in names(canon)
    assert "own-audits" not in names(canon)


# Documents this reader refuses, each with the message it must print.
REFUSALS: tuple[tuple[str, object, str], ...] = (
    ("not JSON", "{", "population document is not JSON"),
    ("not an object", [], "population document is not a JSON object"),
    (
        "another epoch",
        document(member(), schema=SCHEMA + 1),
        (
            f"population document schema is {SCHEMA + 1}, this reader reads"
            f" {SCHEMA} — move the reader with the stele pin"
        ),
    ),
    (
        "no schema",
        {"members": [member()]},
        f"population document schema is None, this reader reads {SCHEMA}",
    ),
    (
        "members not a list",
        {"schema": SCHEMA, "members": {}},
        "population document members is absent or not a list",
    ),
    (
        "no members",
        document(),
        (
            "population document has no members — a walk over nobody passes by"
            " covering nothing (#290 f7)"
        ),
    ),
    (
        "no reconciliation",
        {"schema": SCHEMA, "members": [member()]},
        (
            "population document reconciliation.undeclared is absent or not a"
            " list of strings"
        ),
    ),
    (
        "undeclared not strings",
        document(member(), undeclared=[1]),
        (
            "population document reconciliation.undeclared is absent or not a"
            " list of strings"
        ),
    ),
    (
        "unlisted absent",
        {**document(member()), "reconciliation": {"undeclared": []}},
        (
            "population document reconciliation.unlisted is absent or not a"
            " list of strings"
        ),
    ),
    ("member not an object", document("a"), "members[0] is not an object"),
    (
        "repo absent",
        document({k: v for k, v in member().items() if k != "repo"}),
        "members[0].repo is absent or not a non-empty string",
    ),
    (
        "repo empty",
        document({**member(), "repo": ""}),
        "members[0].repo is absent or not a non-empty string",
    ),
    (
        "repo not a string",
        document({**member(), "repo": 7}),
        "members[0].repo is absent or not a non-empty string",
    ),
    (
        "tracks not a list of strings",
        document(member(), {**member("b"), "tracks": [1]}),
        "members[1] (b).tracks is not a list of strings",
    ),
    (
        "visibility absent",
        document({k: v for k, v in member().items() if k != "visibility"}),
        (
            "members[0] (canon).visibility is absent — the forge listing was not"
            " read, so whether scorecard can run there is unknown"
        ),
    ),
    (
        "releaseTags absent",
        document({k: v for k, v in member().items() if k != "releaseTags"}),
        (
            "members[0] (canon).releaseTags is absent — the policy declares no"
            " tags section, so whether it has released is unknown"
        ),
    ),
)


@pytest.mark.parametrize(
    ("doc", "message"),
    [pytest.param(doc, message, id=name) for name, doc, message in REFUSALS],
)
def test_each_refusal_names_its_field(doc: object, message: str) -> None:
    """A refused document is the one refusal, naming the field it could not read."""
    text = doc if isinstance(doc, str) else json.dumps(doc)
    with pytest.raises(findings.RefusedError) as refused:
        ap.load(text.encode())
    assert str(refused.value).startswith(message), refused.value
    assert (refused.value.subject, refused.value.detail, refused.value.status) == (
        "",
        (),
        1,
    )


def test_the_document_reads_in_its_order() -> None:
    """Members keep the document's order; the reconciliation is read."""
    doc = document(
        member("signer", tracks=["source"]),
        member("canon", tagged=True),
        undeclared=["stray"],
        unlisted=["gone"],
    )
    read = ap.load(json.dumps(doc).encode())
    repos = ["signer", "canon"]
    assert [m.repo for m in read.members] == repos
    assert (read.undeclared, read.unlisted) == (["stray"], ["gone"])
    signer = ap.Member("signer", ("source",), "public", release_tags=False)
    assert read.members[0] == signer


@pytest.mark.parametrize(
    ("undeclared", "unlisted"),
    [
        pytest.param(["stray"], [], id="undeclared"),
        pytest.param([], ["gone"], id="unlisted"),
    ],
)
def test_a_disagreeing_roster_reads_with_no_members(
    undeclared: list[str], unlisted: list[str]
) -> None:
    """A disagreeing roster (exit 1): no members, the reconciliation says why."""
    doc = document(undeclared=undeclared, unlisted=unlisted)
    read = ap.load(json.dumps(doc).encode())
    none: list[ap.Member] = []
    assert (read.members, read.undeclared, read.unlisted) == (
        none,
        undeclared,
        unlisted,
    )
