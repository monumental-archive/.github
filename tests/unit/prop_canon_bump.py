"""canon_bump.py's rewriting of canon pins, in files nobody wrote down.

- `moved` (T): a file whose canon pins are at any releases becomes the same
  file with each at the new one, and every line that is no canon pin stands
  as it was: another repository's, one whose name only holds the canon's, a
  `uses` commented out, any other text.
- `moved` (V): what it has written once, it leaves alone.
- `main` (T): over a tree, each tracked file that holds an older pin is
  written and named, no other, and each lock `relock` moved is named after.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import canon_bump, decoded, identity, lock_follow
from belt.release import forge
from tests.support import trees
from tests.support.ended import ended

SHA = st.text(alphabet="0123456789abcdef", min_size=40, max_size=40)
TAG = st.from_regex(r"v[0-9]{1,2}\.[0-9]\.[0-9](-rc\.[0-9])?", fullmatch=True)
RELEASE = st.tuples(TAG, SHA)
NAME = st.from_regex(r"[a-z][a-z0-9-]{0,8}", fullmatch=True)
CANON = st.builds("{}/{}".format, NAME, st.sampled_from([".github", "canon"]))
# Each surface's pin of the repository named, at a release, by the kind of
# file it is in.
PINS = {
    "ci.yml": (
        "    uses: {repo}/.github/workflows/ci.yml@{sha} # {tag}\n",
        "      - uses: {repo}/.github/actions/canon@{sha} # {tag} # a note\n",
        '    uses: "{repo}/.github/workflows/ci.yml@{sha}" # {tag}\n',
        "    uses: '{repo}/.github/workflows/ci.yml@{sha}' # {tag}\n",
    ),
    "lefthook.yml": ("  - git_url: https://github.com/{repo}\n    ref: {tag}\n",),
    "renovate.json": ('{{"extends": ["github>{repo}#{tag}"]}}\n',),
    "mise.toml": (
        'include = ["git::https://github.com/{repo}.git//mise/x.toml?ref={sha}"]\n',
        '  "git::https://github.com/{repo}.git//mise/tasks?ref={sha}", # {tag}\n',
        '["git::https://github.com/{repo}.git//mise/tasks?ref={sha}"] # {tag}\n',
    ),
}
PIN = st.sampled_from([pin for pins in PINS.values() for pin in pins])
COMMENTED = "    # uses: {repo}/x.yml@{sha} # {tag}\n"
# A name that is not the canon's, made of it.
OTHERS = st.sampled_from(["x{}", "{}x", "o/r"])
# One line, and whether it holds a canon pin.
Line = tuple[str, bool]
OTHER_LINE = st.text(max_size=20).map(lambda text: text + "\n")


def drawn(data: st.DataObject, canon: str) -> tuple[str, str, tuple[str, str]]:
    """Draw a file's text, at any releases and as the new one leaves it.

    Returns:
        The text, the text wanted, and the new release's tag and commit.

    """
    tag, sha = data.draw(RELEASE)
    old, new = "", ""
    for kind in data.draw(st.lists(st.sampled_from("pcot"), max_size=6)):
        was, its = data.draw(RELEASE)
        if kind == "p":
            pin = data.draw(PIN)
            old += pin.format(repo=canon, tag=was, sha=its)
            new += pin.format(repo=canon, tag=tag, sha=sha)
            continue
        if kind == "t":
            line = data.draw(OTHER_LINE)
        else:
            repo = data.draw(OTHERS).format(canon) if kind == "o" else canon
            pin = data.draw(PIN) if kind == "o" else COMMENTED
            line = pin.format(repo=repo, tag=was, sha=its)
        old, new = old + line, new + line
    return old, new, (tag, sha)


@given(st.data(), CANON)
def test_the_canons_pins_move_and_nothing_else(data: st.DataObject, canon: str) -> None:
    """To the new release, whatever each was at; a second time changes nothing."""
    old, new, release = drawn(data, canon)
    assert canon_bump.moved(old, canon, *release) == new
    assert canon_bump.moved(new, canon, *release) == new


@given(
    st.dictionaries(
        st.sampled_from([*PINS, "sub/ci.yaml", "mise.rust.toml", "vendor/ci.yml", "x"]),
        st.booleans(),
    ),
    RELEASE,
    RELEASE,
    st.lists(NAME, max_size=2),
)
def test_each_file_with_an_older_pin_is_written_and_named(
    files: dict[str, bool],
    old: tuple[str, str],
    new: tuple[str, str],
    locks: list[str],
) -> None:
    """A file already there, one under vendor/ and one of no surface are left."""
    canon = identity.repository()

    def text(name: str, release: tuple[str, str]) -> str:
        kind = {"sub/ci.yaml": "ci.yml", "vendor/ci.yml": "ci.yml", "x": "ci.yml"}
        kind |= {"mise.rust.toml": "mise.toml"}
        tag, sha = release
        pins = PINS[kind.get(name, name)]
        return "".join(pin.format(repo=canon, tag=tag, sha=sha) for pin in pins)

    def api(_what: str, endpoint: str, *_args: str) -> str:
        return {
            f"repos/{canon}/releases/latest": new[0],
            f"repos/{canon}/commits/{new[0]}": new[1],
        }[endpoint]

    planting = {name: text(name, new if at else old) for name, at in files.items()}
    with trees.standing(planting), pytest.MonkeyPatch.context() as patched:
        patched.setattr(forge, "api", api)
        patched.setattr(lock_follow, "relock", lambda: locks)
        status, out, err = ended("canon-bump", lambda: canon_bump.main([]))
        left = {name: Path(name).read_text() for name in files}
    held = {name for name in files if name not in {"x", "vendor/ci.yml"}}
    assert (status, err) == (0, "")
    assert left == {
        name: text(name, new) if name in held else planting[name] for name in files
    }
    moved = [name for name in held if planting[name] != text(name, new)]
    said = decoded.lines(out)
    assert sorted(said[: len(moved)]) == sorted(
        f"{name}: {canon} is {new[0]}" for name in moved
    )
    assert said[len(moved) :] == [f"{lock}: locked" for lock in locks]
