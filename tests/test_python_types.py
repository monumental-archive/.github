"""lint:python-types runs mypy on the belt's terms (#1604).

Each row plants a git tree and a belt directory (the canon's `mise/`
and `belt/`, linked), then calls `belt python-types` in this process
from the tree. The STUB rows put a `mypy` on PATH that records its
arguments and prints and exits as the row says: they hold the
command's wiring, which mypy cannot see. The REAL rows run the belt's
pinned mypy over planted files, for what the delivered config makes
mypy refuse; they run where that mypy is installed and skip where the
gate disables it: a tree with no tracked `.py` or `.pyi`, by its
gate-tools row. Two rows run the task's own file, as mise does.
"""

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, TypedDict, Unpack

import pytest

from belt import decoded, python_roots, python_types, python_types_seams
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the command, whose name its findings carry (#1934).
TASK = "lint:python-types"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


BELT = support.MISE
LABEL = TASK
# What the seam guard says of every type-ignore comment, coded or bare.
IGNORED = "`# type: ignore` hides a finding; type the code instead"

# The line the stub ends each run's arguments with, so a row reads how
# many times mypy was asked and with what.
RUN_END = "--end-of-run--"

STUB = """\
#!/usr/bin/env bash
if [[ ${1:-} == --version ]]; then
  [[ -z ${STUB_NO_VERSION:-} ]] || exit 1
  echo "${STUB_VERSION_LINE:-mypy ${STUB_VERSION} (compiled: yes)}"
  exit "${STUB_VERSION_RC:-0}"
fi
{
  printf '%s\\n' "$@"
  echo "${RUN_END}"
} >> "${STUB_LOG}"
out=${STUB_OUT:-}
[[ -z ${out} ]] || printf '%s\\n' "${out//@CFG@/$2}"
exit "${STUB_RC:-0}"
"""


def belt_config() -> dict[str, object]:
    """Read the belt's config.

    Returns:
        mise/config.toml, decoded.

    """
    return decoded.load_toml((BELT / "config.toml").read_bytes())


def pinned() -> str:
    """Read the belt's mypy pin.

    Returns:
        The version `pipx:mypy` is pinned at.

    Raises:
        TypeError: the config has no tools table.

    """
    tools = belt_config()["tools"]
    if not isinstance(tools, dict):
        msg = "mise/config.toml has no [tools]"
        raise TypeError(msg)
    return str(tools["pipx:mypy"])


def real_mypy() -> bool:
    """Say whether this machine has the belt's pinned mypy.

    Returns:
        True when the mypy on PATH names the pin.

    """
    if support.optional_tool("mypy") is None:
        return False
    done = subprocess.run(["mypy", "--version"], capture_output=True, text=True)
    return done.stdout.split()[1:2] == [pinned()]


# Each looked up once, at import, as the skip decorators they replace did.
MYPY = real_mypy()
HYPOTHESIS = support.optional_tool("pytest")


@dataclass(frozen=True)
class Run:
    """What one run of the command left: status, output, each mypy run's args."""

    returncode: int
    stdout: str
    stderr: str
    runs: list[list[str]]


class Running(TypedDict, total=False):
    """What a row plants around its files, each with its default."""

    missing: tuple[str, ...]
    stub: dict[str, str] | None
    stale_venv: bool
    bare: bool


class Typed(Protocol):
    """The `typed` fixture: run the command over planted files."""

    def __call__(self, files: dict[str, str], **options: Unpack[Running]) -> Run:
        """Plant the files and run the command."""
        ...


@dataclass(frozen=True)
class Planted:
    """A planted tree, its belt, and what a run's environment adds."""

    tree: Path
    belt: Path
    log: Path
    overrides: dict[str, str]


def plant(
    root: Path,
    files: dict[str, str],
    *,
    belt: support.Belt,
    env: support.Env,
    **options: Unpack[Running],
) -> Planted:
    """Plant a tracked tree and a belt under `root`.

    `files` are written and tracked. The belt is the whole one, less
    the files `missing` names. With `bare`, PATH is one empty directory.
    With `stub`, a stub mypy leads PATH and
    `stub` is its environment; without, PATH is the suite's. With
    `stale_venv` (and `stub`), a `pytest` entry point with no
    interpreter beside it leads PATH too: a venv left on a removed
    Python.

    Returns:
        The tree, the belt, the stub's log, and the overrides a run's
        environment takes.

    """
    tree = root / "repo"
    tree.mkdir()
    for name, text in files.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text)
    belt_dir = belt(root / "belt")
    for name in options.get("missing", ()):
        (belt_dir / name).unlink()
    overrides = {"ORG_BELT_DIR": str(belt_dir), "ORG_PYTHON": sys.executable}
    environ = env(**overrides)
    subprocess.run(["git", "init", "-q"], cwd=tree, env=environ, check=True)
    subprocess.run(["git", "add", "-A"], cwd=tree, env=environ, check=True)
    log = root / "stub.log"
    if options.get("bare"):
        (root / "bin").mkdir()
        overrides["PATH"] = str(root / "bin")
    stub = options.get("stub")
    if stub is not None:
        bindir = root / "bin"
        bindir.mkdir()
        (bindir / "mypy").write_text(STUB)
        (bindir / "mypy").chmod(0o755)
        if options.get("stale_venv"):
            (bindir / "pytest").write_text("#!/bin/sh\n")
            (bindir / "pytest").chmod(0o755)
        overrides["PATH"] = f"{bindir}{os.pathsep}{environ['PATH']}"
        overrides |= {
            "STUB_LOG": str(log),
            "STUB_VERSION": pinned(),
            "RUN_END": RUN_END,
            **stub,
        }
    return Planted(tree, belt_dir, log, overrides)


