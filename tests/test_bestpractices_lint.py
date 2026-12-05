"""Table tests for lint:bestpractices (#379, #1288, #2191).

The lint's rules are belt/bestpractices_lint.py. Every row but two calls
its `main` in this process, in a planted tree, and asserts the exit
status and the whole of stdout and stderr: a planted row scored on exit
alone can pass for the wrong reason. There is one red row per message.
Two rows run the task's own file (#2189): the skip when no file is
tracked, and the canon's stub end to end.

The display-ID rule (#379): the badge app's input whitelist is the
criteria YAML keys, so an `OSPS-AC-01.01_status` key is dropped without
a word. The stub rule (#1288): `scaffold/.bestpractices.json` is the
file a new repository copies, and the site publishes what it proposes,
so every answer in it that is not `?` cites the org-level control that
makes it true, by a URL under the canon repository. The green rows
plant the canon's real stub, so the stub and the lint cannot drift.
"""

import json
import subprocess
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from belt import bestpractices_lint, decoded, identity
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:bestpractices"
STUB_PATH = "scaffold/.bestpractices.json"
STUB = (support.CANON / STUB_PATH).read_text(encoding="utf-8")
CANON_URL = "https://github.com/monumental-archive/.github/"


def clean(count: int = 1) -> list[str]:
    """Return the clean line.

    Returns:
        stdout's lines on a clean pass.

    """
    return [f"lint:bestpractices: {count} file(s) clean"]


def unsourced(*criteria: str) -> list[str]:
    """Return the red message for answers that cite no canon URL.

    Returns:
        The stderr the lint prints, line for line.

    """
    return [
        (
            f"lint:bestpractices: {STUB_PATH}: pre-set answers that cite no URL"
            f" under {CANON_URL}:"
        ),
        *(f"  {c}" for c in criteria),
        "  the stub answers only what an org-level control makes true of every",
        '  repository, and cites that control; answer the rest "?" (#1288)',
    ]


def planted(edit: dict[str, object]) -> str:
    """Return the canon's stub with keys set or removed (None), layout kept.

    Returns:
        The stub text, written the way the stub itself is written.

    Raises:
        ValueError: a key to change is not in the stub, so the row would
            plant nothing.

    """
    data = decoded.as_object(decoded.load_json(STUB), "the stub")
    missing = sorted(set(edit) - set(data))
    if missing:
        message = f"the stub carries no {missing!r}"
        raise ValueError(message)
    out: dict[str, object] = {}
    for key, value in data.items():
        new = edit.get(key, value)
        if new is not None:
            out[key] = new
    return json.dumps(out, indent=2, ensure_ascii=False) + "\n"


def kept(criterion: str) -> str:
    """Return a kept answer's justification, asserting it is kept.

    Returns:
        The justification text.

    Raises:
        ValueError: the criterion is `?` in the stub, so the row would
            plant a change to an answer that is not there.

    """
    data = decoded.as_object(decoded.load_json(STUB), "the stub")
    if data.get(f"{criterion}_status", "?") == "?":
        message = f"{criterion} is not a pre-set answer in the stub"
        raise ValueError(message)
    return decoded.as_str(
        data[f"{criterion}_justification"], f"{criterion}_justification"
    )


@fixture
def _task(as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch) -> None:
    """Run every row as the task does, recording no finding, in the canon."""
    as_task(TASK)
    monkeypatch.setenv("ORG_CANON_DIR", str(support.CANON))


pytestmark = pytest.mark.usefixtures("_task")


@dataclass(frozen=True)
class Tree:
    """A planted repository; the lint's verdict on its files."""

    root: Path
    run_task: Callable[[Path], subprocess.CompletedProcess[str]]
    capfd: pytest.CaptureFixture[str]
    monkeypatch: pytest.MonkeyPatch

    def plant(self, text: str, name: str = STUB_PATH) -> str:
        """Write one file.

        Returns:
            Its path from the tree's top.

        """
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return name

    def judged(self, *names: str) -> tuple[int, list[str], list[str]]:
        """Call the lint in the planted tree on the files named.

        Returns:
            Its status, then its stdout and stderr lines.

        """
        self.monkeypatch.chdir(self.root)
        status = bestpractices_lint.main(list(names))
        out, err = self.capfd.readouterr()
        return status, out.splitlines(), err.splitlines()

    def task(self) -> subprocess.CompletedProcess[str]:
        """Run the task's own file in the planted tree.

        Returns:
            The finished process.

        """
        return self.run_task(self.root)


