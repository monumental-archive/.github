"""The belt's Hypothesis profiles and its collection refusals (#1332, #2177).

The pytest plugin `belt property-runner` runs every property file
under (`-p belt.testing.property_profiles`): each file's own process
and every HypoFuzz worker imports it before any file, so the profiles
are registered wherever a property runs.
They live here and nowhere else, so no repository sets its own bounds:

- `gate`: `derandomize=True`, so each test's seed is derived from the
  test itself: its source and its signature as printed. What it draws is
  a function of that seed, its own file and the code the file loads,
  since the runner gives each file a process of its own (#3780), so two
  runs of one tree execute the same examples; a bounded `max_examples`,
  no example database, no deadline.
- `audit`: a random seed (property_runner.py chooses and prints it);
  a larger `max_examples`; no example database, no deadline.
- `fuzz`: the search by coverage (#3671), under HypoFuzz, which needs a
  database: Hypothesis's default one, `examples` in the storage directory
  the runner was given, or made for the run (#3808).

No profile has a deadline or the `too_slow` health check: both measure
wall time, and wall time on a shared runner is not a property of the code.

At collection the plugin records, by name, a file that holds no
Hypothesis test, a test that restates any of the profile's four
bounds with its own `@settings`, and a test whose signature prints a
memory address, in REFUSED. The runner collects once in its own process
before anything runs and reads them there.

An address differs in every process, and so would a seed made from one
(#3780). Python prints one for a name it cannot resolve inside a
container: `dict[str, X]`, with `X` imported under `TYPE_CHECKING`. A
`type` alias prints its own name.

The search's verdict is read here too (#3806). `recorded` collects
the tests as the search did, with HypoFuzz's own collection, and asks its
database, through the two modules its dashboard reads, for what the search
recorded against each. The keys are the fuzzer's, so none has to agree
with them. A test's failures are read together: one saved with no account
is told only where the test has none that is whole (#3882). `record` writes
the answer for the runner, which starts it in a process of its own and says
it as findings.

This module imports nothing of the belt. Hypothesis draws some inputs from
the literals of every local module its process has loaded (#3780), and
every process that runs a property loads this one, so a belt module
imported here would change what every repository's tests draw. HypoFuzz's
two are installed packages, which Hypothesis does not read.

Only pytest imports this module into a run: one imported before pytest
starts would be a module pytest's assertion rewriting has already missed,
which the delivered configuration's `filterwarnings = error` reds.
HypoFuzz's collection passes over that one warning by itself.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from hypothesis import HealthCheck, is_hypothesis_test, settings
from hypothesis.extra.hypofuzz.collection import collect_tests
from hypothesis.extra.hypofuzz.database import FailureState
from hypothesis.internal.reflection import get_signature

if TYPE_CHECKING:
    from collections.abc import Sequence

    import pytest

GATE_EXAMPLES = 200
AUDIT_EXAMPLES = 10_000
BOUNDS = ("max_examples", "derandomize", "database", "deadline")
# An object's address, as its default `repr` prints it.
ADDRESS = re.compile(r"\bat 0x[0-9a-fA-F]+")
# Typed here: register_profile takes its settings as `**kwargs: Any`.
SUPPRESSED: list[HealthCheck] = [HealthCheck.too_slow]

settings.register_profile(
    "gate",
    derandomize=True,
    max_examples=GATE_EXAMPLES,
    database=None,
    deadline=None,
    suppress_health_check=SUPPRESSED,
)
settings.register_profile(
    "audit",
    derandomize=False,
    max_examples=AUDIT_EXAMPLES,
    database=None,
    deadline=None,
    suppress_health_check=SUPPRESSED,
)
settings.register_profile(
    "fuzz",
    derandomize=False,
    max_examples=AUDIT_EXAMPLES,
    # The default profile's, named: on CI Hypothesis loads its own `ci`
    # profile, which has none.
    database=settings.get_profile("default").database,
    deadline=None,
    suppress_health_check=SUPPRESSED,
)


def bounds(chosen: settings) -> dict[str, object]:
    """Read the bounds the belt's profile owns from one settings object.

    Returns:
        Each bound in BOUNDS, by name.

    """
    return {
        "max_examples": chosen.max_examples,
        "derandomize": chosen.derandomize,
        "database": chosen.database,
        "deadline": chosen.deadline,
    }


def own_bounds(func: object, profile: settings) -> list[str]:
    """Name the profile bounds a test restates with its own `@settings`.

    Returns:
        `field=value` for each bound that differs from the profile.

    """
    mine: object = getattr(func, "_hypothesis_internal_use_settings", None)
    if not isinstance(mine, settings):
        return []
    have, want = bounds(mine), bounds(profile)
    return [
        f"{field}={have[field]!r}" for field in BOUNDS if have[field] != want[field]
    ]


def addressed(func: object) -> list[str]:
    """Name the parts of a test's signature that print a memory address.

    The signature is the one Hypothesis digests for the seed: the test's
    own, under `@given`.

    Returns:
        Each such parameter's name, then `return` for the return
        annotation; none for a function that is no Hypothesis test.

    """
    handle: object = getattr(func, "hypothesis", None)
    inner: object = getattr(handle, "inner_test", None)
    if inner is None:
        return []
    signature = get_signature(inner)
    printed = {name: str(each) for name, each in signature.parameters.items()}
    printed["return"] = str(signature.replace(parameters=[]))
    return [name for name, text in printed.items() if ADDRESS.search(text)]


def refusals(items: Sequence[tuple[str, str, object]], profile: settings) -> list[str]:
    """Judge what was collected: one line per refused file or test.

    `items` are (file, test id, the test's function) in collection order.

    Returns:
        A line per file with no Hypothesis test, then one per test that
        sets its own bounds, then one per test whose seed would hold an
        address.

    """
    held = {path for path, _, func in items if is_hypothesis_test(func)}
    files = {path: path in held for path, _, _ in items}
    bare = [
        f"{path}: holds no Hypothesis test (no @given)"
        for path, has in files.items()
        if not has
    ]
    bounded = [
        f"{nodeid} sets its own bounds ({', '.join(own)}); the belt's profile owns them"
        for _, nodeid, func in items
        if (own := own_bounds(func, profile))
    ]
    seeded = [
        f"{nodeid} draws other inputs in every process: its signature prints a"
        f" memory address ({', '.join(named)}), which its seed is made from; name"
        " the annotation with a `type` alias"
        for _, nodeid, func in items
        if (named := addressed(func))
    ]
    return [*bare, *bounded, *seeded]


# What the last collection in this process refused, read by `run`.
REFUSED: list[str] = []


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Record each file with no property, and each test the belt refuses."""
    # Hypothesis's own plugin has loaded the run's profile by now.
    profile = settings.get_profile(settings.get_current_profile_name())
    found: list[tuple[str, str, object]] = []
    for item in items:
        func: object = getattr(item, "obj", None)
        found.append((item.nodeid.partition("::")[0], item.nodeid, func))
    REFUSED[:] = refusals(found, profile)


class Recorded(NamedTuple):
    """One thing a search recorded against a test."""

    test: str
    # `input` for a failing input, `choices` for one saved with nothing said
    # of it yet where the test has no `input`, `unrun` for a test the fuzzer
    # could not run.
    kind: str
    told: str


def recorded(args: list[str]) -> list[Recorded]:
    """Read what a search recorded against each test its arguments name.

    A failure in the state fixed is none: the fuzzer tries a saved one
    again, and moves it there once the code holds. A failing input is saved
    before its observation, so a search ended between the two leaves the
    choices that make it alone. The fuzzer passes over such a failure at the
    start of a search, so it is moved to the test's corpus, which the fuzzer
    does try there (#3808): the next search records it whole while the code
    fails, and drops it once the code holds.

    Choices alone are given only for a test with no whole failure (#3882). The
    fuzzer saves a failure shrunk before it deletes it unshrunk, so they can
    be a second copy of one that is whole in the other state. Shrinking
    changes the choices, so nothing in the database ties the two together.

    Returns:
        For each test, in the order they were collected: each failing input,
        shrunk and then not yet, with its reason and its traceback, or where
        there is none each one's choices; then what kept the fuzzer from
        running it.

    """
    facts: list[Recorded] = []
    for target in collect_tests(args).fuzz_targets:
        nodeid: object = target.nodeid
        test, key, held = str(nodeid), target.database_key, target.database
        whole: list[Recorded] = []
        alone: list[Recorded] = []
        for state in (FailureState.SHRUNK, FailureState.UNSHRUNK):
            for choices in list(held.failures(state=state).fetch(key)):
                seen = held.failure_observations(state=state).fetch(key, choices)
                if seen is None:
                    alone.append(Recorded(test, "choices", repr(choices)))
                    held.failures(state=state).delete(key, choices)
                    held.corpus.save(key, choices)
                else:
                    why = (seen.status_reason, seen.metadata.traceback)
                    told = "\n".join(filter(None, (seen.representation, *why)))
                    whole.append(Recorded(test, "input", told))
        facts += whole or alone
        fatal = held.fatal_failures.fetch(key)
        if fatal is not None:
            facts.append(Recorded(test, "unrun", fatal.traceback))
    return facts


def record(out: str, *args: str) -> None:
    """Write what `recorded` reads to a file, as JSON: a list for each.

    A lone surrogate is written as its escape: the belt's JSON reader takes
    no text that holds one.
    """
    facts = [
        (test, kind, told.encode(errors="backslashreplace").decode())
        for test, kind, told in recorded([*args])
    ]
    Path(out).write_text(json.dumps(facts))
