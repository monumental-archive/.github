"""glibc_floor.py, the pgrx library's glibc floor, on any symbol table.

The property of `test_glibc_floor.py`'s fixed rows (#3636), over
generated tables as `readelf --dyn-syms --wide` prints them. readelf's
read is replaced in-process by the row's table, so an example costs no
subprocess:

- V: the command refuses exactly when some symbol's glibc version is
  above the floor as numbers, names the highest one either way, and
  says there is none only of a table that has none, whatever the
  symbols are called and whatever other libraries' versions they carry.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import io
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


@given(
    st.lists(st.tuples(NAME, VERSION), max_size=5),
    st.lists(st.tuples(NAME, OTHER), max_size=3),
    VERSION,
)
@example([("a", (2, 9)), ("b", (2, 10))], [], (2, 9))
@example([("a", (2, 36))], [], (2, 36))
@example([("a", (2, 2, 5))], [], (2, 2))
@example([], [("my_GLIBC_999.999", "")], (2, 36))
def test_refused_exactly_when_a_symbol_is_above_the_floor(
    glibc: list[tuple[str, tuple[int, ...]]],
    others: list[tuple[str, str]],
    floor: tuple[int, ...],
) -> None:
    """The highest version, as numbers, decides and is the one named."""
    needed = [(name, f"@GLIBC_{spelled(version)} (2)") for name, version in glibc]
    table = rendered(needed + others)
    out, err = io.StringIO(), io.StringIO()
    with (
        mock.patch.object(glibc_floor, "library", Path),
        mock.patch.object(glibc_floor, "symbols", return_value=table),
        mock.patch.object(sys, "argv", ["glibc-floor"]),
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
    ):
        status = launcher.ended(lambda: glibc_floor.main(["demo.so", spelled(floor)]))
    said = (status, out.getvalue(), err.getvalue())
    if not glibc:
        none = "::notice::no versioned glibc symbols (static or unusual link)\n"
        assert said == (0, none, "")
        return
    worst = max((version for _, version in glibc), key=worth)
    if worth(worst) > worth(floor):
        above = (
            f"::error::glibc-floor: demo.so needs GLIBC_{spelled(worst)}, above the"
            f" {spelled(floor)} floor the class guarantees\n"
        )
        assert said == (1, "", above)
    else:
        within = (
            f"::notice::glibc ceiling GLIBC_{spelled(worst)} within floor"
            f" {spelled(floor)}\n"
        )
        assert said == (0, within, "")
