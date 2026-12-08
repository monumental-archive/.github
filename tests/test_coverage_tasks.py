"""Table tests for the coverage tasks' Python leg (#1331).

The canon is a Python codebase, and the coverage machinery could not
measure it: every `coverage:*` task skipped unless `Cargo.toml` or
`go.mod` existed. The Python leg runs the repository's own `test` task
under coverage.py and prints `python <percent>` and `python-branches
<percent>`, and each leg is held to a floor of its own (#2143).

The tasks under test are their own files (#2189), run by bash in a
planted git tree, not copies of them, and they call the real
`belt coverage-measure`. Only the measuring tools are stubs
(`coverage`, `go`, and `mise`'s read of the test task), each
answering with a planted number, so a row states the measurement and
asserts what the gate does with it. A child of a task runs the
tracked belt, whose pytest environment a row cannot plant (#2638), so
a row that measures Python with planted figures runs the body's
commands past its guard in this process (`measure_task`); a child row
holds what only a process shows, the guard, its skips and statuses.

Each row asserts the message, not just the exit status: a planted row
scored on exit alone can pass for the wrong reason.
"""

import io
import json
import os
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple, TypedDict, Unpack

import pytest

from belt import (
    coverage_adopt,
    coverage_floor,
    coverage_measure,
    decoded,
    launcher,
    pytest_env,
    workflow_yaml,
)
from tests import support

CANON = support.CANON
BELT = CANON / "mise"

CONFIG = decoded.load_toml((BELT / "config.toml").read_bytes())


class Measured(NamedTuple):
    """One in-process measurement: its status and what it printed."""

    returncode: int
    stdout: str
    stderr: str


def in_tree(
    tree: Path, environ: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stand in a planted tree with exactly `environ`, as a child would.

    The tree is the working directory; both are put back after the row.
    """
    for name in list(os.environ):
        if name not in environ:
            monkeypatch.delenv(name)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(tree)


def measure_in(
    tree: Path,
    environ: dict[str, str],
    argv: list[str],
    *,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Measured:
    """Call `belt coverage-measure` in this process, in a planted tree.

    As `in_tree` sets it. Its tools' output reaches the descriptors, so
    capfd reads it with the command's own.

    Returns:
        The status and the two streams.

    """
    in_tree(tree, environ, monkeypatch)
    capfd.readouterr()
    status = launcher.ended(lambda: coverage_measure.main(argv))
    out, err = capfd.readouterr()
    return Measured(status, out, err)


def check_in(
    tree: Path,
    environ: dict[str, str],
    *,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    label: str = "coverage:check",
) -> Measured:
    """Run coverage:check's body past its guard, in this process, in a tree.

    As mise/tasks/coverage/check does: `belt coverage-measure <label>
    reports`, whose output is red at once when it fails; every line of
    it but the last held by `belt coverage-floor hold`; then the last,
    the upload line, printed. Each command's status ends the body at 1.
    MISE_TASK_NAME is the task's, as mise names it to the body's
    commands.

    Returns:
        The status and the two streams, as the body leaves them.

    """
    legs = measure_in(
        tree,
        environ | {"MISE_TASK_NAME": label},
        [label, "reports"],
        monkeypatch=monkeypatch,
        capfd=capfd,
    )
    if legs.returncode:
        return Measured(1, "", legs.stderr)
    held, newline, upload = legs.stdout.rstrip("\n").rpartition("\n")
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{held if newline else upload}\n"))
    status = launcher.ended(
        lambda: coverage_floor.main(["hold", "--label", label, "--job", "gate"])
    )
    out, err = capfd.readouterr()
    if status:
        return Measured(1, out, legs.stderr + err)
    return Measured(0, f"{out}{upload}\n", legs.stderr + err)


def floor_of(*legs: str) -> str:
    """Write a floor the derived-state law accepts, as the derivation does.

    Returns:
        The file: each leg measured 82.0 and held at 80.0 (#2143).

    """
    return coverage_floor.render(
        {leg: coverage_floor.fresh(Decimal("82.0")) for leg in legs}, "v1.0.0"
    )


# The measuring tools. Each answers only what the leg asks of it, with
# the number the row planted in its environment.
COVERAGE = """\
#!/usr/bin/env bash
set -euo pipefail
out=""
cmd=$1
while [[ $# -gt 0 ]]; do
  [[ $1 == -o ]] && out=$2
  shift
done
case "${cmd}" in
  debug)
    echo "  coverage_module: /stub/site/coverage/__init__.py"
    echo "       executable: ${STUB_PYTHON}"
    ;;
  combine) ;;
  json)
    printf '{"totals": {"percent_statements_covered": %s,' "${STUB_PY}" > "${out}"
    printf ' "percent_branches_covered": %s}}\\n' "${STUB_BR}" >> "${out}"
    ;;
  xml) [[ -n ${STUB_NO_XML:-} ]] || echo "<coverage/>" > "${out}" ;;
  *) exit 1 ;;
esac
"""

# The belt's pytest environment's interpreter, where the python leg
# finds it in the belt (pytest_env.py): `-m coverage` is the coverage
# stub, anything else the suite's own python3.
VENV_PYTHON = """\
#!/usr/bin/env bash
if [[ ${1:-} == -m && ${2:-} == coverage ]]; then
  shift 2
  exec coverage "$@"
