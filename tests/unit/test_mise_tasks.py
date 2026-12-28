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
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, mise_tasks

if TYPE_CHECKING:
    from tests.support import standins

# A stand-in mise: it answers only the one query, and writes where it
# ran and what MISE_ENV_PROBE said beside it.
MISE = """\
import os, pathlib, sys
here = pathlib.Path(__file__).parent
if sys.argv[1:] != ["tasks", "ls", "--hidden", "--json"]:
    sys.exit(f"stand-in mise: no answer for {sys.argv[1:]}")
(here / "cwd").write_text(os.getcwd())
(here / "probe").write_text(os.environ.get("MISE_ENV_PROBE", ""))
config, trusted = map(os.environ.get, ("MISE_CONFIG_DIR", "MISE_TRUSTED_CONFIG_PATHS"))
(here / "config").write_text(f"{config} {trusted}")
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


@dataclass(frozen=True)
class Mise:
    """The stand-in mise, and the directory it is in."""

    bin_dir: Path

    def answers(self, listing: str, *, status: int = 0, said: str = "") -> None:
        """Have it print `listing`, say `said` on stderr and exit `status`."""
        (self.bin_dir / "listing").write_text(listing)
        (self.bin_dir / "status").write_text(str(status))
        (self.bin_dir / "said").write_text(said)


@pytest.fixture
def mise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Mise:
    """Plant the stand-in, first on PATH, answering no tasks.

    Returns:
        The stand-in.

    """
    bin_dir = tmp_path / "bin"
    store.plant(bin_dir / "mise", f"#!{sys.executable}\n{MISE}")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    planted = Mise(bin_dir)
    planted.answers("[]")
    return planted


IN_THE_GATE = {
    "MISE_CONFIG_DIR": "/temp/gate-config",
    "MISE_TRUSTED_CONFIG_PATHS": "/temp/gate-config",
    "MISE_IGNORED_CONFIG_PATHS": "/work/repo",
    "MISE_TASK_DISABLE_PATHS": "/work/repo",
    "MISE_CEILING_PATHS": "/work/repo",
    "MISE_AUTO_ENV": "true",
    "ORG_GATE_CHECKOUT": "/work/repo",
}


def test_the_gate_holds_a_mise_to_the_config_it_wrote() -> None:
    """Read from one directory, and nothing of the checkout's (#3550)."""
    held = mise_tasks.held(Path("/temp/gate-config"), Path("/work/repo"))
    assert held == IN_THE_GATE


def test_the_own_config_is_read_without_it() -> None:
    """The checkout is trusted, as in any other job, and the rest is kept."""
    env = {"PATH": "/bin", "MISE_LOCKED": "1", **IN_THE_GATE}
    assert mise_tasks.own(env) == {
        "PATH": "/bin",
        "MISE_LOCKED": "1",
        "MISE_TRUSTED_CONFIG_PATHS": "/work/repo",
    }


def test_outside_the_gate_the_environment_stands() -> None:
    """A clone's own MISE_CONFIG_DIR is the person's."""
    env = {"PATH": "/bin", "MISE_CONFIG_DIR": "/home/me/mise"}
    assert mise_tasks.own(env) == env


@pytest.mark.parametrize("handed", [True, False], ids=["handed", "its own"])
def test_the_tasks_asked_for_are_those_of_the_checkout(
    mise: Mise, monkeypatch: pytest.MonkeyPatch, *, handed: bool
) -> None:
    """In the gate, whichever environment the question is put in."""
    given = os.environ | IN_THE_GATE
    if not handed:
        for name, value in IN_THE_GATE.items():
            monkeypatch.setenv(name, value)
    mise_tasks.tasks(env=given if handed else None)
    assert (mise.bin_dir / "config").read_text() == "None /work/repo"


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
def test_a_mise_that_exits_1_raises(mise: Mise, said: str, want: str) -> None:
    """A failed query raises, naming the command: never an empty mapping."""
    mise.answers(listing(TEST), status=1, said=said)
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
def test_a_listing_that_is_not_tasks_raises(mise: Mise, listing: str, why: str) -> None:
    """A listing that does not decode to named tasks raises, with why."""
    mise.answers(listing)
    with pytest.raises(findings.RefusedError) as raised:
        mise_tasks.tasks()
    assert refusal(raised.value) == (
        f"'mise tasks ls --hidden --json' printed no task listing: {why}",
        (),
        "",
        1,
    )


def test_the_listing_decodes_to_the_tasks_by_name(mise: Mise) -> None:
    """Every task, hidden ones included, each mise's own object by name."""
    mise.answers(listing(TEST, HIDDEN))
    assert mise_tasks.tasks() == {"test": TEST, "coverage:adopt:start": HIDDEN}


@pytest.mark.usefixtures("mise")
def test_an_empty_listing_is_no_tasks() -> None:
    """Mise answering an empty array: a tree that defines no task."""
    assert mise_tasks.tasks() == {}


def test_the_query_runs_where_and_as_told(tmp_path: Path, mise: Mise) -> None:
    """`cwd` and `env` reach mise."""
    there = tmp_path / "tree"
    there.mkdir()
    env = {"PATH": str(mise.bin_dir), "MISE_ENV_PROBE": "given"}
    assert mise_tasks.tasks(cwd=there, env=env) == {}
    got = (mise.bin_dir / "cwd").read_text(), (mise.bin_dir / "probe").read_text()
    assert got == (str(there.resolve()), "given")


def test_no_mise_on_path_is_not_started(
    mise: Mise, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A PATH that holds no mise: the reader's own error, and nothing ran."""
    monkeypatch.setenv("PATH", str(mise.bin_dir / "none"))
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
    assert not (mise.bin_dir / "cwd").exists()
