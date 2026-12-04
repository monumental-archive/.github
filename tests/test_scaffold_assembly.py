"""Table tests for lint:scaffold-assembly (#777, #2189, #2191).

Each row plants a canon tree (the real scaffold/, LICENSE, the workflow
template and the belt's config, each a link to the canon's file) and a
stub `mise` first on PATH. The stub lists the tasks the row names, and
on `run` logs the task, what the assembled repository tracks and the
environment the task met, then fails a task the row names red after
saying a mise warning and twenty-five lines. Every branch has a row
asserting its message: the task file's skip, an unreadable stub, a
commit that fails, no fixer and no gate task named, a fixer red, a gate
red, and the green run with its report. Two rows run the task's own
file, its skip and a green run; the rest call the command's `main` in
this process. The assembled repository's own gate is the real task's
business in the canon's gate, not these rows'.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, scaffold_assembly, tracked
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

TASK = "lint:scaffold-assembly"
GIT = support.tool("git")
NEW = "docs/new-guide.md.stub"
FIXERS = ["fix:one", "fix:two"]
GATES = ["lint:one", "lint:two"]
# A stub mise: `tasks ls --hidden --json` answers STUB_TASKS (or exits
# STUB_LS_RC), and
# `run` logs one JSON line per task and fails a task STUB_RED names.
MISE = f"""\
import json, os, subprocess, sys
args = sys.argv[1:]
if args == ["tasks", "ls", "--hidden", "--json"]:
    print("stub mise: listing", file=sys.stderr)
    rc = int(os.environ.get("STUB_LS_RC", "0"))
    if rc:
        sys.exit(rc)
    print(json.dumps([{{"name": n}} for n in os.environ["STUB_TASKS"].split()]))
    sys.exit(0)
task = args[1]
listed = subprocess.run(
    [{GIT!r}, "ls-files"], capture_output=True, text=True, check=True
).stdout.split()
with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({{
        "task": task,
        "tracked": listed,
        "belt": os.environ.get("MISE_GLOBAL_CONFIG_FILE"),
        "trusted": os.environ.get("MISE_TRUSTED_CONFIG_PATHS"),
        "git_dir": os.environ.get("GIT_DIR"),
    }}) + "\\n")
if task in os.environ.get("STUB_RED", "").split():
    print("mise WARN a warning nobody asked for")
    for i in range(25):
        print(f"{{task}} said {{i}}")
    sys.exit(1)
"""
SKIPPED = f"{TASK}: no tracked scaffold/, not the canon, skipped"
# The canon's stubs, the row's new one, less the declined.
ASSEMBLED = (
    f"{TASK}: {len(support.tracked(support.CANON, 'scaffold/')) + 1 - 4} stub(s)"
    " assembled into a scratch repository"
)
DECLINED = [
    f"  not assembled: {s} — {w}" for s, w in scaffold_assembly.DECLINED.items()
]
GREEN = f"{TASK}: 2 fixer(s) then 2 gate task(s), all green"
CANON_FILES = ("scaffold/", "LICENSE", "workflow-templates/ci.yml", "mise/config.toml")


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def same[T](got: T, want: T, msg: str = "") -> None:
    """Assert two values equal, `want` typed by `got` (mypy.ini: no Any)."""
    assert got == want, msg or None


def spoke(task: str) -> list[str]:
    """Say what a red task's finding prints.

    Returns:
        The finding's lines: the last twenty its stub said, no warning.

    """
    return [f"{TASK}: {task} spoke:", *(f"    {task} said {i}" for i in range(5, 25))]


class Planted:
    """A planted canon tree, and a stub mise first on PATH."""

    def __init__(
        self, tmp_path: Path, plant: support.Plant, track: support.Track
    ) -> None:
        """Plant the canon's files and a new stub, tracked; list every task."""
        names = support.tracked(support.CANON, *CANON_FILES)
        stubs = {f"scaffold/{NEW}": "# A guide a new repository copies.\n"}
        self.tree = plant(tmp_path / "canon", names, stubs)
        track(self.tree)
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        mise = self.bin / "mise"
        mise.write_text(f"#!{sys.executable}\n{MISE}", encoding="utf-8")
        mise.chmod(0o755)
        self.log = tmp_path / "log"
        self.env = support.environment(
            MISE_TASK_NAME=TASK,
            ORG_FINDINGS="",
            ORG_PYTHON=sys.executable,
            STUB_LOG=str(self.log),
            STUB_TASKS=" ".join([*FIXERS, *GATES]),
        )
        self.env["PATH"] = f"{self.bin}:{self.env['PATH']}"

    def logged(self) -> list[dict[str, object]]:
        """Read the stub's run log.

        Returns:
            One record per task run, in order.

        """
        if not self.log.exists():
            return []
        lines = self.log.read_text(encoding="utf-8").splitlines()
        return [decoded.as_object(decoded.load_json(x), "a run") for x in lines]

    def ran(self) -> list[object]:
        """Name the tasks the stub ran.

        Returns:
            Each task's name, in order.

        """
        return [record["task"] for record in self.logged()]

    def enter(self, monkeypatch: pytest.MonkeyPatch, **more: str) -> None:
        """Stand in the planted tree as the command's main meets it."""
        for name, value in (self.env | more).items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)


