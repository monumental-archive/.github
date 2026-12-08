"""Tests for zizmor_ignores.py, one row per branch (#2370).

zizmor honours a `# zizmor: ignore[<audit>]` that ignores nothing, so
the belt re-runs zizmor with every ignore off and reds each audit a
comment names that no finding of that audit spans.

The task rows run the belt's real `lint:zizmor`, the belt's zizmor
included, over a planted tree: an ignore over a live finding is clean;
the same comment over a job with nothing to find is red by path, line
and audit; a comma list with one live and one dead audit reds the dead
one only. The dead-ignore row is the before/after test: before the
command, `lint:zizmor` was green on it.

The unit rows hold the comment parser, the span index and each shape
of report it refuses, a planted zizmor configuration file, the run
that prints no report, and no zizmor on PATH.
"""

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded
from belt import zizmor_ignores as zi
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:zizmor"
BELT = support.MISE
AUDIT = "secrets-outside-env"
# The line of `deploy`'s workflow that reads the secret.
SECRET_LINE = 14
PATH = ".github/workflows/deploy.yml"


def deploy(environment: str, comment: str) -> str:
    """Render a workflow whose one job reads a secret.

    `environment` is the job's `environment:` line, or "" for none;
    without one zizmor reports `secrets-outside-env` on line 14, the
    line `comment` closes.

    Returns:
        The YAML text.

    """
    return (
        "name: deploy\non: push\npermissions: {}\n"
        "concurrency:\n  group: deploy\n  cancel-in-progress: false\n"
        "jobs:\n  deploy:\n    name: deploy\n"
        f"{environment}"
        "    runs-on: ubuntu-24.04\n    steps:\n      - name: use the key\n"
        "        env:\n"
        f"          KEY: ${{{{ secrets.DEPLOY_KEY }}}}{comment}\n"
        '        run: test -n "${KEY}"\n'
    )


ENVIRONMENT = "    environment: production\n"


def said(line: int, audit: str) -> str:
    """Render the finding a dead ignore in the planted workflow gets.

    Returns:
        The line as the task prints it.

    """
    comment = f"`# zizmor: ignore[{audit}]`"
    return f"{TASK}: {PATH}:{line}: {comment} suppresses nothing — delete it"


def dead(done: subprocess.CompletedProcess[str]) -> list[str]:
    """Read the dead-ignore findings from a run's stderr.

    zizmor logs to stderr too; the rows read only the command's lines.

    Returns:
        Each finding's line, in order.

    """
    return [line for line in done.stderr.splitlines() if "suppresses nothing" in line]


@fixture
def lint(
    tmp_path: Path, env: support.Env, task_run: support.TaskRunner, track: support.Track
) -> Callable[[dict[str, str]], subprocess.CompletedProcess[str]]:
    """Give a row the real lint:zizmor over a tree it plants.

    Returns:
        The runner: plant and track the files, run the task's body.

    """

    def run(files: dict[str, str]) -> subprocess.CompletedProcess[str]:
        tree = tmp_path / "tree"
        for name, text in files.items():
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        track(tree)
        as_mise = task_run(TASK)
        environ = env(ORG_BELT_DIR=str(BELT), ORG_FINDINGS="") | as_mise.env
        return subprocess.run(
            as_mise.argv,
            cwd=tree,
            env=environ,
            capture_output=True,
            text=True,
        )

    return run


@pytest.mark.belt_child
def test_an_ignore_over_a_live_finding_is_clean(
    lint: Callable[[dict[str, str]], subprocess.CompletedProcess[str]],
) -> None:
    """The ignore suppresses zizmor's one finding, and is not reported."""
    done = lint({PATH: deploy("", f"  # zizmor: ignore[{AUDIT}]")})
    assert done.returncode == 0, done.stdout + done.stderr
    assert not dead(done)


@pytest.mark.belt_child
def test_an_ignore_over_nothing_is_red(
    lint: Callable[[dict[str, str]], subprocess.CompletedProcess[str]],
) -> None:
    """The same comment, the job in an environment: nothing to find."""
    done = lint({PATH: deploy(ENVIRONMENT, f"  # zizmor: ignore[{AUDIT}]")})
    assert done.returncode == 1, done.stdout + done.stderr
    line = SECRET_LINE + 1
    assert dead(done) == [said(line, AUDIT)]


