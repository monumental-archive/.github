"""lint:bestpractices on the canon's own stub (#1288, #2706).

The stub rule (#1288): `scaffold/.bestpractices.json` is the file a
new repository copies, and the site publishes what it proposes, so
every answer in it that is not `?` cites the org-level control that
makes it true, by a URL under the canon repository. These rows plant
the canon's real stub, read from its tracked tree, so the stub and the
lint cannot drift: each tracks a tree, calls the command's `main` in
this process, ended as the launcher ends it, and asserts the status
and the whole of stdout and stderr. The command's own rows are
tests/unit/test_bestpractices_lint.py's.
"""

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from belt import bestpractices_lint, decoded, launcher
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

TASK = "lint:bestpractices"
STUB_PATH = "scaffold/.bestpractices.json"
CANON_URL = "https://github.com/monumental-archive/.github/"


def stub() -> dict[str, object]:
    """Read and decode the stub afresh, so a row can change what it is handed.

    Returns:
        The stub's object.

    """
    return decoded.as_object(
        decoded.load_json((repo_support.CANON / STUB_PATH).read_bytes()), "the stub"
    )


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
    data = stub()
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
    data = stub()
    if data.get(f"{criterion}_status", "?") == "?":
        message = f"{criterion} is not a pre-set answer in the stub"
        raise ValueError(message)
    return decoded.as_str(
        data[f"{criterion}_justification"], f"{criterion}_justification"
    )


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


@dataclass(frozen=True)
class Tree:
    """A planted repository; the lint's verdict on its files."""

    root: Path
    track: support.Track
    capfd: pytest.CaptureFixture[str]
    monkeypatch: pytest.MonkeyPatch

    def plant(self, text: str, name: str = STUB_PATH) -> str:
        """Write one file.

        Returns:
            Its path from the tree's top.

        """
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        return name

    def judged(self) -> tuple[int, list[str], list[str]]:
        """Track the planted tree and call the lint there.

        Returns:
            Its status, then its stdout and stderr lines.

        """
        self.track(self.root)
        self.monkeypatch.chdir(self.root)
        status = launcher.ended(lambda: bestpractices_lint.main([]))
        out, err = self.capfd.readouterr()
        return status, out.splitlines(), err.splitlines()


@pytest.fixture
def tree(
    tmp_path: Path,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> Tree:
    """Give each row its own tree.

    Returns:
        The row's tree.

    """
    return Tree(root=tmp_path, track=track, capfd=capfd, monkeypatch=monkeypatch)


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
    tree.plant(planted(edit), name)
    assert tree.judged() == (0, clean(), [])


def test_a_null_status_owes_no_citation(tree: Tree) -> None:
    """A status the file holds as null answers nothing, like `?`."""
    data = stub()
    data |= {"dco_status": None, "dco_justification": None}
    tree.plant(json.dumps(data, indent=2) + "\n")
    assert tree.judged() == (0, clean(), [])


def test_every_file_is_counted(tree: Tree) -> None:
    """Two clean files are both counted in the one clean line."""
    text = (repo_support.CANON / STUB_PATH).read_text()
    tree.plant(text)
    tree.plant(text, ".bestpractices.json")
    assert tree.judged() == (0, clean(2), [])


# Each red row is red when planted, with the stated message.
@pytest.mark.parametrize(
    ("justify", "criteria"),
    [
        pytest.param(
            lambda kept: kept.split(" https://", maxsplit=1)[0], ["dco"], id="no URL"
        ),
        pytest.param(
            lambda kept: kept.replace(
                CANON_URL, "https://github.com/monumental-archive/stele/"
            ),
            ["dco"],
            id="a URL outside the canon",
        ),
        pytest.param(
            lambda kept: kept.replace(
                CANON_URL, "https://github.com/monumental-archive/.github-lab/"
            ),
            ["dco"],
            id="a sibling repository sharing the prefix",
        ),
        pytest.param(lambda _: None, ["dco"], id="no justification"),
    ],
)
def test_an_unsourced_answer_is_red(
    tree: Tree, justify: Callable[[str], str | None], criteria: list[str]
) -> None:
    """A pre-set answer that cites nothing under the canon is named.

    A row rewrites the stub's kept justification for dco.
    """
    tree.plant(planted({"dco_justification": justify(kept("dco"))}))
    assert tree.judged() == (1, [], unsourced(*criteria))


def test_a_null_justification_is_red(tree: Tree) -> None:
    """A justification the file holds as null cites nothing."""
    data = stub()
    data["dco_justification"] = None
    tree.plant(json.dumps(data, indent=2) + "\n")
    assert tree.judged() == (1, [], unsourced("dco"))


def test_a_mixed_case_criterion_is_read(tree: Tree) -> None:
    """require_2FA is a real key; a lowercase-only reader skips it."""
    tree.plant(planted({"require_2FA_justification": "Required org-wide."}))
    assert tree.judged() == (1, [], unsourced("require_2FA"))


def test_every_offender_is_named_in_file_order(tree: Tree) -> None:
    """Two unsourced answers are both listed, in the file's order."""
    tree.plant(
        planted({
            "osps_le_01_01_justification": "Signed off.",
            "dco_justification": "Signed off.",
        })
    )
    assert tree.judged() == (1, [], unsourced("osps_le_01_01", "dco"))


def test_a_file_not_one_key_per_line_is_read(tree: Tree) -> None:
    """The file is read as JSON, so its layout is its own."""
    tree.plant(json.dumps(stub()) + "\n")
    assert tree.judged() == (0, clean(), [])
