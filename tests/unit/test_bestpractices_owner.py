"""Table tests for the Best Practices ownership check (#1197).

The two fixtures are bestpractices.dev's own answers, fetched on
2026-11-15 from `https://www.bestpractices.dev/projects/<id>.json` and
reduced with jq to the fields `audit:badges` reads; no value in them was
typed by hand. 13998 is the entry monumental-archive-db wears, whose
`repo_url` names another owner; 14058 is the canon's own. A hand-written
fixture would only prove the check agrees with an idea of the issuer's
answer, which is how canon v1.24.0 burned.

The normalisation rows build on 14058's real URL, varying one thing at a
time, so each ignored difference and each kept one is planted alone.
"""

import json
from pathlib import Path

import pytest

from belt import bestpractices_owner as owner
from belt import decoded

TESTDATA = Path(__file__).resolve().parents[1] / "testdata"


def recorded(project: int) -> dict[str, object]:
    """Read one project's recorded entry.

    Returns:
        The entry, as the issuer served it.

    """
    source = (TESTDATA / f"bestpractices-{project}.json").read_bytes()
    return decoded.as_object(decoded.load_json(source), f"project {project}'s entry")


@pytest.fixture
def db() -> dict[str, object]:
    """Give a row 13998, the entry monumental-archive-db wears.

    Returns:
        The entry.

    """
    return recorded(13998)


@pytest.fixture
def canon() -> dict[str, object]:
    """Give a row 14058, the canon's own entry.

    Returns:
        The entry.

    """
    return recorded(14058)


DB_WEARER = "https://github.com/monumental-archive/monumental-archive-db"
CANON_WEARER = "https://github.com/monumental-archive/.github"


def entry(canon: dict[str, object], repo_url: str) -> dict[str, object]:
    """Return the canon's real entry with repo_url replaced.

    Returns:
        A copy of the fixture.

    """
    return {**canon, "repo_url": repo_url}


def judged(doc: object, wearer: str) -> str | None:
    """Judge one answer, as JSON bytes, as the leg hands it over.

    Returns:
        The verdict.

    """
    return owner.verdict(json.dumps(doc).encode(), wearer)


# The two entries as the issuer serves them.
def test_13998_is_not_monumental_archive_dbs(db: dict[str, object]) -> None:
    """The defect as measured: red, naming both URLs."""
    assert judged(db, DB_WEARER) == (
        "project 13998's repo_url is "
        "https://github.com/CarlAllenn/monumental-archive-db, not "
        "https://github.com/monumental-archive/monumental-archive-db, "
        "the repository wearing it"
    )


def test_14058_is_the_canons(canon: dict[str, object]) -> None:
    """The canon's own entry passes."""
    assert judged(canon, CANON_WEARER) is None


# Case, one trailing slash and one trailing .git; nothing else.
def test_case_is_ignored(canon: dict[str, object]) -> None:
    """GitHub owners are case-insensitive."""
    shouted = entry(canon, "https://github.com/Monumental-Archive/.GitHub")
    assert judged(shouted, CANON_WEARER) is None


def test_a_trailing_slash_is_ignored(canon: dict[str, object]) -> None:
    """A slash on either side."""
    assert judged(entry(canon, CANON_WEARER + "/"), CANON_WEARER) is None
    assert judged(canon, CANON_WEARER + "/") is None


def test_a_trailing_git_is_ignored(canon: dict[str, object]) -> None:
    """The clone URL form."""
    assert judged(entry(canon, CANON_WEARER + ".git"), CANON_WEARER) is None
    assert judged(entry(canon, CANON_WEARER + ".git/"), CANON_WEARER) is None


def test_an_old_owner_is_still_a_mismatch(canon: dict[str, object]) -> None:
    """A redirect from a renamed owner is not followed."""
    said = judged(entry(canon, "https://github.com/CarlAllenn/.github"), CANON_WEARER)
    assert said is not None
    assert "https://github.com/CarlAllenn/.github" in said
    assert CANON_WEARER in said


def test_another_host_is_a_mismatch(canon: dict[str, object]) -> None:
    """Only the three named differences fold."""
    elsewhere = entry(canon, "https://gitlab.com/monumental-archive/.github")
    assert judged(elsewhere, CANON_WEARER) is not None


def test_a_missing_repo_url_is_red(canon: dict[str, object]) -> None:
    """An entry naming no repository binds to none."""
    bare = {k: v for k, v in canon.items() if k != "repo_url"}
    assert judged(bare, CANON_WEARER) == (
        "project 14058 names no repo_url, so nothing binds it to "
        "https://github.com/monumental-archive/.github"
    )


def test_a_non_object_answer_is_red(canon: dict[str, object]) -> None:
    """A list is not a project."""
    assert judged([canon], CANON_WEARER) == (
        "the issuer's answer is not a project object"
    )


def test_an_answer_that_is_not_json_is_red() -> None:
    """An answer that does not decode is named, never a traceback."""
    said = owner.verdict(b"{", CANON_WEARER)
    assert said is not None
    assert said.startswith("the issuer's answer is not JSON: ")


# The entry as read, field by field (#1872).
def test_an_entry_with_no_id_is_project_question_mark() -> None:
    """The finding names `?` where the entry carries no id."""
    assert owner.Entry.of({"repo_url": CANON_WEARER}).project == "?"


def test_a_repo_url_that_is_not_a_string_is_none() -> None:
    """A number where the URL belongs binds the entry to nothing."""
    assert owner.Entry.of({"id": 14058, "repo_url": 14058}) == owner.Entry(
        project="14058", repo_url=None
    )
