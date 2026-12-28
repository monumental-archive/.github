"""Table tests for `belt pgrx-plan`, the fan-out's planner (#1148, #3463).

Each row plants a stub `mise` that answers the planner's two calls, what
the repository pins and the matrix over it, alone on PATH, then calls the
command's `main` in this process. mise's own answers, over a tree that
pins two versions, are tests/repo/test_pgrx_matrix.py's.

The plan's job runs under no mise task, so a finding names the command.
"""

import json
import sys
from typing import TYPE_CHECKING

import pytest

from belt import launcher, pgrx_plan
from belt.pgrx_postgres import PACKAGE
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

LISTED = ["-E", "pgrx", "ls", "--current", "--json", PACKAGE]
# A mise that answers each call the row planted, by its arguments, and
# exits 99 for one it did not.
MISE = """\
import json, os, sys
answers = json.loads(os.environ["STUB_ANSWERS"])
key = " ".join(sys.argv[1:])
if key not in answers:
    sys.exit(99)
text, status = answers[key]
sys.stdout.write(text)
sys.exit(status)
"""


class Planted:
    """A directory, and what mise says of it."""

    def __init__(
        self,
        tmp_path: Path,
        store: standins.Store,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Plant the stub, under no task."""
        mise = store.plant(tmp_path / "bin" / "mise", f"#!{sys.executable}\n{MISE}")
        monkeypatch.setenv("PATH", str(mise.parent))
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.delenv("MISE_TASK_NAME", raising=False)
        monkeypatch.setattr(sys, "argv", ["pgrx-plan"])
        self.monkeypatch = monkeypatch
        self.capfd = capfd

    def said(self, *answers: tuple[list[str], str, int]) -> tuple[int, str, str]:
        """Run the command over mise's answers.

        Returns:
            The status, stdout and stderr.

        """
        table = {" ".join(argv): (text, status) for argv, text, status in answers}
        self.monkeypatch.setenv("STUB_ANSWERS", json.dumps(table))
        status = launcher.ended(lambda: pgrx_plan.main([]))
        return status, *self.capfd.readouterr()


@pytest.fixture
def planted(
    tmp_path: Path,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, store, monkeypatch, capfd)


def test_the_plan_is_mises_matrix_over_the_pins(planted: Planted) -> None:
    """Every requested version is handed over, and mise's answer is the output."""
    pins = [{"requested_version": "19.0.0"}, {"requested_version": "17.12.0"}]
    asked = ["run", "--matrix", f"{PACKAGE}=19.0.0,17.12.0", "--matrix-json"]
    assert planted.said(
        (LISTED, json.dumps(pins), 0),
        ([*asked, "test:pgrx:major"], "the matrix\n", 0),
    ) == (0, "the matrix\n", "")


def test_no_pin_is_an_empty_plan(planted: Planted) -> None:
    """`[]`, and mise is asked for no matrix: it has none of nothing.

    A crate that declares majors is then red in the gate's test leg
    (tests/unit/test_pgrx_test.py's rows of a plan handed over).
    """
    assert planted.said((LISTED, "[]", 0)) == (0, "[]\n", "")


def test_a_mise_that_cannot_list_the_pins_is_red(planted: Planted) -> None:
    """Its failure is never read as a repository that pins none."""
    assert planted.said((LISTED, "", 3)) == (
        1,
        "",
        f"pgrx-plan: mise {' '.join(LISTED)} exited 3\n",
    )


def test_a_mise_that_refuses_the_matrix_is_red(planted: Planted) -> None:
    """No plan is printed for a matrix mise did not give."""
    status, out, err = planted.said((LISTED, '[{"requested_version": "18.7.0"}]', 0))
    assert (status, out) == (1, "")
    assert err == (
        f"pgrx-plan: mise run --matrix {PACKAGE}=18.7.0 --matrix-json"
        " test:pgrx:major exited 99\n"
    )


def test_an_argument_is_a_usage_error(planted: Planted) -> None:
    """The planner takes nothing: the pins are the working tree's."""
    with pytest.raises(SystemExit) as stopped:
        pgrx_plan.main(["canon"])
    out, err = planted.capfd.readouterr()
    assert (stopped.value.code, out) == (support.USAGE, "")
    assert "unrecognized arguments: canon" in err
