"""belt.testing.property_profiles, the runner's plugin, as properties (#1696).

The example rows over the real plugin are `test_property_profiles.py`'s;
these are the properties.

- Invariance (V): the plugin refuses exactly the files that hold no
  Hypothesis test, exactly the tests that restate a bound, whichever of
  the four they restate and to whatever value (#3663), and exactly those
  whose signature prints an address.
- Invariance (V): what is read of a search's record is each failing input
  and each test the fuzzer could not run, and no failure it has marked
  fixed (#3806). An input saved as its choices alone is given only where its
  test has no whole one (#3882), and is in the test's corpus by the time the
  record is read again, where the next search tries it (#3808).
"""

from __future__ import annotations

import functools
import tempfile
import types
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, override

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.database import InMemoryExampleDatabase
from hypothesis.extra.hypofuzz.database import (
    FailureState,
    FatalFailure,
    HypofuzzDatabase,
    Observation,
    ObservationMetadata,
    ObservationStatus,
)
from hypothesis.internal.conjecture.data import Status

from belt import decoded
from belt.testing import property_profiles

if TYPE_CHECKING:
    from collections.abc import Callable

    from hypothesis.database import ExampleDatabase


@st.composite
def restated(draw: st.DrawFn, profile: settings) -> tuple[settings, list[str]]:
    """Draw a test's own `@settings`: any of the four bounds, any value.

    Returns:
        The settings, over the profile, and what the plugin says of each
        bound that is not the profile's, in its order.

    """
    held = property_profiles.bounds(profile)
    examples = draw(st.just(profile.max_examples) | st.integers(1, 20_000))
    derandomize = draw(st.booleans())
    deadline = draw(st.none() | st.integers(1, 1000))
    database: ExampleDatabase | None = None
    # Hypothesis takes no database beside `derandomize=True`.
    if not derandomize:
        fresh = st.builds(InMemoryExampleDatabase)
        database = draw(st.sampled_from([None, profile.database]) | fresh)
    own = settings(
        profile,
        max_examples=examples,
        derandomize=derandomize,
        database=database,
        deadline=deadline,
    )
    # A deadline is Hypothesis's own duration, written in milliseconds.
    said = {
        "max_examples": (f"{examples}", examples == profile.max_examples),
        "derandomize": (f"{derandomize}", derandomize == profile.derandomize),
        "database": (f"{database!r}", database == held["database"]),
        "deadline": (f"timedelta(milliseconds={deadline})", deadline is None),
    }
    return own, [f"{name}={text}" for name, (text, same) in said.items() if not same]


def plain() -> None:
    """Draw nothing: the test that is no Hypothesis test."""


@given(st.integers())
def holds(n: int) -> None:
    """Hold for any integer, as a property file's Hypothesis test does."""
    assert 2 * n % 2 == 0


@given(n=st.integers())
def seeded(n: int, table: object = object()) -> None:
    """Print an address in its signature, which its seed is made from."""
    assert isinstance(n, int)
    assert table is not None


def another(of: Callable[[], None]) -> Callable[[], None]:
    """Make a Hypothesis test that no `@settings` has marked yet.

    Returns:
        A test with all that `@given` left on `of`.

    """

    @functools.wraps(of)
    def test() -> None:
        of()

    return test


class Found(NamedTuple):
    """One test of a collection, and what the plugin is to say of it."""

    path: str
    func: object
    # Each bound it restates.
    bounds: list[str]
    # Whether its signature prints an address.
    addressed: bool


