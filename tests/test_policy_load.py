"""Table tests for lint:policy-load and belt/policy_load.py (#617, #2191).

Each row plants a git tree and a stub `stele` first on PATH that logs
its arguments, says a line on stderr and exits with the status the row
gives the document it is handed. The helper's rows call `main` in this
process and assert every line printed: both documents loading, one
refused, one unreadable, stele missing, an untracked document left
alone. The task's rows run its file: the skip with no document
tracked, and a load end to end.
"""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import policy_load
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:policy-load"
ASSERT = "slsa/assert-policy.json"
VERIFY = "slsa/verify-policy.json"
# The stub answers STUB_<document's stem> as its status, 0 when unset.
STUB = """\
import os, sys
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
print("stub stele: loading " + sys.argv[-1], file=sys.stderr)
stem = os.path.basename(sys.argv[-1]).split(".")[0].replace("-", "_").upper()
sys.exit(int(os.environ.get("STUB_" + stem, "0")))
"""
REFUSED = [
    f"{TASK}: {VERIFY} does not load against the pinned stele.",
    "  The refusal above is the engine's own. Bring the document to the",
    "  shape this pin implements; never restate its epoch here (#617).",
]


def same[T](got: T, want: T) -> None:
    """Assert two values equal, `want` typed by `got` (mypy.ini: no Any)."""
    assert got == want


class Planted:
    """A planted git tree, the stub stele on PATH, the row standing in it."""

    def __init__(self, tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Plant an empty repository and the stub, which loads everything."""
        self.tree = tree / "tree"
        self.bin = tree / "bin"
        self.tree.mkdir()
        self.bin.mkdir()
        stele = self.bin / "stele"
        stele.write_text(f"#!{sys.executable}\n{STUB}")
        stele.chmod(0o755)
        self.log = self.bin / "log"
        self.monkeypatch = monkeypatch
        self.env = support.environment(STUB_LOG=str(self.log))
        self.env["PATH"] = f"{self.bin}:{self.env.get('PATH', '')}"
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the planted tree."""
        subprocess.run(
            ["git", *args],
            cwd=self.tree,
            env=self.env,
            capture_output=True,
            check=True,
        )

    def plant(self, rel: str, *, track: bool = True) -> None:
        """Write one policy document, tracked unless asked otherwise."""
        path = self.tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}\n")
        if track:
            self.git("add", "--", rel)

    def answer(self, stem: str, status: int) -> None:
        """Make the stub exit with `status` on the document named `stem`."""
        self.env[f"STUB_{stem}"] = str(status)
        self.monkeypatch.setenv(f"STUB_{stem}", str(status))

    def logged(self) -> list[str]:
        """Read the stub's argument log.

        Returns:
            One line per call, its arguments space-joined.

        """
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()


@fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Planted:
    """Give each row its own tree, standing in it as the task.

    Returns:
        The planted tree.

    """
    out = Planted(tmp_path, monkeypatch)
    as_task(TASK)
    return out


LOADS = f"{TASK}: 2 policy document(s) load against the pinned stele"
LOADS_ONE = f"{TASK}: 1 policy document(s) load against the pinned stele"


def test_every_tracked_document_loads(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Both documents load: each is handed over by its own flag."""
    planted.plant(ASSERT)
    planted.plant(VERIFY)
    same(policy_load.main([]), 0)
    out, err = capfd.readouterr()
    same(out.splitlines(), [LOADS])
    same(
        err.splitlines(),
        [f"stub stele: loading {ASSERT}", f"stub stele: loading {VERIFY}"],
    )
    same(
        planted.logged(),
        [
            f"verify policy --assert-policy {ASSERT}",
            f"verify policy --verify-policy {VERIFY}",
        ],
    )


def test_a_refused_document_is_its_verdict(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Exit 1 is the document's: the other still loads, the task reds."""
    planted.plant(ASSERT)
    planted.plant(VERIFY)
    planted.answer("VERIFY_POLICY", 1)
    same(policy_load.main([]), 1)
    out, err = capfd.readouterr()
    same(out, "")
    same(err.splitlines()[2:], REFUSED)


@pytest.mark.parametrize("status", [2, 70])
def test_an_unreadable_document_is_the_tasks_input(
    planted: Planted, capfd: pytest.CaptureFixture[str], status: int
) -> None:
    """Any other exit is this task's own input, named with its status."""
    planted.plant(ASSERT)
    planted.answer("ASSERT_POLICY", status)
    same(policy_load.main([]), 1)
    out, err = capfd.readouterr()
    same(out, "")
    same(
        err.splitlines()[1:],
        [
            f"{TASK}: the load-check could not read {ASSERT} (exit {status}).",
            "  That is this task's own input, not the document's verdict.",
        ],
    )


def test_an_untracked_document_is_not_loaded(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A document on disk that git does not track reaches no verdict."""
    planted.plant(ASSERT, track=False)
    planted.plant(VERIFY)
    same(policy_load.main([]), 0)
    out, _ = capfd.readouterr()
    same(out.splitlines(), [LOADS_ONE])
    same(planted.logged(), [f"verify policy --verify-policy {VERIFY}"])


def test_stele_missing_is_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No stele on PATH reds by name, before anything is loaded."""
    planted.plant(VERIFY)
    planted.monkeypatch.setenv("PATH", support.git_only(planted.tree.parent / "bare"))
    same(policy_load.main([]), 1)
    out, err = capfd.readouterr()
    same(out, "")
    same(err.splitlines(), [f"{TASK}: stele missing from the belt"])


def test_an_argument_is_a_usage_error(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The command takes no argument: argparse refuses one with 2."""
    with pytest.raises(SystemExit) as stopped:
        policy_load.main(["slsa"])
    same(stopped.value.code, 2)
    same(planted.logged(), [])
    _, err = capfd.readouterr()
    assert "unrecognized arguments: slsa" in err


def test_the_help_says_what_the_command_loads(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--help: the usage, then what the command loads, and no load."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as stopped:
        policy_load.main(["--help"])
    same(stopped.value.code, 0)
    same(planted.logged(), [])
    out, err = capfd.readouterr()
    same(err, "")
    same(
        out.splitlines()[:3],
        [
            "usage: belt policy-load [-h]",
            "",
            "Load every committed policy document against the pinned stele",
        ],
    )


def run_task(
    planted: Planted, task_run: support.TaskRunner
) -> subprocess.CompletedProcess[str]:
    """Run the task's file in the planted tree.

    Returns:
        The finished process.

    """
    as_mise = task_run(TASK)
    return subprocess.run(
        as_mise.argv,
        cwd=planted.tree,
        env=planted.env
        | as_mise.env
        | {"ORG_CANON_DIR": str(support.CANON), "ORG_PYTHON": sys.executable},
        capture_output=True,
        text=True,
    )


def test_the_task_skips_with_no_document_tracked(
    planted: Planted, task_run: support.TaskRunner
) -> None:
    """No tracked policy document: a skip by name, stele never asked."""
    planted.plant(ASSERT, track=False)
    done = run_task(planted, task_run)
    same(done.returncode, 0)
    same(done.stdout.splitlines(), [f"{TASK}: no committed policy documents, skipped"])
    same(planted.logged(), [])


def test_the_task_loads_through_the_belt(
    planted: Planted, task_run: support.TaskRunner
) -> None:
    """One tracked document: the task's one belt start loads it."""
    planted.plant(ASSERT)
    done = run_task(planted, task_run)
    same(done.returncode, 0)
    same(done.stdout.splitlines(), [LOADS_ONE])
    same(planted.logged(), [f"verify policy --assert-policy {ASSERT}"])
