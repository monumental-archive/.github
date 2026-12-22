"""Table tests for audit:security-config (#1213), on inputs a row writes.

The report, the record comparison, the readers of the records, the
roster and gh's answers, each on a value the row writes, and the
command's skip and refusals on a tree the row makes. Every red is a
refusal, those of one run raised together and written by the launcher
(#2706). The rows over the tree's own records and roster, and the
answers fetched from the live org, are
tests/repo/test_security_config.py's.
"""

import os
import sys
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import decoded, findings, identity, launcher, stele_findings
from belt import security_config as sc
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "audit:security-config"
# A roster with a name, for the rows whose record is the one refused.
NAMED = {"population": {"repositories": [{"repo": "x"}]}}
NAMES = sc.roster_names


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def test_a_report_ends_with_what_to_do(capfd: pytest.CaptureFixture[str]) -> None:
    """Passes on stdout; each red, each blind read, then the two instructions."""
    verdict = sc.Verdict()
    verdict.passed.append("a pass")
    verdict.red.append("a red")
    verdict.blind.append("a blind read")
    assert launcher.ended(lambda: sc.report(verdict)) == 1
    assert capfd.readouterr() == (
        f"{TASK}: a pass\n",
        (
            f"{TASK}: a red\n"
            f"{TASK}: a blind read\n"
            f"{TASK}: a blind read is not a pass. Grant the audit App"
            " organisation permission Administration: read (#1213).\n"
            f"{TASK}: reconcile security/*.json with the live settings, or put"
            " the live settings back (security/README.md)\n"
        ),
    )


@pytest.mark.parametrize(
    ("record", "live", "found"),
    [
        pytest.param(
            {"k": {"b": 1, "a": [1, 2]}},
            {"k": {"a": 0}},
            ['r.json states k={"a":[1,2],"b":1}; configuration 7 has {"a":0}'],
            id="a value, written compact with sorted keys",
        ),
        pytest.param(
            {"k": "on"},
            {},
            ['r.json states k="on"; configuration 7 has no k'],
            id="a stated field live lacks",
        ),
    ],
)
def test_a_disagreement_names_both_values(
    record: dict[str, object], live: dict[str, object], found: list[str]
) -> None:
    """Each value is written as the record writes it."""
    assert sc.compare_record(record, live, 7, "r.json") == found


REPOS = "population.repositories"
RECORDS_AND_ROSTER_ROWS: list[object] = [
    (
        lambda: sc.read_records([], {}, NAMED),
        "org-default.json is not an object",
    ),
    (
        lambda: sc.read_records({}, 1, NAMED),
        "org-private.json is not an object",
    ),
    pytest.param(
        lambda: sc.read_records({}, {}, {"population": {}}),
        f"{REPOS} is absent or empty",
        id="records whole, roster without names",
    ),
    (lambda: NAMES([]), "the roster is not an object"),
    pytest.param(
        lambda: NAMES({}),
        f"{REPOS} is absent or empty",
        id="population absent",
    ),
    (lambda: NAMES({"population": []}), "population is not an object"),
    pytest.param(
        lambda: NAMES({"population": {}}),
        f"{REPOS} is absent or empty",
        id="repositories absent",
    ),
    pytest.param(
        lambda: NAMES({"population": {"repositories": []}}),
        f"{REPOS} is absent or empty",
        id="repositories empty",
    ),
    (
        lambda: NAMES({"population": {"repositories": ["x"]}}),
        f"{REPOS}[0] is not an object",
    ),
    (
        lambda: NAMES({"population": {"repositories": [{"r": 1}]}}),
        f"{REPOS}[0].repo is not a string",
    ),
    (lambda: sc.pages("e", {}), "e: the pages is not a list"),
    (lambda: sc.pages("e", [[1], 2]), "e: a page is not a list"),
]


# An input of the wrong shape is refused by name.
@pytest.mark.parametrize(("call", "message"), RECORDS_AND_ROSTER_ROWS)
def test_records_and_roster(call: Callable[[], object], message: str) -> None:
    """Each input field the audit reads, wrongly shaped in turn."""
    with pytest.raises(decoded.UndecodableError) as cm:
        call()
    assert str(cm.value) == message


def test_every_wrongly_shaped_input_is_refused() -> None:
    """A wrong-shape record does not hide a roster without names (#2500)."""
    with pytest.raises(decoded.UndecodableError) as cm:
        sc.read_records([], {}, {"population": {}})
    assert str(cm.value) == (
        f"org-default.json is not an object; {REPOS} is absent or empty"
    )


def test_pages_flatten() -> None:
    """A paginated read's pages are one list, in order."""
    assert sc.pages("e", [[1], [], [2, 3]]) == [1, 2, 3]


class Gh(Protocol):
    """The `gh_answers` fixture: what the stub gh says, and its calls."""

    def __call__(self, stdout: str, stderr: str = "", status: int = 0) -> Path:
        """Make the stub print `stdout` and `stderr`, then exit `status`."""
        ...


