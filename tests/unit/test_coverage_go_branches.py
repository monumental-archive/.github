"""`belt coverage-go-branches` in this process: the Go condition floor (#1546).

`audit:coverage-go-branches` holds the `go-branches` line of
`.coverage-floor` on the Monday cron, measured with gobco by
`belt coverage-go-branches` (belt/coverage_go_branches.py), whose task's
file is this one command (#2706); `coverage:adopt` writes that line.
These rows call its `main` in this process from a planted git tree, the
floor read for real through coverage_floor.py. Only `go` and `gobco` are
stubs, and no row runs gobco or a Go suite. The rows that run the
coverage tasks' files on the same stubs are
tests/repo/test_coverage_go_branches.py's.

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
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypedDict, Unpack

import pytest

from belt import coverage_go_branches, launcher, tree
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable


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

# A go-branches line held at 0.0, measured 2.0: any figure holds it.
LOW = """\
# go-branches measured: 2.0
go-branches 0.0
"""
HELD = f"{TASK}: go-branches holds its floor 80.0 (84%)\n"

# Two packages, 42 of 50 conditions taken both ways: 84%.
COUNTS = "a=5/8 b=37/42"

GO = """\
#!/usr/bin/env bash
echo "go $*" >> "${STUB_GO_LOG}"
case "$1 $2" in
  "env GOROOT") echo "${STUB_GOROOT}" ;;
  "env GOVERSION") echo "${STUB_RUNNING}" ;;
  "version -m")
    printf '{"GoVersion": "%s", "Path": "github.com/rillig/gobco"}\\n' \\
      "${STUB_BUILT}"
    ;;
  "list -f")
    [[ -z ${STUB_LIST_FAIL:-} ]] || exit 3
    # Asked for each package's directory, under the toolchain's PATH.
    [[ "$3 $4" == "{{.Dir}} ./..." ]] || exit 4
    [[ $(command -v go) == "${STUB_GOROOT}/bin/go" ]] || exit 5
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
case "${STUB_REPORT:-}" in
  silent) ;;
  twice) printf 'Condition coverage: %s\n' "${count}" "${count}" ;;
  bare) echo "Condition coverage:" ;;
  *) echo "Condition coverage: ${count}" ;;
esac
"""

# mise's shim: `which gobco` names the real binary, the task query
# (belt/mise_tasks.py) lists no task, and anything else is refused, as
# a shim run would be.
MISE = """\
#!/usr/bin/env bash
case "$*" in
  "which gobco") printf '%s\\n' "${STUB_REAL_GOBCO}" ;;
  "tasks ls --hidden --json") echo "[]" ;;
  *) echo "mise ERROR shim refused: $*" >&2; exit 2 ;;
