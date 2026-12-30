"""Unit rows for lint:bestpractices, belt/bestpractices_lint.py (#379, #2706).

Each row plants a tracked tree and the canon's identity, stands in the
tree, and calls the command's `main` in this process, ended as the
launcher ends it, asserting the status and the whole of stdout and
stderr. The skip and the files the lint is handed are the command's
own, as they were the task's (#2706). The rows that plant the canon's
real stub are tests/repo/test_bestpractices_lint.py's.

The display-ID rule (#379): the badge app's input whitelist is the
criteria YAML keys, so an `OSPS-AC-01.01_status` key is dropped without
a word. The size rule: the app skips a file over MAX_FILE_SIZE whole.
The stub rule (#1288): every answer the stub a new repository copies
pre-sets cites a URL under the canon repository.
"""

import json
from typing import TYPE_CHECKING

import pytest

from belt import bestpractices_lint, findings, identity, launcher
from tests.support import shared as support
from tests.support import trees
from tests.support.ended import ended

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:bestpractices"
STUB = "scaffold/.bestpractices.json"
CANON_URL = "https://github.com/monumental-archive/.github/"
CLEAN = '{"dco_status": "?"}\n'


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


@pytest.fixture
def tree(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Callable[[dict[str, str]], tuple[int, list[str], list[str]]]:
    """Give each row a tracked tree, and the canon's identity beside it.

    Returns:
        A function that writes and tracks the files, then runs the lint
        there: its status, then its stdout and stderr lines.

    """
    canon = tmp_path / "canon"
    (canon / "security").mkdir(parents=True)
    (canon / "security" / "identity.toml").write_text(
        'owner = "monumental-archive"\nrepo = ".github"\n'
    )
    monkeypatch.setattr(identity, "ROOT", canon)
    root = tmp_path / "tree"

    def judged(files: dict[str, str]) -> tuple[int, list[str], list[str]]:
        for name, text in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
        root.mkdir(exist_ok=True)
        track(root)
        monkeypatch.chdir(root)
        status = launcher.ended(lambda: bestpractices_lint.main([]))
        out, err = capfd.readouterr()
        return status, out.splitlines(), err.splitlines()

    return judged


# The task's own decisions, now the command's (#2706).
def test_no_file_tracked_is_skipped_by_name(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
) -> None:
    """No .bestpractices.json tracked: the task's skip line, 0 (fails before)."""
    assert tree({"README.md": "{}\n"}) == (
        0,
        ["lint:bestpractices: no .bestpractices.json, skipped"],
        [],
    )


def test_every_tracked_file_at_its_places_is_judged(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
) -> None:
    """The root file, one a directory down, and .project.d's (fails before)."""
    assert tree({
        ".bestpractices.json": CLEAN,
        "sub/.bestpractices.json": CLEAN,
        ".project.d/bestpractices.json": CLEAN,
    }) == (0, ["lint:bestpractices: 3 file(s) clean"], [])


@pytest.mark.parametrize(
    "name",
    [
        "vendor/.bestpractices.json",
        "bestpractices.json",
    ],
)
def test_a_file_elsewhere_is_not_the_apps(
    name: str, tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]]
) -> None:
    """Vendored, or not dot-named: not judged (fails before)."""
    assert tree({name: "[]", ".bestpractices.json": CLEAN}) == (
        0,
        ["lint:bestpractices: 1 file(s) clean"],
        [],
    )


