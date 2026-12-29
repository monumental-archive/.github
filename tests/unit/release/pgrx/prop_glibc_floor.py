"""glibc_floor.py, the pgrx library's glibc floor, on any symbol table.

The property of `test_glibc_floor.py`'s fixed rows (#3636), over
generated packages, each library's table as `readelf --dyn-syms --wide`
prints it. The run of readelf is replaced in-process by the row's table,
so an example costs no subprocess:

- V: the command refuses a package exactly when some library's highest
  glibc version is above the floor as numbers, naming each such library
  with that version, or when a library has none; else it names the
  highest of all. Neither what the symbols are called nor the versions
  of other libraries they carry moves it.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import io
import subprocess
import sys
from pathlib import Path
from unittest import mock

from hypothesis import example, given
from hypothesis import strategies as st

from belt import launcher
from belt.release.pgrx import glibc_floor

# Above every part drawn, so a version's worth is its parts as digits.
BASE = 1000
PART = st.integers(0, BASE - 1)
# `2.36`, and the three parts of `2.2.5`, whose last is never 0.
VERSION = st.tuples(PART, PART) | st.tuples(PART, PART, st.integers(1, BASE - 1))
# A symbol's name: an identifier, one that spells a version among them.
NAME = st.from_regex(r"[A-Za-z_][A-Za-z0-9_.$]{0,12}", fullmatch=True) | st.just(
    "my_GLIBC_999.999"
)
# What else readelf prints after a name: nothing, or another version node.
OTHER = st.sampled_from([
    "",
    "@GLIBC_PRIVATE (3)",
    "@GLIBCXX_3.4.30 (4)",
    "@GCC_3.0 (5)",
    "@@DEMO_9.9",
])


def spelled(version: tuple[int, ...]) -> str:
    """Spell a version as readelf prints it.

    Returns:
        The parts joined by dots.

    """
    return ".".join(map(str, version))


def worth(version: tuple[int, ...]) -> int:
    """Weigh a version by its parts, as the digits of one number.

    Returns:
        The number, larger for a newer version.

    """
    major, minor, patch = (*version, 0)[:3]
    return (major * BASE + minor) * BASE + patch


def rendered(symbols: list[tuple[str, str]]) -> str:
    """Render symbols, each a name and what follows it, as readelf's table.

    Returns:
        The table, its heading first.

    """
    rows = [
        f"{number:6}: 0000000000000000     0 FUNC    GLOBAL DEFAULT  UND {name}{node}"
        for number, (name, node) in enumerate(symbols)
    ]
    head = "   Num:    Value          Size Type    Bind   Vis      Ndx Name"
    return "\n".join([head, *rows, ""])


# One library: the symbols that need glibc, and those that do not.
type Library = tuple[list[tuple[str, tuple[int, ...]]], list[tuple[str, str]]]
LIBRARY = st.tuples(
    st.lists(st.tuples(NAME, VERSION), min_size=1, max_size=4),
    st.lists(st.tuples(NAME, OTHER), max_size=3),
)
UNVERSIONED = st.tuples(st.just([]), st.lists(st.tuples(NAME, OTHER), max_size=3))


def judged(packaged: list[Library], floor: tuple[int, ...]) -> tuple[int, str, str]:
    """Hold a package of these libraries, `0.so` on, to a floor.

    Returns:
        The command's status, stdout and stderr.

    """
    tables = {
        f"{number}.so": rendered([
            *((name, f"@GLIBC_{spelled(version)} (2)") for name, version in glibc),
            *others,
        ])
        for number, (glibc, others) in enumerate(packaged)
    }

    def readelf(
        argv: list[str], *, capture_output: bool
    ) -> subprocess.CompletedProcess[bytes]:
        del capture_output
        return subprocess.CompletedProcess(argv, 0, tables[argv[-1]].encode(), b"")

    out, err = io.StringIO(), io.StringIO()
    with (
        mock.patch.object(
            glibc_floor, "libraries", return_value=[Path(name) for name in tables]
        ),
        mock.patch.object(subprocess, "run", readelf),
        mock.patch.object(sys, "argv", ["glibc-floor"]),
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
    ):
        status = launcher.ended(lambda: glibc_floor.main(["root", spelled(floor)]))
    return status, out.getvalue(), err.getvalue()


@given(st.lists(LIBRARY, min_size=1, max_size=3), VERSION)
@example([([("a", (2, 9)), ("b", (2, 10))], [])], (2, 9))
@example([([("a", (2, 36))], [])], (2, 36))
@example([([("a", (2, 2, 5))], [])], (2, 2))
@example([([("a", (2, 17))], []), ([("a", (2, 38))], [])], (2, 36))
def test_refused_exactly_when_a_library_is_above_the_floor(
    packaged: list[Library], floor: tuple[int, ...]
) -> None:
    """Each library's highest version, as numbers, decides and is named."""
    highest = [max((v for _, v in glibc), key=worth) for glibc, _ in packaged]
    above = [
        f"::error::glibc-floor: {number}.so needs GLIBC_{spelled(version)}, above the"
        f" {spelled(floor)} floor the class guarantees\n"
        for number, version in enumerate(highest)
        if worth(version) > worth(floor)
    ]
    if above:
        assert judged(packaged, floor) == (1, "", "".join(above))
    else:
        within = (
            f"::notice::glibc ceiling GLIBC_{spelled(max(highest, key=worth))} within"
            f" floor {spelled(floor)}\n"
        )
        assert judged(packaged, floor) == (0, within, "")


@given(st.lists(LIBRARY, max_size=2), UNVERSIONED, VERSION)
@example([], ([], [("my_GLIBC_999.999", "")]), (2, 36))
def test_a_library_with_no_glibc_version_is_refused(
    before: list[Library], bare: Library, floor: tuple[int, ...]
) -> None:
    """Whatever its symbols are called, and whatever is packaged beside it."""
    status, out, err = judged([*before, bare], floor)
    assert (status, out) == (1, "")
    assert err.startswith(
        f"::error::glibc-floor: {len(before)}.so has no versioned glibc symbol,"
    )