def ran(planted: Planted, returncode: int, stdout: str, stderr: str) -> Run:
    """Read what a run left, the belt's path written `<belt>`.

    Returns:
        The status, both streams and each mypy run's arguments.

    """
    belt_dir = str(planted.belt)
    logged = planted.log.read_text() if planted.log.exists() else ""
    runs: list[list[str]] = [[]]
    for line in logged.replace(belt_dir, "<belt>").splitlines():
        if line == RUN_END:
            runs.append([])
        else:
            runs[-1].append(line)
    return Run(
        returncode=returncode,
        stdout=stdout.replace(belt_dir, "<belt>"),
        stderr=stderr.replace(belt_dir, "<belt>"),
        runs=runs[:-1],
    )


@fixture
def typed(
    belt: support.Belt,
    env: support.Env,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Typed:
    """Give a row the command, called in process from a planted tree.

    Returns:
        The runner: `typed(files, stub={...})`.

    """

    def call(files: dict[str, str], **options: Unpack[Running]) -> Run:
        planted = plant(tmp_path, files, belt=belt, env=env, **options)
        for name, value in planted.overrides.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(planted.tree)
        status = python_types.main([])
        out, err = capfd.readouterr()
        return ran(planted, status, out, err)

    return call


def run_task(
    files: dict[str, str],
    *,
    belt: support.Belt,
    env: support.Env,
    task_run: support.TaskRunner,
    tmp_path: Path,
    **options: Unpack[Running],
) -> Run:
    """Run the task's own file in a planted tree, as mise does.

    Returns:
        The run's exit status, output and the stub's arguments.

    """
    planted = plant(tmp_path, files, belt=belt, env=env, **options)
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=planted.tree,
        env=env(**planted.overrides) | as_mise.env,
        capture_output=True,
        text=True,
    )
    return ran(planted, done.returncode, done.stdout, done.stderr)


CLEAN = {"a.py": "X: int = 1\n"}


# The task's own file, as mise runs it: the one belt start.
def test_the_task_file_skips_no_python_clean(
    belt: support.Belt,
    env: support.Env,
    task_run: support.TaskRunner,
    tmp_path: Path,
) -> None:
    """A tree with no .py or .pyi skips in the file, and mypy is never asked."""
    done = run_task(
        {"README.md": "x\n"},
        stub={},
        belt=belt,
        env=env,
        task_run=task_run,
        tmp_path=tmp_path,
    )
    assert (done.returncode, done.stderr) == (0, "")
    assert f"{LABEL}: no Python tracked, skipped\n" == done.stdout
    assert list[list[str]]() == done.runs


def test_the_task_file_passes_the_belt_config(
    belt: support.Belt,
    env: support.Env,
    task_run: support.TaskRunner,
    tmp_path: Path,
) -> None:
    """The stub gets --config-file <belt>/mypy.ini and every tracked file."""
    done = run_task(
        {**CLEAN, "mypy.ini": "[mypy]\nignore_errors = True\n"},
        stub={},
        belt=belt,
        env=env,
        task_run=task_run,
        tmp_path=tmp_path,
    )
    assert done.returncode == 0, done.stderr
    [args] = done.runs
    assert args[:2] == ["--config-file", "<belt>/mypy.ini"]
    assert args[4:] == ["a.py"]
    assert f"{LABEL}: 1 file(s) clean under mypy {pinned()}\n" == done.stdout