esac
"""


def plant_tools(tmp: Path, gobco: str, go: str = "both") -> None:
    """Write the go and gobco stubs, the planted GOROOT and the logs.

    `gobco` is "binary" (the stub on PATH), "shim" (on PATH as a mise
    shim whose `which` names the stub) or "missing". `go` is "both" (on
    PATH and in the GOROOT), "path" (on PATH alone) or "missing".
    """
    stubs, real, goroot = tmp / "stubs", tmp / "real", tmp / "goroot"
    for d in (stubs, real, goroot / "bin"):
        d.mkdir(parents=True)
    gos = {
        "both": [stubs / "go", goroot / "bin" / "go"],
        "path": [stubs / "go"],
        "missing": [],
    }
    for path, text in (
        *((each, GO) for each in gos[go]),
        (real / "gobco", GOBCO),
        (stubs / "mise", MISE),
    ):
        path.write_text(text)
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
        (tree / pkg / f"{pkg}.go").write_text(f"package {pkg}\n")
        tracked.append(f"{pkg}/{pkg}.go")
    if go_mod:
        (tree / "go.mod").write_text("module example\n\ngo 1.27.0\n")
        tracked.append("go.mod")
    if floor is not None:
        (tree / ".coverage-floor").write_text(floor)
        tracked.append(".coverage-floor")
    return tracked


HIDDEN = ("gobco", "go")


def path_without_go(path: str, tmp: Path) -> list[str]:
    """Hide every gobco and go on the suite's PATH.

    It may carry them (the belt's lazy pin puts a mise shim for gobco
    beside the others), and the stubs stand in for them: a directory
    that holds one is mirrored without it, so "missing" is missing and
    every other tool in that directory still resolves.

    Returns:
        The PATH entries, in order.

    """
    entries = []
    for i, entry in enumerate(path.split(os.pathsep)):
        if not any((Path(entry) / name).exists() for name in HIDDEN):
            entries.append(entry)
            continue
        mirror = tmp / f"path{i}"
        mirror.mkdir()
        for tool in Path(entry).iterdir():
            if tool.name not in HIDDEN:
                (mirror / tool.name).symlink_to(tool)
        entries.append(str(mirror))
    return entries


# What a row that names none of them plants.
PLANT_DEFAULTS: Plant = {
    "floor": MAIN + BRANCH,
    "go_mod": True,
    "counts": COUNTS,
    "pkgs": "a b",
    "built": "go1.27.4",
    "running": "go1.27.4",
    "gobco": "binary",
    "go": "both",
    "fail": "",
    "report": "",
    "list_fail": False,
    "real_gobco": True,
}


def planted(tmp: Path, path: str, **options: Unpack[Plant]) -> dict[str, str]:
    """Plant a Go tree and stub tools under `tmp`, the tree's index included.

    Returns:
        What the run's environment gains: the stubs first on a PATH
        (`path`, with no other go or gobco) and the stubs' facts.

    """
    facts: Plant = {**PLANT_DEFAULTS, **options}
    root = tmp / "tree"
    plant_tools(tmp, facts["gobco"], facts["go"])
    tracked = plant_tree(
        root, facts["pkgs"], go_mod=facts["go_mod"], floor=facts["floor"]
    )
    inherited = path_without_go(path, tmp)
    real = tmp / "real" / "gobco"
    added = {
        "ORG_BELT_DIR": str(tree.MISE),
        "PATH": os.pathsep.join([str(tmp / "stubs"), *inherited]),
        "STUB_LOG": str(tmp / "gobco.log"),
        "STUB_GO_LOG": str(tmp / "go.log"),
        "STUB_GOROOT": str(tmp / "goroot"),
        "STUB_RUNNING": facts["running"],
        "STUB_BUILT": facts["built"],
        "STUB_PKGS": facts["pkgs"],
        "STUB_COUNTS": facts["counts"],
        "STUB_FAIL": facts["fail"],
        "STUB_REPORT": facts["report"],
        "STUB_LIST_FAIL": "1" if facts["list_fail"] else "",
        "STUB_LINES": "95.0",
        "STUB_REAL_GOBCO": str(real) if facts["real_gobco"] else "",
        "ORG_COVERAGE_REPORTS": str(tmp / "reports"),
    }
    git = support.environment()
    subprocess.run(["git", "init", "-q"], cwd=root, env=git, check=True)
    if tracked:
        subprocess.run(["git", "add", *tracked], cwd=root, env=git, check=True)
    return added


class Plant(TypedDict, total=False):
    """The facts a row may plant: `run_task`'s keyword parameters."""

    floor: str | None
    go_mod: bool
    counts: str
    pkgs: str
    built: str
    running: str
    gobco: str
    go: str
    fail: str
    report: str
    list_fail: bool
    real_gobco: bool


class Measured(TypedDict):
    """What one in-process run of the command left."""

    status: int
    out: str
    err: str
    tmp: Path
    calls: list[str]


class Run(Protocol):
    """The command, run in a row's own planted tree."""

    def __call__(self, **plant: Unpack[Plant]) -> Measured:
        """Plant, run, and read what it left."""
        ...


def measure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
    **plant: Unpack[Plant],
) -> Measured:
    """Run `belt coverage-go-branches` in process, in a planted Go tree.

    Ended as the launcher ends it, so a refusal is its finding.

    Returns:
        Its status, stdout and stderr, the temporary directory, and one
        line per gobco call: the package, its arguments, and its `go`.

    """
    added = planted(tmp_path, os.environ.get("PATH", ""), **plant)
    for name, value in added.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(tmp_path / "tree")
    as_task(TASK)
    status = launcher.ended(lambda: coverage_go_branches.main([]))
    out, err = capfd.readouterr()
    calls = (tmp_path / "gobco.log").read_text().splitlines()
    return {"status": status, "out": out, "err": err, "tmp": tmp_path, "calls": calls}


@pytest.fixture
def run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> Run:
    """Give a row the command, run in its own planted tree.

    Returns:
        The runner: `run(**plant)`.

    """

    def ran(**plant: Unpack[Plant]) -> Measured:
        return measure(tmp_path, monkeypatch, capfd, as_task, **plant)

    return ran


def test_below_the_floor_is_red_by_name(run: Run) -> None:
    """39 of 50 is 78%, under the 80.0 line: red, naming both numbers."""
    done = run(counts="a=5/8 b=34/42")
    assert (done["status"], done["out"]) == (1, "")
    assert done["err"].endswith(
        "Condition coverage: 34/42\n"
        f"{TASK}: go-branches: 78% is below its derived floor 80.0%\n"
    )


