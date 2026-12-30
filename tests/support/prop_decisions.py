"""A drawn change to a repository's VEX decisions, for two property files (#3653).

`change()` draws the files of a base and of a head: decisions, under any name a
file can have, and files beside them that are none. Each is kept, edited,
added, removed or moved. `prop_vex_one_per_merge.py` counts what a change
holds, and `prop_vex_decisions.py` hands it to be signed.

- A: a change's `changed` is what its two trees say, by the definition: the
  decisions the head holds that the base does not hold alike.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import os
from typing import TYPE_CHECKING, NamedTuple

from hypothesis import given
from hypothesis import strategies as st

if TYPE_CHECKING:
    from collections.abc import Iterable

FOLDER = "security/vex/"
SUFFIX = ".openvex.json"


def decision(name: str) -> bool:
    """Say whether a file is a decision, by its name alone.

    Returns:
        True under security/vex/, at any depth, ending `.openvex.json`.

    """
    return name.startswith(FOLDER) and name.endswith(SUFFIX)


def ordered(names: Iterable[str]) -> list[str]:
    """Sort names as git lists them, by their bytes.

    Returns:
        The names, in order.

    """
    return sorted(names, key=os.fsencode)


class Change(NamedTuple):
    """The files of a base and of a head, by name."""

    base: dict[str, str]
    head: dict[str, str]

    @property
    def decisions(self) -> list[str]:
        """Name the head's decisions, in git's order."""
        return ordered(name for name in self.head if decision(name))

    @property
    def changed(self) -> list[str]:
        """Name the decisions the head adds or edits, in git's order."""
        return ordered(
            name for name in self.decisions if self.head[name] != self.base.get(name)
        )


# A file's name in the folder: any bytes a name can hold, and the ones git
# quotes, or a listing could be cut at, more often than chance draws them.
STEM = st.one_of(
    st.from_regex(r"RUSTSEC-[0-9]{4}", fullmatch=True),
    st.text(' "\\\n\té\udcff:*-a', min_size=1, max_size=4),
)
DECISION = st.one_of(STEM, STEM.map("old/{}".format)).map(
    lambda stem: f"{FOLDER}{stem}{SUFFIX}"
)
# What stands beside a decision and is none.
BESIDE = st.sampled_from([
    f"{FOLDER}README.md",
    f"other/a{SUFFIX}",
    f"{FOLDER}a{SUFFIX}.bak",
    "security/vex.openvex.json",
])
TEXT = st.sampled_from(["one\n", "two\n"])


def draw_change(draw: st.DrawFn) -> Change:
    """Draw a base, and a head that differs from it by at most a few files.

    Returns:
        The change.

    """
    base = draw(st.dictionaries(st.one_of(DECISION, BESIDE), TEXT, max_size=3))
    head = dict(base)
    for name in base:
        match draw(st.sampled_from(["kept", "kept", "edited", "removed", "moved"])):
            case "edited":
                head[name] = "three\n"
            case "removed":
                del head[name]
            case "moved":
                head[draw(DECISION)] = head.pop(name)
            case _:
                pass
    head |= draw(st.dictionaries(st.one_of(DECISION, BESIDE), TEXT, max_size=2))
    return Change(base, head)


change = st.composite(draw_change)


@given(change())
def test_what_changed_is_the_difference(drawn: Change) -> None:
    """Taking a change's decisions back leaves the base's own, or fewer."""
    kept = {name: drawn.head[name] for name in drawn.decisions}
    for name in drawn.changed:
        assert drawn.base.get(name) != kept.pop(name)
    assert kept.items() <= drawn.base.items()
