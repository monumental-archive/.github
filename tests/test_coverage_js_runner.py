"""Tests for coverage_js_runner.py's readers (#1659, #2105).

The runner line a tree's package.json and lockfile answer, and the
vitest run `measured` reads off its own command line (`measured-run`).
"""

import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import coverage_js_runner as cj
from belt.testing.typed_pytest import fixture

if TYPE_CHECKING:
    from collections.abc import Callable

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "coverage:check"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


# Every shape the runner reader decides (#1659).
def test_other_runners_are_named_from_the_manifest() -> None:
    """A dependency, a `test` script, npm's placeholder, or nothing."""
    placeholder = 'echo "Error: no test specified" && exit 1'
    for manifest, runner in (
        ({"devDependencies": {"cypress": "13"}}, "cypress"),
        (
            {"dependencies": {"jest": "29"}, "devDependencies": {"vite": "7"}},
            "jest",
        ),
        ({"scripts": {"test": 5}}, None),
        ({"dependencies": "not a table", "scripts": {"test": "ava -v"}}, "ava"),
        ({"scripts": {"test": "node --test src/"}}, "node --test"),
        ({"scripts": {"test": placeholder}}, None),
        ({"scripts": {"test": "   "}}, None),
        ({"scripts": "not a table"}, None),
    ):
        assert runner == cj.other_runner(cj.read_manifest(manifest))


class Main:
    """The runner line for a planted tree's package.json (#1659)."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def enter(self, monkeypatch: pytest.MonkeyPatch, files: dict[str, str]) -> None:
        """Plant a scratch tree holding `files` and step into it."""
        tmp = tempfile.mkdtemp(dir=self.tmp)
        for name, text in files.items():
            (Path(tmp) / name).write_text(text)
        monkeypatch.chdir(tmp)


@fixture
def main_state(tmp_path: Path) -> Main:
    """Give each row its own Main.

    Returns:
        The row's Main.

    """
    return Main(tmp_path)


def test_no_tracked_package_json_prints_nothing(
    main_state: Main, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """An untracked package.json is never read."""
    main_state.enter(monkeypatch, {"package.json": "{"})
    status = cj.main(["runner"])
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "")


def test_an_unreadable_package_json_is_refused(
    main_state: Main, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Broken JSON is exit 1, named, never read as no runner."""
    main_state.enter(monkeypatch, {"package.json": "{"})
    status = cj.main(["runner", "package.json"])
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.startswith(f"{TASK}: package.json: "), err


# The refusal of a package.json that is tracked and not there.
ABSENT = f"{TASK}: package.json: [Errno 2] No such file or directory: 'package.json'\n"