@pytest.mark.parametrize(
    ("plant", "said"),
    [
        pytest.param({"go_mod": False}, f"{TASK}: no go.mod, skipped\n", id="go.mod"),
        pytest.param({"floor": MAIN}, SKIP, id="no line"),
        pytest.param({"floor": None}, SKIP, id="no floor"),
    ],
)
def test_a_tree_the_audit_does_not_apply_to_skips_unmeasured(
    run: Run, plant: Plant, said: str
) -> None:
    """No go.mod tracked, or a floor with no go-branches line: nothing run."""
    done = run(**plant)
    assert (done["status"], done["out"], done["err"], done["calls"]) == (
        0,
        said,
        "",
        EMPTY,
    )


def test_a_typed_line_is_refused_as_drift(run: Run) -> None:
    """A go-branches number typed over its record reds before measuring."""
    done = run(floor=MAIN + "# go-branches measured: 82.0\ngo-branches 60.0\n")
    assert (done["status"], done["out"], done["calls"]) == (1, "", EMPTY)
    assert (
        "go-branches floor 60.0 disagrees with its own record: measured"
        " 82.0 under band 2 and the cap 90 derives 80.0."
    ) in done["err"]


def test_one_gobco_call_per_package_under_the_real_go(run: Run) -> None:
    """42 of 50 is 84; each package its own gobco call, real go first."""
    done = run()
    go = done["tmp"] / "goroot" / "bin" / "go"
    both: list[str] = [f"a [] go={go}", f"b [] go={go}"]
    assert (done["status"], done["out"], done["calls"]) == (0, HELD, both)


def test_a_fraction_is_printed_as_awk_printed_it(run: Run) -> None:
    """1 of 3 is printed to 16 significant digits, as `%.16g` did."""
    done = run(counts="a=1/3", pkgs="a", floor=MAIN + LOW)
    assert (done["status"], done["out"]) == (
        0,
        f"{TASK}: go-branches holds its floor 0.0 (33.33333333333334%)\n",
    )


def test_gobcos_own_output_goes_to_stderr(run: Run) -> None:
    """Only the audit's line is on stdout; gobco's report is on stderr."""
    done = run()
    assert done["out"] == HELD
    assert "ok  \texample/a\t0.1s\n\nCondition coverage: 5/8\n" in done["err"]


def test_a_shim_is_resolved_to_the_binary(run: Run) -> None:
    """A gobco found as a mise shim runs as the binary `mise which` names."""
    done = run(gobco="shim")
    go = done["tmp"] / "goroot" / "bin" / "go"
    both: list[str] = [f"a [] go={go}", f"b [] go={go}"]
    assert (done["status"], done["calls"]) == (0, both)


def test_a_shim_naming_no_binary_is_refused(run: Run) -> None:
    """A shim whose `mise which` names nothing is red, unrun."""
    done = run(gobco="shim", real_gobco=False)
    want = (
        f"{TASK}: gobco resolves to a mise shim and `mise which gobco` names"
        " no binary\n"
    )
    assert (done["status"], done["out"], done["err"], done["calls"]) == (
        1,
        "",
        want,
        EMPTY,
    )


def test_go_missing_is_refused(run: Run) -> None:
    """No go on PATH: red, naming the pin."""
    done = run(go="missing")
    want = f"{TASK}: go.mod present but go missing — pin go in mise.toml\n"
    assert (done["status"], done["out"], done["err"]) == (1, "", want)


def test_a_go_other_than_the_toolchains_is_refused(run: Run) -> None:
    """GOROOT's bin holds no go, so PATH's would run: red, naming both."""
    done = run(go="path")
    tmp = done["tmp"]
    want = f"{TASK}: go resolves to {tmp}/stubs/go, not {tmp}/goroot/bin/go\n"
    assert (done["status"], done["err"], done["calls"]) == (1, want, EMPTY)


def test_gobco_missing_reds_with_the_install_line(run: Run) -> None:
    """The belt pins it lazy; a missing gobco is named, never skipped."""
    done = run(gobco="missing")
    want = (
        f"{TASK}: gobco missing — the belt pins it lazy; install it by name:\n" + REMEDY
    )
    assert (done["status"], done["out"], done["err"]) == (1, "", want)


