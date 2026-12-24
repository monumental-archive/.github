"""Tests for coverage_js_runner.py's readers (#1659, #2105, #3084).

The provider a tree's lockfile pins beside vitest, and the vitest run
`measured` reads off its own command line (`measured_run`).
"""

from typing import TYPE_CHECKING

import pytest

from belt import coverage_js_runner as cj
from belt import findings

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support


# A pnpm lockfile's entries for vitest and each named provider.
def pnpm_lock(*providers: str) -> str:
    """Write a pnpm lockfile pinning vitest and `providers`.

    Returns:
        The lockfile's text.

    """
    entries = "".join(f"  '@vitest/coverage-{name}@4.1.12':\n" for name in providers)
    return f"lockfileVersion: '9.0'\npackages:\n  vitest@4.1.12:\n{entries}"


@pytest.mark.parametrize(
    ("files", "provider"),
    [
        ({"pnpm-lock.yaml": pnpm_lock("v8")}, "v8"),
        ({"pnpm-lock.yaml": pnpm_lock("istanbul")}, "istanbul"),
        ({"pnpm-lock.yaml": pnpm_lock("v8", "istanbul")}, "both"),
        ({"pnpm-lock.yaml": pnpm_lock()}, "none"),
        (
            {"pnpm-lock.yaml": "packages:\n  '@vitest/coverage-v8@4.1.12':\n"},
            None,
        ),
        (
            {
                "package-lock.json": (
                    '{"packages": {"node_modules/vitest": {},'
                    ' "node_modules/@vitest/coverage-istanbul": {}}}'
                )
            },
            None,
        ),
        ({}, None),
    ],
    ids=["v8", "istanbul", "both", "none", "no vitest", "npm's lockfile", "no file"],
)
def test_the_provider_a_tree_pins(
    files: dict[str, str],
    provider: str | None,
    tmp_path: Path,
    track: support.Track,
) -> None:
    """Each provider pnpm's lockfile pins, and each tree that pins no vitest."""
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    track(tmp_path)
    assert cj.provider(tmp_path) == provider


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
    assert ["node_modules/.bin/vitest", "run", "--silent", *FLAGS] == got


@pytest.mark.parametrize(
    "command",
    [
        ["vitest", "list"],
        ["bunx", "vitest", "run"],
        ["npx", "vitest", "run"],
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