def test_a_tracked_package_json_that_is_gone_is_named(
    main_state: Main, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The read's own error, under package.json, for either question."""
    main_state.enter(monkeypatch, {})
    status = cj.main(["runner", "package.json"])
    assert (status, *capfd.readouterr()) == (1, "", ABSENT)
    status = cj.main(["measured-run", "/d", "--tracked", "package.json", "--"])
    assert (status, *capfd.readouterr()) == (1, "", ABSENT)


# A pnpm lockfile's entries for vitest and each named provider.
def pnpm_lock(*providers: str) -> str:
    """Write a pnpm lockfile pinning vitest and `providers`.

    Returns:
        The lockfile's text.

    """
    entries = "".join(f"  '@vitest/coverage-{name}@4.1.12':\n" for name in providers)
    return f"lockfileVersion: '9.0'\npackages:\n  vitest@4.1.12:\n{entries}"


@pytest.mark.parametrize(
    ("files", "line"),
    [
        ({"pnpm-lock.yaml": pnpm_lock("v8")}, "vitest v8\n"),
        ({"pnpm-lock.yaml": pnpm_lock("v8", "istanbul")}, "vitest both\n"),
        ({"pnpm-lock.yaml": pnpm_lock()}, "vitest none\n"),
        (
            {
                "package-lock.json": (
                    '{"packages": {"node_modules/vitest": {},'
                    ' "node_modules/@vitest/coverage-istanbul": {}}}'
                )
            },
            "vitest istanbul\n",
        ),
        (
            {
                "package.json": '{"devDependencies": {"jest": "29"}}',
                "pnpm-lock.yaml": "lockfileVersion: '9.0'\npackages:\n  jest@29.7.0:\n",
            },
            "unsupported jest\n",
        ),
        (
            {"package.json": '{"scripts": {"test": "vitest run"}}'},
            "unsupported vitest-without-a-lockfile-entry\n",
        ),
    ],
)
def test_the_runner_line(
    files: dict[str, str],
    line: str,
    main_state: Main,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each provider a lockfile pins, and a runner the lockfile does not."""
    planted = {"package.json": "{}"} | files
    main_state.enter(monkeypatch, planted)
    status = cj.main(["runner", *planted])
    assert (status, *capfd.readouterr()) == (0, line, "")


def test_a_package_json_that_is_not_an_object_names_no_runner(
    main_state: Main, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A JSON array declares nothing."""
    main_state.enter(monkeypatch, {"package.json": "[]"})
    status = cj.main(["runner", "package.json"])
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "")


def test_vitest_declared_without_a_lockfile_entry_is_named(
    main_state: Main, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Declared but not pinned: nothing the leg may run."""
    declared: dict[str, object] = {"devDependencies": {"vitest": "4.1.12"}}
    manifest = json.dumps(declared)
    main_state.enter(monkeypatch, {"package.json": manifest})
    status = cj.main(["runner", "package.json"])
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        0,
        "unsupported vitest-without-a-lockfile-entry\n",
        "",
    )


def test_another_runner_is_named(
    main_state: Main, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A jest tree is named so the skip says what it skipped."""
    declared: dict[str, object] = {"devDependencies": {"jest": "29"}}
    manifest = json.dumps(declared)
    main_state.enter(monkeypatch, {"package.json": manifest})
    status = cj.main(["runner", "package.json"])
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        0,
        "unsupported jest\n",
        "",
    )


FLAGS = [
    "--coverage.enabled=true",
    "--coverage.provider=v8",
    "--coverage.reporter=json-summary",
    "--coverage.reporter=lcov",
    "--coverage.reportsDirectory=/run/typescript",
]


class MeasuredRun:
    """`measured-run`: the vitest run on `measured`'s line (#2105)."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def enter(
        self,
        monkeypatch: pytest.MonkeyPatch,
        *command: str,
        files: dict[str, str] | None = None,
    ) -> list[str]:
        """Plant a scratch pnpm vitest tree with v8 and step into it.

        Returns:
            The argv that runs `command` on `measured`'s line.

        """
        lock = (
            "lockfileVersion: '9.0'\npackages:\n"
            "  vitest@4.1.12:\n  '@vitest/coverage-v8@4.1.12':\n"
        )
        planted = {"package.json": "{}", "pnpm-lock.yaml": lock} | (files or {})
        tmp = tempfile.mkdtemp(dir=self.tmp)
        for name, text in planted.items():
            (Path(tmp) / name).write_text(text)
        monkeypatch.chdir(tmp)
        return [
            "measured-run",
            "/run/typescript",
            "--tracked",
            *planted,
            "--",
            *command,
        ]


@fixture
def measured_run_state(tmp_path: Path) -> MeasuredRun:
    """Give each row its own MeasuredRun.

    Returns:
        The row's MeasuredRun.

    """
    return MeasuredRun(tmp_path)


def test_a_launched_run_gains_the_flags(
    measured_run_state: MeasuredRun,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`pnpm exec vitest run x`: the five flags, NUL-separated."""
    argv = measured_run_state.enter(monkeypatch, "pnpm", "exec", "vitest", "run", "x")
    status = cj.main(argv)
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    want = ["pnpm", "exec", "vitest", "run", "x", *FLAGS]
    assert "".join(f"{w}\0" for w in want) == out


@pytest.mark.usefixtures("measured_run_state")
def test_no_subcommand_is_run() -> None:
    """A bare vitest is its watch mode; `run` is inserted."""
    got = cj.measured_run(
        "v8", "/run/typescript", ["node_modules/.bin/vitest", "--silent"]
    )
    want: list[str] = ["node_modules/.bin/vitest", "run", "--silent", *FLAGS]
    assert want == got


@pytest.mark.parametrize(
    "command",
    [
        ["vitest", "list"],
        ["bunx", "vitest", "run"],
        ["python3", "-m", "unittest"],
        [],
    ],
)
def test_what_is_not_a_run_is_unchanged(
    measured_run_state: MeasuredRun,
    command: list[str],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Another subcommand, another launcher, or no vitest: nothing."""
    argv = measured_run_state.enter(monkeypatch, *command)
    status = cj.main(argv)
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "")


def test_a_tree_the_leg_reports_on_is_unchanged(
    measured_run_state: MeasuredRun,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No provider pinned: the leg names it; measured adds nothing."""
    lock = "lockfileVersion: '9.0'\npackages:\n  vitest@4.1.12:\n"
    argv = measured_run_state.enter(
        monkeypatch, "vitest", "run", files={"pnpm-lock.yaml": lock}
    )
    status = cj.main(argv)
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "")


def test_a_coverage_flag_of_its_own_is_refused(
    measured_run_state: MeasuredRun,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The leg owns the coverage flags: exit 1, named."""
    argv = measured_run_state.enter(
        monkeypatch, "vitest", "run", "--coverage.enabled=false"
    )
    status = cj.main(argv)
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == (
        "measured: --coverage.enabled=false is on the vitest run, which would"
        " measure TypeScript a second way or replace the measurement's own"
        " (#2105); drop it: the typescript leg sets vitest's coverage flags on"
        " the measured run\n"
    )


def test_an_istanbul_run_gains_its_provider(
    measured_run_state: MeasuredRun,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The provider flag names the one the lockfile pins."""
    argv = measured_run_state.enter(
        monkeypatch, "vitest", files={"pnpm-lock.yaml": pnpm_lock("istanbul")}
    )
    status = cj.main(argv)
    out, err = capfd.readouterr()
    flags = [flag.replace("=v8", "=istanbul") for flag in FLAGS]
    assert (status, err) == (0, "")
    assert "".join(f"{w}\0" for w in ["vitest", "run", *flags]) == out


def test_no_tracked_files_is_no_run(
    main_state: Main, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--tracked` left out names no file, so the command goes unchanged."""
    main_state.enter(monkeypatch, {"package.json": "{}"})
    status = cj.main(["measured-run", "/d", "--", "vitest", "run"])
    assert (status, *capfd.readouterr()) == (0, "", "")


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        (
            ["--help"],
            (
                "usage: belt coverage-js-runner [-h] {runner,measured-run} ...\n"
                "\n"
                "Name the tree's TypeScript runner, or measure its command\n"
                "\n"
                "positional arguments:\n"
                "  {runner,measured-run}\n"
                "    runner              print the runner line\n"
                "    measured-run        the command, measured\n"
                "\n"
                "options:\n"
                "  -h, --help            show this help message and exit\n"
            ),
        ),
        (
            ["runner", "--help"],
            (
                "usage: belt coverage-js-runner runner [-h] [TRACKED ...]\n"
                "\n"
                "positional arguments:\n"
                "  TRACKED\n"
                "\n"
                "options:\n"
                "  -h, --help  show this help message and exit\n"
            ),
        ),
        (
            ["measured-run", "--help"],
            (
                "usage: belt coverage-js-runner measured-run [-h] [--tracked"
                " [TRACKED ...]] DIRECTORY [COMMAND ...]\n"
                "\n"
                "positional arguments:\n"
                "  DIRECTORY\n"
                "  COMMAND               after --: the test command\n"
                "\n"
                "options:\n"
                "  -h, --help            show this help message and exit\n"
                "  --tracked [TRACKED ...]\n"
            ),
        ),
    ],
)
def test_the_help_says_what_each_mode_does(
    argv: list[str],
    said: str,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each mode's whole help, at a wide terminal."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as stopped:
        cj.main(argv)
    assert stopped.value.code == 0
    assert capfd.readouterr() == (said, "")


def test_no_mode_is_refused(capfd: pytest.CaptureFixture[str]) -> None:
    """A mode is required: argparse's usage error, status 2."""
    with pytest.raises(SystemExit) as stopped:
        cj.main([])
    assert stopped.value.code == USAGE
    assert "error: the following arguments are required: mode" in capfd.readouterr().err


# argparse's status for a command line it refuses.
USAGE = 2
