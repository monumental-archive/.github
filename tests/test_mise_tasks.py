"""Table tests for belt/mise_tasks.py, the belt's one task query (#2360).

A row per branch: mise exiting non-zero raises with its own words, and
with none; a listing that is not an array of named tasks raises; a
listing decodes to the tasks by name, hidden ones included; and the
query runs where and with what it is told.
"""

import json
import sys
from typing import TYPE_CHECKING

import pytest

from belt import mise_tasks

if TYPE_CHECKING:
    from pathlib import Path

# A stand-in mise: it answers only the one query, and writes where it
# ran and what MISE_ENV_PROBE said beside it.
MISE = """\
import os, pathlib, sys
here = pathlib.Path(__file__).parent
if sys.argv[1:] != ["tasks", "ls", "--hidden", "--json"]:
    sys.exit(f"stand-in mise: no answer for {sys.argv[1:]}")
(here / "cwd").write_text(os.getcwd(), encoding="utf-8")
(here / "probe").write_text(os.environ.get("MISE_ENV_PROBE", ""), encoding="utf-8")
sys.stderr.write((here / "said").read_text(encoding="utf-8"))
sys.stdout.write((here / "listing").read_text(encoding="utf-8"))
sys.exit(int((here / "status").read_text(encoding="utf-8")))
"""

TEST: dict[str, object] = {"name": "test", "run": ["pytest"], "hide": False}
HIDDEN: dict[str, object] = {"name": "coverage:adopt:start", "file": "x", "hide": True}


def listing(*tasks: dict[str, object]) -> str:
    """Render mise's listing of these tasks.

    Returns:
        The JSON text.

    """
    entries: list[dict[str, object]] = list(tasks)
    return json.dumps(entries)


def stub(tmp_path: Path, listing: str, *, status: int = 0, said: str = "") -> str:
    """Plant the stand-in mise.

    Returns:
        Its path.

    """
    (tmp_path / "listing").write_text(listing, encoding="utf-8")
    (tmp_path / "status").write_text(str(status), encoding="utf-8")
    (tmp_path / "said").write_text(said, encoding="utf-8")
    mise = tmp_path / "mise"
    mise.write_text(f"#!{sys.executable}\n{MISE}", encoding="utf-8")
    mise.chmod(0o755)
    return str(mise)


@pytest.mark.parametrize(
    ("said", "want"),
    [
        pytest.param(
            "mise ERROR could not load the config\n",
            "'mise tasks ls --hidden --json' failed (exit 1): mise ERROR could"
            " not load the config",
            id="its words",
        ),
        pytest.param(
            "", "'mise tasks ls --hidden --json' failed (exit 1)", id="no words"
        ),
    ],
)
def test_a_mise_that_exits_1_raises(tmp_path: Path, said: str, want: str) -> None:
    """A failed query raises, naming the command: never an empty mapping."""
    mise = stub(tmp_path, listing(TEST), status=1, said=said)
    with pytest.raises(mise_tasks.MiseUnanswerableError) as raised:
        mise_tasks.tasks(mise)
    assert str(raised.value) == want


@pytest.mark.parametrize(
    ("listing", "why"),
    [
        pytest.param("not json", "", id="not-json"),
        pytest.param('{"name": "test"}', "mise tasks ls --hidden --json", id="object"),
        pytest.param('["test"]', "a task is not an object", id="not-a-task"),
        pytest.param('[{"run": "x"}]', "a task's name", id="no-name"),
        pytest.param('[{"name": 1}]', "a task's name", id="name-not-a-string"),
    ],
)
def test_a_listing_that_is_not_tasks_raises(
    tmp_path: Path, listing: str, why: str
) -> None:
    """A listing that does not decode to named tasks raises, with why."""
    mise = stub(tmp_path, listing)
    with pytest.raises(mise_tasks.MiseUnanswerableError) as raised:
        mise_tasks.tasks(mise)
    said = str(raised.value)
    assert said.startswith("'mise tasks ls --hidden --json' printed no task listing: ")
    assert why in said, said


def test_the_listing_decodes_to_the_tasks_by_name(tmp_path: Path) -> None:
    """Every task, hidden ones included, each mise's own object by name."""
    mise = stub(tmp_path, listing(TEST, HIDDEN))
    assert mise_tasks.tasks(mise) == {"test": TEST, "coverage:adopt:start": HIDDEN}


def test_an_empty_listing_is_no_tasks(tmp_path: Path) -> None:
    """Mise answering an empty array: a tree that defines no task."""
    assert mise_tasks.tasks(stub(tmp_path, "[]")) == {}


def test_the_query_runs_where_and_as_told(tmp_path: Path) -> None:
    """`cwd` and `env` reach mise."""
    there = tmp_path / "tree"
    there.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    mise = stub(bin_dir, "[]")
    env = {"MISE_ENV_PROBE": "given"}
    assert mise_tasks.tasks(mise, cwd=there, env=env) == {}
    got = (bin_dir / "cwd").read_text("utf-8"), (bin_dir / "probe").read_text("utf-8")
    assert got == (str(there.resolve()), "given")