@pytest.mark.belt_child
def test_a_comma_list_reds_its_dead_audit_only(
    lint: Callable[[dict[str, str]], subprocess.CompletedProcess[str]],
) -> None:
    """One live audit and one dead, zizmor's spacing after the comma."""
    done = lint({PATH: deploy("", f"  # zizmor: ignore[{AUDIT}, github-env]")})
    line = SECRET_LINE
    assert done.returncode == 1, done.stdout + done.stderr
    assert dead(done) == [said(line, "github-env")]


# The comment parser: zizmor's pattern and its comma list.
@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("a: 1 # zizmor: ignore[github-env]\n", [(1, "github-env")]),
        ("\n# zizmor: ignore[a,b]\n", [(2, "a"), (2, "b")]),
        ("x # zizmor: ignore[a, b ] why\n", [(1, "a"), (1, "b")]),
        ("x # zizmor: ignore[a,,]\n", [(1, "a")]),
        ("x # zizmor:ignore[a]\n", []),
        ("x # zizmor: ignore[a]why\n", []),
        ("x # zizmor: ignore[]\n", []),
        ("x: 1\n", []),
    ],
)
def test_ignores(text: str, want: list[tuple[int, str]]) -> None:
    """Each audit named, by its 1-based line; anything else is not one."""
    assert zi.ignores(text) == want


def location(path: str | None, first: int, last: int) -> dict[str, object]:
    """Render one location of a zizmor JSON finding.

    `path` None is a remote key, which names no local file.

    Returns:
        The location as zizmor writes it.

    """
    key: dict[str, object] = (
        {"Remote": {}} if path is None else {"Local": {"verbatim_path": path}}
    )
    return {
        "symbolic": {"key": key},
        "concrete": {
            "location": {
                "start_point": {"row": first, "column": 0},
                "end_point": {"row": last, "column": 0},
            }
        },
    }


def test_spans_cover_every_row_of_every_local_location() -> None:
    """A location from row 2 to row 4 covers 2, 3 and 4; a remote one none."""
    report = [
        {"ident": "a", "locations": [location(None, 9, 9), location("f.yml", 2, 4)]},
        {"ident": "b", "locations": [location("f.yml", 3, 3)]},
    ]
    assert zi.spans(report) == {
        ("f.yml", 2): {"a"},
        ("f.yml", 3): {"a", "b"},
        ("f.yml", 4): {"a"},
    }


def placed(at: str, value: object) -> list[object]:
    """Render a one-finding report whose one location holds `value` at `at`.

    `at` is a dotted path into the location.

    Returns:
        The report.

    """
    place = location("f", 0, 0)
    held = place
    *parents, last = at.split(".")
    for name in parents:
        held = decoded.as_object(held[name], name)
    held[last] = value
    return [{"ident": "a", "locations": [place]}]


# A report not of zizmor's shape, and where its refusal says it is wrong.
WRONG_REPORTS: tuple[tuple[object, str], ...] = (
    ({}, "report is not a list"),
    ([1], "finding is not an object"),
    ([{"ident": 1, "locations": []}], "ident is not a string"),
    ([{"ident": "a", "locations": {}}], "locations is not a list"),
    ([{"ident": "a", "locations": [1]}], "location is not an object"),
    (placed("symbolic", 1), "symbolic is not an object"),
    (placed("symbolic.key", 1), "key is not an object"),
    (placed("symbolic.key.Local", 1), "Local is not an object"),
    (placed("symbolic.key.Local.verbatim_path", 1), "verbatim_path is not a string"),
    (placed("concrete", 1), "concrete is not an object"),
    (placed("concrete.location", 1), "concrete.location is not an object"),
    (placed("concrete.location.start_point", 1), "start_point is not an object"),
    (placed("concrete.location.end_point", 1), "end_point is not an object"),
    (
        placed("concrete.location.start_point.row", "0"),
        "start_point.row is not an integer",
    ),
    (placed("concrete.location.end_point.row", "0"), "end_point.row is not an integer"),
)


@pytest.mark.parametrize(("report", "where"), WRONG_REPORTS)
def test_a_report_of_the_wrong_shape_is_refused_by_where(
    report: object, where: str
) -> None:
    """Each value the index reads, named where it is not what zizmor writes."""
    with pytest.raises(decoded.UndecodableError) as refused:
        zi.spans(report)
    assert str(refused.value) == where


