"""belt.testing.property_profiles, the runner's plugin, as properties (#1696).

The example rows over the real plugin are `test_property_profiles.py`'s;
these are the properties.

- Invariance (V): the plugin refuses exactly the files that hold no
  Hypothesis test, exactly the tests that restate a bound, and exactly
  those whose signature prints an address.
"""

from __future__ import annotations

from hypothesis import Phase, given, settings
from hypothesis import strategies as st

from belt.testing import property_profiles


# The four tests a property file can hold, as the plugin is handed them.
@given(st.integers())
def holds(n: int) -> None:
    """Hold for any integer, as a property file's Hypothesis test does."""
    assert 2 * n % 2 == 0


def plain() -> None:
    """Draw nothing: the test that is no Hypothesis test."""


@settings(max_examples=3)
@given(st.integers())
def bounded(n: int) -> None:
    """Restate one of the profile's bounds, as a file may not."""
    assert isinstance(n, int)


@given(n=st.integers())
def seeded(n: int, table: object = object()) -> None:
    """Print an address in its signature, which its seed is made from."""
    assert isinstance(n, int)
    assert table is not None


SHAPES = {"holds": holds, "plain": plain, "bounded": bounded, "seeded": seeded}


# The plugin's judgment of what was collected.
@given(
    st.lists(
        st.tuples(
            st.sampled_from(["a.py", "b.py", "c.py"]),
            st.sampled_from(sorted(SHAPES)),
        ),
        max_size=8,
    )
)
def test_exactly_the_files_and_tests_that_break_the_rules(
    collected: list[tuple[str, str]],
) -> None:
    """V: each file with no property, each restated bound, each address."""
    items = [
        (path, f"{path}::{shape}{i}", SHAPES[shape])
        for i, (path, shape) in enumerate(collected)
    ]
    # The profile the shapes were decorated under, as a property
    # file's tests are under the profile its run loaded first.
    got = property_profiles.refusals(items, settings())
    bare = []
    for path, _, _ in items:
        if path not in bare and not any(
            p == path and s != "plain" for p, s in collected
        ):
            bare.append(path)
    named = [
        (item[1], shape) for item, (_, shape) in zip(items, collected, strict=True)
    ]
    want = [
        *(f"{path}: holds no Hypothesis test (no @given)" for path in bare),
        *(
            f"{nodeid} sets its own bounds (max_examples=3); the belt's profile"
            " owns them"
            for nodeid, shape in named
            if shape == "bounded"
        ),
        *(
            f"{nodeid} draws other inputs in every process: its signature prints a"
            " memory address (table), which its seed is made from; name the"
            " annotation with a `type` alias"
            for nodeid, shape in named
            if shape == "seeded"
        ),
    ]
    assert got == want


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
