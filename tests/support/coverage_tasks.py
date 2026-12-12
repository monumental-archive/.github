"""coverage_tasks's helpers, shared by both suites (#2706).

tests/unit/test_coverage_tasks.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

import os
import subprocess
from decimal import Decimal
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    coverage_check,
    coverage_floor,
    coverage_measure,
    gate_cache_key,
    launcher,
    pytest_env,
)
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


class Measured(NamedTuple):
    """One in-process measurement: its status and what it printed."""

    returncode: int
    stdout: str
    stderr: str


def stable_digest() -> str:
    """Name the stand-in `rustc` under `stable`, as a directory does (#1877).

    Returns:
        The directory digest of what it prints when RUSTUP_TOOLCHAIN
        is `stable`, the toolchain the rows set.

    """
    return gate_cache_key.directory_digest(support.rustc_verbose("stable"))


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
) -> Measured:
    """Run coverage:check's one command in this process, in a planted tree.

    As mise/tasks/coverage/check does (#2706): `belt coverage-check`,
    MISE_TASK_NAME the task's, as mise names it.

    Returns:
        The status and the two streams.

    """
    in_tree(tree, environ | {"MISE_TASK_NAME": "coverage:check"}, monkeypatch)
    capfd.readouterr()
    status = launcher.ended(lambda: coverage_check.main([]))
    out, err = capfd.readouterr()
    return Measured(status, out, err)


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
