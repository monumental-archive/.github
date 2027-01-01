"""coverage_go_branches's helpers, shared by both suites (#2706).

tests/unit/test_coverage_go_branches.py and its tests/repo twin import
them from here: a helper two suites need lives in tests/support.
"""

import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict, Unpack

from tests.support import shared as support

if TYPE_CHECKING:
    from tests.support import standins

# What a row expects of the call log (or of the parse's problems),
# named so the expected list carries its element type.
EMPTY: list[str] = []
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
# The floor coverage:adopt's `start` leaves for its `write`: empty, and
# not tracked.
STARTED = ""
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
printf '%s\\n' "${GIT_DIR:-}" "${GIT_INDEX_FILE:-}" > "${STUB_LOG}.git"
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
# (belt/mise_tasks.py) lists no task, an install brings nothing, and
# anything else is refused, as a shim run would be.
MISE = """\
#!/usr/bin/env bash
case "$*" in
  "which go") command -v go ;;
  "which gobco") printf '%s\\n' "${STUB_REAL_GOBCO}" ;;
  "tasks ls --hidden --json") echo "[]" ;;
  "install "*) ;;
  *) echo "mise ERROR shim refused: $*" >&2; exit 2 ;;
esac
"""


def plant_tools(store: standins.Store, tmp: Path, gobco: str, go: str) -> None:
    """Plant the go and gobco stubs, the planted GOROOT and the logs.

    `gobco` is "binary" (the stub on PATH), "shim" (on PATH as a mise
    shim whose `which` names the stub) or "missing". `go` is "both" (on
    PATH and in the GOROOT), "path" (on PATH alone) or "missing".
    """
    stubs, real, goroot = tmp / "stubs", tmp / "real", tmp / "goroot"
    gos = {
        "both": [stubs / "go", goroot / "bin" / "go"],
        "path": [stubs / "go"],
        "missing": [],
    }
    for path in gos[go]:
        store.plant(path, GO)
    store.plant(real / "gobco", GOBCO)
    store.plant(stubs / "mise", MISE)
    shims = {"binary": real / "gobco", "shim": stubs / "mise"}
    if gobco in shims:
        (stubs / "gobco").symlink_to(shims[gobco])
    for name in ("gobco.log", "go.log"):
        (tmp / name).touch()


def plant_tree(tree: Path, pkgs: str, *, go_mod: bool, floor: str | None) -> list[str]:
    """Write one directory per package, go.mod and the floor.

    Returns:
        The paths to track: a floor among them unless it is `STARTED`.

    """
    tree.mkdir()
    (tree / "mise.go.toml").touch()
    tracked = ["mise.go.toml"]
    for pkg in pkgs.split():
        (tree / pkg).mkdir()
        (tree / pkg / f"{pkg}.go").write_text(f"package {pkg}\n")
        tracked.append(f"{pkg}/{pkg}.go")
    if go_mod:
        (tree / "go.mod").write_text("module example\n\ngo 1.27.0\n")
        tracked.append("go.mod")
    if floor is not None:
        (tree / ".coverage-floor").write_text(floor)
    if floor:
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


def planted(
    store: standins.Store, tmp: Path, path: str, **options: Unpack[Plant]
) -> dict[str, str]:
    """Plant a Go tree and stub tools under `tmp`, the tree's index included.

    Returns:
        What the run's environment gains: the stubs first on a PATH
        (`path`, with no other go or gobco) and the stubs' facts.

    """
    facts: Plant = {**PLANT_DEFAULTS, **options}
    root = tmp / "tree"
    plant_tools(store, tmp, facts["gobco"], facts["go"])
    tracked = plant_tree(
        root, facts["pkgs"], go_mod=facts["go_mod"], floor=facts["floor"]
    )
    inherited = path_without_go(path, tmp)
    real = tmp / "real" / "gobco"
    added = {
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
