"""Table tests for lint:installer-pinned and its helper (#1911).

Each row plants workflows and asserts the exit status and every line of
the message: each way a workflow holds (no mise-action step, as many
pins as steps, more pins than steps, a step only in a comment), each way
it falls short (no pin, fewer pins than steps, a pin only in a comment),
a file that is not UTF-8, a call with no workflows, and the help. Two
rows run the
task's own file: the skip when there are no
tracked workflows, and a shortfall end to end; the rest call the
helper's `main` in this process, in the planted tree.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import installer_pinned
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:installer-pinned"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


BELT = support.MISE
OK = ["lint:installer-pinned: ok"]
STEP = "      - uses: jdx/mise-action@0123456789abcdef0123456789abcdef01234567\n"
PIN = "        with:\n          version: 2026.11.3\n"


def same[T](got: T, want: T, msg: str = "") -> None:
    """Assert two values equal, `want` typed by `got` (mypy.ini: no Any)."""
    assert got == want, msg or None


def red(*short: str) -> list[str]:
    """Build the red message naming each short workflow with its counts.

    Returns:
        Its lines.

    """
    named = "".join(f" {s}" for s in short)
    return [
        f"lint:installer-pinned: mise-action without a mise version pin:{named}",
        "  the installer is a build input — an unpinned mise delivers",
        "  same-day releases straight into attested builds (v0.18.2 darwin leg)",
    ]


class Pinned:
    """Planted workflows; the installer pin's verdict on them."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, task_run: support.TaskRunner
    ) -> None:
        """Plant an empty workflows directory."""
        self.task_run = task_run
        self.make_env = env
        self.tree = tmp_path
        (self.tree / ".github" / "workflows").mkdir(parents=True)
        self.env = self.make_env(
            MISE_TASK_NAME=TASK,
            ORG_BELT_DIR=str(BELT),
            ORG_PYTHON=sys.executable,
        )

    def plant(self, name: str, text: str | bytes) -> str:
        """Write one workflow.

        Returns:
            Its path from the tree's top.

        """
        rel = f".github/workflows/{name}"
        path = self.tree / rel
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)
        return rel

    def enter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Stand in the planted tree as the task's main meets it."""
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)

    def task(self, *tracked: str) -> subprocess.CompletedProcess[str]:
        """Run the task body in the planted tree, git tracking some files.

        Returns:
            The finished process.

        """
        subprocess.run(["git", "init", "-q"], cwd=self.tree, env=self.env, check=True)
        if tracked:
            add = ["git", "add", "--", *tracked]
            subprocess.run(add, cwd=self.tree, env=self.env, check=True)
        as_mise = self.task_run(TASK)
        return subprocess.run(
            as_mise.argv,
            cwd=self.tree,
            env=self.env | as_mise.env,
            capture_output=True,
            text=True,
        )


@fixture
def pinned(tmp_path: Path, env: support.Env, task_run: support.TaskRunner) -> Pinned:
    """Give each row its own Pinned.

    Returns:
        The row's Pinned.

    """
    return Pinned(tmp_path, env=env, task_run=task_run)


def test_no_tracked_workflows_is_skipped_by_name(pinned: Pinned) -> None:
    """An untracked workflow only: the task says it skipped."""
    pinned.plant("loose.yml", STEP)
    done = pinned.task()
    same(done.returncode, 0, done.stderr)
    skipped = ["lint:installer-pinned: no workflows, skipped"]
    same(done.stdout.splitlines(), skipped)


def test_shortfall_is_red_through_the_task(pinned: Pinned) -> None:
    """The task body hands the helper the tracked workflows only."""
    good = pinned.plant("good.yml", STEP + PIN)
    bad = pinned.plant("bad.yaml", STEP)
    pinned.plant("loose.yml", STEP)
    done = pinned.task(good, bad)
    same(done.returncode, installer_pinned.EXIT_RED)
    same(done.stderr.splitlines(), red(f"{bad}(1 steps, 0 version pins)"))


def test_holding_workflows_are_ok(
    pinned: Pinned, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No step, a pin per step, spare pins, a step in a comment: ok."""
    rows = {
        "no step": "on: push\n",
        "pinned": STEP + PIN,
        "tabs, no final newline": "uses:\tjdx/mise-action@v3\nversion:\t2026.1.1",
        "spare pins": STEP + PIN + PIN,
        "step in a comment": "# uses: jdx/mise-action@v3\n",
        "step after a hash": "x: 1 # uses: jdx/mise-action@v3\n",
    }
    for text in rows.values():
        rel = pinned.plant("wf.yml", text)
        pinned.enter(monkeypatch)
        status = installer_pinned.main([rel])
        out, err = capfd.readouterr()
        same(status, 0, err)
        same(out.splitlines(), OK)
        same(err, "")


def test_shortfalls_are_red_with_counts(
    pinned: Pinned, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No pin, too few, a pin in prose or short: each named, in order."""
    bare = pinned.plant("bare.yml", STEP)
    few = pinned.plant("few.yml", STEP + PIN + STEP)
    prose = pinned.plant("prose.yml", STEP + "  # version: 2026.11.3\n")
    short = pinned.plant("short.yml", STEP + "version: 2026.1\n")
    clean = pinned.plant("clean.yml", STEP + PIN)
    pinned.enter(monkeypatch)
    status = installer_pinned.main([bare, clean, few, prose, short])
    out, err = capfd.readouterr()
    same(status, installer_pinned.EXIT_RED)
    want = red(
        f"{bare}(1 steps, 0 version pins)",
        f"{few}(2 steps, 1 version pins)",
        f"{prose}(1 steps, 0 version pins)",
        f"{short}(1 steps, 0 version pins)",
    )
    same(err.splitlines(), want)
    same(out, "")


def test_not_utf8_is_an_error(
    pinned: Pinned, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A workflow that is not UTF-8 is refused by name, exit 2."""
    rel = pinned.plant("bad.yml", b"on: \xff\n")
    pinned.enter(monkeypatch)
    status = installer_pinned.main([rel])
    _out, err = capfd.readouterr()
    same(status, installer_pinned.EXIT_ERROR)
    assert err.startswith(f"{TASK}: {rel}: cannot be read as UTF-8:"), err


def test_no_workflows_is_a_usage_error(
    pinned: Pinned, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No workflow named: argparse's exit 2 and its error."""
    pinned.enter(monkeypatch)
    with pytest.raises(SystemExit) as ended:
        installer_pinned.main([])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt installer-pinned "), err
    assert err.splitlines()[-1] == (
        "belt installer-pinned: error: the following arguments are required: WORKFLOW"
    )


def test_the_help_is_argparses(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` names the command, what it does and its arguments."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        installer_pinned.main(["--help"])
    same(ended.value.code, 0)
    same(
        capfd.readouterr(),
        (
            (
                "usage: belt installer-pinned [-h] WORKFLOW [WORKFLOW ...]\n\n"
                "Judge every workflow named\n\n"
                "positional arguments:\n"
                "  WORKFLOW\n\n"
                "options:\n"
                "  -h, --help  show this help message and exit\n"
            ),
            "",
        ),
    )