@pytest.fixture
def gh_answers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Gh:
    """Stand a stub `gh` first on PATH, printing a row's answer.

    Returns:
        A function that sets what the stub says, returning the log of
        its arguments, one call per line.

    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "gh.log"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    def answer(stdout: str, stderr: str = "", status: int = 0) -> Path:
        stub = bin_dir / "gh"
        stub.write_text(
            f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{log}'\n"
            f"printf '%s' '{stdout}'\nprintf '%s' '{stderr}' >&2\nexit {status}\n"
        )
        stub.chmod(0o755)
        return log

    return answer


def test_gh_reads_strictly_and_names_the_endpoint(gh_answers: Gh) -> None:
    """A duplicate key in gh's output is refused with the endpoint."""
    gh_answers('{"a": 1, "a": 2}')
    with pytest.raises(decoded.UndecodableError) as cm:
        sc.gh_fetch("x/y", paginate=False)
    assert str(cm.value) == 'x/y: duplicate key "a"'


def test_gh_reads_a_paginated_endpoint_as_one_list(gh_answers: Gh) -> None:
    """Every page slurped, then flattened in order."""
    log = gh_answers("[[1], [2]]")
    assert sc.gh_fetch("x/y", paginate=True) == (200, [1, 2])
    assert log.read_text() == "api x/y --paginate --slurp\n"


def test_gh_reads_one_object_as_it_is(gh_answers: Gh) -> None:
    """An unpaginated read is the document itself, not pages."""
    log = gh_answers('{"a": 1}')
    assert sc.gh_fetch("x/y", paginate=False) == (200, {"a": 1})
    assert log.read_text() == "api x/y\n"


def test_gh_pages_that_are_not_a_list_name_the_endpoint(gh_answers: Gh) -> None:
    """A paginated answer that is no list of pages is refused by name."""
    gh_answers("{}")
    with pytest.raises(decoded.UndecodableError) as cm:
        sc.gh_fetch("x/y", paginate=True)
    assert str(cm.value) == "x/y: the pages is not a list"


@pytest.mark.parametrize(
    ("stdout", "stderr", "status", "want"),
    [
        pytest.param("", "", 0, (204, None), id="an empty body is no content"),
        pytest.param(
            " \n", "", 0, (204, None), id="a body of whitespace is no content"
        ),
        pytest.param(
            "",
            "gh: Not Found (HTTP 404)",
            1,
            (404, None),
            id="a failure carries gh's status",
        ),
        pytest.param(
            "", "error connecting to api.github.com", 1, (0, None), id="or none"
        ),
    ],
)
def test_gh_answers_without_a_body(
    gh_answers: Gh,
    stdout: str,
    stderr: str,
    status: int,
    want: tuple[int, object],
) -> None:
    """No body to read: the status alone, as gh reported it."""
    gh_answers(stdout, stderr, status)
    assert sc.gh_fetch("x/y", paginate=False) == want


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        sc.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt security-config [-h]",
        "",
        "Hold the org's security configuration records to what is live (#1213).",
    ]


def test_a_tree_with_no_identity_is_skipped(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Off the canon the command skips clean, and reads nothing."""
    (tmp_path / "README.md").write_text("x\n")
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    status = launcher.ended(lambda: sc.main([], sc.gh_fetch))
    assert (status, *capfd.readouterr()) == (
        0,
        f"{TASK}: no tracked security/identity.toml, not the canon, skipped\n",
        "",
    )


def test_each_red_and_blind_read_is_a_refusal_of_its_own() -> None:
    """The report raises one group: each red, each blind read, then what to do."""
    verdict = sc.Verdict()
    verdict.red.append("a red")
    verdict.blind.append("a blind read")
    with pytest.RaisesGroup(*(findings.RefusedError,) * 4) as caught:
        sc.report(verdict)
    said = [
        (str(e), e.status)
        for e in caught.value.exceptions
        if isinstance(e, findings.RefusedError)
    ]
    assert said == [
        ("a red", 1),
        ("a blind read", 1),
        (
            (
                "a blind read is not a pass. Grant the audit App organisation"
                " permission Administration: read (#1213)."
            ),
            1,
        ),
        (
            (
                "reconcile security/*.json with the live settings, or put the"
                " live settings back (security/README.md)"
            ),
            1,
        ),
    ]


def test_every_input_that_cannot_be_read_is_a_refusal_of_its_own(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No gh, no owner and three unread inputs: five refusals, in that order."""
    (tmp_path / "security").mkdir()
    (tmp_path / sc.IDENTITY).write_text("")
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    monkeypatch.setattr(identity, "ROOT", tmp_path)
    with pytest.RaisesGroup(*(findings.RefusedError,) * 5) as caught:
        sc.main([])
    assert [str(e) for e in caught.value.exceptions] == [
        "gh missing",
        (
            f"field 'owner' missing from {tmp_path / sc.IDENTITY} — declare it;"
            " a task never defaults an identity (#579)"
        ),
        *(
            f"cannot read an input: [Errno 2] No such file or directory: '{path}'"
            for path in (sc.RECORD, sc.PRIVATE_RECORD, stele_findings.POLICY)
        ),
    ]
