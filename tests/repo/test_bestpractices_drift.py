"""audit:bestpractices on the canon's own answers (#1536, #1681, #2706).

The answers planted are the canon's real `.bestpractices.json`, read
from its tracked tree, so a row exercises every key shape the file
carries, Baseline display names included, and the entry is the same
answers under the names the site serves them by. Each row calls the
command's `main` in this process through the unit rows' planted site
(tests/unit/test_bestpractices_drift.py), whose rows hold the rest.
"""

import json
from typing import TYPE_CHECKING

import pytest

from belt import decoded
from tests.repo import support as repo_support
from tests.support.bestpractices_drift import (
    LABEL,
    STEP,
    Site,
    audited,
    published,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins


@pytest.fixture(scope="module")
def answers() -> dict[str, object]:
    """Read the canon's own answers.

    Returns:
        `.bestpractices.json`, parsed.

    """
    return decoded.as_object(
        decoded.load_json((repo_support.CANON / ".bestpractices.json").read_bytes()),
        ".bestpractices.json",
    )


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding (#1934)."""
    as_task("audit:bestpractices")


pytestmark = pytest.mark.usefixtures("_task")


@pytest.fixture
def site(
    answers: dict[str, object],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    store: standins.Store,
) -> Site:
    """Give a row the canon's answers, planted, and a site serving them.

    Returns:
        The site.

    """
    return Site(tmp_path, monkeypatch, track, answers, store)


def test_a_matching_entry_passes(site: Site, capfd: pytest.CaptureFixture[str]) -> None:
    """The published entry says what the canon's file says, every key."""
    said = f"{LABEL}: the published entry matches .bestpractices.json\n"
    assert audited(capfd) == (0, said, "")
    assert len(site.asked()) == 1


@pytest.mark.parametrize(
    ("edit", "line"),
    [
        pytest.param(
            {"test_most_status": "Unmet"},
            'test_most: status "Unmet" on the site, "Met" in the file',
            id="the defect measured on 14058",
        ),
        pytest.param(
            {"osps_ac_01_01_status": "?"},
            'osps_ac_01_01: status "?" on the site, "Met" in the file',
            id="a Baseline status under its display name",
        ),
        pytest.param(
            {"regression_tests_added50_justification": "Not measured."},
            "regression_tests_added50: justification differs",
            id="the 16735 shape",
        ),
        pytest.param(
            {
                "dynamic_analysis_status": "Unmet",
                "dynamic_analysis_justification": "Not met.",
            },
            'dynamic_analysis: status "Unmet" on the site, "Met" in the file;'
            " justification differs",
            id="both fields of one criterion",
        ),
        pytest.param(
            {"test_most_status": None},
            'test_most: status absent on the site, "Met" in the file',
            id="a criterion the site lacks",
        ),
    ],
)
def test_a_drift_is_red_by_criterion(
    edit: dict[str, object], line: str, site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """One line per criterion, then the step the red asks for."""
    site.serve(json.dumps(published(site.answers, edit)) + "\n200")
    said = (
        f"{LABEL}: the published entry differs from .bestpractices.json:\n"
        f"  {line}\n{STEP}"
    )
    assert audited(capfd) == (1, "", said)


@pytest.mark.parametrize(
    ("edit", "key"),
    [
        pytest.param({"test_most_status": 3}, "test_most_status", id="plain"),
        pytest.param(
            {"osps_ac_01_01_justification": ["x"]},
            "OSPS-AC-01.01_justification",
            id="Baseline, under its display name",
        ),
    ],
)
def test_a_site_answer_that_is_not_a_string_is_refused(
    edit: dict[str, object], key: str, site: Site, capfd: pytest.CaptureFixture[str]
) -> None:
    """A number where a status belongs is no answer to compare (#1681)."""
    site.serve(json.dumps(published(site.answers, edit)) + "\n200")
    said = f"{LABEL}: the site's answer: {key} is not a string or null\n"
    assert audited(capfd) == (1, "", said)