# The command's own decisions, with a stub mypy.
def test_a_vendored_file_is_not_checked(typed: Typed) -> None:
    """A file under `vendor/` is not the repository's: not asked of mypy."""
    done = typed({**CLEAN, "vendor/lib.py": "X = f(\n"}, stub={})
    assert done.returncode == 0, done.stderr
    [args] = done.runs
    assert args[4:] == ["a.py"]


def test_a_stub_file_is_checked(typed: Typed) -> None:
    """A tracked `.pyi` is Python too."""
    done = typed({"a.pyi": "X: int\n"}, stub={})
    assert done.returncode == 0, done.stderr
    [args] = done.runs
    assert args[4:] == ["a.pyi"]


def test_no_mypy_is_red(typed: Typed) -> None:
    """Python tracked and no mypy on PATH: red by name, with the fix."""
    done = typed(CLEAN, bare=True)
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr == (
        f"{LABEL}: Python tracked but mypy is missing — the belt pins"
        " pipx:mypy; run: mise install\n"
    )


def test_a_pytest_venv_with_no_interpreter_is_red(typed: Typed) -> None:
    """The tool venv mypy would read has no python: refused (#1788)."""
    done = typed(CLEAN, stub={}, stale_venv=True)
    assert done.returncode == 1
    assert re.search(
        rf"\A{LABEL}: pytest runs on 'no interpreter' but the suite's"
        r" python3 is '3\.[^']+' — the tool venv must be built on the"
        r" belt's python pin \(reinstall: mise install -f pipx:pytest\)\n\Z",
        done.stderr,
    )
    assert list[list[str]]() == done.runs


def test_a_mypy_that_is_not_the_pin_is_red(typed: Typed) -> None:
    """A stale install is named with the pin, before it checks anything."""
    done = typed(CLEAN, stub={"STUB_VERSION": "0.0.1"})
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: mypy 0.0.1 is running but the belt pins '{pinned()}'\n"
        "  reinstall: mise install -f pipx:mypy\n"
    )
    assert list[list[str]]() == done.runs


def test_a_mypy_that_names_no_version_is_red(typed: Typed) -> None:
    """`mypy --version` failing is a mypy that is not the pin."""
    done = typed(CLEAN, stub={"STUB_NO_VERSION": "1"})
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: mypy unknown is running but the belt pins '{pinned()}'\n"
        "  reinstall: mise install -f pipx:mypy\n"
    )
    assert list[list[str]]() == done.runs


@pytest.mark.parametrize(
    ("stub", "named"),
    [
        pytest.param({"STUB_VERSION_LINE": "mypy"}, "unknown", id="no version word"),
        pytest.param(
            {"STUB_VERSION_LINE": "mypy 0.0.1"}, "0.0.1", id="two words, the second"
        ),
        pytest.param({"STUB_VERSION_RC": "1"}, "unknown", id="a failing --version"),
    ],
)
def test_the_version_is_the_second_word_of_a_clean_answer(
    typed: Typed, stub: dict[str, str], named: str
) -> None:
    """`mypy --version` names its version second, and only when it exits 0."""
    done = typed(CLEAN, stub=stub)
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: mypy {named} is running but the belt pins '{pinned()}'\n"
        "  reinstall: mise install -f pipx:mypy\n"
    )


def test_a_version_of_two_words_is_the_pin(typed: Typed) -> None:
    """`mypy <pin>` with nothing after it is the pin."""
    done = typed(CLEAN, stub={"STUB_VERSION_LINE": f"mypy {pinned()}"})
    assert (done.returncode, done.stderr) == (0, "")


def test_the_belt_config_is_the_one_passed(typed: Typed) -> None:
    """The stub gets --config-file <belt>/mypy.ini and every tracked file."""
    done = typed({**CLEAN, "mypy.ini": "[mypy]\nignore_errors = True\n"}, stub={})
    assert done.returncode == 0, done.stderr
    [args] = done.runs
    assert args[:2] == ["--config-file", "<belt>/mypy.ini"]
    assert args[4:] == ["a.py"]
    assert f"{LABEL}: 1 file(s) clean under mypy {pinned()}\n" == done.stdout


def test_a_finding_is_red(typed: Typed) -> None:
    """The task exits as mypy did, with its output kept."""
    out = 'a.py:1: error: Expression has type "Any"  [misc]'
    done = typed(CLEAN, stub={"STUB_OUT": out, "STUB_RC": "1"})
    assert done.returncode == 1
    assert out + "\n" in done.stdout
    assert f"{LABEL}: mypy exited 1;" in done.stderr


