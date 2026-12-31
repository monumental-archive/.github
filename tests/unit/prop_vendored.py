"""vendored.py, the pins of vendored text, on any tree of manifests.

The properties of `test_vendored.py`'s fixed rows (#3655), over generated
trees: files under several vendor/ directories, one inside another, some
with a PINNED.toml, of a commit, an archive or both, whose every key and
entry is drawn.

- V: the findings are the ones the tree holds, one a broken rule and no
  others: a file no manifest covers, each key missing, keys of both forms, a
  commit that moves, an archive's address or sha256 not of its form,
  each entry that is no sha256, not tracked, gone from the disk or of other
  bytes, and each file not listed. The count is of the files that match.
- R: a manifest that is not TOML, whose [files] is no table, or that is gone
  from the disk is one finding, and nothing it covers is judged.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import hashlib
from typing import TYPE_CHECKING, NamedTuple

from hypothesis import given
from hypothesis import strategies as st

from belt import vendored
from tests.support import prop_toml, trees
from tests.support.ended import ended

if TYPE_CHECKING:
    from collections.abc import Callable

TASK = "lint:vendored"
# Nearest first, so a file's manifest is the first above it.
DIRECTORIES = ("vendor/a/b", "vendor/a", "vendor", "sub/vendor/c")
NAMES = st.sets(st.sampled_from(["x.md", "y z.sh", "é/w"]), max_size=2)
SHA = st.from_regex(r"[0-9a-f]{40}", fullmatch=True)
SHA256 = st.from_regex(r"[0-9a-f]{64}", fullmatch=True)
SHORT = st.from_regex(r"[0-9a-f]{7}", fullmatch=True)
ADDRESSES = [
    "https://example.org/a.tgz",
    "http://example.org/a.tgz",
    "ftp://example.org/a.tgz",
    "http://",
    "https:///a",
]
# What each key may hold, by the form it is of; upstream_path is of both.
REPOSITORY = {
    "repo": st.just("https://github.com/o/r"),
    "commit": SHA | SHA.map(str.upper) | SHORT,
}
ARCHIVE = {
    "archive": st.sampled_from(ADDRESSES),
    "sha256": SHA256 | SHA256.map(str.upper) | SHA,
}
FORMS = (REPOSITORY, REPOSITORY, ARCHIVE, ARCHIVE, {**REPOSITORY, **ARCHIVE})
# What is wrong with a covered file's entry, if anything.
ENTRIES = ("right", "right", "right", "other", "no sha256", "unlisted")
# What a manifest is.
STATES = ("read", "read", "read", "read", "not TOML", "no table", "gone")


class Manifest(NamedTuple):
    """One PINNED.toml: how it stands, its head, and its [files]."""

    state: str
    head: dict[str, object]
    entries: dict[str, str]
    extra: list[str]


class Tree(NamedTuple):
    """The vendored files, those gone from the disk, and the manifests."""

    files: dict[str, bytes]
    gone: list[str]
    manifests: dict[str, Manifest]


def covering(path: str, manifests: dict[str, Manifest]) -> str | None:
    """Name the directory of the nearest manifest above a file.

    Returns:
        It, or None where there is none.

    """
    return next(
        (at for at in DIRECTORIES if at in manifests and path.startswith(f"{at}/")),
        None,
    )


def draw_manifest(draw: st.DrawFn, covered: list[str]) -> Manifest:
    """Write one manifest over the files it covers.

    Returns:
        The manifest.

    """
    odd = prop_toml.VALUE | st.sampled_from(["", "main"])
    head: dict[str, object] = {}
    form = {**draw(st.sampled_from(FORMS)), "upstream_path": st.just("skills")}
    for key, good in form.items():
        match draw(st.sampled_from(["good", "good", "good", "odd", "absent"])):
            case "good":
                head[key] = draw(good)
            case "odd":
                head[key] = draw(odd)
            case _:
                pass
    return Manifest(
        draw(st.sampled_from(STATES)),
        head,
        {name: draw(st.sampled_from(ENTRIES)) for name in covered},
        draw(st.lists(st.sampled_from(["gone.md", "../up"]), unique=True)),
    )


def draw_tree(draw: st.DrawFn) -> Tree:
    """Write the vendored files, then a manifest over some directories.

    Returns:
        The tree.

    """
    files = {
        f"{at}/{name}": draw(st.binary(max_size=4))
        for at in DIRECTORIES
        for name in sorted(draw(NAMES))
    }
    pinned = sorted(draw(st.sets(st.sampled_from(DIRECTORIES))), key=DIRECTORIES.index)
    bare = dict.fromkeys(pinned, Manifest("read", {}, {}, []))
    held = {at: [f for f in files if covering(f, bare) == at] for at in pinned}
    manifests = {
        at: draw_manifest(draw, [f.removeprefix(f"{at}/") for f in held[at]])
        for at in pinned
    }
    gone = [name for name in files if draw(st.integers(0, 7)) == 7]
    return Tree(files, gone, manifests)


drawn = st.composite(draw_tree)


def rendered(at: str, manifest: Manifest, files: dict[str, bytes]) -> str:
    """Write a manifest's text.

    Returns:
        The TOML, or what stands in its place.

    """
    if manifest.state == "not TOML":
        return "repo = \n"
    if manifest.state == "no table":
        return prop_toml.written({**manifest.head, "files": ["x.md"]})
    entries: dict[str, object] = dict.fromkeys(manifest.extra, "0" * 64)
    for name, how in manifest.entries.items():
        right = hashlib.sha256(files[f"{at}/{name}"]).hexdigest()
        if how == "no sha256":
            entries[name] = right.upper() if right.upper() != right else 1
        elif how != "unlisted":
            entries[name] = right if how == "right" else "0" * 64
    return prop_toml.written({**manifest.head, "files": entries})


def is_hex(value: str, length: int) -> bool:
    """Say whether a value is a whole lowercase hash.

    Returns:
        True when it has that many characters, each a hexadecimal one.

    """
    return len(value) == length and set(value) <= set("0123456789abcdef")


def is_address(value: str) -> bool:
    """Say whether a value is an http or https address.

    Returns:
        True when a host follows the scheme and no space is in it.

    """
    scheme, _, rest = value.partition("://")
    host = rest.partition("/")[0]
    return scheme in {"http", "https"} and host != "" and value.split() == [value]


def of_head(head: dict[str, object]) -> list[str]:
    """Say what is wrong with a manifest's head.

    Returns:
        The words each finding holds, in order.

    """
    of_archive = not head.keys().isdisjoint(ARCHIVE)
    wrong = [
        f"missing required key '{key}'"
        for key in (["upstream_path"] if of_archive else ["repo", "upstream_path"])
        if not isinstance(head.get(key), str) or not head[key]
    ]
    if of_archive and not head.keys().isdisjoint(REPOSITORY):
        return [*wrong, "never both"]
    pins: dict[str, Callable[[str], bool]] = (
        {"archive": is_address, "sha256": lambda value: is_hex(value, 64)}
        if of_archive
        else {"commit": lambda value: is_hex(value, 40)}
    )
    for key, holds in pins.items():
        value = head.get(key)
        if not isinstance(value, str):
            wrong.append(f"missing required key '{key}'")
        elif not holds(value):
            wrong.append(f"pins {key} '")
    return wrong


def of_manifest(at: str, tree: Tree) -> list[tuple[str, str]]:
    """Say what is wrong with a manifest and the files it covers.

    Returns:
        A path and words for each finding, in no order.

    """
    manifest = tree.manifests[at]
    path = f"{at}/PINNED.toml"
    if manifest.state != "read":
        return [(path, "cannot be read")]
    wrong = [(path, words) for words in of_head(manifest.head)]
    wrong += [(f"{at}/{name}", "not tracked under it") for name in manifest.extra]
    for name, how in manifest.entries.items():
        file = f"{at}/{name}"
        if how == "unlisted":
            wrong.append((file, "tracked but not listed"))
        elif how == "no sha256":
            wrong.append((path, f'lists "{name}", which is not'))
        elif file in tree.gone:
            wrong.append((file, "absent from the working tree"))
        elif how == "other":
            wrong.append((file, "does not match its sha256"))
    return wrong


# V and R: a finding a broken rule, and the rest counted.
@given(drawn())
def test_the_findings_are_what_the_tree_breaks(tree: Tree) -> None:
    """Each by its path and its words; the files that match are the count."""
    manifests = {
        f"{at}/PINNED.toml": rendered(at, manifest, tree.files)
        for at, manifest in tree.manifests.items()
    }
    gone = {*tree.gone} | {
        f"{at}/PINNED.toml" for at, m in tree.manifests.items() if m.state == "gone"
    }
    held: dict[str, str | bytes] = {**tree.files, **manifests}
    with trees.standing({name: None if name in gone else held[name] for name in held}):
        said = ended(TASK, lambda: vendored.main([]))
    if not tree.files and not manifests:
        skip = f"{TASK}: no tracked file under a vendor/ directory, skipped\n"
        assert said == (0, skip, "")
        return
    want = [
        (file, "has no PINNED.toml")
        for file in tree.files
        if covering(file, tree.manifests) is None
    ]
    want += [wrong for at in tree.manifests for wrong in of_manifest(at, tree)]
    matching = sum(
        how == "right" and f"{at}/{name}" not in tree.gone
        for at, manifest in tree.manifests.items()
        if manifest.state == "read"
        for name, how in manifest.entries.items()
    )
    counted = f"{matching} files verified against {len(manifests)} manifests"
    if not want:
        assert said == (0, f"{TASK}: {counted}\n", "")
        return
    *found, summary = said.err.split(f"{TASK}: ")[1:]
    assert (said.status, said.out) == (1, "")
    assert summary.startswith(f"{counted}, {len(want)} problems above\n")
    assert len(found) == len(want), found
    for path, words in want:
        assert any(m.startswith(f"{path} ") and words in m for m in found), found