fi
exec "${STUB_PYTHON}" "$@"
"""
# uv finding the environment built: the sync has nothing to do.
UV = "#!/usr/bin/env bash\nexit 0\n"


def plant_pytest_environment(belt: Path, stubs: Path) -> None:
    """Plant the pytest environment in `belt`, and a `uv` in `stubs` that syncs it."""
    python = belt.joinpath(pytest_env.PROJECT, *pytest_env.INTERPRETER)
    python.parent.mkdir(parents=True)
    for path, text in ((python, VENV_PYTHON), (stubs / "uv", UV)):
        path.write_text(text)
        path.chmod(0o755)


GO = """\
#!/usr/bin/env bash
out=""
for arg in "$@"; do
  case "${arg}" in -coverprofile=* | -o=*) out=${arg#*=} ;; *) ;; esac
done
case "$1 ${2:-}" in
  "test "*)
    # The profile `go test -coverprofile` writes (a tree with no test
    # task), unless the row plants a run that wrote none.
    [[ -z ${STUB_GO_NO_PROFILE:-} ]] || exit 0
    [[ -z ${out} ]] || echo "mode: atomic" > "${out}"
    ;;
  "tool covdata")
    # The merged profile of the run's counters (#1651).
    [[ -z ${STUB_GO_NO_PROFILE:-} ]] || exit 0
    echo "mode: atomic" > "${out}"
    ;;
  "tool cover") printf 'total:\\t(statements)\\t%s%%\\n' "${STUB_GO}" ;;
  *) exit 1 ;;
