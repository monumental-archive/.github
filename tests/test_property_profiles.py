"""The plugin every property run loads: its refusals, in this process (#1332).

Each row plants property files and runs the gate over them, its pytest
a real in-process one that loads the belt's plugin, so the plugin's
hook judges what that pytest collected. The runner's own rows, over a
stand-in pytest, are test_property_runner.py's.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from belt.testing import property_runner

if TYPE_CHECKING:
    import types

    import pytest

GATE_LABEL = property_runner.LABELS["gate"]


# The real plugin, collecting planted property files in a pytest this
# row runs in process: what it refuses, and what it lets through.
PLANTED_HOLDS = """\
from hypothesis import given, strategies as st


@given(st.integers())
def test_holds(n):
    assert 2 * n % 2 == 0
"""
PLANTED_PLAIN = """\
def test_plain():
    pass
"""
PLANTED_BOUNDED = """\
from hypothesis import given, settings, strategies as st


@settings(max_examples=3)
@given(st.integers())
def test_few(n):
    assert isinstance(n, int)
"""


class Kept:
    """A plugin for a row's own pytest: it keeps the belt's plugin module.

    The row's pytest imports the belt's plugin itself and drops it from
    `sys.modules` when it returns, as every in-process run does; this
    holds the module it collected with, for the runner to read.
    """

    def __init__(self) -> None:
        """Hold no module yet."""
        self.module: types.ModuleType | None = None

    def pytest_collection_finish(self) -> None:
        """Keep the plugin module the collection ran."""
        self.module = sys.modules.get(property_runner.PLUGIN)


def collected_by_the_plugin(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, **files: str
) -> int:
    """Run the gate over planted files, its pytest a real in-process one.

    Returns:
        The runner's exit status.

    """
    monkeypatch.setattr(sys, "dont_write_bytecode", sys.dont_write_bytecode)
    monkeypatch.chdir(pytester.path)
    monkeypatch.setenv("MISE_TASK_NAME", GATE_LABEL)
    for name, text in files.items():
        pytester.makepyfile(**{name: text})

    def inprocess(argv: list[str]) -> int:
        # Each run imports the plugin afresh, with the Hypothesis it
        # imports: the module kept from the last would register its
        # profiles with a Hypothesis this run no longer has.
        monkeypatch.delitem(sys.modules, property_runner.PLUGIN, raising=False)
        kept = Kept()
        plugins: list[object] = [kept]
        status = int(pytester.runpytest_inprocess(*argv, plugins=plugins).ret)
        if kept.module is not None:
            monkeypatch.setitem(sys.modules, property_runner.PLUGIN, kept.module)
        return status

    paths = [pytester.path / f"{name}.py" for name in files]
    environ = {property_runner.WORKERS: "1"}
    return property_runner.run("gate", paths, environ, pytest_main=inprocess)


def test_the_plugin_lets_a_property_file_run(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A file whose one test is a property, under the profile's bounds, holds."""
    status = collected_by_the_plugin(pytester, monkeypatch, prop_holds=PLANTED_HOLDS)
    assert status == 0, capfd.readouterr()
    assert capfd.readouterr().out.endswith(f"{GATE_LABEL}: 1 file(s) held\n")


def test_the_plugin_refuses_a_bare_file_and_a_test_with_its_own_bounds(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Both refusals named by the real plugin, and nothing run after."""
    status = collected_by_the_plugin(
        pytester, monkeypatch, prop_plain=PLANTED_PLAIN, prop_few=PLANTED_BOUNDED
    )
    err = capfd.readouterr().err
    assert status == 1
    assert f"{GATE_LABEL}: prop_plain.py: holds no Hypothesis test (no @given)" in err
    assert (
        f"{GATE_LABEL}: prop_few.py::test_few sets its own bounds (max_examples=3);"
        " the belt's profile owns them"
    ) in err
