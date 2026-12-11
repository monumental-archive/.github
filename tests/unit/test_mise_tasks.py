"""Table tests for belt/mise_tasks.py, the belt's one task query (#2360).

A row per branch: mise exiting non-zero is refused with its own words,
and with none; a listing that is not an array of named tasks is
refused (each a `findings.RefusedError`, ending 1, #2706); a
listing decodes to the tasks by name, hidden ones included; the query
runs where and with what it is told; and no mise on PATH. The stand-in
mise is first on PATH.
"""

import json
import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import findings, mise_tasks

if TYPE_CHECKING:
    from pathlib import Path

# A stand-in mise: it answers only the one query, and writes where it
# ran and what MISE_ENV_PROBE said beside it.
MISE = """\
import os, pathlib, sys
here = pathlib.Path(__file__).parent
if sys.argv[1:] != ["tasks", "ls", "--hidden", "--json"]:
    sys.exit(f"stand-in mise: no answer for {sys.argv[1:]}")
(here / "cwd").write_text(os.getcwd())
(here / "probe").write_text(os.environ.get("MISE_ENV_PROBE", ""))
sys.stderr.write((here / "said").read_text())
sys.stdout.write((here / "listing").read_text())
sys.exit(int((here / "status").read_text()))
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


def stub(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    listing: str,
    *,
    status: int = 0,
    said: str = "",
) -> None:
    """Plant the stand-in mise, first on PATH."""
    (tmp_path / "listing").write_text(listing)
    (tmp_path / "status").write_text(str(status))
    (tmp_path / "said").write_text(said)
    mise = tmp_path / "mise"
    mise.write_text(f"#!{sys.executable}\n{MISE}")
    mise.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")


def refusal(refused: findings.RefusedError) -> tuple[str, tuple[str, ...], str, int]:
    """Read what a refusal carries.

    Returns:
        Its words, its detail, its subject and its status.

    """
    return str(refused), refused.detail, refused.subject, refused.status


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
def test_a_mise_that_exits_1_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, said: str, want: str
) -> None:
    """A failed query raises, naming the command: never an empty mapping."""
    stub(tmp_path, monkeypatch, listing(TEST), status=1, said=said)
    with pytest.raises(findings.RefusedError) as raised:
        mise_tasks.tasks()
    assert refusal(raised.value) == (want, (), "", 1)


@pytest.mark.parametrize(
    ("listing", "why"),
    [
        pytest.param(
            "not json", "Expecting value: line 1 column 1 (char 0)", id="not-json"
        ),
        pytest.param(
            '{"name": "test"}',
            "mise tasks ls --hidden --json is not a list",
            id="object",
        ),
        pytest.param('["test"]', "a task is not an object", id="not-a-task"),
        pytest.param('[{"run": "x"}]', "a task's name is not a string", id="no-name"),
        pytest.param(
            '[{"name": 1}]', "a task's name is not a string", id="name-not-a-string"
        ),
    ],
)
def test_a_listing_that_is_not_tasks_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, listing: str, why: str
) -> None:
    """A listing that does not decode to named tasks raises, with why."""
    stub(tmp_path, monkeypatch, listing)
    with pytest.raises(findings.RefusedError) as raised:
        mise_tasks.tasks()
    assert refusal(raised.value) == (
        f"'mise tasks ls --hidden --json' printed no task listing: {why}",
        (),
        "",
        1,
    )


def test_the_listing_decodes_to_the_tasks_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every task, hidden ones included, each mise's own object by name."""
    stub(tmp_path, monkeypatch, listing(TEST, HIDDEN))
    assert mise_tasks.tasks() == {"test": TEST, "coverage:adopt:start": HIDDEN}


def test_an_empty_listing_is_no_tasks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mise answering an empty array: a tree that defines no task."""
    stub(tmp_path, monkeypatch, "[]")
    assert mise_tasks.tasks() == {}


def test_the_query_runs_where_and_as_told(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`cwd` and `env` reach mise."""
    there = tmp_path / "tree"
    there.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub(bin_dir, monkeypatch, "[]")
    env = {"PATH": str(bin_dir), "MISE_ENV_PROBE": "given"}
    assert mise_tasks.tasks(cwd=there, env=env) == {}
    got = (bin_dir / "cwd").read_text(), (bin_dir / "probe").read_text()
    assert got == (str(there.resolve()), "given")


def test_no_mise_on_path_is_not_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A PATH that holds no mise: the reader's own error, and nothing ran."""
    stub(tmp_path, monkeypatch, "[]")
    monkeypatch.setenv("PATH", str(tmp_path / "none"))
    with pytest.raises(findings.RefusedError) as missing:
        mise_tasks.tasks()
    assert refusal(missing.value) == (
        (
            "mise is not on PATH, so 'mise tasks ls --hidden --json' cannot say"
            " which tasks exist"
        ),
        (),
        "",
        1,
    )
    assert not (tmp_path / "cwd").exists()
