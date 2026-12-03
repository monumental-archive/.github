"""Table tests for the Go condition-coverage floor (#1546).

`audit:coverage-go-branches` holds the `go-branches` line of
`.coverage-floor` on the Monday cron, measured by
`mise/coverage-go-branches.sh` with gobco;
`coverage:adopt` writes that line. The bodies under test are the tasks'
own `run` strings, read out of mise/config.toml with decoded.load_toml
and run by bash in a planted git tree, and they call the real
measurement script and the real `coverage_floor.py`. Only `go` and
`gobco` are stubs, and no row runs gobco or a Go suite.

The `go` stub answers what the leg asks of it (GOROOT, GOVERSION, the
build version of a binary, the package list, and the gate leg's
`go test` and `go tool cover`). The planted GOROOT's `bin/go` is the
same stub, so a row can tell which `go` gobco found first on PATH.
`gobco` logs each call (its directory, its arguments, and the `go` it
resolves) and prints the condition count the row planted for that
package.

Each row asserts the message, not just the exit status: a planted row
scored on exit alone can pass for the wrong reason.
"""

import os
import subprocess
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import TypedDict, Unpack

import pytest

from belt import coverage_floor as cf
from belt.testing.typed_pytest import fixture
from tests import support

# The go calls a measured run makes: the version, then gobco's.
GO_CALLS = 2

CANON = support.CANON
BELT = CANON / "mise"
BASH = support.tool("bash")
GIT = support.tool("git")

# What a row expects of the call log (or of the parse's problems),
# named so the expected list carries its element type.
EMPTY: list[str] = []


TASK = "audit:coverage-go-branches"
SKIP = f"{TASK}: no go-branches line in .coverage-floor, skipped\n"
REMEDY = "    mise install go:github.com/rillig/gobco\n"

# The go leg's floor, measured 92.0 minus the band; the go-branches line
# beside it, measured 82.0 minus the band. Both hold to the derived-state
# law, each a floor of its own (#2143).
MAIN = """\
# band: 2
# derived: v1.0.0
# legs: go
# go measured: 92.0
go 90.0
"""
BRANCH = """\
# go-branches measured: 82.0
go-branches 80.0
"""

# Two packages, 42 of 50 conditions taken both ways: 84%.
COUNTS = "a=5/8 b=37/42"

GO = """\
#!/usr/bin/env bash
echo "go $*" >> "${STUB_GO_LOG}"
case "$1 $2" in
  "env GOROOT") echo "${STUB_GOROOT}" ;;
  "env GOVERSION") echo "${STUB_RUNNING}" ;;
  "version -m")
    [[ -z ${STUB_BUILT} ]] || printf '%s: %s\\n' "$3" "${STUB_BUILT}"
    printf '\\tpath\\tgithub.com/rillig/gobco\\n'
    ;;
  "list -f")
    for pkg in ${STUB_PKGS}; do echo "${PWD}/${pkg}"; done
    ;;
  "test ./...")
    # The profile at the path the leg names (#1628), outside the tree.
    for arg in "$@"; do
      [[ ${arg} != -coverprofile=* ]] || echo "mode: atomic" > "${arg#*=}"
    done
    ;;
  "tool cover") printf 'total:\\t(statements)\\t%s%%\\n' "${STUB_LINES}" ;;
  *) exit 1 ;;
esac
"""

GOBCO = """\
#!/usr/bin/env bash
pkg=${PWD##*/}
echo "${pkg} [$*] go=$(command -v go)" >> "${STUB_LOG}"
for entry in ${STUB_COUNTS}; do
  if [[ ${entry%%=*} == "${pkg}" ]]; then
    count=${entry#*=}
  fi
done
if [[ ${pkg} == "${STUB_FAIL:-}" ]]; then
  echo "--- FAIL: TestPlanted"
  echo "go test .: exit status 1"
  echo
  echo "Condition coverage: ${count}"
  exit 1
fi
echo "ok  	example/${pkg}	0.1s"
echo
[[ -n ${STUB_SILENT:-} ]] || echo "Condition coverage: ${count}"
"""

# mise's shim: `which gobco` names the real binary, anything else is
# refused, as a shim run would be.
MISE = """\
#!/usr/bin/env bash
case "$*" in
  "which gobco") printf '%s\\n' "${STUB_REAL_GOBCO}" ;;
  *) echo "mise ERROR shim refused: $*" >&2; exit 2 ;;
esac
"""


