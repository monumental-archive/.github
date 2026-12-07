"""Table tests for lint:scaffold-assembly (#777, #2189, #2191).

Each row plants a canon tree (the real scaffold/, LICENSE, the workflow
template and the belt's config, each a link to the canon's file), a
stub `mise` first on PATH and a caller whose git signs every commit with
a gpg that fails. The stub lists the tasks the row names, and on `run`
logs the task, what the assembled repository tracks, its branch, who
committed it, the probe's files and the environment the task met, then
fails a task the row names red after saying twenty-five lines. Every
branch has a row asserting its message: the task file's skip, an
unreadable stub, a commit that fails, no fixer and no gate task named, a
fixer red, a gate red, and the green run with its report. Two rows run
the task's own file, its skip and a green run; the rest call the
command's `main` in this process. The assembled repository's own gate is the real task's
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
NEW = "docs/guides/new-guide.md.stub"
FIXERS = ["fix:one", "fix:two"]
GATES = ["lint:one", "lint:two"]
# A stub mise: `tasks ls --hidden --json` logs where it was asked and
# answers STUB_TASKS (or exits STUB_LS_RC); `run` logs one JSON line per
# task, the probe's files STUB_PROBE names read in, and fails a task
# STUB_RED names after saying twenty-five lines: a mise warning among
# the last twenty, one on stderr and one not UTF-8. Any other command
# is refused.
MISE = f"""\
import json, os, subprocess, sys
args = sys.argv[1:]
if args == ["tasks", "ls", "--hidden", "--json"]:
    print("stub mise: listing", file=sys.stderr)
    rc = int(os.environ.get("STUB_LS_RC", "0"))
    if rc:
        sys.exit(rc)
    with open(os.environ["STUB_LOG"] + ".ls", "a") as log:
        log.write(json.dumps({{
            "cwd": os.getcwd(),
            "belt": os.environ.get("MISE_GLOBAL_CONFIG_FILE"),
        }}) + "\\n")
    print(json.dumps([{{"name": n}} for n in os.environ["STUB_TASKS"].split()]))
    sys.exit(0)
if args[0] != "run":
    sys.exit(f"stub mise: no command {{args[0]}}")
task = args[1]
def git(*argv):
    return subprocess.run(
        [{GIT!r}, *argv], capture_output=True, text=True, check=True
    ).stdout
probe = {{}}
for name in os.environ.get("STUB_PROBE", "").split():
    with open(name) as file:
        probe[name] = file.read()
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps({{
        "task": task,
        "tracked": git("ls-files").split(),
        "branch": git("symbolic-ref", "--short", "HEAD").strip(),
        "author": git("log", "-1", "--format=%an <%ae>, %cn <%ce>").strip(),
        "node_modules": os.path.isdir("node_modules"),
        "probe": probe,
        "cwd": os.getcwd(),
        "belt": os.environ.get("MISE_GLOBAL_CONFIG_FILE"),
        "trusted": os.environ.get("MISE_TRUSTED_CONFIG_PATHS"),
        "git_dir": os.environ.get("GIT_DIR"),
    }}) + "\\n")
if task in os.environ.get("STUB_RED", "").split():
    for i in range(25):
        if i == 10:
            print("mise WARN a warning nobody asked for", flush=True)
        if i == 23:
            print(f"{{task}} said {{i}}", file=sys.stderr, flush=True)
        elif i == 24:
            sys.stdout.buffer.write(f"{{task}} said {{i}} ".encode() + b"\\xff\\n")
        else:
            print(f"{{task}} said {{i}}", flush=True)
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
        The finding's lines: the last twenty its stub said, no warning,
        the byte that is not UTF-8 replaced.

    """
    return [
        f"{TASK}: {task} spoke:",
        *(f"    {task} said {i}" for i in range(5, 24)),
        f"    {task} said 24 \ufffd",
    ]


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
        mise.write_text(f"#!{sys.executable}\n{MISE}")
        mise.chmod(0o755)
        self.log = tmp_path / "log"
        # A caller whose git signs every commit with a gpg that fails:
        # the scratch commit is the probe's, never signed.
        signing = tmp_path / "gitconfig"
        signing.write_text("[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = false\n")
        self.env = support.environment(
            GIT_CONFIG_GLOBAL=str(signing),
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
        lines = self.log.read_bytes().splitlines()
        return [decoded.as_object(decoded.load_json(x), "a run") for x in lines]

    def listed(self) -> list[dict[str, object]]:
        """Read where the stub was asked for the task list.

        Returns:
            One record per listing, in order.

        """
        lines = Path(f"{self.log}.ls").read_text().splitlines()
        return [
            decoded.as_object(decoded.load_json(x.encode()), "a listing") for x in lines
        ]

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


def test_the_task_runs_the_command(
    planted: Planted, task_run: support.TaskRunner
) -> None:
    """The task's file runs the command: green, every task once."""
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=planted.tree,
        env=planted.env | as_mise.env,
        capture_output=True,
        text=True,
    )
    same(done.returncode, 0, done.stdout + done.stderr)
    same(done.stdout.splitlines()[-1], GREEN)
    same(planted.ran(), [*FIXERS, *GATES])


