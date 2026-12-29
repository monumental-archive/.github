"""rust_properties.py's lock reading and seeds, on inputs nobody wrote down.

The properties of `test_rust_properties.py`'s fixed rows (.github#3659),
over generated lock files, versions, seeds and answers of mise, which is
stood in for:

- Invariance (V): `versions` is each locked proptest's version in file
  order, whatever else is locked; any TOML document is read or refused.
- Invariance (V): a version is at the minimum exactly where semver orders it
  at 1.7.0 or above; any text that is no semver is below it.
- Refusal (R): a seed is a u64 written in digits, read whole, or none.
- Invariance (V): a run is a skip where every lock reads and none locks
  proptest; `lint` is red on an unreadable lock and on a proptest below the
  minimum; `audit` starts the `test` task once, at the seed it printed, and
  ends with that task's status.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import re
import string
from typing import NamedTuple

from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, rust_properties
from tests.support import prop_toml, trees
from tests.support import shared as support
from tests.support.answering import Answer, Call, answering
from tests.support.ended import Ended, ended
from tests.support.outcome import outcome

NUMBER = st.integers(0, 9) | st.integers(0, (1 << 64) - 1)
EXTRA = st.from_regex(r"[0-9A-Za-z.-]{1,6}", fullmatch=True)
SEED = "ORG_PROPERTY_SEED"
U64 = (1 << 64) - 1


class Version(NamedTuple):
    """A semver, by its parts."""

    core: tuple[int, int, int]
    pre: str | None
    build: str | None

    def text(self) -> str:
        """Write it.

        Returns:
            The version.

        """
        pre = "" if self.pre is None else f"-{self.pre}"
        build = "" if self.build is None else f"+{self.build}"
        return ".".join(map(str, self.core)) + pre + build

    def below(self) -> bool:
        """Say whether semver orders it below 1.7.0.

        Returns:
            True when it does.

        """
        major, minor, patch = self.core
        if (major, minor, patch) == (1, 7, 0):
            return self.pre is not None
        return major == 0 or (major == 1 and minor < 7)


VERSION = st.builds(
    Version,
    st.sampled_from([(1, 7, 0), (1, 6, 9), (1, 7, 1), (0, 9, 9), (2, 0, 0)])
    | st.tuples(NUMBER, NUMBER, NUMBER),
    st.none() | EXTRA,
    st.none() | EXTRA,
)
PACKAGE = st.tuples(st.sampled_from(["proptest", "proptest-derive", "serde"]), VERSION)
PACKAGES = st.lists(PACKAGE, max_size=4)


def lock(packages: list[tuple[str, Version]]) -> str:
    """Write a Cargo.lock.

    Returns:
        The TOML text.

    """
    return "version = 4\n" + "".join(
        f'\n[[package]]\nname = "{name}"\nversion = "{version.text()}"\n'
        for name, version in packages
    )


@given(PACKAGES)
def test_every_locked_proptest_is_read(packages: list[tuple[str, Version]]) -> None:
    """In file order, and no crate whose name only starts so."""
    found = support.from_file(rust_properties.versions, lock(packages).encode())
    assert found == [v.text() for name, v in packages if name == "proptest"]


@given(
    st.dictionaries(
        st.sampled_from(["package", "version"]),
        prop_toml.VALUE
        | st.lists(
            st.fixed_dictionaries(
                {"name": st.just("proptest") | prop_toml.VALUE},
                optional={"version": prop_toml.VALUE},
            ),
            max_size=3,
        ),
    )
)
def test_any_lock_is_read_or_refused(document: dict[str, object]) -> None:
    """Versions, or a refusal on the document's shape."""
    text = prop_toml.written(document).encode()
    found = outcome(lambda: support.from_file(rust_properties.versions, text))
    if isinstance(found, findings.RefusedError):
        assert "package" in str(found) or "proptest version" in str(found)
    else:
        assert all(isinstance(version, str) for version in found)


@given(VERSION)
def test_a_version_is_ordered_as_semver_orders_it(version: Version) -> None:
    """A pre-release of the minimum is below it, and a build is not."""
    assert rust_properties.below_minimum(version.text()) == version.below()


@given(st.text("0123456789.-+rc \n٣", max_size=8) | st.text())
@example("1.7.0\n")
@example("\u0661.\u0667.\u0660")
@example(f"1.{'9' * 5000}.0")
def test_what_is_no_semver_is_below_the_minimum(text: str) -> None:
    """Any text is judged, and only one of the form reads the seed."""
    formed = re.fullmatch(r"([0-9]+\.){2}[0-9]+([-+][0-9A-Za-z.+-]+)?", text)
    if not rust_properties.below_minimum(text):
        assert formed is not None


@given(st.integers(0, 1 << 65), st.integers(0, 3))
@example(U64, 0)
@example(U64 + 1, 0)
@example(0, 5000)
def test_a_seed_is_a_u64(number: int, zeros: int) -> None:
    """Read whole, zeros before it aside; one past 64 bits is none."""
    found = rust_properties.seed("0" * zeros + str(number))
    assert found == (number if number <= U64 else None)