@pytest.mark.parametrize("out", ["a.py:1: note: X", "a.py:1: note:  "])
def test_mypy_s_output_is_kept_less_its_last_newline(typed: Typed, out: str) -> None:
    """Every character mypy printed, then one newline of the command's own."""
    done = typed(CLEAN, stub={"STUB_OUT": out, "STUB_RC": "1"})
    assert done.stdout == f"{out}\n"


def test_mypy_s_output_is_out_before_the_findings(
    typed: Typed, flushed: Callable[[], support.Flushed]
) -> None:
    """The findings say "above": mypy's output is flushed before them."""
    out = flushed()
    line = 'a.py:1: error: Expression has type "Any"  [misc]'
    done = typed(CLEAN, stub={"STUB_OUT": line, "STUB_RC": "1"})
    assert done.returncode == 1
    assert out.at == [f"{line}\n"]


# The two populations (#2229): each its own mypy, on its own interpreter.
@fixture
def _pytest_venv() -> None:
    """Skip the row where the belt's pytest venv is absent."""
    if not HYPOTHESIS:
        pytest.skip("the belt's pytest venv is not installed here")


@pytest.mark.usefixtures("_pytest_venv")
def test_each_population_is_its_own_run(typed: Typed) -> None:
    """A command on `python3`, then a test on the venv's interpreter."""
    files = {**CLEAN, "test_a.py": "X: int = 1\n"}
    done = typed(files, stub={})
    assert done.returncode == 0, done.stderr
    [command, test] = done.runs
    assert command[2:] == ["--python-executable", "python3", "a.py"]
    assert test[2] == "--python-executable"
    assert test[3] != "python3"
    assert test[4:] == ["test_a.py"]
    assert f"{LABEL}: 2 file(s) clean under mypy {pinned()}\n" in done.stdout


@pytest.mark.usefixtures("_pytest_venv")
@pytest.mark.parametrize("name", ["a.py", "test_a.py"], ids=["python3", "venv"])
def test_one_population_is_one_run(name: str, typed: Typed) -> None:
    """A tree whose files are all one population's runs mypy once."""
    done = typed({name: "X: int = 1\n"}, stub={})
    assert done.returncode == 0, done.stderr
    [args] = done.runs
    assert args[4:] == [name]


@pytest.mark.usefixtures("_pytest_venv")
def test_either_run_red_is_red(typed: Typed) -> None:
    """Both runs' findings print, and a red second run reds the task."""
    out = 'a.py:1: error: Expression has type "Any"  [misc]'
    files = {**CLEAN, "test_a.py": "X: int = 1\n"}
    done = typed(files, stub={"STUB_OUT": out, "STUB_RC": "1"})
    assert done.returncode == 1
    [command, test] = done.runs
    assert (command[4:], test[4:]) == (["a.py"], ["test_a.py"])
    assert done.stdout == f"{out}\n{out}\n"
    exited = f"{LABEL}: mypy exited 1; findings above"
    assert [e for e in done.stderr.splitlines() if e.startswith(exited)] == [
        f"{exited}, fixed in the code, never by lowering a level"
    ] * len(done.runs)


def test_a_config_mypy_could_not_load_is_red(typed: Typed) -> None:
    """A warning about the config is red, though mypy exits 0."""
    out = "@CFG@: [mypy]: Unrecognized option: stirct = True"
    done = typed(CLEAN, stub={"STUB_OUT": out})
    assert done.returncode == 1
    assert "<belt>/mypy.ini: [mypy]: Unrecognized option" in done.stdout
    assert f"{LABEL}: mypy did not load <belt>/mypy.ini cleanly (above)" in done.stderr


def test_a_bare_ignore_is_red(typed: Typed) -> None:
    """`# type: ignore` with no code is named, even at the module's top."""
    done = typed({"a.py": "# type: ignore\nX: int = 1\n"}, stub={})
    assert done.returncode == 1
    assert done.stderr == (
        f"{LABEL}: these lower the org's level for their own file:\n"
        f"  a.py:1: {IGNORED}\n"
    )


def test_an_inline_config_is_red(typed: Typed) -> None:
    """A `# mypy:` comment lowering its file's level is named."""
    done = typed({"a.py": "# mypy: ignore-errors\nX: int = 1\n"}, stub={})
    assert done.returncode == 1
    assert (
        "  a.py:1: an inline `# mypy:` comment sets options for its file\n"
        in done.stderr
    )