@fixture
def run_task(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> Callable[[Path], subprocess.CompletedProcess[str]]:
    """Give a row the task's own file, run as mise runs it in a tree.

    Returns:
        The runner: it tracks the tree, then runs the task there.

    """
    environ = env(
        ORG_BELT_DIR=str(support.MISE),
        ORG_CANON_DIR=str(support.CANON),
        ORG_PYTHON=sys.executable,
    )

    def run(root: Path) -> subprocess.CompletedProcess[str]:
        track(root)
        as_mise = task_run(TASK)
        return subprocess.run(
            as_mise.argv,
            cwd=root,
            env=environ | as_mise.env,
            capture_output=True,
            text=True,
            check=False,
        )

    return run


@fixture
def tree(
    tmp_path: Path,
    run_task: Callable[[Path], subprocess.CompletedProcess[str]],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> Tree:
    """Give each row its own tree.

    Returns:
        The row's tree.

    """
    return Tree(root=tmp_path, run_task=run_task, capfd=capfd, monkeypatch=monkeypatch)


# The task's own file.
def test_no_file_tracked_is_skipped_by_name(tree: Tree) -> None:
    """No .bestpractices.json tracked: the task says it skipped."""
    tree.plant("{}\n", "README.md")
    done = tree.task()
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.splitlines() == [
        "lint:bestpractices: no .bestpractices.json, skipped"
    ]


def test_the_task_hands_every_tracked_file_to_the_lint(tree: Tree) -> None:
    """The root file, the stub and a .project.d file are each judged."""
    tree.plant(STUB)
    tree.plant(STUB, ".bestpractices.json")
    tree.plant(planted({"dco_justification": None}), ".project.d/bestpractices.json")
    done = tree.task()
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.splitlines() == clean(3)


# The shapes the lint passes.
@pytest.mark.parametrize(
    ("edit", "name"),
    [
        pytest.param({}, STUB_PATH, id="the canon's stub"),
        pytest.param(
            {"dco_status": "?", "dco_justification": None},
            STUB_PATH,
            id="a question mark owes no citation",
        ),
        pytest.param(
            {"dco_status": None, "dco_justification": None},
            STUB_PATH,
            id="a missing status owes no citation",
        ),
        pytest.param(
            {"dco_justification": "Signed off. No URL."},
            ".bestpractices.json",
            id="a copied file is not the stub",
        ),
    ],
)
def test_a_readable_file_passes(tree: Tree, edit: dict[str, object], name: str) -> None:
    """Each shape is clean, with the ok line and nothing on stderr."""
    path = tree.plant(planted(edit), name)
    assert tree.judged(path) == (0, clean(), [])


def test_a_null_status_owes_no_citation(tree: Tree) -> None:
    """A status the file holds as null answers nothing, like `?`."""
    data = decoded.as_object(decoded.load_json(STUB), "the stub")
    data |= {"dco_status": None, "dco_justification": None}
    path = tree.plant(json.dumps(data, indent=2) + "\n")
    assert tree.judged(path) == (0, clean(), [])


def test_every_file_is_counted(tree: Tree) -> None:
    """Two clean files are both counted in the one clean line."""
    first = tree.plant(STUB)
    second = tree.plant(STUB, ".bestpractices.json")
    assert tree.judged(first, second) == (0, clean(2), [])


def test_a_file_at_the_size_cap_passes(tree: Tree) -> None:
    """MAX_FILE_SIZE bytes exactly is not over the cap."""
    body = '{"x": ""}\n'
    padded = body.replace('""', '"' + "a" * (100_000 - len(body)) + '"')
    path = tree.plant(padded, ".bestpractices.json")
    assert tree.judged(path) == (0, clean(), [])


# Each red row is red when planted, with the stated message.
@pytest.mark.parametrize(
    ("justification", "criteria"),
    [
        pytest.param(
            kept("dco").split(" https://", maxsplit=1)[0], ["dco"], id="no URL"
        ),
        pytest.param(
            kept("dco").replace(
                CANON_URL, "https://github.com/monumental-archive/stele/"
            ),
            ["dco"],
            id="a URL outside the canon",
        ),
        pytest.param(
            kept("dco").replace(
                CANON_URL, "https://github.com/monumental-archive/.github-lab/"
            ),
            ["dco"],
            id="a sibling repository sharing the prefix",
        ),
        pytest.param(None, ["dco"], id="no justification"),
    ],
)
def test_an_unsourced_answer_is_red(
    tree: Tree, justification: str | None, criteria: list[str]
) -> None:
    """A pre-set answer that cites nothing under the canon is named."""
    path = tree.plant(planted({"dco_justification": justification}))
    assert tree.judged(path) == (1, [], unsourced(*criteria))


def test_a_null_justification_is_red(tree: Tree) -> None:
    """A justification the file holds as null cites nothing."""
    data = decoded.as_object(decoded.load_json(STUB), "the stub")
    data["dco_justification"] = None
    path = tree.plant(json.dumps(data, indent=2) + "\n")
    assert tree.judged(path) == (1, [], unsourced("dco"))


def test_a_mixed_case_criterion_is_read(tree: Tree) -> None:
    """require_2FA is a real key; a lowercase-only reader skips it."""
    path = tree.plant(planted({"require_2FA_justification": "Required org-wide."}))
    assert tree.judged(path) == (1, [], unsourced("require_2FA"))


def test_every_offender_is_named_in_file_order(tree: Tree) -> None:
    """Two unsourced answers are both listed, in the file's order."""
    path = tree.plant(
        planted({
            "osps_le_01_01_justification": "Signed off.",
            "dco_justification": "Signed off.",
        })
    )
    assert tree.judged(path) == (1, [], unsourced("osps_le_01_01", "dco"))


def test_a_file_not_one_key_per_line_is_read(tree: Tree) -> None:
    """The file is read as JSON, so its layout is its own."""
    path = tree.plant(json.dumps(decoded.load_json(STUB)) + "\n")
    assert tree.judged(path) == (0, clean(), [])


def test_display_id_keys_are_red(tree: Tree) -> None:
    """Every display-ID key is named once, quoted, sorted (#379)."""
    keyed: dict[str, str] = {
        "OSPS-QA-01.01_status": "Met",
        "OSPS-AC-01.01_status": "Met",
        "OSPS-AC-01.01_justification": "x",
        "osps_ac_02_01_status": "Met",
    }
    path = tree.plant(json.dumps(keyed), ".bestpractices.json")
    assert tree.judged(path) == (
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


def test_a_file_over_the_size_cap_is_red(tree: Tree) -> None:
    """One byte past MAX_FILE_SIZE: the app skips the whole file."""
    body = '{"x": ""}\n'
    padded = body.replace('""', '"' + "a" * (100_001 - len(body)) + '"')
    path = tree.plant(padded, ".bestpractices.json")
    assert tree.judged(path) == (
        1,
        [],
        [
            (
                "lint:bestpractices: .bestpractices.json: 100001 bytes exceeds"
                " MAX_FILE_SIZE (100000);"
            ),
            (
                "  the app checks the size before downloading and skips the file"
                " entirely"
            ),
        ],
    )


@pytest.mark.parametrize(
    ("text", "error"),
    [
        pytest.param(
            "{",
            " is not JSON: Expecting property name enclosed in double quotes:"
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
def test_an_unreadable_file_is_refused_by_name(
    tree: Tree, text: str, error: str
) -> None:
    """A file the app cannot read either is red, the problem named."""
    path = tree.plant(text, ".bestpractices.json")
    assert tree.judged(path) == (
        1,
        [],
        [f"lint:bestpractices: .bestpractices.json{error}"],
    )


def test_one_red_file_reds_the_run(tree: Tree) -> None:
    """A clean file beside a red one: exit 1 and no clean line."""
    good = tree.plant(STUB)
    bad = tree.plant("[]", ".bestpractices.json")
    status, out, err = tree.judged(good, bad)
    assert (status, out) == (1, [])
    assert err == ["lint:bestpractices: .bestpractices.json is not a JSON object"]


def test_no_identity_is_refused(tree: Tree) -> None:
    """With no canon to read the identity from, nothing is judged."""
    path = tree.plant(STUB)
    tree.monkeypatch.delenv("ORG_CANON_DIR")
    assert tree.judged(path) == (1, [], [f"lint:bestpractices: {identity.NO_BELT}"])


def test_no_file_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """A call naming no file is argparse's usage error."""
    with pytest.raises(SystemExit) as exited:
        bestpractices_lint.main([])
    assert exited.value.code == support.USAGE
    _out, err = capfd.readouterr()
    assert err.splitlines()[-1] == (
        "belt bestpractices-lint: error: the following arguments are required: FILE"
    )


def test_help_names_the_command_and_its_file(capfd: pytest.CaptureFixture[str]) -> None:
    """The module's first line describes it; FILE is a tracked file."""
    with pytest.raises(SystemExit) as exited:
        bestpractices_lint.main(["--help"])
    assert exited.value.code == 0
    out, _err = capfd.readouterr()
    said = " ".join(out.split())
    assert said.startswith("usage: belt bestpractices-lint [-h] FILE [FILE ...] ")
    assert " Hold each `.bestpractices.json` to what the badge app reads " in said
    assert " FILE a tracked file " in said


# The verdict on one file is False itself, by each rule (#1872).
@pytest.mark.parametrize(
    ("text", "name"),
    [
        pytest.param('{"OSPS-AC-01.01_status": "Met"}', ".bestpractices.json", id="ID"),
        pytest.param('{"x": "' + "a" * 100_000 + '"}', ".bestpractices.json", id="big"),
        pytest.param(planted({"dco_justification": None}), STUB_PATH, id="unsourced"),
    ],
)
def test_a_red_file_is_judged_false(tree: Tree, text: str, name: str) -> None:
    """Not merely falsy: the verdict is a bool."""
    path = tree.plant(text, name)
    tree.monkeypatch.chdir(tree.root)
    assert bestpractices_lint.judged(path, CANON_URL) is False


@pytest.mark.parametrize("canon_url", [CANON_URL, "X"])
def test_a_missing_justification_cites_no_url(canon_url: str) -> None:
    """No justification is no text at all, so it holds no URL, any URL."""
    answers: dict[str, str | None] = {"dco_status": "Met"}
    assert bestpractices_lint.unsourced(answers, canon_url) == ["dco"]