def plant_tools(tmp: Path, gobco: str) -> None:
    """Write the go and gobco stubs, the planted GOROOT and the logs.

    `gobco` is "binary" (the stub on PATH), "shim" (on PATH as a mise
    shim whose `which` names the stub) or "missing".
    """
    stubs, real, goroot = tmp / "stubs", tmp / "real", tmp / "goroot"
    for d in (stubs, real, goroot / "bin"):
        d.mkdir(parents=True)
    for path, text in (
        (stubs / "go", GO),
        (goroot / "bin" / "go", GO),
        (real / "gobco", GOBCO),
        (stubs / "mise", MISE),
    ):
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)
    shims = {"binary": real / "gobco", "shim": stubs / "mise"}
    if gobco in shims:
        (stubs / "gobco").symlink_to(shims[gobco])
    for name in ("gobco.log", "go.log"):
        (tmp / name).touch()


def plant_tree(tree: Path, pkgs: str, *, go_mod: bool, floor: str | None) -> list[str]:
    """Write one directory per package, go.mod and the floor.

    Returns:
        The paths to track.

    """
    tree.mkdir()
    tracked = []
    for pkg in pkgs.split():
        (tree / pkg).mkdir()
        (tree / pkg / f"{pkg}.go").write_text(f"package {pkg}\n", encoding="utf-8")
        tracked.append(f"{pkg}/{pkg}.go")
    if go_mod:
        (tree / "go.mod").write_text("module example\n\ngo 1.27.0\n", encoding="utf-8")
        tracked.append("go.mod")
    if floor is not None:
        (tree / ".coverage-floor").write_text(floor, encoding="utf-8")
        tracked.append(".coverage-floor")
    return tracked


def path_without_gobco(path: str, tmp: Path) -> list[str]:
    """Hide every gobco on the suite's PATH.

    It may carry one (the belt's lazy pin puts a mise shim for it beside
    the others), and the stubs stand in for it: a directory that holds
    one is mirrored without it, so "missing" is missing and every other
    tool in that directory still resolves.

    Returns:
        The PATH entries, in order.

    """
    entries = []
    for i, entry in enumerate(path.split(os.pathsep)):
        if not (Path(entry) / "gobco").exists():
            entries.append(entry)
            continue
        mirror = tmp / f"path{i}"
        mirror.mkdir()
        for tool in Path(entry).iterdir():
            if tool.name != "gobco":
                (mirror / tool.name).symlink_to(tool)
        entries.append(str(mirror))
    return entries


def measuring_step(task: str) -> str:
    """Name the task that measures, of a coverage task (#1667).

    `coverage:adopt` is a sequence of task references: create the
    floor, `test`, then `coverage:adopt:write`, the measurement, which
    is the step these rows run (#2189).

    Returns:
        The task's name, or its sequence's last step.

    """
    return "coverage:adopt:write" if task == "coverage:adopt" else task


# What a row that names none of them plants.
PLANT_DEFAULTS: Plant = {
    "floor": MAIN + BRANCH,
    "go_mod": True,
    "counts": COUNTS,
    "pkgs": "a b",
    "built": "go1.27.4",
    "running": "go1.27.4",
    "gobco": "binary",
    "fail": "",
    "silent": False,
}