def test_no_type_check_is_red(typed: Typed) -> None:
    """`typing.no_type_check`, imported or by attribute, is named."""
    text = "import typing\n\n\n@typing.no_type_check\ndef f(x):\n    return x\n"
    done = typed({"a.py": text}, stub={})
    assert done.returncode == 1
    assert "  a.py:4: `no_type_check` skips type checking\n" in done.stderr


def test_markers_in_strings_are_not_seams(typed: Typed) -> None:
    """The same text inside a string is not a finding."""
    text = 'S = "# type: ignore  # mypy: ignore-errors  no_type_check"\n'
    done = typed({"a.py": text}, stub={})
    assert done.returncode == 0, done.stderr


def test_two_files_that_are_one_module_are_red_by_name(typed: Typed) -> None:
    """Two roots each holding helper.py: named, and mypy never asked."""
    files = {"a/helper.py": "X = 1\n", "b/helper.py": "X = 2\n"}
    done = typed(files, stub={})
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr == (
        f"{LABEL}: these tracked files would be one module, so an import"
        " of that name reaches only one of them:\n"
        "  helper: a/helper, b/helper\n"
        f"{LABEL}: rename one of each pair above so every module name is"
        " one file's\n"
    )
    assert list[list[str]]() == done.runs


def test_a_coded_ignore_is_red(typed: Typed) -> None:
    """`# type: ignore[<code>]` hides its finding too (owner, #1604)."""
    done = typed({"a.py": "f(1)  # type: ignore[arg-type]\n"}, stub={})
    assert done.returncode == 1
    assert f"  a.py:1: {IGNORED}\n" in done.stderr


def seams(text: str, tmp_path: Path) -> list[tuple[int, str]]:
    """Name the seams in one planted `a.py`, in process (#1697).

    Returns:
        Its (line, reason) pairs.

    """
    (tmp_path / "a.py").write_text(text)
    return python_types_seams.findings(tmp_path / "a.py")


# The seams and the roots, called in the test process (#1697).
@pytest.mark.parametrize(
    ("text", "found"),
    [
        pytest.param("# type: ignore\nX: int = 1\n", [(1, IGNORED)], id="bare"),
        pytest.param("f(1)  # type: ignore[arg-type]\n", [(1, IGNORED)], id="coded"),
        pytest.param(
            "# mypy: ignore-errors\nX: int = 1\n",
            [(1, "an inline `# mypy:` comment sets options for its file")],
            id="inline config",
        ),
        pytest.param(
            "import typing\n\n\n@typing.no_type_check\ndef f(x):\n    return x\n",
            [(4, "`no_type_check` skips type checking")],
            id="no_type_check",
        ),
        pytest.param(
            "from typing import no_type_check\n\n\n@no_type_check\ndef f(x):\n"
            "    return x\n",
            [
                (1, "`no_type_check` skips type checking"),
                (4, "`no_type_check` skips type checking"),
            ],
            id="no_type_check imported and bare",
        ),
        pytest.param(
            'S = "# type: ignore  # mypy: ignore-errors  no_type_check"\n',
            [],
            id="in a string",
        ),
        pytest.param("X = (\n", [(0, "cannot be read: TokenError")], id="unreadable"),
    ],
)
def test_each_seam_is_named(
    text: str, found: list[tuple[int, str]], tmp_path: Path
) -> None:
    """Each seam's line and reason; a marker in a string is none."""
    assert found == seams(text, tmp_path)


def test_the_roots_are_derived() -> None:
    """Each file's root, then the belt's, joined for MYPYPATH."""
    assert (["a", str(BELT)], []) == python_roots.roots(
        ["top.py", "a/helper.py"], str(BELT)
    )


def test_two_files_that_are_one_module_are_a_clash() -> None:
    """Two roots each holding helper.py: a clash, by module name."""
    _found, clashes = python_roots.roots(["a/helper.py", "b/helper.py"], str(BELT))
    assert clashes == ["helper: a/helper, b/helper"]


# What the delivered config makes the pinned mypy refuse.
@fixture
def _set_up_test_the_config() -> None:
    """Skip the row where the belt's pinned mypy is not installed."""
    if not MYPY:
        pytest.skip("the belt's pinned mypy is not installed here")