@fixture
def planted(tmp_path: Path, plant: support.Plant, track: support.Track) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, plant, track)


def run(capfd: pytest.CaptureFixture[str], argv: list[str]) -> tuple[int, str, str]:
    """Call the command's main in this process.

    Returns:
        Its status, then what it printed to stdout and to stderr.

    """
    status = scaffold_assembly.main(argv)
    out, err = capfd.readouterr()
    return status, out, err


def test_the_task_assembles_a_new_stub_with_no_table_change(
    planted: Planted, task_run: support.TaskRunner
) -> None:
    """The task's file: a stub planted under scaffold/ lands, `.stub` stripped."""
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=planted.tree,
        env=planted.env | as_mise.env,
        capture_output=True,
        text=True,
        check=False,
    )
    same(done.returncode, 0, done.stdout + done.stderr)
    same(done.stdout.splitlines()[-1], GREEN)
    same(planted.ran(), [*FIXERS, *GATES])
    listed = planted.logged()[0]["tracked"]
    assert decoded.is_strings(listed)
    assert "docs/new-guide.md" in listed
    assert NEW not in listed
    assert {".github/CODEOWNERS", "mise-tasks/test", "biome.json"} <= set(listed)
    assert not {"REUSE.toml.stub", "REUSE.toml", "README.md"} & set(listed)


