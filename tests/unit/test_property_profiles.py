"""The plugin every property run loads, in this process (#1332).

Each row plants property files and runs the gate over them, its pytest
a real in-process one that loads the belt's plugin, so the plugin's
hook judges what that pytest collected. The last row runs a property
under each profile, one of which keeps an example database (#3671). What the
plugin reads of a search's record is read here from a database the row wrote
(#3882), and from one a real search left in test_property_runner.py, which has
the runner's own rows too.
"""

from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt.testing import property_runner

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator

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
    holds the module it collected with, for the runner to read. The
    Hypothesis it imported goes with it, still holding the interpreter's one
    tracing slot, so the next row's own Hypothesis would warn it cannot
    trace: each gives the slot up as its pytest ends.
    """

    def __init__(self) -> None:
        """Hold no module yet."""
        self.module: types.ModuleType | None = None

    def pytest_collection_finish(self) -> None:
        """Keep the plugin module the collection ran."""
        self.module = sys.modules.get(property_runner.PLUGIN)

    @staticmethod
    def pytest_unconfigure() -> None:
        """Give up the tracing slot the run's Hypothesis took."""
        sys.modules["hypothesis.internal.branches"].uninstall()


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
        status = int(pytester.runpytest_inprocess(*argv, plugins=[kept]).ret)
        if kept.module is not None:
            monkeypatch.setitem(sys.modules, property_runner.PLUGIN, kept.module)
        return status

    paths = [pytester.path / name for name in files if name != "conftest.py"]
    environ = {property_runner.WORKERS: "1"}
    return property_runner.run("gate", paths, environ, pytest_main=inprocess)