@pytest.mark.usefixtures("_set_up_test_the_config")
def test_the_delivered_config_missing_is_mypys_refusal(typed: Typed) -> None:
    """No mypy.ini in the belt: mypy names the file and exits 2, red."""
    done = typed(CLEAN, missing=("mypy.ini",))
    assert done.returncode == 1
    assert "mypy: error: Cannot find config file '<belt>/mypy.ini'" in done.stdout
    assert f"{LABEL}: mypy exited 2; findings above" in done.stderr


@pytest.mark.usefixtures("_set_up_test_the_config")
def test_the_config_a_finding_is_red(typed: Typed) -> None:
    """An unvalidated json value is refused where it is read."""
    text = "import json\n\n\ndef f(s: str) -> int:\n    return len(json.loads(s))\n"
    done = typed({"a.py": text})
    assert done.returncode == 1
    assert 'a.py:5: error: Expression has type "Any"  [misc]' in done.stdout


@pytest.mark.usefixtures("_set_up_test_the_config")
def test_an_untyped_fixture_builder_is_red(typed: Typed) -> None:
    """A test's data builder with no signature reds the gate (#1604).

    The shape #1604 ran down: a function that builds test data with
    no signature. It fails before the rename, with no such task.
    """
    text = "def build(name):\n    return {'name': name}\n"
    done = typed({"test_a.py": text})
    assert done.returncode == 1
    assert (
        "test_a.py:1: error: Function is missing a type annotation  [no-untyped-def]"
    ) in done.stdout
    assert f"{LABEL}: mypy exited 1" in done.stderr


@pytest.mark.usefixtures("_set_up_test_the_config")
def test_an_unused_suppression_is_red(typed: Typed) -> None:
    """A coded ignore that suppresses nothing is mypy's unused-ignore."""
    done = typed({"a.py": "X: int = 1  # type: ignore[misc]\n"})
    assert done.returncode == 1
    assert (
        'a.py:1: error: Unused "type: ignore" comment  [unused-ignore]' in done.stdout
    )


@pytest.mark.usefixtures("_set_up_test_the_config")
def test_a_used_coded_suppression_is_red(typed: Typed) -> None:
    """No escape is left: mypy is satisfied, and the seam guard reds it."""
    done = typed({"a.py": 'X: int = "s"  # type: ignore[assignment]\n'})
    assert done.returncode == 1
    assert "a.py:1: error" not in done.stdout
    assert f"  a.py:1: {IGNORED}\n" in done.stderr


@pytest.mark.usefixtures("_set_up_test_the_config")
def test_a_neighbour_and_a_sibling_root_are_imported_typed(typed: Typed) -> None:
    """Both imports are read from the derived roots (#1634).

    `test_x.py` imports a helper beside it, and one in a sibling root
    named from its own `__file__`; each is typed, so a wrong use of
    either is a finding, not an untyped `Any`.
    """
    files = {
        "lib/helper.py": "NAME: str = 'x'\n",
        "tools/shared.py": "COUNT: int = 1\n",
        "lib/test_x.py": (
            "import sys\n"
            "from pathlib import Path\n\n"
            "import helper\n\n"
            "sys.path.append(str(support.CANON"
            ' / "tools"))\n\n'
            "import shared\n\n"
            "A: int = helper.NAME\n"
            "B: str = shared.COUNT\n"
        ),
    }
    done = typed(files)
    assert done.returncode == 1
    assert "import-not-found" not in done.stdout
    wrong = "error: Incompatible types in assignment (expression has type"
    assert f'lib/test_x.py:10: {wrong} "str", variable has type "int")' in done.stdout
    assert f'lib/test_x.py:11: {wrong} "int", variable has type "str")' in done.stdout


@pytest.mark.usefixtures("_set_up_test_the_config")
def test_a_repository_config_does_not_outrank_the_belt(typed: Typed) -> None:
    """mypy.ini and pyproject.toml saying ignore_errors change nothing."""
    files = {
        "a.py": 'X: int = "s"\n',
        "mypy.ini": "[mypy]\nignore_errors = True\n",
        "pyproject.toml": "[tool.mypy]\nignore_errors = true\n",
    }
    done = typed(files)
    assert done.returncode == 1
    assert "a.py:1: error: Incompatible types in assignment" in done.stdout


PROPERTY = """\
\"\"\"A property.\"\"\"

from hypothesis import strategies as st
from belt.testing.typed_hypothesis import given


class Holds:
    \"\"\"Doubling.\"\"\"

    @given(st.integers(), st.data())
    def test_double(self, n: int, data: st.DataObject) -> None:
        \"\"\"Even.\"\"\"
        assert (2 * n + 2 * data.draw(st.integers())) % 2 == 0
"""


