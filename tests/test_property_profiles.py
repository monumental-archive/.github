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
HOLDS = """\
from hypothesis import given, strategies as st


@given(st.integers())
def test_holds(n):
    assert 2 * n % 2 == 0
"""
PLAIN = """\
def test_plain():
    pass
"""
BOUNDED = """\
from hypothesis import given, settings, strategies as st


@settings(max_examples=3, derandomize=False)
@given(st.integers())
def test_few(n):
    assert isinstance(n, int)
"""
# pytest's own example of tests that are not Python: each line of a
# `.yaml` file is an item with no function behind it.
NOT_PYTHON = """\
import pytest


class Lines(pytest.File):
    def collect(self):
        for line in self.path.read_text().splitlines():
            yield Line.from_parent(self, name=line)


class Line(pytest.Item):
    def runtest(self):
        pass


def pytest_collect_file(parent, file_path):
    if file_path.suffix == ".yaml":
        return Lines.from_parent(parent, path=file_path)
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
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    files: dict[str, str],
) -> int:
    """Run the gate over planted files, its pytest a real in-process one.

    Returns:
        The runner's exit status.

    """
    monkeypatch.setattr(sys, "dont_write_bytecode", sys.dont_write_bytecode)
    monkeypatch.chdir(pytester.path)
    monkeypatch.setenv("MISE_TASK_NAME", GATE_LABEL)
    for name, text in files.items():
        (pytester.path / name).write_text(text)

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

    paths = [pytester.path / name for name in files if name != "conftest.py"]
    environ = {property_runner.WORKERS: "1"}
    return property_runner.run("gate", paths, environ, pytest_main=inprocess)


def test_the_plugin_lets_a_property_file_run(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A file whose one test is a property, under the profile's bounds, holds."""
    status = collected_by_the_plugin(pytester, monkeypatch, {"prop_holds.py": HOLDS})
    out, err = capfd.readouterr()
    assert (status, err) == (0, ""), out
    assert out.endswith(f"{GATE_LABEL}: 1 file(s) held\n")


def test_one_property_among_plain_tests_holds_the_file(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A property, then a plain test: the file holds a property, so it runs."""
    files = {"prop_mixed.py": HOLDS + "\n\n" + PLAIN}
    status = collected_by_the_plugin(pytester, monkeypatch, files)
    out, err = capfd.readouterr()
    assert (status, err) == (0, ""), out
    assert out.endswith(f"{GATE_LABEL}: 1 file(s) held\n")


def test_a_bound_the_profile_already_sets_is_not_refused(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`derandomize=True` restates the gate's own value: judged by the gate's."""
    files = {
        "prop_same.py": HOLDS.replace(
            "@given", "@settings(derandomize=True)\n@given"
        ).replace("import given,", "import given, settings,")
    }
    status = collected_by_the_plugin(pytester, monkeypatch, files)
    out, err = capfd.readouterr()
    assert (status, err) == (0, ""), out


def test_the_plugin_refuses_a_bare_file_and_a_test_with_its_own_bounds(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Both refusals named by the real plugin, each bound, and nothing run."""
    files = {"prop_few.py": BOUNDED, "prop_plain.py": PLAIN}
    status = collected_by_the_plugin(pytester, monkeypatch, files)
    assert status == 1
    assert capfd.readouterr().err == (
        f"{GATE_LABEL}: prop_plain.py: holds no Hypothesis test (no @given)\n"
        f"{GATE_LABEL}: prop_few.py::test_few sets its own bounds"
        " (max_examples=3, derandomize=False); the belt's profile owns them\n"
    )


def test_a_class_of_plain_tests_is_refused_by_its_file(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A test class's rows are judged by the file that holds them."""
    files = {"prop_class.py": "class TestPlain:\n    def test_a(self):\n        pass\n"}
    status = collected_by_the_plugin(pytester, monkeypatch, files)
    assert status == 1
    assert capfd.readouterr().err == (
        f"{GATE_LABEL}: prop_class.py: holds no Hypothesis test (no @given)\n"
    )


def test_an_item_with_no_function_is_no_property(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A file a plugin collects as items with no function holds no property."""
    files = {"conftest.py": NOT_PYTHON, "prop_lines.yaml": "one\ntwo\n"}
    status = collected_by_the_plugin(pytester, monkeypatch, files)
    assert status == 1
    assert capfd.readouterr().err == (
        f"{GATE_LABEL}: prop_lines.yaml: holds no Hypothesis test (no @given)\n"
    )