@pytest.mark.parametrize("built", ["go1.24.13", "go1.27.3"])
def test_a_build_go_older_than_the_running_go_is_refused(run: Run, built: str) -> None:
    """An older minor or patch release is red, unrun."""
    done = run(built=built)
    want = (
        f"{TASK}: {done['tmp']}/stubs/gobco was built with {built}, older"
        " than the go1.27.4 it runs under —\n"
        "  rebuild it with the repository's go:\n" + REMEDY
    )
    assert (done["status"], done["out"], done["err"], done["calls"]) == (
        1,
        "",
        want,
        EMPTY,
    )


def test_a_build_with_no_readable_go_is_refused(run: Run) -> None:
    """A `GoVersion` that is no Go release is no build information, unrun."""
    done = run(built="")
    want = (
        f"{TASK}: {done['tmp']}/stubs/gobco carries no Go build information —"
        " rebuild it with the repository's go:\n" + REMEDY
    )
    assert (done["status"], done["out"], done["err"], done["calls"]) == (
        1,
        "",
        want,
        EMPTY,
    )


@pytest.mark.parametrize("built", ["go1.27.4", "go1.28.0"])
def test_a_build_go_as_new_or_newer_runs(run: Run, built: str) -> None:
    """A build Go equal to or later than the running one reads its syntax."""
    done = run(built=built)
    assert (done["status"], len(done["calls"])) == (0, 2)


def test_a_failing_go_list_is_refused(run: Run) -> None:
    """A package list go cannot give is red with go's status, unrun."""
    done = run(list_fail=True)
    assert (done["status"], done["out"], done["err"], done["calls"]) == (
        1,
        "",
        f"{TASK}: go list exited 3\n",
        EMPTY,
    )


def test_a_failing_package_reds_by_name(run: Run) -> None:
    """A suite that fails under gobco is refused, naming the package."""
    done = run(fail="a")
    assert (done["status"], done["out"], len(done["calls"])) == (1, "", 1)
    assert done["err"].endswith(
        "go test .: exit status 1\n\nCondition coverage: 5/8\n"
        f"{TASK}: gobco failed in a — a suite that does not pass\n"
        "  under measurement cannot measure a floor\n"
    )


@pytest.mark.parametrize("report", ["silent", "twice", "bare"])
def test_a_report_without_one_count_is_refused(run: Run, report: str) -> None:
    """No count, two, or an empty one: refused, never read as a figure."""
    done = run(report=report)
    assert (done["status"], done["out"], len(done["calls"])) == (1, "", 1)
    assert done["err"].endswith(
        f"{TASK}: gobco printed no condition count in a — a\n"
        "  measurement that reads nothing must not become a floor\n"
    )


@pytest.mark.parametrize(("counts", "pkgs"), [("a=x/8", "a"), ("a=5/", "a")])
def test_a_count_that_is_not_two_numbers_is_refused(
    run: Run, counts: str, pkgs: str
) -> None:
    """`x/8` or `5/` is no count."""
    done = run(counts=counts, pkgs=pkgs)
    assert (done["status"], done["out"]) == (1, "")
    assert f"{TASK}: gobco printed no condition count in a — a\n" in done["err"]


@pytest.mark.parametrize(("counts", "pkgs"), [("a=0/0 b=0/0", "a b"), ("", "")])
def test_no_conditions_counted_is_refused(run: Run, counts: str, pkgs: str) -> None:
    """0 of 0, or no package at all, measured nothing: never 0%."""
    done = run(counts=counts, pkgs=pkgs)
    assert (done["status"], done["out"]) == (1, "")
    assert done["err"].endswith(
        f"{TASK}: gobco counted no conditions in any package — a\n"
        "  measurement that reads nothing must not become a floor\n"
    )


def test_the_tree_is_left_untouched(run: Run) -> None:
    """The leg writes nothing into the tree it measures."""
    done = run()
    status = subprocess.run(
        ["git", "ls-files", "--others", "--modified", "--exclude-standard"],
        cwd=done["tmp"] / "tree",
        capture_output=True,
        text=True,
        check=True,
    )
    assert (done["status"], status.stdout) == (0, "")


def test_an_argument_is_refused(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes none: argparse's usage, status 2."""
    with pytest.raises(SystemExit) as stopped:
        coverage_go_branches.main(["audit:coverage-go-branches"])
    assert stopped.value.code == support.USAGE
    assert "usage: belt coverage-go-branches [-h]" in capfd.readouterr().err


def test_the_help_names_the_command_and_its_purpose(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`--help` opens with the module's first line, status 0."""
    with pytest.raises(SystemExit) as stopped:
        coverage_go_branches.main(["--help"])
    assert stopped.value.code == 0
    assert capfd.readouterr().out.startswith(
        "usage: belt coverage-go-branches [-h]\n\n"
        "Measure Go condition coverage with gobco: the `go-branches` leg (#1546).\n"
    )