@given(st.none() | st.text("0123456789-+ \n٣", max_size=6) | st.text())
@example(None)
@example("")
@example("5\n")
@example("9" * 5000)
def test_any_other_seed_is_none_or_drawn(given_: str | None) -> None:
    """None of the drawn text is a seed but digits; none given is drawn."""
    found = rust_properties.seed(given_)
    if not given_:
        assert found is not None
        assert 0 <= found <= U64
    elif found is None:
        assert set(given_) - set(string.digits) or int(given_.lstrip("0")[:25]) > U64
    else:
        assert not set(given_) - set(string.digits)
        assert found == int(given_)


TASK = "lint:drawn"


class Mise:
    """A mise that lists its tasks, and runs one with a drawn status."""

    def __init__(self, tasks: list[str] | None, status: int) -> None:
        """List these tasks, or fail to; exit `test` with this status."""
        self.tasks = tasks
        self.status = status
        self.seeds: list[str] = []

    def __call__(self, call: Call) -> Answer:
        """Answer one command of mise's.

        Returns:
            How it ends.

        """
        if call.argv == ["mise", "run", "test"]:
            self.seeds.append(call.env[SEED])
            return Answer(self.status)
        assert call.argv[:3] == ["mise", "tasks", "ls"]
        if self.tasks is None:
            return Answer(1, err=b"broken")
        listing = ", ".join(f'{{"name": "{name}"}}' for name in self.tasks)
        return Answer(out=f"[{listing}]".encode())


class Drawn(NamedTuple):
    """What one run is given; a lock that is no list does not read."""

    locks: dict[str, list[tuple[str, Version]] | bytes | None]
    seed: str | None
    tasks: list[str] | None
    status: int

    def read(self) -> list[Version]:
        """List each proptest a lock of the repository's own holds.

        Returns:
            Their versions.

        """
        return [
            version
            for path, packages in self.locks.items()
            if isinstance(packages, list) and "vendor/" not in path
            for name, version in packages
            if name == "proptest"
        ]

    def unread(self) -> bool:
        """Say whether a lock of the repository's own does not read.

        Returns:
            True when one does not.

        """
        return any(
            not isinstance(packages, list)
            for path, packages in self.locks.items()
            if "vendor/" not in path
        )


RUN = st.builds(
    Drawn,
    st.dictionaries(
        st.sampled_from(["Cargo.lock", "a/Cargo.lock", "a/vendor/b/Cargo.lock"]),
        PACKAGES | st.sampled_from([None, b"\xff", b"package = 1"]),
    ),
    st.none() | st.sampled_from(["7", "-1", "x", str(U64), str(U64 + 1)]),
    st.none() | st.sampled_from([["test"], ["build"], []]),
    st.integers(0, 255),
)


def ran(profile: str, drawn: Drawn) -> tuple[Ended, Mise]:
    """Run one profile over a drawn tree.

    Returns:
        How it ended, and the mise it asked.

    """
    files = {
        path: lock(content) if isinstance(content, list) else content
        for path, content in drawn.locks.items()
    }
    mise = Mise(drawn.tasks, drawn.status)
    given_ = {} if drawn.seed is None else {SEED: drawn.seed}
    with trees.standing(files), answering(mise, real=["git"], **given_):
        return ended(TASK, lambda: rust_properties.main([profile])), mise


@given(RUN)
def test_lint_is_red_on_a_lock_that_holds_no_seed(drawn: Drawn) -> None:
    """An old proptest or an unreadable lock; nothing is started."""
    done, mise = ran("lint", drawn)
    old = any(version.below() for version in drawn.read())
    assert done.status == int(drawn.unread() or old)
    assert ("could not be read" in done.err) == drawn.unread()
    assert (rust_properties.SLOW in done.err) == old
    assert ("skipped" in done.out) == (not drawn.read() and not drawn.unread())
    assert mise.seeds == []


LOCKED: dict[str, list[tuple[str, Version]] | bytes | None] = {
    "Cargo.lock": [("proptest", Version((1, 7, 0), None, None))]
}


@given(RUN)
@example(Drawn(LOCKED, "x", ["test"], 0))
@example(Drawn(LOCKED, "7", ["build"], 0))
@example(Drawn(LOCKED, None, ["test"], 101))
def test_audit_runs_the_task_at_the_seed_it_says(drawn: Drawn) -> None:
    """Once, where there is a proptest, a `test` task and a seed to hand on."""
    done, mise = ran("audit", drawn)
    seeded = drawn.seed is None or (drawn.seed.isdecimal() and int(drawn.seed) <= U64)
    if not drawn.read():
        assert (done.status, mise.seeds) == (int(drawn.unread()), [])
        return
    if not seeded or "test" not in (drawn.tasks or []):
        assert (done.status, mise.seeds) == (1 if seeded else 2, [])
        return
    [seed] = mise.seeds
    assert drawn.seed in {None, seed}
    assert f": seed {seed} (reproduce: {SEED}={seed})\n" in done.out
    assert done.status == (drawn.status or int(drawn.unread()))
    assert (f"seed {seed} —" in done.err) == (drawn.status != 0)