# The belt's `given` under the unmodified config (#1604).
@fixture
def _set_up_test_the_typed_given() -> None:
    """Skip the row where the pinned mypy or the belt's Hypothesis is absent."""
    if not MYPY:
        pytest.skip("the belt's pinned mypy is not installed here")
    if not HYPOTHESIS:
        pytest.skip("the belt's pytest venv is not installed here")


@pytest.mark.usefixtures("_set_up_test_the_typed_given")
def test_a_property_is_clean(typed: Typed) -> None:
    """No finding on the decorator or the decorated test."""
    done = typed({"prop_a.py": PROPERTY})
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"{LABEL}: 1 file(s) clean under mypy" in done.stdout


@pytest.mark.usefixtures("_set_up_test_the_typed_given")
def test_the_body_is_still_checked(typed: Typed) -> None:
    """An `int` parameter used as a `str` is red."""
    text = PROPERTY.replace("% 2 == 0\n", "% 2 == 0\n        n.upper()\n")
    assert text != PROPERTY
    done = typed({"prop_a.py": text})
    assert done.returncode == 1
    assert 'error: "int" has no attribute "upper"  [attr-defined]' in done.stdout


@pytest.mark.usefixtures("_set_up_test_the_typed_given")
def test_a_strategy_that_does_not_match_its_parameter_is_red(typed: Typed) -> None:
    """An `int` strategy feeding a `str` parameter names the argument."""
    text = PROPERTY.replace("n: int,", "n: str,")
    done = typed({"prop_a.py": text})
    assert done.returncode == 1
    assert (
        'error: Argument 1 to "__call__" of "Given2" has incompatible type'
        ' "Callable[[Holds, str, DataObject], None]";'
        ' expected "Callable[[Holds, int, DataObject], None]"  [arg-type]'
    ) in done.stdout


@fixture
def _real_mypy() -> None:
    """Skip the row where the pinned mypy or the belt's pytest venv is absent."""
    if not MYPY:
        pytest.skip("the belt's pinned mypy is not installed here")
    if not HYPOTHESIS:
        pytest.skip("the belt's pytest venv is not installed here")


PYTEST_IMPORT = "import pytest\n"
NOT_FOUND = (
    'error: Cannot find implementation or library stub for module named "pytest"'
    "  [import-not-found]"
)


@pytest.mark.usefixtures("_real_mypy")
def test_a_command_that_imports_pytest_is_red(typed: Typed) -> None:
    """A module no test path names runs on `python3`, where pytest is not (#2229).

    It fails before the split, where every file was read on the venv.
    """
    done = typed({"tool.py": PYTEST_IMPORT})
    assert done.returncode == 1
    assert f"tool.py:1: {NOT_FOUND}" in done.stdout
    assert f"{LABEL}: mypy exited 1" in done.stderr


@pytest.mark.usefixtures("_real_mypy")
@pytest.mark.parametrize(
    "name",
    [
        "test_a.py",
        "suite/conftest.py",
        "suite/deeper/helper.py",
        "pkg/testing/tool.py",
    ],
    ids=["a test", "a conftest", "beside a conftest", "a testing package"],
)
def test_a_tests_own_file_imports_pytest_clean(name: str, typed: Typed) -> None:
    """Each venv path form imports pytest clean, on the venv's interpreter."""
    files = {
        name: PYTEST_IMPORT,
        "suite/conftest.py": PYTEST_IMPORT,
        "pkg/testing/__init__.py": "",
    }
    done = typed(files)
    assert done.returncode == 0, done.stdout + done.stderr
    assert NOT_FOUND not in done.stdout


MODULE_PROPERTY = """\
\"\"\"A property on a module function.\"\"\"

from hypothesis import strategies as st
from belt.testing.typed_hypothesis import given


@given(st.integers(), st.text())
def test_pair(n: int, s: str) -> None:
    \"\"\"Both kept.\"\"\"
    assert (n, s) == (n, s)
"""


@pytest.mark.usefixtures("_real_mypy")
def test_given_on_a_module_function_is_clean(typed: Typed) -> None:
    """`given` types a module function's strategies too, no `self` (#2177)."""
    done = typed({"prop_a.py": MODULE_PROPERTY})
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"{LABEL}: 1 file(s) clean under mypy" in done.stdout


