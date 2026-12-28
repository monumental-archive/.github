"""Table tests for `belt canon-audit` (#3559).

A row an audit: the arguments belt/canon_assert.py is given, recorded in
its place, and its status passed on. The rows that run the task files
against a stub stele are tests/repo/test_canon_assert.py's.
"""

from typing import TYPE_CHECKING

import pytest

from belt import canon_assert, canon_audit
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

ASSERTED = 3  # a status only canon-assert's stand-in gives
POLICY = "slsa/policy.json"
READS_POLICY = ["--needs", POLICY]
BY_POLICY = ["--policy", POLICY]


def recording(given: list[list[str]]) -> Callable[[list[str]], int]:
    """Stand in for canon-assert, recording what it is given.

    Returns:
        The stand-in, which answers ASSERTED.

    """

    def main(argv: list[str]) -> int:
        given.append(argv)
        return ASSERTED

    return main


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        pytest.param(
            "attestations",
            [*READS_POLICY, "evidence", "--", *BY_POLICY, "--depth", "full"],
            id="attestations",
        ),
        pytest.param(
            "blast-radius",
            [
                *READS_POLICY,
                "--needs",
                "security/vex",
                "blast-radius",
                "--",
                *BY_POLICY,
                "--vex",
                "security/vex",
            ],
            id="blast-radius",
        ),
        pytest.param(
            "caller-permissions",
            [
                *READS_POLICY,
                "--advice",
                "a consumer's grant is below what canon",
                "--advice",
                "HEAD's callee asks for — its next pin bump dies as",
                "--advice",
                "startup_failure. Fix the stub before or with the bump (#358).",
                "permissions",
                "--",
                *BY_POLICY,
                "--tree",
                ".",
            ],
            id="caller-permissions",
        ),
        pytest.param(
            "release-tags",
            [*READS_POLICY, "tags", "--", *BY_POLICY],
            id="release-tags",
        ),
        pytest.param(
            "source-vsa",
            [*READS_POLICY, "chains", "--", *BY_POLICY],
            id="source-vsa",
        ),
    ],
)
def test_an_audit_is_the_arguments_canon_assert_is_given(
    name: str, arguments: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """One call, the audit's own arguments, and canon-assert's status."""
    given: list[list[str]] = []
    monkeypatch.setattr(canon_assert, "main", recording(given))
    assert canon_audit.main([name]) == ASSERTED
    assert given == [arguments]


def test_a_name_that_is_no_audit_runs_nothing(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Exit 2, argparse's, under the command's name, every audit listed."""
    given: list[list[str]] = []
    monkeypatch.setattr(canon_assert, "main", recording(given))
    with pytest.raises(SystemExit) as ended:
        canon_audit.main(["evidence"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out, given) == (support.USAGE, "", [])
    assert err.startswith("usage: belt canon-audit "), err
    assert "invalid choice: 'evidence'" in err
