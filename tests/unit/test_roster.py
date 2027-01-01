"""Table tests for belt/roster.py, the population guard's comparison.

#680: the repository baseline and audit:org-pins each asserted the org's
size as a hand-written count beside the roster that already names every
member. Both now reconcile the token's listing against the roster BY
NAME through this one module, called in process, so a row here covers
both guards. Each row plants a git tree holding the roster and calls
`reconcile` in this process, ended as the launcher ends a command: a
roster that cannot be read is the one refusal (#2706), its finding
written by `launcher.ended`. The canon's own roster is
tests/repo/test_roster.py's.

Every row asserts the exact message, not only the exit status (a red
scored on status alone can pass for the wrong reason), and no message
may tell the reader to edit a number.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, roster, stele_findings

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from tests.support import shared as support

ROSTER = ["alpha", "beta", "gamma"]
PATH = stele_findings.POLICY
UNLISTED = (
    "probe: {}: in the org, not in the roster — add it to the roster"
    " or remove the repository\n"
)
UNSEEN = (
    "probe: {}: in the roster, not visible to this token — an unseen"
    " repository is unchecked, not clean\n"
)
NO_ROSTER = (
    "probe: no roster at slsa/policy.json — the population is named there, and\n"
    "  without it an unseen repository cannot be told from a clean one.\n"
)
UNREADABLE = (
    "probe: slsa/policy.json: no readable .population.repositories[].repo: {}\n"
)


def policy(names: Sequence[object]) -> str:
    """Write a policy whose population names `names`.

    Returns:
        Its JSON.

    """
    members: list[object] = [{"repo": n} for n in names]
    population: dict[str, object] = {"repositories": members}
    body: dict[str, object] = {"population": population}
    return json.dumps(body)


@pytest.fixture
def tree(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    """Stand each row in an empty git tree, findings named for `probe`.

    Returns:
        The tree.

    """
    as_task("probe")
    (tmp_path / PATH).parent.mkdir()
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def planted(tree: Path, track: support.Track, text: str = policy(ROSTER)) -> Path:
    """Track a roster in the row's tree.

    Returns:
        The tree.

    """
    (tree / PATH).write_text(text)
    track(tree)
    return tree


@pytest.fixture
def rostered(tree: Path, track: support.Track) -> Path:
    """Give a row a tree tracking the three-member roster.

    Returns:
        The tree.

    """
    return planted(tree, track)


def reconciled(
    listing: list[str], capfd: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    """Reconcile `listing` against the roster of the row's tree, ended as a command is.

    Returns:
        The status and what was printed on stderr.

    """
    status = launcher.ended(lambda: roster.reconcile(listing))
    out, err = capfd.readouterr()
    assert not out
    return status, err


@pytest.mark.usefixtures("rostered")
@pytest.mark.parametrize(
    ("listing", "status", "want"),
    [
        pytest.param(["gamma", "alpha", "beta"], 0, "", id="equal-any-order"),
        pytest.param(
            ["alpha", "", "  ", "beta", "gamma"], 0, "", id="blank-is-no-name"
        ),
        pytest.param(["alpha", "beta", "beta", "gamma"], 0, "", id="twice-is-once"),
        pytest.param(
            ["alpha", "beta", "gamma", "delta"],
            1,
            UNLISTED.format("delta"),
            id="extra-named",
        ),
        pytest.param(["alpha", "gamma"], 1, UNSEEN.format("beta"), id="missing-named"),
        pytest.param(
            ["alpha", "beta", "delta"],
            1,
            UNLISTED.format("delta") + UNSEEN.format("gamma"),
            id="offsetting-both-named",
        ),
        pytest.param(
            ["zeta", "alpha", "beta", "gamma", "delta"],
            1,
            UNLISTED.format("delta") + UNLISTED.format("zeta"),
            id="extras-sorted",
        ),
        pytest.param(
            [],
            1,
            "".join(UNSEEN.format(r) for r in ROSTER),
            id="blind-token-every-member-unseen",
        ),
    ],
)
def test_the_listing_is_reconciled_by_name(
    listing: list[str],
    status: int,
    want: str,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each difference is red by its name; equal sets pass silently."""
    assert reconciled(listing, capfd) == (status, want)


@pytest.mark.parametrize(
    ("text", "want"),
    [
        pytest.param(
            "not json",
            UNREADABLE.format("Expecting value: line 1 column 1 (char 0)"),
            id="not-json",
        ),
        pytest.param(
            "[]", UNREADABLE.format("the policy is not an object"), id="not-an-object"
        ),
        pytest.param(
            "{}", UNREADABLE.format("population is not an object"), id="no-population"
        ),
        pytest.param(
            '{"population": {}}',
            UNREADABLE.format("repositories is not a list"),
            id="no-repositories",
        ),
        pytest.param(
            policy([1]),
            UNREADABLE.format("repo is not a string"),
            id="repo-not-a-string",
        ),
        pytest.param(
            '{"population": {"repositories": [1]}}',
            UNREADABLE.format("a member is not an object"),
            id="member-not-object",
        ),
        pytest.param(
            policy([]),
            "probe: slsa/policy.json names no repositories — an empty roster\n"
            "  reconciles against nothing.\n",
            id="empty",
        ),
    ],
)
def test_an_unreadable_roster_refuses(
    text: str,
    want: str,
    tree: Path,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A roster that names no population refuses, never trusts the listing."""
    planted(tree, track, text)
    assert reconciled(["alpha"], capfd) == (roster.REFUSED, want)


@pytest.mark.usefixtures("tree")
def test_no_roster_refuses(capfd: pytest.CaptureFixture[str]) -> None:
    """A tree with no roster refuses by name."""
    assert reconciled(["alpha"], capfd) == (roster.REFUSED, NO_ROSTER)


def test_an_untracked_roster_is_no_roster(
    tree: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The roster is the file git tracks, not one lying in the tree (#2013)."""
    (tree / PATH).write_text(policy(ROSTER))
    assert reconciled(ROSTER, capfd) == (roster.REFUSED, NO_ROSTER)


def test_a_tracked_roster_gone_from_disk_is_unreadable(
    tree: Path, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked but deleted: the read fails, and the refusal says why."""
    planted(tree, track).joinpath(PATH).unlink()
    gone = f"[Errno 2] No such file or directory: '{tree / PATH}'"
    assert reconciled(ROSTER, capfd) == (roster.REFUSED, UNREADABLE.format(gone))


@pytest.mark.usefixtures("tree")
def test_an_unreadable_roster_is_the_one_refusal() -> None:
    """The refusal carries the roster's words, no subject, and REFUSED."""
    with pytest.raises(findings.RefusedError) as refused:
        roster.members()
    assert str(refused.value) == (
        "no roster at slsa/policy.json — the population is named there, and"
    )
    assert (refused.value.subject, refused.value.detail, refused.value.status) == (
        "",
        ("without it an unseen repository cannot be told from a clean one.",),
        roster.REFUSED,
    )


@pytest.mark.usefixtures("rostered")
def test_no_message_asks_for_a_number(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No red tells the reader to edit a count."""
    _, err = reconciled(["alpha", "delta"], capfd)
    for word in ("count", "number", "constant"):
        assert word not in err