def test_the_tree_judged_is_the_working_one(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A GIT_DIR naming another repository does not hide the tree's file."""
    other = tmp_path / "other"
    other.mkdir()
    track(other)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert tree({".bestpractices.json": CLEAN}) == (
        0,
        ["lint:bestpractices: 1 file(s) clean"],
        [],
    )


def test_an_untracked_file_is_not_judged(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
    tmp_path: Path,
) -> None:
    """A file on disk that git does not track is no file of the tree (#2013)."""
    assert tree({".bestpractices.json": CLEAN})[0] == 0
    (tmp_path / "tree" / "sub").mkdir()
    (tmp_path / "tree" / "sub" / ".bestpractices.json").write_text("[]")
    status = launcher.ended(lambda: bestpractices_lint.main([]))
    assert status == 0


def test_an_identity_that_cannot_be_read_is_refused(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
    tmp_path: Path,
) -> None:
    """No owner declared: the identity's refusal, in its words, red (#579)."""
    declared = tmp_path / "canon" / "security" / "identity.toml"
    declared.write_text('repo = ".github"\n')
    assert tree({".bestpractices.json": CLEAN}) == (
        1,
        [],
        [
            (
                f"lint:bestpractices: field 'owner' missing from {declared} — declare"
                " it; a task never defaults an identity (#579)"
            )
        ],
    )


# Each rule, red when planted, with the stated message.
def test_display_id_keys_are_red(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
) -> None:
    """Every display-ID key is named once, quoted, sorted (#379)."""
    keyed = {
        "OSPS-QA-01.01_status": "Met",
        "OSPS-AC-01.01_status": "Met",
        "OSPS-AC-01.01_justification": "x",
        "osps_ac_02_01_status": "Met",
    }
    assert tree({".bestpractices.json": json.dumps(keyed)}) == (
        1,
        [],
        [
            (
                "lint:bestpractices: .bestpractices.json: display-ID keys the badge"
                " app silently drops:"
            ),
            '  "OSPS-AC-01.01_justification"',
            '  "OSPS-AC-01.01_status"',
            '  "OSPS-QA-01.01_status"',
            "  use the criteria YAML key form instead: osps_ac_01_01_status",
        ],
    )


def test_a_file_at_the_size_cap_passes(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
) -> None:
    """MAX_FILE_SIZE bytes exactly is not over the cap."""
    body = '{"x": ""}\n'
    padded = body.replace('""', '"' + "a" * (100_000 - len(body)) + '"')
    assert tree({".bestpractices.json": padded}) == (
        0,
        ["lint:bestpractices: 1 file(s) clean"],
        [],
    )


def test_a_file_over_the_size_cap_is_red(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
) -> None:
    """One byte past MAX_FILE_SIZE: the app skips the whole file."""
    body = '{"x": ""}\n'
    padded = body.replace('""', '"' + "a" * (100_001 - len(body)) + '"')
    assert tree({".bestpractices.json": padded}) == (
        1,
        [],
        [
            (
                "lint:bestpractices: .bestpractices.json: 100001 bytes exceeds"
                " MAX_FILE_SIZE (100000);"
            ),
            "  the app checks the size before downloading and skips the file entirely",
        ],
    )


@pytest.mark.parametrize(
    ("text", "error"),
    [
        pytest.param(
            "{",
            ": Expecting property name enclosed in double quotes:"
            " line 1 column 2 (char 1)",
            id="not JSON",
        ),
        pytest.param("[]", " is not a JSON object", id="not an object"),
        pytest.param(
            '{"dco_status": 1}',
            ": dco_status is not a string or null",
            id="an answer not a string",
        ),
    ],
)
@pytest.mark.parametrize("name", [".bestpractices.json", STUB])
def test_an_unreadable_file_is_refused_by_name(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
    name: str,
    text: str,
    error: str,
) -> None:
    """A file the app cannot read either is red, the stub too, and only once."""
    assert tree({name: text}) == (1, [], [f"lint:bestpractices: {name}{error}"])


def test_one_red_file_reds_the_run(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
) -> None:
    """A clean file beside a red one: exit 1 and no clean line."""
    assert tree({"sub/.bestpractices.json": CLEAN, ".bestpractices.json": "[]"}) == (
        1,
        [],
        ["lint:bestpractices: .bestpractices.json is not a JSON object"],
    )


def test_every_rule_is_said_for_one_file(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
) -> None:
    """An unreadable answer, a display ID and the size, all in rule order."""
    keyed = {"OSPS-AC-01.01_status": 1, "x": "a" * 100_000}
    status, out, err = tree({".bestpractices.json": json.dumps(keyed)})
    assert (status, out) == (1, [])
    assert [line for line in err if not line.startswith("  ")] == [
        (
            "lint:bestpractices: .bestpractices.json: OSPS-AC-01.01_status is not a"
            " string or null"
        ),
        (
            "lint:bestpractices: .bestpractices.json: display-ID keys the badge"
            " app silently drops:"
        ),
        (
            "lint:bestpractices: .bestpractices.json: 100036 bytes exceeds"
            " MAX_FILE_SIZE (100000);"
        ),
    ]


def test_an_unsourced_answer_in_the_stub_is_red(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
) -> None:
    """A pre-set answer in the stub cites nothing under the canon (#1288)."""
    stub = {"dco_status": "Met", "dco_justification": "Signed off."}
    assert tree({STUB: json.dumps(stub)}) == (
        1,
        [],
        [
            (
                f"lint:bestpractices: {STUB}: pre-set answers that cite no URL"
                f" under {CANON_URL}:"
            ),
            "  dco",
            "  the stub answers only what an org-level control makes true of every",
            '  repository, and cites that control; answer the rest "?" (#1288)',
        ],
    )


def test_the_same_answer_outside_the_stub_is_clean(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
) -> None:
    """A copied file is not the stub: its answers owe no canon URL."""
    stub = {"dco_status": "Met", "dco_justification": "Signed off."}
    assert tree({".bestpractices.json": json.dumps(stub)}) == (
        0,
        ["lint:bestpractices: 1 file(s) clean"],
        [],
    )


# The judgement of one file, as refusals (#2706).
def test_the_red_files_are_raised_as_one_group(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
) -> None:
    """The group is named for the lint, and holds each refusal."""
    tree({".bestpractices.json": "[]"})
    with pytest.RaisesGroup(findings.RefusedError) as refused:
        bestpractices_lint.main([])
    assert refused.value.message == "lint:bestpractices is red"


def test_a_red_file_is_judged_one_refusal_per_rule(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
) -> None:
    """Each refusal names the file, its words and status 1 (fails before)."""
    tree({".bestpractices.json": '{"OSPS-AC-01.01_status": "Met"}'})
    refused = bestpractices_lint.judged(".bestpractices.json", CANON_URL)
    assert [(r.subject, str(r), r.detail, r.status, type(r)) for r in refused] == [
        (
            ".bestpractices.json",
            "display-ID keys the badge app silently drops:",
            (
                '"OSPS-AC-01.01_status"',
                "use the criteria YAML key form instead: osps_ac_01_01_status",
            ),
            1,
            findings.RefusedError,
        )
    ]


def test_a_clean_file_is_judged_no_refusal(
    tree: Callable[[dict[str, str]], tuple[int, list[str], list[str]]],
) -> None:
    """Nothing to say is an empty list."""
    tree({".bestpractices.json": CLEAN})
    assert bestpractices_lint.judged(".bestpractices.json", CANON_URL) == []


def test_every_pre_set_answer_is_judged_to_the_files_end() -> None:
    """`?`, null and a citing answer owe nothing, and none ends the walk."""
    answers: dict[str, str | None] = {
        "asked_status": "?",
        "empty_status": None,
        "cited_status": "Met",
        "cited_justification": f"Org-wide: {CANON_URL}blob/main/SECURITY.md",
        "bare_status": "Met",
        "bare_justification": None,
        "elsewhere_status": "Unmet",
        "elsewhere_justification": "https://example.com/",
    }
    assert bestpractices_lint.unsourced(answers, CANON_URL) == ["bare", "elsewhere"]


@pytest.mark.parametrize("canon_url", [CANON_URL, "X"])
def test_a_missing_justification_cites_no_url(canon_url: str) -> None:
    """No justification is no text at all, so it holds no URL, any URL."""
    answers: dict[str, str | None] = {"dco_status": "Met"}
    assert bestpractices_lint.unsourced(answers, canon_url) == ["dco"]


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command reads its own files: a file named is argparse's error."""
    with pytest.raises(SystemExit) as exited:
        bestpractices_lint.main([".bestpractices.json"])
    assert exited.value.code == support.USAGE
    _out, err = capfd.readouterr()
    assert err.splitlines()[-1] == (
        "belt bestpractices-lint: error: unrecognized arguments: .bestpractices.json"
    )


def test_a_tracked_file_that_is_gone_is_refused_by_name() -> None:
    """Deleted and not staged: never passed over, and the next is judged (#3704)."""
    with trees.standing({".bestpractices.json": None, "x/.bestpractices.json": "[]"}):
        said = ended("lint:bestpractices", lambda: bestpractices_lint.main([]))
    assert (said.status, said.out, said.err.splitlines()) == (
        1,
        "",
        [
            (
                "lint:bestpractices: .bestpractices.json: [Errno 2]"
                " No such file or directory: '.bestpractices.json'"
            ),
            "lint:bestpractices: x/.bestpractices.json is not a JSON object",
        ],
    )