def run_task(
    task: str,
    *,
    env: support.Env,
    task_run: support.TaskRunner,
    **options: Unpack[Plant],
) -> tuple[subprocess.CompletedProcess[str], Path]:
    """Run one task's body in a planted Go tree with stub tools.

    Returns:
        The finished process, and the temporary directory holding the
        tree (`tree/`), the gobco log (`gobco.log`), the go log
        (`go.log`) and the planted GOROOT (`goroot/`).

    """
    facts: Plant = {**PLANT_DEFAULTS, **options}
    tmp = Path(tempfile.mkdtemp())
    tree = tmp / "tree"
    stubs = tmp / "stubs"
    plant_tools(tmp, facts["gobco"])
    tracked = plant_tree(
        tree, facts["pkgs"], go_mod=facts["go_mod"], floor=facts["floor"]
    )
    environ = env()
    inherited = path_without_gobco(environ.get("PATH", ""), tmp)
    environ |= {
        "ORG_BELT_DIR": str(BELT),
        "PATH": os.pathsep.join([str(stubs), *inherited]),
        "STUB_LOG": str(tmp / "gobco.log"),
        "STUB_GO_LOG": str(tmp / "go.log"),
        "STUB_GOROOT": str(tmp / "goroot"),
        "STUB_RUNNING": facts["running"],
        "STUB_BUILT": facts["built"],
        "STUB_PKGS": facts["pkgs"],
        "STUB_COUNTS": facts["counts"],
        "STUB_FAIL": facts["fail"],
        "STUB_LINES": "95.0",
        "STUB_REAL_GOBCO": str(tmp / "real" / "gobco"),
        "ORG_COVERAGE_REPORTS": str(tmp / "reports"),
    }
    if facts["silent"]:
        environ["STUB_SILENT"] = "1"
    subprocess.run([GIT, "init", "-q"], cwd=tree, env=environ, check=True)
    if tracked:
        subprocess.run([GIT, "add", *tracked], cwd=tree, env=environ, check=True)
    as_mise = task_run(measuring_step(task))
    done = subprocess.run(
        as_mise.argv,
        cwd=tree,
        env=environ | as_mise.env,
        capture_output=True,
        text=True,
        check=False,
    )
    return done, tmp


class Plant(TypedDict, total=False):
    """The facts a row may plant: `run_task`'s keyword parameters."""

    floor: str | None
    go_mod: bool
    counts: str
    pkgs: str
    built: str
    running: str
    gobco: str
    fail: str
    silent: bool


class GoBranchCase:
    """Runs a task and removes the planted tree afterwards."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path


@fixture
def go_branch_case(tmp_path: Path) -> GoBranchCase:
    """Give each row its own GoBranchCase.

    Returns:
        The row's GoBranchCase.

    """
    return GoBranchCase(tmp_path)


def go_branch_case_run_task(
    task: str = TASK,
    *,
    env: support.Env,
    task_run: support.TaskRunner,
    **plant: Unpack[Plant],
) -> tuple[subprocess.CompletedProcess[str], Path, list[str]]:
    """Run a task and schedule its tree for removal.

    Returns:
        The finished process, the temporary directory, and one line
        per gobco call: the package, its arguments, and its `go`.

    """
    done, tmp = run_task(task, **plant, env=env, task_run=task_run)
    calls = (tmp / "gobco.log").read_text(encoding="utf-8").splitlines()
    return done, tmp, calls


@pytest.mark.usefixtures("go_branch_case")
def test_a_floor_held(env: support.Env, task_run: support.TaskRunner) -> None:
    """A measurement at or above the line holds it, by name."""
    done, _, _ = go_branch_case_run_task(env=env, task_run=task_run)
    assert done.returncode == 0, done.stderr
    assert f"{TASK}: go-branches holds its floor 80.0 (84%)\n" == done.stdout


@pytest.mark.usefixtures("go_branch_case")
def test_below_the_floor_reds_by_name(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """39 of 50 is 78%, under the 80.0 line: red, naming both numbers."""
    done, _, _ = go_branch_case_run_task(
        counts="a=5/8 b=34/42", env=env, task_run=task_run
    )
    assert done.returncode == 1
    assert not done.stdout
    assert f"{TASK}: go-branches: 78% is below its derived floor 80.0%\n" in done.stderr


@pytest.mark.usefixtures("go_branch_case")
def test_one_package_per_call_with_the_real_go_first(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """Each package is its own gobco call, default mode, real go first."""
    done, tmp, calls = go_branch_case_run_task(env=env, task_run=task_run)
    assert done.returncode == 0, done.stderr
    go = tmp / "goroot" / "bin" / "go"
    both: list[str] = [f"a [] go={go}", f"b [] go={go}"]
    assert both == calls


@pytest.mark.usefixtures("go_branch_case")
def test_a_shim_is_resolved_to_the_binary(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A gobco found as a mise shim runs as the binary `mise which` names."""
    done, tmp, calls = go_branch_case_run_task(gobco="shim", env=env, task_run=task_run)
    assert done.returncode == 0, done.stderr
    go = tmp / "goroot" / "bin" / "go"
    both: list[str] = [f"a [] go={go}", f"b [] go={go}"]
    assert both == calls