def test_the_green_run_reports_and_pins_the_belt(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """All green: the report, every task once, this commit's belt pinned."""
    planted.enter(monkeypatch)
    status, out, err = run(capfd, [])
    same(status, 0, err)
    report = [ASSEMBLED, *DECLINED, *scaffold_assembly.REPORT.splitlines(), GREEN]
    same(out.splitlines(), report)
    same(err, "", "mise's own words on a listing are not the run's")
    same(planted.ran(), [*FIXERS, *GATES])
    first = planted.logged()[0]
    same(first["belt"], str(planted.tree / "mise/config.toml"))
    trusted = first["trusted"]
    assert isinstance(trusted, str)
    assert not Path(trusted).exists(), "the scratch tree outlives the run"


def test_the_probe_files_are_tracked(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The probe's own files are committed with the stubs, nothing more."""
    planted.enter(monkeypatch)
    same(run(capfd, [])[0], 0)
    listed = planted.logged()[0]["tracked"]
    assert decoded.is_strings(listed)
    probe = {
        "LICENSE",
        "package.json",
        "stryker.config.json",
        ".coverage-floor",
        ".github/workflows/ci.yml",
        "src/ts/helper.ts",
        "src/ts/index.ts",
        "src/mts/helper.mts",
        "src/mts/index.mts",
    }
    assert probe <= set(listed)
    stubs = tracked.tracked("scaffold/", root=planted.tree)
    same(len(listed), len(probe) + len(stubs) - len(DECLINED))


def test_an_inherited_git_dir_is_scrubbed(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GIT_DIR naming the calling repository reaches no git and no task."""
    planted.enter(
        monkeypatch,
        GIT_DIR=str(planted.tree / ".git"),
        GIT_WORK_TREE=str(planted.tree),
    )
    same(run(capfd, [])[0], 0)
    same(planted.logged()[0]["git_dir"], None)
    listed = planted.logged()[0]["tracked"]
    assert decoded.is_strings(listed)
    assert "package.json" in listed
    # The planted canon was tracked, never committed: still no commit.
    head = subprocess.run(
        [GIT, "-C", str(planted.tree), "rev-parse", "-q", "--verify", "HEAD"],
        env=support.environment(),
        capture_output=True,
        check=False,
    )
    same(head.returncode, 1)


def test_the_task_skips_with_no_tracked_scaffold(
    tmp_path: Path, track: support.Track, task_run: support.TaskRunner
) -> None:
    """The task's file: no tracked scaffold/ is not the canon, a skip."""
    (tmp_path / "scaffold").mkdir()
    (tmp_path / "scaffold/untracked.md").write_text("x\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("x\n", encoding="utf-8")
    track(tmp_path)
    subprocess.run(
        [GIT, "-C", str(tmp_path), "rm", "-q", "--cached", "scaffold/untracked.md"],
        env=support.environment(),
        check=True,
    )
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=tmp_path,
        env=support.environment(ORG_PYTHON="false") | as_mise.env,
        capture_output=True,
        text=True,
        check=False,
    )
    same((done.returncode, done.stdout, done.stderr), (0, f"{SKIPPED}\n", ""))


def test_an_unreadable_stub_is_red(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tracked stub gone from disk: red by name, nothing run."""
    (planted.tree / "scaffold/deny.toml").unlink()
    planted.enter(monkeypatch)
    status, out, err = run(capfd, [])
    same((status, out), (scaffold_assembly.EXIT_RED, ""))
    same(
        err.splitlines(), [f"{TASK}: scaffold/deny.toml is tracked but unreadable here"]
    )
    same(planted.ran(), [])


def test_a_failed_commit_is_red(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A scratch repository git cannot commit: red, nothing run."""
    git = planted.bin / "git"
    git.write_text(
        f'#!/bin/sh\n[ "$1" = commit ] && exit 1\nexec {GIT} "$@"\n', encoding="utf-8"
    )
    git.chmod(0o755)
    planted.enter(monkeypatch)
    monkeypatch.setattr(tracked, "GIT", str(git))
    status, out, err = run(capfd, [])
    same((status, out), (scaffold_assembly.EXIT_RED, ""))
    same(err.splitlines(), [f"{TASK}: the scratch repository could not be committed"])
    same(planted.ran(), [])


def test_a_mise_that_cannot_list_is_red_by_its_words(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A mise that cannot list tasks is red in its words, not "no fixer"."""
    planted.enter(monkeypatch, STUB_LS_RC="3", STUB_TASKS=" ".join(FIXERS))
    status, out, err = run(capfd, [])
    same(status, scaffold_assembly.EXIT_RED)
    same(out.splitlines()[0], ASSEMBLED)
    same(
        err.splitlines()[-1],
        f"{TASK}: 'mise tasks ls --hidden --json' failed (exit 3): stub mise: listing",
    )
    same(planted.ran(), [])


def test_no_fixer_is_red(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No fix:* task to run: a run that checked nothing is red."""
    planted.enter(monkeypatch, STUB_TASKS=" ".join(GATES))
    status, out, err = run(capfd, [])
    same(status, scaffold_assembly.EXIT_RED)
    same(out.splitlines()[0], ASSEMBLED)
    same(
        err.splitlines()[-1],
        f"{TASK}: the belt named no fix:* tasks inside the assembled repo",
    )
    same(planted.ran(), [])


def test_no_gate_task_is_red(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fixers but no lint:* task: red after the fixers ran."""
    planted.enter(monkeypatch, STUB_TASKS=" ".join(FIXERS))
    status, _, err = run(capfd, [])
    same(status, scaffold_assembly.EXIT_RED)
    same(
        err.splitlines()[-1],
        f"{TASK}: the belt named no lint:* tasks inside the assembled repo",
    )
    same(planted.ran(), FIXERS)


def test_a_red_fixer_stops_before_the_gate(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fixer speaks: every fixer still runs, its last lines, no gate task."""
    planted.enter(monkeypatch, STUB_RED="fix:one")
    status, out, err = run(capfd, [])
    same(status, scaffold_assembly.EXIT_RED)
    assert GREEN not in out
    expected = [
        *spoke("fix:one"),
        f"{TASK}: a fixer failed on a repository built from scaffold/",
    ]
    same(err.splitlines(), expected)
    same(planted.ran(), FIXERS)


def test_a_red_gate_names_every_task_that_spoke(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two gate tasks speak: both are named, then the gate's red."""
    planted.enter(monkeypatch, STUB_RED=" ".join(GATES))
    status, out, err = run(capfd, [])
    same(status, scaffold_assembly.EXIT_RED)
    assert GREEN not in out
    expected = [
        *spoke("lint:one"),
        *spoke("lint:two"),
        f"{TASK}: a repository built from scaffold/ fails the org's gate",
        (
            "  the task above is what spoke — a red is a defect in scaffold/"
            " only if the task"
        ),
        "  is judging a stub; read what it said before changing anything",
    ]
    same(err.splitlines(), expected)
    same(planted.ran(), [*FIXERS, *GATES])


def test_an_argument_is_a_usage_error(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The command takes no argument: argparse's exit 2, nothing run."""
    planted.enter(monkeypatch)
    with pytest.raises(SystemExit) as ended:
        scaffold_assembly.main(["extra"])
    out, err = capfd.readouterr()
    same((ended.value.code, out), (2, ""))
    same(
        err.splitlines()[-1],
        "belt scaffold-assembly: error: unrecognized arguments: extra",
    )
    same(planted.ran(), [])