@st.composite
def collected(draw: st.DrawFn, profile: settings) -> list[Found]:
    """Draw what a collection found: each test's file, and the test itself.

    Returns:
        The tests: a property, bounds of its own or none, an address in its
        signature or none, a plain test, and an item with no function
        behind it.

    """
    tests: list[Found] = []
    for _ in range(draw(st.integers(0, 6))):
        path = draw(st.sampled_from(["a.py", "b.py", "c.py"]))
        kind = draw(st.sampled_from(["property", "bounded", "plain", "none"]))
        if kind == "none":
            tests.append(Found(path, None, [], addressed=False))
        elif kind == "plain":
            tests.append(Found(path, plain, [], addressed=False))
        else:
            addressed = draw(st.booleans())
            made = another(seeded if addressed else holds)
            own, said = draw(restated(profile)) if kind == "bounded" else (profile, [])
            tests.append(Found(path, own(made), said, addressed))
    return tests


class Planted(pytest.Item):
    """An item of a collection: its id, and the function behind it if any."""

    obj: object

    @override
    def runtest(self) -> None:
        """Run nothing: the plugin reads an item and never runs one."""


@pytest.fixture(scope="module")
def session(request: pytest.FixtureRequest) -> pytest.Session:
    """Name the run a planted item belongs to.

    A fixture, since the search by coverage gives a test its fixtures and not
    `request` itself (#3881).

    Returns:
        The session.

    """
    return request.session


# The plugin's judgment of what was collected, by the hook pytest calls.
@given(data=st.data(), name=st.sampled_from(["gate", "audit", "fuzz"]))
def test_exactly_the_files_and_tests_that_break_the_rules(
    session: pytest.Session, data: st.DataObject, name: str
) -> None:
    """V: each file with no property, each restated bound, each address."""
    profile = settings.get_profile(name)
    tests = data.draw(collected(profile))
    items: list[pytest.Item] = []
    for i, (path, func, *_) in enumerate(tests):
        nodeid = f"{path}::t{i}"
        item = Planted.from_parent(session, name=f"t{i}", nodeid=nodeid)
        if func is not None:
            item.obj = func
        items.append(item)
    held = {test.path for test in tests if test.func not in {None, plain}}
    bare = dict.fromkeys(test.path for test in tests if test.path not in held)
    want = [
        *(f"{path}: holds no Hypothesis test (no @given)" for path in bare),
        *(
            f"{test.path}::t{i} sets its own bounds ({', '.join(test.bounds)});"
            " the belt's profile owns them"
            for i, test in enumerate(tests)
            if test.bounds
        ),
        *(
            f"{test.path}::t{i} draws other inputs in every process: its signature"
            " prints a memory address (table), which its seed is made from; name the"
            " annotation with a `type` alias"
            for i, test in enumerate(tests)
            if test.addressed
        ),
    ]
    refused: list[str] = []
    running = settings.get_current_profile_name()
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(property_profiles, "REFUSED", refused)
        # The run's profile is loaded by the time pytest calls the hook.
        settings.load_profile(name)
        try:
            property_profiles.pytest_collection_modifyitems(items)
        finally:
            settings.load_profile(running)
    assert refused == want


def test_the_fuzz_profile_alone_keeps_a_database() -> None:
    """The fuzzer's bounds are the audit's, over Hypothesis's own database."""
    kept = settings.get_profile("default").database
    assert property_profiles.bounds(settings.get_profile("fuzz")) == {
        "max_examples": property_profiles.AUDIT_EXAMPLES,
        "derandomize": False,
        "database": kept,
        "deadline": None,
    }


def test_the_profiles_hold_the_four_bounds() -> None:
    """Gate derandomised and bounded, audit larger; no database or deadline."""
    gate, audit = settings.get_profile("gate"), settings.get_profile("audit")
    assert property_profiles.bounds(gate) == {
        "max_examples": property_profiles.GATE_EXAMPLES,
        "derandomize": True,
        "database": None,
        "deadline": None,
    }
    assert property_profiles.bounds(audit) == {
        "max_examples": property_profiles.AUDIT_EXAMPLES,
        "derandomize": False,
        "database": None,
        "deadline": None,
    }


class Failure(NamedTuple):
    """One failure a search saved: its state, its choices, and what they gave."""

    state: FailureState
    choices: tuple[int, ...]
    # None where the search ended before it was saved.
    said: tuple[str, str, str | None] | None


