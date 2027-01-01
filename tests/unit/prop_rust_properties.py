"""rust_properties.py's lock reading and runs, on inputs nobody wrote down.

The properties of `test_rust_properties.py`'s fixed rows (.github#3659),
over generated lock files, versions, seeds and answers of mise, which is
stood in for:

- Invariance (V): `versions` is each locked proptest's version in file
  order, whatever else is locked; any TOML document is read or refused.
- Invariance (V): a version is at the minimum exactly where semver orders it
  at 1.7.0 or above; any text that is no semver is below it.
- Invariance (V): a run is a skip where every lock reads and none locks
  proptest; `lint` is red on an unreadable lock and on a proptest below the
  minimum; `audit` starts the `test` task and then `test:pgrx`, once each, at
  the seed it printed, and ends with the first red one's status.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import re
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


TASK = "lint:drawn"


class Mise:
    """A mise that lists its tasks, and runs each with a drawn status."""

    def __init__(self, tasks: list[str] | None, statuses: dict[str, int]) -> None:
        """List these tasks, or fail to; exit each run with its status."""
        self.tasks = tasks
        self.statuses = statuses
        self.runs: list[tuple[str, str]] = []

    def __call__(self, call: Call) -> Answer:
        """Answer one command of mise's.

        Returns:
            How it ends.

        """
        if call.argv[:2] == ["mise", "run"]:
            [task] = call.argv[2:]
            self.runs.append((task, call.env[SEED]))
            return Answer(self.statuses[task])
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
    test: int
    pgrx: int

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
    mise = Mise(drawn.tasks, {"test": drawn.test, "test:pgrx": drawn.pgrx})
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
    assert mise.runs == []


LOCKED: dict[str, list[tuple[str, Version]] | bytes | None] = {
    "Cargo.lock": [("proptest", Version((1, 7, 0), None, None))]
}


@given(RUN)
@example(Drawn(LOCKED, "x", ["test"], 0, 0))
@example(Drawn(LOCKED, "7", ["build"], 0, 0))
@example(Drawn(LOCKED, None, ["test"], 101, 3))
@example(Drawn(LOCKED, None, ["test"], 0, 3))
def test_audit_runs_both_tasks_at_the_seed_it_says(drawn: Drawn) -> None:
    """Once each, where there is a proptest, a `test` task and a seed to hand on."""
    done, mise = ran("audit", drawn)
    seeded = drawn.seed is None or (drawn.seed.isdecimal() and int(drawn.seed) <= U64)
    if not drawn.read():
        assert (done.status, mise.runs) == (int(drawn.unread()), [])
        return
    if not seeded or "test" not in (drawn.tasks or []):
        assert (done.status, mise.runs) == (1 if seeded else 2, [])
        return
    seed = mise.runs[0][1]
    assert mise.runs == [("test", seed), ("test:pgrx", seed)]
    assert drawn.seed in {None, seed}
    assert f": seed {seed} (reproduce: {SEED}={seed})\n" in done.out
    assert done.status == (drawn.test or drawn.pgrx or int(drawn.unread()))
    for task, status in mise.statuses.items():
        red = f"{SEED}={seed} mise run {task} reproduces it\n"
        assert (red in done.err) == (status != 0)
