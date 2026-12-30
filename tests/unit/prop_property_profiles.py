"""belt.testing.property_profiles, the runner's plugin, as properties (#1696).

The example rows over the real plugin are `test_property_profiles.py`'s;
these are the properties.

- Invariance (V): the plugin refuses exactly the files that hold no
  Hypothesis test, and exactly the tests that restate a bound, whichever
  of the four they restate and to whatever value (#3663).
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, override

import pytest
from hypothesis import Phase, given, settings
from hypothesis import strategies as st
from hypothesis.database import InMemoryExampleDatabase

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


def another() -> Callable[[], None]:
    """Make a Hypothesis test that no `@settings` has marked yet.

    Returns:
        A test with all that `@given` left on `holds`.

    """

    @functools.wraps(holds)
    def test() -> None:
        holds()

    return test


type Test = tuple[str, object, list[str]]


@st.composite
def collected(draw: st.DrawFn, profile: settings) -> list[Test]:
    """Draw what a collection found: each test's file, itself and its bounds.

    Returns:
        The tests: a property, bounds of its own or none, a plain test,
        and an item with no function behind it.

    """
    tests: list[Test] = []
    for _ in range(draw(st.integers(0, 6))):
        path = draw(st.sampled_from(["a.py", "b.py", "c.py"]))
        kind = draw(st.sampled_from(["property", "bounded", "plain", "none"]))
        if kind == "none":
            tests.append((path, None, []))
        elif kind == "plain":
            tests.append((path, plain, []))
        elif kind == "property":
            tests.append((path, profile(another()), []))
        else:
            own, said = draw(restated(profile))
            tests.append((path, own(another()), said))
    return tests


class Planted(pytest.Item):
    """An item of a collection: its id, and the function behind it if any."""

    obj: object

    @override
    def runtest(self) -> None:
        """Run nothing: the plugin reads an item and never runs one."""


# The plugin's judgment of what was collected, by the hook pytest calls.
@given(data=st.data(), name=st.sampled_from(["gate", "audit", "fuzz", "replay"]))
def test_exactly_the_files_and_tests_that_break_the_rules(
    request: pytest.FixtureRequest, data: st.DataObject, name: str
) -> None:
    """V: each file with no property, then each test restating a bound."""
    profile = settings.get_profile(name)
    tests = data.draw(collected(profile))
    items: list[pytest.Item] = []
    for i, (path, func, _) in enumerate(tests):
        nodeid = f"{path}::t{i}"
        item = Planted.from_parent(request.session, name=f"t{i}", nodeid=nodeid)
        if func is not None:
            item.obj = func
        items.append(item)
    held = {path for path, func, _ in tests if func not in {None, plain}}
    bare = dict.fromkeys(path for path, _, _ in tests if path not in held)
    want = [
        *(f"{path}: holds no Hypothesis test (no @given)" for path in bare),
        *(
            f"{path}::t{i} sets its own bounds ({', '.join(said)});"
            " the belt's profile owns them"
            for i, (path, _, said) in enumerate(tests)
            if said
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


def test_the_fuzz_and_replay_profiles_share_one_database() -> None:
    """The fuzzer's bounds are the audit's; the replay draws no new input."""
    fuzz, replay = settings.get_profile("fuzz"), settings.get_profile("replay")
    kept = settings.get_profile("default").database
    assert property_profiles.bounds(fuzz) == {
        "max_examples": property_profiles.AUDIT_EXAMPLES,
        "derandomize": False,
        "database": kept,
        "deadline": None,
    }
    assert property_profiles.bounds(replay) == property_profiles.bounds(fuzz)
    assert fuzz.phases == tuple(Phase)
    assert replay.phases == (Phase.reuse, Phase.shrink, Phase.explain)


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