@pytest.mark.parametrize("name", ["prop_holds.py", "prop_x_test.py"])
def test_the_plugin_lets_a_property_file_run(
    name: str,
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A file whose one test is a property, under the profile's bounds, holds.

    Whatever its name: the runner names the file, so the config's
    `python_files` leaves out none (#3771).
    """
    status = collected_by_the_plugin(pytester, monkeypatch, {name: HOLDS})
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


# A name only a type checker resolves, inside a container: on Python 3.15
# the signature prints it with its owner's address (#3780).
CONTAINED = """\
from typing import TYPE_CHECKING

from hypothesis import given, strategies as st

if TYPE_CHECKING:
    from decimal import Decimal

type Named = dict[str, Decimal]


@given(st.just({}), st.integers())
def test_contained(table: dict[str, Decimal], n: int) -> None:
    assert not table
"""


def test_a_signature_that_prints_an_address_is_refused(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Its seed would differ in every process: named, with the remedy."""
    files = {"prop_seed.py": CONTAINED}
    status = collected_by_the_plugin(pytester, monkeypatch, files)
    assert status == 1
    assert capfd.readouterr().err == (
        f"{GATE_LABEL}: prop_seed.py::test_contained draws other inputs in every"
        " process: its signature prints a memory address (table), which its seed"
        " is made from; name the annotation with a `type` alias\n"
    )


def test_a_type_alias_of_the_same_annotation_is_not_refused(
    pytester: pytest.Pytester,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The alias prints its own name, so the seed is the test's alone."""
    text = CONTAINED.replace("table: dict[str, Decimal]", "table: Named")
    status = collected_by_the_plugin(pytester, monkeypatch, {"prop_seed.py": text})
    out, err = capfd.readouterr()
    assert (status, err) == (0, ""), out


@pytest.fixture
def plugin(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> Generator[types.ModuleType]:
    """Import the plugin itself, for a row to read a record in this process.

    `pytester` puts back the modules it brings. The Hypothesis among them
    takes the interpreter's one tracing slot, and gives it up as the row ends.

    Yields:
        The module.

    """
    del pytester
    monkeypatch.delitem(sys.modules, property_runner.PLUGIN, raising=False)
    yield importlib.import_module(property_runner.PLUGIN)
    sys.modules["hypothesis.internal.branches"].uninstall()


def account(choices: tuple[int, ...]) -> dict[str, object]:
    """Write what HypoFuzz saves of a failing input beside its choices.

    Returns:
        The observation's fields.

    """
    return {
        "type": "test_case",
        "status": "failed",
        "status_reason": "AssertionError",
        "representation": f"test_x{choices}",
        "arguments": {},
        "how_generated": "",
        "features": {},
        "timing": {},
        "metadata": {
            "traceback": None,
            "reproduction_decorator": None,
            "predicates": {},
            "backend": {},
            "sys_argv": [],
            "os_getpid": 0,
            "imported_at": 0.0,
            "data_status": 3,
        },
        "property": "",
        "run_start": 0.0,
        "stability": None,
    }


@pytest.mark.parametrize(
    ("whole", "alone", "told"),
    [
        pytest.param(
            [("UNSHRUNK", (1000,))],
            [("SHRUNK", (1000,))],
            [("input", "test_x(1000,)\nAssertionError")],
            id="one failure, its shrunk save cut short",
        ),
        pytest.param(
            [("UNSHRUNK", (1234,))],
            [("SHRUNK", (1000,))],
            [("input", "test_x(1234,)\nAssertionError")],
            id="one failure, shrunk to other choices",
        ),
        pytest.param(
            [],
            [("SHRUNK", (1000,))],
            [("choices", "(1000,)")],
            id="choices alone, shrunk",
        ),
        pytest.param(
            [],
            [("UNSHRUNK", (1000,))],
            [("choices", "(1000,)")],
            id="choices alone, unshrunk",
        ),
        pytest.param(
            [("UNSHRUNK", (1234,)), ("SHRUNK", (1000,))],
            [],
            [
                ("input", "test_x(1000,)\nAssertionError"),
                ("input", "test_x(1234,)\nAssertionError"),
            ],
            id="a whole failure in each state",
        ),
    ],
)
def test_choices_alone_are_told_only_where_no_failure_is_whole(
    plugin: types.ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    whole: list[tuple[str, tuple[int, ...]]],
    alone: list[tuple[str, tuple[int, ...]]],
    told: list[tuple[str, str]],
) -> None:
    """The two states are read together, and choices alone go to the corpus.

    A search ended inside its save of a shrunk failure leaves the choices
    alone there, and the failure whole where it was unshrunk (#3882).
    """
    hypofuzz = importlib.import_module("hypothesis.extra.hypofuzz.database")
    memory = importlib.import_module("hypothesis.database").InMemoryExampleDatabase()
    database, key = hypofuzz.HypofuzzDatabase(memory), b"k" * 48
    for state, choices in whole:
        seen = hypofuzz.Observation.from_dict(account(choices))
        database.failures(state=plugin.FailureState[state]).save(key, choices, seen)
    for state, choices in alone:
        database.failures(state=plugin.FailureState[state]).save(key, choices, None)
    target = types.SimpleNamespace(
        nodeid="prop_x.py::test_x", database_key=key, database=database
    )
    collected = types.SimpleNamespace(fuzz_targets=[target])
    monkeypatch.setattr(plugin, "collect_tests", lambda _: collected)
    assert plugin.recorded(["prop_x.py"]) == [
        ("prop_x.py::test_x", kind, text) for kind, text in told
    ]
    left = [
        (state, choices)
        for state in ("UNSHRUNK", "SHRUNK")
        for choices in database.failures(state=plugin.FailureState[state]).fetch(key)
    ]
    assert left == whole
    assert list(database.corpus.fetch(key)) == [choices for _, choices in alone]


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


PROPERTY = Path("prop_x.py")
# Its phases are all but the one that explains a failure, which traces: mutmut's
# whole-suite run holds the tool id Hypothesis traces under (#3310).
FAILS = """\
from hypothesis import Phase, given, settings, strategies as st


@settings(phases=[Phase.reuse, Phase.generate, Phase.shrink])
@given(st.integers())
def test_holds(n):
    assert n < 10
"""
# The id of `sys.monitoring` Hypothesis traces under.
TRACING = 3


class Profiled:
    """A property run under one of the belt's profiles, over one storage directory."""

    def __init__(
        self, pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Name a storage directory nothing has written yet."""
        self.pytester = pytester
        self.monkeypatch = monkeypatch
        self.storage = pytester.path / "storage"
        monkeypatch.setenv(property_runner.STORAGE, str(self.storage))
        monkeypatch.setattr(sys, "dont_write_bytecode", sys.dont_write_bytecode)
        monkeypatch.chdir(pytester.path)

    def run(self, profile: str, text: str) -> pytest.RunResult:
        """Run a property file under a profile, the plugin imported afresh.

        Returns:
            The run's result.

        """
        PROPERTY.write_text(text)
        self.monkeypatch.delitem(sys.modules, property_runner.PLUGIN, raising=False)
        return self.pytester.runpytest_inprocess(
            *property_runner.arguments(profile, [PROPERTY], seed=None, report=None),
            plugins=[Kept()],
        )


@pytest.fixture
def profiled(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> Profiled:
    """Give a row its runs over one storage directory.

    Returns:
        The runs.

    """
    return Profiled(pytester, monkeypatch)


@pytest.fixture
def _held() -> Iterator[None]:
    """Hold the id Hypothesis traces under, where no tool does yet."""
    mine = sys.monitoring.get_tool(TRACING) is None
    if mine:
        sys.monitoring.use_tool_id(TRACING, "another tool")
    yield
    if mine:
        sys.monitoring.free_tool_id(TRACING)


@pytest.mark.usefixtures("_held")
@pytest.mark.parametrize(
    ("profile", "kept"), [("gate", False), ("audit", False), ("fuzz", True)]
)
def test_only_the_search_keeps_a_failing_input(
    profile: str, profiled: Profiled, *, kept: bool
) -> None:
    """Each fails for an input it drew, and the fuzz profile alone saves it.

    Whatever holds the tracing id, which a run under mutmut finds held.
    """
    done = profiled.run(profile, FAILS)
    done.assert_outcomes(failed=1)
    done.stdout.re_match_lines([r"E\s+n=10,$"])
    assert (profiled.storage / "examples").exists() is kept