@pytest.mark.usefixtures("go_branch_case")
def test_no_go_module_skips_clean(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A tree with no go.mod has no Go condition to measure."""
    done, _, calls = go_branch_case_run_task(go_mod=False, env=env, task_run=task_run)
    assert done.returncode == 0, done.stderr
    assert f"{TASK}: no go.mod, skipped\n" == done.stdout
    assert calls == EMPTY


@pytest.mark.usefixtures("go_branch_case")
def test_no_such_line_skips_clean(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A floor with no go-branches line measures nothing at all."""
    done, _, calls = go_branch_case_run_task(floor=MAIN, env=env, task_run=task_run)
    assert done.returncode == 0, done.stderr
    assert done.stdout == SKIP
    assert calls == EMPTY


@pytest.mark.usefixtures("go_branch_case")
def test_no_floor_file_skips_clean(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A repository that adopted no floor owes no condition figure either."""
    done, _, calls = go_branch_case_run_task(floor=None, env=env, task_run=task_run)
    assert done.returncode == 0, done.stderr
    assert done.stdout == SKIP
    assert calls == EMPTY


@pytest.mark.usefixtures("go_branch_case")
def test_a_build_go_older_than_the_running_go_is_refused(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A gobco built with Go 1.24.13 under Go 1.27.4 is red, unrun."""
    done, tmp, calls = go_branch_case_run_task(
        built="go1.24.13", env=env, task_run=task_run
    )
    assert done.returncode == 1
    assert not done.stdout
    assert (
        f"{TASK}: {tmp}/stubs/gobco was built with go1.24.13, older than the"
        " go1.27.4 it runs under —\n"
        "  rebuild it with the repository's go:\n" + REMEDY
    ) == done.stderr
    assert calls == EMPTY


@pytest.mark.usefixtures("go_branch_case")
def test_an_older_patch_release_is_refused(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """go1.27.3 under go1.27.4 is older too."""
    done, _, calls = go_branch_case_run_task(
        built="go1.27.3", env=env, task_run=task_run
    )
    assert done.returncode == 1
    assert "was built with go1.27.3, older than the go1.27.4" in done.stderr
    assert calls == EMPTY


@pytest.mark.usefixtures("go_branch_case")
def test_an_unreadable_build_go_is_refused(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """No build version reads as older, never as fine."""
    done, _, calls = go_branch_case_run_task(built="", env=env, task_run=task_run)
    assert done.returncode == 1
    assert "was built with an unreadable Go, older than the go1.27.4" in done.stderr
    assert calls == EMPTY


@pytest.mark.usefixtures("go_branch_case")
def test_a_newer_build_go_runs(env: support.Env, task_run: support.TaskRunner) -> None:
    """A build Go later than the running one reads its syntax."""
    done, _, calls = go_branch_case_run_task(
        built="go1.28.0", env=env, task_run=task_run
    )
    assert done.returncode == 0, done.stderr
    assert len(calls) == GO_CALLS


@pytest.mark.usefixtures("go_branch_case")
def test_gobco_missing_reds_with_the_install_line(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """The belt pins it lazy; a missing gobco is named, never skipped."""
    done, _, _ = go_branch_case_run_task(gobco="missing", env=env, task_run=task_run)
    assert done.returncode == 1
    assert (
        f"{TASK}: gobco missing — the belt pins it lazy; install it by name:\n" + REMEDY
    ) == done.stderr


@pytest.mark.usefixtures("go_branch_case")
def test_a_failing_package_reds_by_name(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A suite that fails under gobco is refused, naming the package."""
    done, _, calls = go_branch_case_run_task(fail="a", env=env, task_run=task_run)
    assert done.returncode == 1
    assert not done.stdout
    assert f"{TASK}: gobco failed in a — a suite that does not pass\n" in done.stderr
    assert len(calls) == 1


@pytest.mark.usefixtures("go_branch_case")
def test_no_count_printed_is_refused(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A gobco run that prints no count is refused, never read as 0."""
    done, _, _ = go_branch_case_run_task(silent=True, env=env, task_run=task_run)
    assert done.returncode == 1
    assert f"{TASK}: gobco printed no condition count in a — a\n" in done.stderr


@pytest.mark.usefixtures("go_branch_case")
def test_no_conditions_counted_is_refused(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """0 of 0 is a run that measured nothing, never a 0% to compare."""
    done, _, _ = go_branch_case_run_task(
        counts="a=0/0 b=0/0", env=env, task_run=task_run
    )
    assert done.returncode == 1
    assert f"{TASK}: gobco counted no conditions in any package — a\n" in done.stderr


@pytest.mark.usefixtures("go_branch_case")
def test_a_typed_line_is_refused_as_drift(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A go-branches number typed over its record reds before measuring."""
    typed = MAIN + "# go-branches measured: 82.0\ngo-branches 60.0\n"
    done, _, calls = go_branch_case_run_task(floor=typed, env=env, task_run=task_run)
    assert done.returncode == 1
    assert (
        "go-branches floor 60.0 disagrees with its own record: measured"
        " 82.0 under band 2 and the cap 90 derives 80.0."
    ) in done.stderr
    assert calls == EMPTY


@pytest.mark.usefixtures("go_branch_case")
def test_the_tree_is_left_untouched(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """The leg writes nothing into the tree it measures."""
    done, tmp, _ = go_branch_case_run_task(env=env, task_run=task_run)
    assert done.returncode == 0, done.stderr
    status = subprocess.run(
        [GIT, "ls-files", "--others", "--modified", "--exclude-standard"],
        cwd=tmp / "tree",
        env=env(),
        capture_output=True,
        text=True,
        check=True,
    )
    assert not status.stdout


@pytest.mark.usefixtures("go_branch_case")
def test_check_measures_statements_beside_a_go_branches_line(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A committed go-branches line changes nothing the gate runs."""
    done, tmp, calls = go_branch_case_run_task(
        "coverage:check", env=env, task_run=task_run
    )
    assert done.returncode == 0, done.stderr
    assert (
        "coverage:check: go leg holds its floor 90.0 (95.0%)\n"
        f"coverage:check: upload {tmp / 'reports' / 'coverage.txt'}\n"
    ) == done.stdout
    assert calls == EMPTY


@pytest.mark.usefixtures("go_branch_case")
def test_adopt_writes_a_derived_go_branches_line(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """Both legs measured; the file parses with the line derived."""
    done, tmp, calls = go_branch_case_run_task(
        "coverage:adopt", floor=None, env=env, task_run=task_run
    )
    assert done.returncode == 0, done.stderr
    assert (
        "coverage-floor: adopted .coverage-floor: go 90 (measured 95.0),"
        " go-branches 82.0 (measured 84.0)\n"
    ) in done.stdout
    parsed, problems = cf.parse(
        (tmp / "tree" / ".coverage-floor").read_text(encoding="utf-8")
    )
    assert problems == EMPTY
    if parsed is None:
        pytest.fail("the adopted .coverage-floor did not parse")
    assert (
        cf.Held(Decimal("82.0"), Decimal("84.0"), None) == parsed.floors["go-branches"]
    )
    assert len(calls) == GO_CALLS


@pytest.mark.usefixtures("go_branch_case")
def test_adopt_cannot_lower_the_go_branches_line(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """Below its floor, nothing is written."""
    done, tmp, _ = go_branch_case_run_task(
        "coverage:adopt", counts="a=5/8 b=34/42", env=env, task_run=task_run
    )
    assert done.returncode == 1
    assert (
        "coverage:adopt:write: go-branches: measured 78.0% is below its floor 80.0%."
        in done.stderr
    )
    assert (tmp / "tree" / ".coverage-floor").read_text(
        encoding="utf-8"
    ) == MAIN + BRANCH


@pytest.mark.usefixtures("go_branch_case")
def test_adopt_with_gobco_missing_writes_nothing(
    env: support.Env, task_run: support.TaskRunner
) -> None:
    """A Go tree's adoption owes the line; a missing gobco is red."""
    done, tmp, _ = go_branch_case_run_task(
        "coverage:adopt", floor=None, gobco="missing", env=env, task_run=task_run
    )
    assert done.returncode == 1
    assert "coverage:adopt:write: gobco missing — the belt pins it lazy" in done.stderr
    assert not (tmp / "tree" / ".coverage-floor").exists()
