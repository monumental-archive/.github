"""Tests for coverage_js_runner.py's readers (#1659, #2105).

The runner line a tree's package.json and lockfile answer, and the
vitest run `measured` reads off its own command line (`measured_run`).
"""

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import coverage_js_runner as cj
from belt import findings

if TYPE_CHECKING:
    from collections.abc import Callable

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "coverage:check"


@pytest.fixture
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


class Tree:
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


@pytest.fixture
def tree_state(tmp_path: Path) -> Tree:
    """Give each row its own Tree.

    Returns:
        The row's Tree.

    """
    return Tree(tmp_path)


def test_no_tracked_package_json_names_nothing(
    tree_state: Tree, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """An untracked package.json is never read."""
    tree_state.enter(monkeypatch, {"package.json": "{"})
    assert cj.runner([]) is None
    assert capfd.readouterr() == ("", "")


def test_an_unreadable_package_json_is_refused(
    tree_state: Tree, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Broken JSON is refused, named, never read as no runner."""
    tree_state.enter(monkeypatch, {"package.json": "{"})
    with pytest.raises(findings.RefusedError) as refused:
        cj.runner(["package.json"])
    refused.value.write()
    out, err = capfd.readouterr()
    assert not out
    assert err.startswith(f"{TASK}: package.json: "), err


def test_a_tracked_package_json_that_is_gone_is_named(
    tree_state: Tree, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The read's own error, under package.json."""
    tree_state.enter(monkeypatch, {})
    with pytest.raises(findings.RefusedError) as refused:
        cj.runner(["package.json"])
    refused.value.write()
    assert capfd.readouterr() == (
        "",
        f"{TASK}: package.json: [Errno 2] No such file or directory: 'package.json'\n",
    )


def test_a_lockfile_that_is_not_utf8_is_refused_by_name(
    tree_state: Tree, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The loader's refusal names the lockfile it read."""
    tree_state.enter(monkeypatch, {"package.json": "{}"})
    Path("pnpm-lock.yaml").write_bytes(b"lockfileVersion: \xff\n")
    with pytest.raises(findings.RefusedError) as refused:
        cj.runner(["package.json", "pnpm-lock.yaml"])
    refused.value.write()
    assert capfd.readouterr() == (
        "",
        f"{TASK}: pnpm-lock.yaml: not UTF-8: byte 17 cannot be decoded\n",
    )


def test_a_lockfile_that_does_not_read_is_its_own_finding(
    tree_state: Tree, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The finding's subject is the lockfile, not package.json (#2667)."""
    tree_state.enter(monkeypatch, {"package.json": "{}"})
    Path("package-lock.json").mkdir()
    with pytest.raises(findings.RefusedError) as refused:
        cj.runner(["package.json", "package-lock.json"])
    refused.value.write()
    assert capfd.readouterr() == (
        "",
        f"{TASK}: package-lock.json: [Errno 21] Is a directory: 'package-lock.json'\n",
    )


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
        ({"pnpm-lock.yaml": pnpm_lock("v8")}, "vitest v8"),
        ({"pnpm-lock.yaml": pnpm_lock("v8", "istanbul")}, "vitest both"),
        ({"pnpm-lock.yaml": pnpm_lock()}, "vitest none"),
        (
            {
                "package-lock.json": (
                    '{"packages": {"node_modules/vitest": {},'
                    ' "node_modules/@vitest/coverage-istanbul": {}}}'
                )
            },
            "vitest istanbul",
        ),
        (
            {
                "package.json": '{"devDependencies": {"jest": "29"}}',
                "pnpm-lock.yaml": "lockfileVersion: '9.0'\npackages:\n  jest@29.7.0:\n",
            },
            "unsupported jest",
        ),
        (
            {"package.json": '{"scripts": {"test": "vitest run"}}'},
            "unsupported vitest-without-a-lockfile-entry",
        ),
        ({"package.json": "[]"}, None),
        (
            {"package.json": '{"devDependencies": {"vitest": "4.1.12"}}'},
            "unsupported vitest-without-a-lockfile-entry",
        ),
        (
            {"package.json": '{"devDependencies": {"jest": "29"}}'},
            "unsupported jest",
        ),
    ],
)
def test_the_runner_line(
    files: dict[str, str],
    line: str | None,
    tree_state: Tree,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each provider a lockfile pins, a runner it does not, and none declared."""
    planted = {"package.json": "{}"} | files
    tree_state.enter(monkeypatch, planted)
    assert cj.runner(list(planted)) == line
    assert capfd.readouterr() == ("", "")


FLAGS = [
    "--coverage.enabled=true",
    "--coverage.provider=v8",
    "--coverage.reporter=json-summary",
    "--coverage.reporter=lcov",
    "--coverage.reportsDirectory=/run/typescript",
]


def test_a_launched_run_gains_the_flags() -> None:
    """`pnpm exec vitest run x`: the five flags appended."""
    command = ["pnpm", "exec", "vitest", "run", "x"]
    got = cj.measured_run("v8", "/run/typescript", command)
    assert got == [*command, *FLAGS]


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
def test_what_is_not_a_run_is_unchanged(command: list[str]) -> None:
    """Another subcommand, another launcher, or no vitest: nothing."""
    assert cj.measured_run("v8", "/run/typescript", command) is None


def test_a_coverage_flag_of_its_own_is_refused() -> None:
    """The leg owns the coverage flags: refused, named."""
    with pytest.raises(findings.RefusedError) as refused:
        cj.measured_run(
            "v8", "/run/typescript", ["vitest", "run", "--coverage.enabled=false"]
        )
    assert (refused.value.subject, refused.value.status) == ("", 1)
    assert str(refused.value) == (
        "--coverage.enabled=false is on the vitest run, which would"
        " measure TypeScript a second way or replace the measurement's own"
        " (#2105); drop it: the typescript leg sets vitest's coverage flags on"
        " the measured run"
    )


def test_an_istanbul_run_gains_its_provider() -> None:
    """The provider flag names the one the caller read."""
    got = cj.measured_run("istanbul", "/run/typescript", ["vitest"])
    flags = [flag.replace("=v8", "=istanbul") for flag in FLAGS]
    assert got == ["vitest", "run", *flags]