@fixture
def tree(tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Make a tracked tree holding one dead ignore, and stand in it.

    Its `bin` leads PATH, where a row puts its zizmor.

    Returns:
        The tree.

    """
    (tmp_path / "w.yml").write_text("x: 1 # zizmor: ignore[a]\n")
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    (tmp_path / "bin").mkdir()
    return tmp_path


def stub(tree: Path, body: str) -> None:
    """Put a zizmor that runs `body` on the tree's PATH."""
    path = tree / "bin" / "zizmor"
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def test_no_zizmor_on_path_is_an_error(
    tree: Path,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exit 2, by name."""
    monkeypatch.setenv("PATH", support.git_only(tree / "bin"))
    as_task(TASK)
    assert zi.main(["w.yml"]) == zi.EXIT_ERROR
    assert capfd.readouterr().err == f"{TASK}: zizmor is not on PATH\n"


def test_a_run_with_no_json_is_red_with_its_stderr(
    tree: Path, as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """Zizmor's exit is not read; what it printed is."""
    as_task(TASK)
    stub(tree, "echo 'error: no audit' >&2; exit 3")
    assert zi.main(["w.yml"]) == zi.EXIT_RED
    assert capfd.readouterr().err == (
        f"{TASK}: zizmor printed no report (exit 3):"
        " Expecting value: line 1 column 1 (char 0)\n  error: no audit\n"
    )


def test_a_report_of_the_wrong_shape_is_red_with_the_reason(
    tree: Path, as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """A JSON document zizmor never writes is refused, never a traceback."""
    as_task(TASK)
    stub(tree, "echo '[{\"ident\": 1}]'; exit 14")
    assert zi.main(["w.yml"]) == zi.EXIT_RED
    assert capfd.readouterr().err == (
        f"{TASK}: zizmor printed no report (exit 14): ident is not a string\n"
    )


def test_a_report_that_is_not_utf8_is_red_with_the_reason(
    tree: Path, as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """The bytes reach the loader as zizmor wrote them, and it names the fault."""
    as_task(TASK)
    stub(tree, "printf '\\377[]'")
    assert zi.main(["w.yml"]) == zi.EXIT_RED
    assert capfd.readouterr().err == (
        f"{TASK}: zizmor printed no report (exit 0):"
        " not UTF-8: byte 0 cannot be decoded\n"
    )


CONFIG_FOUND = (
    "a zizmor configuration file — an ignore there has no line to be"
    " checked against; write `# zizmor: ignore[<audit>]` on the line"
)


@pytest.mark.parametrize("config", zi.CONFIGS)
def test_a_zizmor_config_file_is_red_by_name(
    tree: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    config: str,
) -> None:
    """Every name zizmor discovers one by; the ignores are still judged."""
    (tree / config).parent.mkdir(exist_ok=True)
    (tree / config).write_text("rules: {}\n")
    track(tree)
    as_task(TASK)
    stub(tree, "echo '[]'")
    assert zi.main(["w.yml"]) == zi.EXIT_RED
    assert capfd.readouterr().err == (
        f"{TASK}: {config}: {CONFIG_FOUND}\n"
        f"{TASK}: w.yml:1: `# zizmor: ignore[a]` suppresses nothing — delete it\n"
    )


def test_a_config_file_alone_is_red(
    tree: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every ignore live, the configuration file is still a finding."""
    (tree / "zizmor.yml").write_text("rules: {}\n")
    track(tree)
    as_task(TASK)
    report = [{"ident": "a", "locations": [location("w.yml", 0, 0)]}]
    stub(tree, f"echo '{json.dumps(report)}'")
    assert zi.main(["w.yml"]) == zi.EXIT_RED
    assert capfd.readouterr().err == f"{TASK}: zizmor.yml: {CONFIG_FOUND}\n"


def test_a_non_zero_exit_with_json_is_read(
    tree: Path, as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """Zizmor exits non-zero whenever it finds anything; the JSON decides."""
    as_task(TASK)
    report = [{"ident": "a", "locations": [location("w.yml", 0, 0)]}]
    stub(tree, f"echo '{json.dumps(report)}'; exit 14")
    assert zi.main(["w.yml"]) == 0
    assert not capfd.readouterr().err


def test_the_run_is_offline_auditor_with_ignores_off(
    tree: Path, as_task: Callable[[str], None]
) -> None:
    """The command the probe measured, over exactly the files named."""
    as_task(TASK)
    args = tree / "args"
    stub(tree, f'printf "%s\\n" "$@" > "{args}"; echo "[]"')
    assert zi.main(["w.yml"]) == zi.EXIT_RED
    assert args.read_text().splitlines() == [*zi.COMMAND, "w.yml"]


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        zi.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out == (
        "usage: belt zizmor-ignores [-h] FILE [FILE ...]\n\n"
        "Report every zizmor ignore that suppresses nothing\n\n"
        "positional arguments:\n  FILE\n\n"
        "options:\n  -h, --help  show this help message and exit\n"
    )