# Lone surrogates among them, which a test's words can hold.
WORDS = st.text(
    st.characters(exclude_characters="\r", exclude_categories=[]), max_size=8
)
FAILURES = st.lists(
    st.builds(
        Failure,
        st.sampled_from(FailureState),
        st.tuples(st.integers()),
        st.none() | st.tuples(WORDS, WORDS, st.none() | WORDS),
    ),
    max_size=4,
    # One state holds the same choices once; two can each hold them.
    unique_by=lambda each: (each.state, each.choices),
)


def printable(text: str) -> str:
    """Write each lone surrogate as its escape.

    Returns:
        The text, as a UTF-8 file can hold it.

    """
    return text.encode(errors="backslashreplace").decode()


def observed(said: tuple[str, str, str | None]) -> Observation:
    """Make what HypoFuzz saves of a failing input.

    Returns:
        The observation: its input, its reason and its traceback.

    """
    representation, reason, traceback = said
    return Observation(
        type="test_case",
        status=ObservationStatus.FAILED,
        status_reason=reason,
        representation=representation,
        arguments={},
        how_generated="",
        features={},
        timing={},
        metadata=ObservationMetadata(
            traceback=traceback,
            reproduction_decorator=None,
            predicates={},
            backend={},
            sys_argv=[],
            os_getpid=0,
            imported_at=0.0,
            data_status=Status.INTERESTING,
        ),
        property="",
        run_start=0.0,
        stability=None,
    )


# A search's record, written by HypoFuzz's own database.
@given(st.lists(st.tuples(FAILURES, st.none() | WORDS), max_size=3))
def test_the_record_is_every_failure_but_the_fixed(
    tests: list[tuple[list[Failure], str | None]],
) -> None:
    """V: each named by its test, its input's words whole and printable."""
    database = HypofuzzDatabase(InMemoryExampleDatabase())
    targets: list[types.SimpleNamespace] = []
    want: list[list[str]] = []
    moved: dict[bytes, set[tuple[int, ...]]] = {}
    for i, (failures, fatal) in enumerate(tests):
        nodeid, key = f"prop_x.py::t{i}", bytes([i]) * 48
        whole: list[list[str]] = []
        alone: list[list[str]] = []
        moved[key] = set()
        targets.append(
            types.SimpleNamespace(nodeid=nodeid, database_key=key, database=database)
        )
        for state, choices, said in failures:
            seen = None if said is None else observed(said)
            database.failures(state=state).save(key, choices, seen)
            if state is FailureState.FIXED:
                continue
            if said is None:
                alone.append([nodeid, "choices", repr(choices)])
                moved[key].add(choices)
            else:
                told = "\n".join(part for part in said if part)
                whole.append([nodeid, "input", printable(told)])
        want += whole or alone
        if fatal is not None:
            database.fatal_failures.save(key, FatalFailure(nodeid, fatal))
            want.append([nodeid, "unrun", printable(fatal)])

    def collect(named: list[str]) -> types.SimpleNamespace:
        assert named == ["prop_x.py"]
        return types.SimpleNamespace(fuzz_targets=targets)

    with (
        pytest.MonkeyPatch.context() as patched,
        tempfile.TemporaryDirectory() as scratch,
    ):
        patched.setattr(property_profiles, "collect_tests", collect)
        out = Path(scratch, "recorded.json")
        got: list[list[object]] = []
        for _ in range(2):
            property_profiles.record(str(out), "prop_x.py")
            got.append(decoded.as_array(decoded.json_file(out), "the record"))
    again = [each for each in want if each[1] != "choices"]
    for read, told_of in zip(got, (want, again), strict=True):
        assert sorted(map(repr, read)) == sorted(map(repr, told_of))
    for key, inputs in moved.items():
        assert set(database.corpus.fetch(key)) == inputs