def test_each_stub_lands_at_its_path(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A new stub lands two directories down, `.stub` stripped; none declined."""
    planted.enter(monkeypatch)
    same(run(capfd, [])[0], 0)
    listed = planted.logged()[0]["tracked"]
    assert decoded.is_strings(listed)
    assert "docs/guides/new-guide.md" in listed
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
    belt = str(planted.tree / "mise/config.toml")
    first = planted.logged()[0]
    same(first["belt"], belt)
    trusted = first["trusted"]
    cwd = first["cwd"]
    assert isinstance(trusted, str)
    assert isinstance(cwd, str)
    same(Path(trusted).resolve(), Path(cwd))
    assert not Path(trusted).exists(), "the scratch tree outlives the run"
    same(planted.listed(), [{"cwd": cwd, "belt": belt}])
    same(first["branch"], "main")
    probe = f"{scaffold_assembly.NAME} <{scaffold_assembly.EMAIL}>"
    same(first["author"], f"{probe}, {probe}")
    assert first["node_modules"] is True


def test_the_probe_files_are_tracked(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The probe's own files are committed with the stubs, nothing more."""
    probe = {
        "LICENSE": (planted.tree / "LICENSE").read_text(),
        "package.json": scaffold_assembly.PACKAGE_JSON,
        "stryker.config.json": "{}\n",
        ".coverage-floor": "90\n",
        ".github/workflows/ci.yml": (
            planted.tree / "workflow-templates/ci.yml"
        ).read_text(),
        "src/ts/helper.ts": scaffold_assembly.HELPER,
        "src/ts/index.ts": scaffold_assembly.INDEX,
        "src/mts/helper.mts": scaffold_assembly.HELPER,
        "src/mts/index.mts": scaffold_assembly.INDEX,
    }
    planted.enter(monkeypatch, STUB_PROBE=" ".join(probe))
    same(run(capfd, [])[0], 0)
    first = planted.logged()[0]
    listed = first["tracked"]
    assert decoded.is_strings(listed)
    assert set(probe) <= set(listed)
    stubs = tracked.tracked("scaffold/", root=planted.tree)
    same(len(listed), len(probe) + len(stubs) - len(DECLINED))
    same(first["probe"], dict[str, object](probe))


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
        ["git", "-C", str(planted.tree), "rev-parse", "-q", "--verify", "HEAD"],
        env=support.environment(),
        capture_output=True,
    )
    same(head.returncode, 1)


def test_the_task_skips_with_no_tracked_scaffold(
    tmp_path: Path, track: support.Track, task_run: support.TaskRunner
) -> None:
    """The task's file: no tracked scaffold/ is not the canon, a skip."""
    (tmp_path / "scaffold").mkdir()
    (tmp_path / "scaffold/untracked.md").write_text("x\n")
    (tmp_path / "README.md").write_text("x\n")
    track(tmp_path)
    subprocess.run(
        ["git", "-C", str(tmp_path), "rm", "-q", "--cached", "scaffold/untracked.md"],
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
    git.write_text(f'#!/bin/sh\n[ "$1" = commit ] && exit 1\nexec {GIT} "$@"\n')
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


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage line, then what the command does."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        scaffold_assembly.main(["--help"])
    out, err = capfd.readouterr()
    same((ended.value.code, err), (0, ""))
    same(
        out.splitlines()[:3],
        [
            "usage: belt scaffold-assembly [-h]",
            "",
            "A repository built from scaffold/ survives the org's own gate",
        ],
    )


def test_the_report_is_flushed_before_the_tasks_run(
    flushed: Callable[[], support.Flushed],
) -> None:
    """Every line of the report is out before an inner task starts."""
    out = flushed()
    scaffold_assembly.report(3)
    assert out.getvalue().startswith(
        f"{TASK}: 3 stub(s) assembled into a scratch repository\n"
    )
    same(out.at[-1], out.getvalue())