esac
"""

MISE = """\
#!/usr/bin/env bash
# `tasks ls --hidden --json`: the test task, where one is planted.
[[ $* == "tasks ls --hidden --json" ]] || exit 1
if [[ -f ${STUB_TASK} ]]; then echo '[{"name": "test"}]'; else echo '[]'; fi
"""

# The repository's own vitest, installed in node_modules: writes the
# json-summary and lcov reports its provider would, with planted totals,
# and counts its own runs, one line of arguments each, in STUB_VITEST_LOG.
VITEST = """\
#!/usr/bin/env bash
set -euo pipefail
dir=""
for arg in "$@"; do
  case "${arg}" in --coverage.reportsDirectory=*) dir=${arg#*=} ;; esac
done
echo "vitest suite ran" >&2
echo "vitest args: $*" >&2
echo "$*" >> "${STUB_VITEST_LOG}"
[[ -n ${dir} ]] || exit 0
lines='{"total": {"lines": {"pct": %s}, "branches": {"pct": %s}}}\\n'
printf "${lines}" "${STUB_TS}" "${STUB_TS_BR}" > "${dir}/coverage-summary.json"
echo "TN:" > "${dir}/lcov.info"
"""

# A vitest tree's test command, through `measured` (#2105).
MEASURED_VITEST = (
    '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I'
    ' "${ORG_CANON_DIR:?}/belt" measured node_modules/.bin/vitest run'
)

# Lockfile entries, in pnpm's form, by what the row plants.
PNPM_VITEST = "  vitest@4.1.12:\n    resolution: {integrity: stub}\n"
PNPM_V8 = "  '@vitest/coverage-v8@4.1.12':\n    resolution: {integrity: stub}\n"


def plant_typescript(tree: Path, runner: str) -> list[str]:
    """Plant a JavaScript tree whose runner is `runner`.

    `vitest` pins the v8 provider beside it; `vitest-bare` pins vitest
    alone; any other name is declared in package.json with no vitest.

    Returns:
        The paths to track.

    """
    if runner.startswith("vitest"):
        manifest = {"devDependencies": {"vitest": "4.1.12"}}
        lock = "lockfileVersion: '9.0'\npackages:\n" + PNPM_VITEST
        if runner == "vitest":
            lock += PNPM_V8
        (tree / "pnpm-lock.yaml").write_text(lock)
        bin_dir = tree / "node_modules" / ".bin"
        bin_dir.mkdir(parents=True)
        (bin_dir / "vitest").write_text(VITEST)
        (bin_dir / "vitest").chmod(0o755)
        tracked = ["package.json", "pnpm-lock.yaml"]
    else:
        manifest = {"devDependencies": {runner: "1.0.0"}}
        tracked = ["package.json"]
    (tree / "package.json").write_text(json.dumps(manifest))
    return tracked


def upload_line(tree: Path, *names: str, label: str = "coverage:check") -> str:
    """Render the upload line naming reports in the row's directory.

    Returns:
        The line, with each name under the ORG_COVERAGE_REPORTS the
        planted run was given: `reports` beside the tree.

    """
    paths = ",".join(str(tree.parent / "reports" / name) for name in names)
    return f"{label}: upload {paths}\n"


def reports_env(tmp: Path, *, reports_dir: bool | str) -> dict[str, str]:
    """Name the row's ORG_COVERAGE_REPORTS, or leave it unset.

    Returns:
        The variable to add: `reports` beside the tree for True, the
        given path for a string, nothing for False.

    """
    if not reports_dir:
        return {}
    named = tmp / "reports" if reports_dir is True else Path(reports_dir)
    return {"ORG_COVERAGE_REPORTS": str(named)}


def init_tree(
    tree: Path, env: dict[str, str], tracked: list[str], *, commit: bool
) -> None:
    """Make the planted tree a repository tracking `tracked`.

    `commit` commits it, so `git status` reads what the run changed.
    """
    subprocess.run(["git", "init", "-q"], cwd=tree, env=env, check=True)
    if tracked:
        subprocess.run(["git", "add", *tracked], cwd=tree, env=env, check=True)
    if commit:
        subprocess.run(
            ["git", "-c", "commit.gpgsign=false", "commit", "-qm", "planted"],
            cwd=tree,
            env=env,
            check=True,
        )


def measuring_step(task: str) -> str:
    """Name the task that measures, of a coverage task (#1667).

    `coverage:adopt` is a sequence of task references: create the
    floor, `test`, then `coverage:adopt:write`, the measurement, which
    is the step these rows run (#2189).

    Returns:
        The task's name, or its sequence's last step.

    """
    return "coverage:adopt:write" if task == "coverage:adopt" else task


def plant_run(
    run: Path, *, python: bool = True, typescript: tuple[str, str] | None = None
) -> None:
    """Leave a run's directory as `measured` leaves it (#1667, #1651).

    The suite ran through `measured`, which wrote the run's rc file and
    coverage.py's data, and each Go test process its counters; the stub
    `coverage` and `go` read none of them, but the legs find them.
    `python` False leaves out coverage.py's data: a Python suite that ran
    outside `measured`. `typescript`, the lines and branches totals of
    the reports a measured vitest run writes (#2105).
    """
    (run / "go").mkdir(parents=True)
    (run / "go" / "covcounters.stub").write_text("")
    if python:
        (run / "python").mkdir()
        (run / "coverage.rc").write_text("[run]\n")
        (run / "python" / ".coverage.stub").write_text("")
    if typescript is not None:
        (run / "typescript" / "test").mkdir(parents=True)
        lines, branches = typescript
        summary = {
            "total": {
                "lines": {"pct": float(lines)},
                "branches": {"pct": float(branches)},
            }
        }
        (run / "typescript" / "test" / "coverage-summary.json").write_text(
            json.dumps(summary)
        )
        lcov = run / "typescript" / "test" / "lcov.info"
        lcov.write_text("TN:\n")


def run_test_step(
    tree: Path, env: dict[str, str], argv: list[str]
) -> subprocess.CompletedProcess[str]:
    """Run the tree's test command, as mise runs `test` first.

    Returns:
        The finished process.

    """
    return subprocess.run(argv, cwd=tree, env=env, capture_output=True, text=True)


def plant_tree(tree: Path, facts: Plant) -> list[str]:
    """Plant the languages and the floor a row names in the tree.

    Returns:
        The planted paths, for git to track.

    """
    tracked: list[str] = []
    if facts["python"]:
        (tree / "helper.py").write_text("print('hi')\n")
        tracked.append("helper.py")
    if facts["go"] is not None:
        (tree / "go.mod").write_text("module example.com/x\n")
        tracked.append("go.mod")
    if facts["typescript"] is not None:
        tracked += plant_typescript(tree, facts["typescript"])
    if facts["floor"]:
        named = (
            facts["legs"].split()
            if facts["legs"] is not None
            else [
                *(["python", "python-branches"] if facts["python"] else []),
                *(["go"] if facts["go"] is not None else []),
                *(
                    ["typescript", "typescript-branches"]
                    if facts["typescript"] is not None
                    else []
                ),
            ]
        )
        (tree / ".coverage-floor").write_text(floor_of(*named))
        tracked.append(".coverage-floor")
    return tracked


# What a row that names none of them plants.
PLANT_DEFAULTS: Plant = {
    "py": "90.0",
    "branches": "85.0",
    "go": None,
    "floor": True,
    "test_task": True,
    "python": True,
    "typescript": None,
    "ts": "88.0",
    "ts_branches": "81.0",
    "go_profile": True,
    "reports_dir": True,
    "commit": False,
    "measured": True,
    "python_measured": True,
    "legs": None,
    "run_test": False,
    "test_run": None,
}


class Laid:
    """A planted tree with stub tools for one coverage task, its test run.

    `tmp` holds the tree, `environ` is its environment, and `tested` the
    test step's process when one ran.
    """

    def __init__(
        self,
        *,
        env: support.Env,
        task_run: support.TaskRunner,
        **options: Unpack[Plant],
    ) -> None:
        """Plant the tree and its stubs, then run the test step.

        `reports_dir` names `reports`, beside the tree and not yet made, as
        ORG_COVERAGE_REPORTS, as the gate job names one; False leaves the
        variable unset, as on a developer's machine; a path names that.
        `commit` commits the planted tree, so `git status` reads what the
        run changed. `measured` leaves the run's directory as a suite run
        through `measured` does (#1667); False, as one that ran outside it;
        `python_measured` False, with Go's counters and no Python data.
        `legs` is the floor's `legs:` record (#1666), each leg at 80.0;
        unset, the legs the planted languages measure. `run_test` runs the
        test command in the tree first, as mise runs `test` before the
        coverage task; a red one ends the run there.

        The planted pytest environment, `belt` beside the tree, is the one
        the measuring step reads: a child of the task reads the tracked
        belt's (#2638), so only a step called in this process reaches it.

        """
        facts: Plant = {**PLANT_DEFAULTS, **options}
        test_run = facts["test_run"]
        tmp = Path(tempfile.mkdtemp())
        tree = tmp / "tree"
        stubs = tmp / "stubs"
        tree.mkdir()
        stubs.mkdir()
        for name, text in (("coverage", COVERAGE), ("go", GO), ("mise", MISE)):
            (stubs / name).write_text(text)
            (stubs / name).chmod(0o755)
        (stubs / "python3").symlink_to(sys.executable)
        plant_pytest_environment(tmp / "belt", stubs)
        task_json = tmp / "task.json"
        if test_run is None and facts["typescript"] is not None:
            # A vitest tree's test task runs vitest through `measured` (#2105);
            # the stub binary, not pnpm.
            test_run = MEASURED_VITEST
        if facts["test_task"]:
            test_answer: dict[str, object] = {
                "dir": str(tree),
                "run": [test_run or "echo suite ran"],
            }
            task_json.write_text(json.dumps(test_answer))

        tracked = plant_tree(tree, facts)

        self.environ = env()
        self.environ |= {
            "ORG_BELT_DIR": str(BELT),
            "PATH": f"{stubs}{os.pathsep}{self.environ['PATH']}",
            "STUB_PYTHON": sys.executable,
            "STUB_PY": facts["py"],
            "STUB_BR": facts["branches"],
            "STUB_GO": facts["go"] or "",
            "STUB_GO_NO_PROFILE": "" if facts["go_profile"] else "1",
            "STUB_TASK": str(task_json),
            "STUB_TS": facts["ts"],
            "STUB_TS_BR": facts["ts_branches"],
            "STUB_VITEST_LOG": str(tmp / "vitest.log"),
        }
        self.environ |= reports_env(tmp, reports_dir=facts["reports_dir"])
        self.environ["ORG_COVERAGE_RUN"] = str(tmp / "run")
        if facts["measured"]:
            plant_run(
                tmp / "run",
                python=facts["python_measured"],
                typescript=(facts["ts"], facts["ts_branches"])
                if facts["typescript"] == "vitest"
                else None,
            )
        init_tree(tree, self.environ, tracked, commit=facts["commit"])
        # The test runs without the measuring stubs: they answer the coverage
        # task's reads, and `measured` would start the stub `coverage` as
        # coverage.py.
        as_test = task_run(
            "test", f"#!/usr/bin/env bash\nset -euo pipefail\n{test_run or 'true'}\n"
        )
        test_path = self.environ["PATH"].removeprefix(f"{stubs}{os.pathsep}")
        test_env = self.environ | as_test.env | {"PATH": test_path}
        tested = (
            run_test_step(tree, test_env, as_test.argv) if facts["run_test"] else None
        )
        self.tmp = tmp
        self.tested = tested


def run_task(
    task: str,
    *,
    env: support.Env,
    task_run: support.TaskRunner,
    **options: Unpack[Plant],
) -> tuple[Measured, Path]:
    """Run one coverage task's body as a child, in a planted tree.

    What a process shows: the body's guard, its skips and its status.
    The options are `Laid`'s.

    Returns:
        The finished process, and a snapshot directory holding the
        tree's files as the task left them.

    """
    laid = Laid(env=env, task_run=task_run, **options)
    if laid.tested is not None and laid.tested.returncode != 0:
        return joined(None, laid.tested), laid.tmp
    as_mise = task_run(measuring_step(task))
    done = subprocess.run(
        as_mise.argv,
        cwd=laid.tmp / "tree",
        env=laid.environ | as_mise.env,
        capture_output=True,
        text=True,
    )
    return joined(laid.tested, done), laid.tmp


def measure_task(
    task: str,
    *,
    env: support.Env,
    task_run: support.TaskRunner,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    **options: Unpack[Plant],
) -> tuple[Measured, Path]:
    """Run one coverage task's body past its guard in this process.

    The planted pytest environment is the belt's (`pytest_env.MISE`),
    so the stub coverage answers the planted figures. coverage:check is
    `check_in`; coverage:adopt measures with `belt coverage-adopt
    write`, its last step. The options are `Laid`'s, the test
    step's output joined as `run_task` joins it.

    Returns:
        The measurement, and the planted tree.

    """
    laid = Laid(env=env, task_run=task_run, **options)
    tree = laid.tmp / "tree"
    if laid.tested is not None and laid.tested.returncode != 0:
        return joined(None, laid.tested), tree
    monkeypatch.setattr(pytest_env, "MISE", laid.tmp / "belt")
    if task == "coverage:adopt":
        in_tree(
            tree, laid.environ | {"MISE_TASK_NAME": measuring_step(task)}, monkeypatch
        )
        capfd.readouterr()
        status = coverage_adopt.main(["write"])
        done = Measured(status, *capfd.readouterr())
    else:
        done = check_in(
            tree,
            laid.environ,
            monkeypatch=monkeypatch,
            capfd=capfd,
            label=task,
        )
    return joined(laid.tested, done), tree


def joined(
    tested: subprocess.CompletedProcess[str] | None,
    done: subprocess.CompletedProcess[str] | Measured,
) -> Measured:
    """Join a test step's output to the coverage task's, the test's first.

    Returns:
        The coverage task's status, its output joined.

    """
    if tested is None:
        return Measured(done.returncode, done.stdout, done.stderr)
    return Measured(
        done.returncode, tested.stdout + done.stdout, tested.stderr + done.stderr
    )


def vitest_runs(tree: Path) -> list[str]:
    """Read the stub vitest's count of its own runs, beside the row's tree.

    Returns:
        Each run's arguments, one entry per run.

    """
    log = tree.parent / "vitest.log"
    return log.read_text().splitlines() if log.exists() else []


class Plant(TypedDict, total=False):
    """The facts a row may plant: every `run_task` keyword parameter."""

    py: str
    branches: str
    go: str | None
    floor: bool
    test_task: bool
    python: bool
    typescript: str | None
    ts: str
    ts_branches: str
    test_run: str | None
    go_profile: bool
    reports_dir: bool | str
    commit: bool
    measured: bool
    python_measured: bool
    legs: str | None
    run_test: bool


def run_in_tree(
    task: str, *, env: support.Env, task_run: support.TaskRunner, **plant: Unpack[Plant]
) -> tuple[Measured, Path]:
    """Run a task in a planted tree.

    Returns:
        The finished process and the planted tree.

    """
    done, tmp = run_task(task, **plant, env=env, task_run=task_run)
    return done, tmp / "tree"


def test_python_only_tree_measures_and_holds(
    env: support.Env,
    task_run: support.TaskRunner,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Both Python legs print, and each holds its floor by name."""
    done, tree = measure_task(
        "coverage:check",
        env=env,
        task_run=task_run,
        monkeypatch=monkeypatch,
        capfd=capfd,
    )
    assert done.returncode == 0, done.stderr
    assert (
        "coverage:check: python leg holds its floor 80.0 (90.0%)\n"
        "coverage:check: python-branches leg holds its floor 80.0 (85.0%)\n"
        + upload_line(tree, "coverage.xml")
    ) == done.stdout
    # The check reads the run `measured` left and runs no suite (#1667).
    assert "suite ran" not in done.stderr


@pytest.mark.belt_child
def test_python_run_outside_measured_reports_no_figure(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A suite that ran outside `measured`: no python figure, by name."""
    done, _ = run_in_tree(
        "coverage:check",
        go="91.0",
        python_measured=False,
        legs="go",
        env=env,
        task_run=task_run,
    )
    assert done.returncode == 0, done.stderr
    assert (
        "coverage:check: python: the test run measured no Python — its test"
        ' command runs\n  pytest through "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I'
        ' "${ORG_CANON_DIR:?}/belt" measured (#1667,'
        " #2177): `measured pytest …` or\n  `measured python3 -m pytest …`;"
        " any other Python command is not measured,\n  or no suite ran under"
        " mise\n"
    ) in done.stderr
    assert "python" not in done.stdout


def test_branches_below_the_floor_red_by_name(
    env: support.Env,
    task_run: support.TaskRunner,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Statements holding does not carry the branch leg."""
    done, _ = measure_task(
        "coverage:check",
        branches="79.9",
        env=env,
        task_run=task_run,
        monkeypatch=monkeypatch,
        capfd=capfd,
    )
    assert done.returncode == 1
    assert (
        "coverage:check: python-branches: 79.9% is below its derived floor 80.0%\n"
        in done.stderr
    )


def test_statements_below_the_floor_red_by_name(
    env: support.Env,
    task_run: support.TaskRunner,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The line leg reds before the branch leg is read."""
    done, _ = measure_task(
        "coverage:check",
        py="70.0",
        env=env,
        task_run=task_run,
        monkeypatch=monkeypatch,
        capfd=capfd,
    )
    assert done.returncode == 1
    assert (
        "coverage:check: python: 70.0% is below its derived floor 80.0%\n"
        in done.stderr
    )


@pytest.mark.belt_child
def test_no_floor_skips_clean(env: support.Env, task_run: support.TaskRunner) -> None:
    """A repository that tracks Python but adopted no floor owes nothing."""
    done, _ = run_in_tree("coverage:check", floor=False, env=env, task_run=task_run)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "coverage:check: no .coverage-floor, skipped\n"
    assert "suite ran" not in done.stderr


@pytest.mark.belt_child
def test_python_without_a_test_task_is_red_by_name(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A floor recording the Python legs and no suite: each leg named.

    Every floor records its legs (#2143), so a tracked *.py with no
    suite is a recorded leg that measured nothing, never a skip.
    """
    done, _ = run_in_tree("coverage:check", test_task=False, env=env, task_run=task_run)
    needs = (
        "  the python leg needs tracked *.py and a `test` task whose test"
        ' command runs through "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I'
        ' "${ORG_CANON_DIR:?}/belt" measured; or record the'
        " leg's removal on purpose: `# dropped: LEG <reason>` in"
        " .coverage-floor\n"
    )
    assert (
        1,
        "".join(
            f"{head}the floor was derived with {leg} and this"
            " run measured none\n" + needs.replace("LEG", leg)
            for leg, head in (("python", "coverage:check: "), ("python-branches", "  "))
        ),
    ) == (done.returncode, done.stderr)


def test_mixed_go_and_python_prints_every_leg(
    env: support.Env,
    task_run: support.TaskRunner,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A mixed tree measures each language it tracks."""
    done, tree = measure_task(
        "coverage:check",
        go="93.0",
        env=env,
        task_run=task_run,
        monkeypatch=monkeypatch,
        capfd=capfd,
    )
    assert done.returncode == 0, done.stderr
    assert (
        "coverage:check: go leg holds its floor 80.0 (93.0%)\n"
        "coverage:check: python leg holds its floor 80.0 (90.0%)\n"
        "coverage:check: python-branches leg holds its floor 80.0 (85.0%)\n"
        + upload_line(tree, "coverage.txt", "coverage.xml")
    ) == done.stdout


def test_mixed_tree_every_leg_must_hold(
    env: support.Env,
    task_run: support.TaskRunner,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Python holding does not carry a Go leg below the floor."""
    done, _ = measure_task(
        "coverage:check",
        go="75.0",
        env=env,
        task_run=task_run,
        monkeypatch=monkeypatch,
        capfd=capfd,
    )
    assert done.returncode == 1
    assert "coverage:check: go: 75.0% is below its derived floor 80.0%\n" in done.stderr


def upload_step() -> str:
    """Read the upload job's "List the reports" `run:` value from ci.yml.

    Returns:
        The value, as the runner's bash receives it.

    """
    ci = workflow_yaml.document(CANON / ".github/workflows/ci.yml")
    (run,) = [
        s["run"]
        for s in workflow_yaml.steps(workflow_yaml.jobs(ci)["coverage-upload"])
        if s.get("name") == "List the reports"
    ]
    return decoded.as_str(run, "run")


def run_upload_step(
    reports: list[str], *, has_token: bool = True, env: support.Env
) -> subprocess.CompletedProcess[str]:
    """Run the lifted step beside the planted reports.

    Returns:
        The finished step, its GITHUB_OUTPUT appended to stdout.

    """
    with tempfile.TemporaryDirectory() as tmp:
        for name in reports:
            (Path(tmp) / name).write_text("report\n")
        out = Path(tmp) / "outputs"
        environ = env(
            HAS_TOKEN="true" if has_token else "false",
            GITHUB_OUTPUT=str(out),
        )
        done = subprocess.run(
            ["bash", "-e", "-c", upload_step()],
            cwd=tmp,
            env=environ,
            capture_output=True,
            text=True,
        )
        done.stdout += out.read_text() if out.exists() else ""
        return done


# ci.yml's upload job hands Codecov what the gate's artifact holds.
#
# The job measures nothing (#1528): it downloads the reports the gate's
# coverage:check wrote and lists them, in coverage:check's order. These
# rows run the lifted step in a directory holding the planted reports.
def test_every_report_the_gate_wrote_is_named_and_uploaded(env: support.Env) -> None:
    """A mixed tree uploads each report, in coverage:check's order."""
    done = run_upload_step(["coverage.xml", "lcov.info", "coverage.txt"], env=env)
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        "upload lcov.info\\,coverage.txt\\,coverage.xml\n"
        "files=lcov.info,coverage.txt,coverage.xml\n"
    )


def test_a_python_only_tree_uploads(env: support.Env) -> None:
    """The step once skipped any tree without Cargo.toml or go.mod."""
    done = run_upload_step(["coverage.xml"], env=env)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "upload coverage.xml\nfiles=coverage.xml\n"


def test_no_token_skips_and_says_why(env: support.Env) -> None:
    """No token: nothing is uploaded, and the step says why."""
    done = run_upload_step(["coverage.xml"], has_token=False, env=env)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "::notice::no token; badge upload skipped\nfiles=\n"


def test_no_report_skips_by_name(env: support.Env) -> None:
    """Nothing came down: skipped by name, never an upload of nothing.

    The job reads no gate output (#1740), so a tree without a floor,
    whose gate wrote no report, reaches this step with none.
    """
    done = run_upload_step(["unrelated.txt"], env=env)
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        "::notice::no coverage report came down from the gate;"
        " badge upload skipped\nfiles=\n"
    )


def test_adopt_derives_each_python_leg_from_its_own_figure(
    env: support.Env,
    task_run: support.TaskRunner,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Branches below statements set the branch floor alone (#2143)."""
    done, tree = measure_task(
        "coverage:adopt",
        floor=False,
        branches="83.47",
        env=env,
        task_run=task_run,
        monkeypatch=monkeypatch,
        capfd=capfd,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        "coverage-floor: adopted .coverage-floor: python 88.0 (measured"
        " 90.0), python-branches 81.4 (measured 83.4)\n"
    )
    assert (tree / ".coverage-floor").is_file()


@pytest.mark.belt_child
def test_adopt_without_a_measurable_language_measures_nothing(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """No suite, nothing to adopt."""
    done, _ = run_in_tree(
        "coverage:adopt", floor=False, test_task=False, env=env, task_run=task_run
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        "coverage:adopt: no measurable language (go.mod, Cargo.toml,"
        " tracked *.py with a test task, package.json with vitest, or"
        " a floor recording its legs),"
        " nothing to measure\n"
    )


def test_the_line_lists_the_report_the_run_wrote(
    env: support.Env,
    task_run: support.TaskRunner,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The Cobertura report is rendered from the leg's own run."""
    done, tree = measure_task(
        "coverage:check",
        env=env,
        task_run=task_run,
        monkeypatch=monkeypatch,
        capfd=capfd,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.endswith(upload_line(tree, "coverage.xml")), done.stdout
    assert (tree.parent / "reports" / "coverage.xml").read_text() == "<coverage/>\n"


def status(tree: Path, *, env: support.Env) -> str:
    """Read the planted tree's `git status --porcelain`.

    Returns:
        The status, empty for a tree as it was planted.

    """
    return subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=tree,
        env=env(),
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def named(stdout: str) -> list[Path]:
    """Read the paths the upload line names.

    Returns:
        Each path, in the line's order.

    """
    line = stdout.splitlines()[-1]
    assert line.startswith("coverage:check: upload "), stdout
    return [Path(p) for p in line.split(" upload ", 1)[1].split(",")]


def test_a_named_directory_holds_every_report_and_the_tree_is_clean(
    env: support.Env,
    task_run: support.TaskRunner,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The gate's shape: the files the line names exist, outside it."""
    done, tree = measure_task(
        "coverage:check",
        go="93.0",
        commit=True,
        env=env,
        task_run=task_run,
        monkeypatch=monkeypatch,
        capfd=capfd,
    )
    assert done.returncode == 0, done.stderr
    assert not status(tree, env=env)
    listed = named(done.stdout)
    reports = [tree.parent / "reports" / n for n in ("coverage.txt", "coverage.xml")]
    assert reports == listed
    for path in listed:
        assert path.is_file(), path


def test_the_figures_the_check_judged_are_kept_beside_the_reports(
    env: support.Env,
    task_run: support.TaskRunner,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """coverage-figures.txt: the leg lines, for the release job (#1622)."""
    done, tree = measure_task(
        "coverage:check",
        go="93.0",
        commit=True,
        env=env,
        task_run=task_run,
        monkeypatch=monkeypatch,
        capfd=capfd,
    )
    assert done.returncode == 0, done.stderr
    assert (
        tree.parent / "reports" / "coverage-figures.txt"
    ).read_text() == "go 93.0\npython 90.0\npython-branches 85.0\n"
    assert "coverage-figures.txt" not in done.stdout


def test_unset_writes_a_scratch_directory_and_removes_it(
    env: support.Env,
    task_run: support.TaskRunner,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A developer's run: the tree is clean and the scratch is gone."""
    done, tree = measure_task(
        "coverage:check",
        go="93.0",
        reports_dir=False,
        commit=True,
        env=env,
        task_run=task_run,
        monkeypatch=monkeypatch,
        capfd=capfd,
    )
    assert done.returncode == 0, done.stderr
    assert not status(tree, env=env)
    listed = named(done.stdout)
    files: list[str] = ["coverage.txt", "coverage.xml"]
    names = [p.name for p in listed]
    assert files == names
    scratch = listed[0].parent
    assert tree != scratch
    assert tree not in scratch.parents
    assert not scratch.exists(), scratch


@pytest.mark.belt_child
def test_a_run_that_wrote_no_report_is_refused(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A leg that ran and left no report is refused by the task."""
    # The Go stub measures but writes no profile, so the Go leg ran
    # and nothing exists to upload.
    done, _ = run_in_tree(
        "coverage:check",
        go="90.0",
        python=False,
        go_profile=False,
        env=env,
        task_run=task_run,
    )
    assert done.returncode == 1, done.stdout
    assert (
        "coverage:check: the legs measured wrote no report — nothing for"
        " the badge to upload"
    ) in done.stderr
    assert "upload " not in done.stdout


@pytest.mark.belt_child
def test_no_floor_lists_nothing(env: support.Env, task_run: support.TaskRunner) -> None:
    """No floor: skipped, and no upload line for the badge to read."""
    done, _ = run_in_tree("coverage:check", floor=False, env=env, task_run=task_run)
    assert done.returncode == 0, done.stderr
    assert "upload" not in done.stdout


def test_report_task_is_gone() -> None:
    """The badge's second measurement no longer exists to drift."""
    assert "coverage:report" not in decoded.as_object(
        CONFIG["tasks"], "the belt's [tasks]"
    )


def reports(
    tree: Path,
    *,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Measured:
    """Run the `reports` selector in a planted tree.

    Returns:
        The measurement.

    """
    environ = env()
    environ |= {
        "ORG_BELT_DIR": str(BELT),
        "ORG_COVERAGE_REPORTS": str(tree.parent / "reports"),
    }
    return measure_in(
        tree,
        environ,
        ["coverage:test", "reports"],
        monkeypatch=monkeypatch,
        capfd=capfd,
    )


def test_a_stale_report_in_a_named_directory_is_not_listed(
    env: support.Env,
    task_run: support.TaskRunner,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An earlier run's report is cleared: the list is this run's."""
    with tempfile.TemporaryDirectory() as tmp:
        stale = Path(tmp) / "lcov.info"
        stale.write_text("stale\n")
        done, _ = measure_task(
            "coverage:check",
            reports_dir=tmp,
            env=env,
            task_run=task_run,
            monkeypatch=monkeypatch,
            capfd=capfd,
        )
        assert done.returncode == 0, done.stderr
        assert done.stdout.endswith(
            f"coverage:check: upload {Path(tmp) / 'coverage.xml'}\n"
        ), done.stdout
        assert not stale.exists()


def test_a_run_that_measured_nothing_is_refused(
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No leg lines: refused before any report is read."""
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "tree"
        tree.mkdir()
        (Path(tmp) / "reports").mkdir()
        (Path(tmp) / "reports" / "coverage.xml").write_text("x\n")
        subprocess.run(["git", "init", "-q"], cwd=tree, env=env(), check=True)
        done = reports(tree, env=env, monkeypatch=monkeypatch, capfd=capfd)
    assert done.returncode == 1
    assert not done.stdout
    assert (
        "coverage:test: no leg was measured — a check that reads nothing must not pass"
    ) in done.stderr


# The refusal the python leg prints when coverage recorded a file that
# no longer resolves, with the planted child's file named.
NO_SOURCE_MSG = (
    "coverage:test: coverage recorded 'helper.py', which no file in the tree"
    " matches —\n"
    "  a test ran a Python child under measurement from a directory other than"
    " the\n"
    "  repository root, and its files were recorded relative to that directory;\n"
    "  start the child from the repository root\n"
)


# The planted suite: one test starting `sub/helper.py` as a child of the
# measured pytest, from the directory CHILD_CWD names. `patch =
# subprocess` measures the child, which runs the venv's interpreter.
CHILD_TEST = """\
import subprocess
import sys


def test_child():
    subprocess.run([sys.executable, {script!r}], cwd={cwd!r}, check=True)
"""


def run_python_leg(
    cwd: str,
    *,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> tuple[Measured, bool]:
    """Measure a planted tree's python leg with the real coverage.py.

    The tree tracks `sub/helper.py` and an empty floor. The suite, one
    test starting the helper from `cwd` (`sub` or the root `.`), runs
    first through the real `measured`, as the repository's test task
    would (#1667, #2177), then the leg reads the run it measured.

    Returns:
        The finished measurement, and whether it wrote coverage.xml.

    """
    script = "helper.py" if cwd == "sub" else "sub/helper.py"
    test_run = "pytest -q -p no:cacheprovider test_child.py"
    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp) / "tree"
        stubs = Path(tmp) / "stubs"
        (tree / "sub").mkdir(parents=True)
        stubs.mkdir()
        (stubs / "mise").write_text(MISE)
        (stubs / "mise").chmod(0o755)
        (tree / "sub" / "helper.py").write_text("print('hi')\n")
        (tree / "test_child.py").write_text(CHILD_TEST.format(script=script, cwd=cwd))
        task = Path(tmp) / "task.json"
        answer: dict[str, object] = {"dir": str(tree), "run": [test_run]}
        task.write_text(json.dumps(answer))
        (tree / ".coverage-floor").write_text("")
        environ = env()
        environ |= {
            "ORG_BELT_DIR": str(BELT),
            "ORG_PYTHON": os.environ.get("ORG_PYTHON") or sys.executable,
            "PATH": f"{stubs}{os.pathsep}{environ['PATH']}",
            "STUB_TASK": str(task),
            "ORG_COVERAGE_REPORTS": str(Path(tmp) / "reports"),
            "ORG_COVERAGE_RUN": str(Path(tmp) / "run"),
        }
        for args in (["init", "-q"], ["add", "sub/helper.py"]):
            subprocess.run(["git", *args], cwd=tree, env=environ, check=True)
        subprocess.run(
            [
                environ["ORG_PYTHON"],
                "-I",
                str(support.CANON / "belt"),
                "measured",
                *test_run.split(),
            ],
            cwd=tree,
            env=environ,
            capture_output=True,
            check=True,
        )
        done = measure_in(
            tree,
            environ,
            ["coverage:test", "all"],
            monkeypatch=monkeypatch,
            capfd=capfd,
        )
        return done, (Path(tmp) / "reports" / "coverage.xml").is_file()


# A child measured from a subdirectory is refused by name (#1528).
#
# Under `relative_files` a child records its files relative to its own
# directory, so a child started in `sub/` records `helper.py`, and the
# report cannot find it. The gate renders coverage.xml on every run
# since #1528, where it rendered only the JSON before. These rows run
# the leg with the real coverage.py, from the belt's pytest environment,
# not a stub: what they hold is coverage's own reading of the child.


@pytest.mark.belt_child
def test_a_child_run_from_a_subdirectory_is_red_by_name(
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The belt's words, the recorded file, and the remedy."""
    done, wrote = run_python_leg("sub", env=env, monkeypatch=monkeypatch, capfd=capfd)
    assert done.returncode == 1, done.stderr
    assert NO_SOURCE_MSG in done.stderr
    assert not done.stdout
    assert not wrote


@pytest.mark.belt_child
def test_the_same_child_from_the_root_renders_the_report(
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Control: started from the root, it measures and renders."""
    done, wrote = run_python_leg(".", env=env, monkeypatch=monkeypatch, capfd=capfd)
    assert done.returncode == 0, done.stderr
    assert done.stdout == "python 100.0\npython-branches 100.0\n"
    assert wrote


@pytest.mark.belt_child
def test_no_test_task_measures_go_test_itself_by_name(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """go.mod and no test task: today's command, named."""
    done, _ = run_in_tree(
        "coverage:check",
        go="93.0",
        python=False,
        test_task=False,
        env=env,
        task_run=task_run,
    )
    assert done.returncode == 0, done.stderr
    assert "coverage:check: go: no test task: measuring `go test ./...`" in done.stderr
    assert "coverage:check: go leg holds its floor 80.0 (93.0%)" in done.stdout


@pytest.mark.belt_child
def test_a_run_with_no_counters_is_refused_by_name(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A test task whose run measured no Go: refused, no figure."""
    done, _ = run_in_tree(
        "coverage:check",
        go="93.0",
        python=False,
        measured=False,
        env=env,
        task_run=task_run,
    )
    assert done.returncode == 1
    assert (
        "coverage:check: the test task ran no measured Go — its test command"
        ' runs\n  through "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I'
        ' "${ORG_CANON_DIR:?}/belt" measured (#1651), or no suite ran'
        " under mise\n"
    ) in done.stderr
    assert "go leg holds" not in done.stdout