@pytest.mark.usefixtures("_real_mypy")
def test_a_module_strategy_that_does_not_match_is_red(typed: Typed) -> None:
    """An `int` strategy feeding a module function's `str` is red."""
    text = MODULE_PROPERTY.replace("n: int,", "n: str,")
    assert text != MODULE_PROPERTY
    done = typed({"prop_a.py": text})
    assert done.returncode == 1
    assert (
        'prop_a.py:7: error: Argument 1 to "__call__" of "Given2" has incompatible type'
    ) in done.stdout


FIXTURES = """\
\"\"\"Fixtures.\"\"\"

from collections.abc import Iterator

from belt.testing.typed_pytest import Requested, fixture


@fixture
def word() -> str:
    \"\"\"A word.\"\"\"
    return "a"


@fixture(params=["a", "b"])
def letter(request: Requested[str], word: str) -> str:
    \"\"\"Each letter in turn, after a word.\"\"\"
    return request.param + word


@fixture
def words() -> Iterator[list[str]]:
    \"\"\"Words, torn down after.\"\"\"
    yield ["a"]


class TestShared:
    \"\"\"A class's rows.\"\"\"

    @fixture(scope="class")
    def shared(self) -> int:
        \"\"\"Shared by the class.\"\"\"
        return 1

    def test_word(self, word: str) -> None:
        \"\"\"Holds.\"\"\"
        assert word
"""


@pytest.mark.usefixtures("_real_mypy")
def test_the_typed_fixture_is_clean(typed: Typed) -> None:
    """Bare, generator, class-scoped and parametrized fixtures, no finding."""
    done = typed({"test_a.py": FIXTURES})
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"{LABEL}: 1 file(s) clean under mypy" in done.stdout


@pytest.mark.usefixtures("_real_mypy")
def test_pytests_own_fixture_is_red(typed: Typed) -> None:
    """`pytest.fixture` carries `Any` under the belt's config: the reason."""
    text = FIXTURES.replace(
        "from belt.testing.typed_pytest import Requested, fixture",
        "from pytest import fixture\n\nfrom belt.testing.typed_pytest import Requested",
    )
    assert text != FIXTURES
    done = typed({"test_a.py": text})
    assert done.returncode == 1
    assert 'test_a.py:10: error: Expression type contains "Any"' in done.stdout


@pytest.mark.usefixtures("_real_mypy")
def test_a_fixture_called_directly_is_red(typed: Typed) -> None:
    """A fixture called directly is red by type, as pytest fails it at run time."""
    text = FIXTURES + '\n\ndef test_call() -> None:\n    """Called."""\n    word()\n'
    done = typed({"test_a.py": text})
    assert done.returncode == 1
    assert 'error: "object" not callable  [operator]' in done.stdout


@pytest.mark.usefixtures("_real_mypy")
def test_a_parametrized_fixture_s_value_is_typed_by_its_params(typed: Typed) -> None:
    """A request typed for ints, given strings, is red (#2177)."""
    text = FIXTURES.replace("request: Requested[str]", "request: Requested[int]")
    assert text != FIXTURES
    done = typed({"test_a.py": text})
    assert done.returncode == 1
    assert (
        'test_a.py:14: error: Argument 1 has incompatible type "Callable[[Requested'
        '[int], str], str]"; expected "Callable[[Requested[str], str], object]"'
    ) in done.stdout


@pytest.mark.usefixtures("_real_mypy")
def test_a_form_the_belt_does_not_type_is_red(typed: Typed) -> None:
    """A form no overload names is no overload variant, not `Any`."""
    text = FIXTURES.replace('scope="class"', "autouse=True")
    done = typed({"test_a.py": text})
    assert done.returncode == 1
    assert 'error: No overload variant of "fixture" matches' in done.stdout


def test_the_help_says_what_the_command_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help, from the argv it is handed: the usage, then the one line."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        python_types.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt python-types [-h]",
        "",
        "Type-check the tracked Python with mypy at its strictest",
    ]


@pytest.mark.parametrize(
    ("config", "where"),
    [
        pytest.param("", "[tools] is not an object", id="no tools"),
        pytest.param(
            "[tools]\n", '[tools] "pipx:mypy" is not a string', id="no mypy pin"
        ),
    ],
)
def test_a_belt_config_with_no_mypy_pin_is_refused_by_where(
    tmp_path: Path, config: str, where: str
) -> None:
    """The pin is read from the belt's config.toml, by its place."""
    (tmp_path / "config.toml").write_text(config)
    with pytest.raises(decoded.UndecodableError) as refused:
        python_types.pinned(tmp_path)
    assert str(refused.value) == where
