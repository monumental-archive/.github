"""vendored.py, the pins of vendored text, on any tree of manifests.

The properties of `test_vendored.py`'s fixed rows (#3655), over generated
trees: files under several vendor/ directories, one inside another, some
with a PINNED.toml whose every key and entry is drawn.

- V: the findings are the ones the tree holds, one a broken rule and no
  others: a file no manifest covers, each key missing, a commit that moves,
  each entry that is no sha256, not tracked, gone from the disk or of other
  bytes, and each file not listed. The count is of the files that match.
- R: a manifest that is not TOML, whose [files] is no table, or that is gone
  from the disk is one finding, and nothing it covers is judged.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import hashlib
from typing import NamedTuple

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import vendored
from tests.support import planted
from tests.support import shared as support
from tests.unit.release.prop_caller_pins import VALUE, toml_document

TASK = "lint:vendored"
# Nearest first, so a file's manifest is the first above it.
DIRECTORIES = ("vendor/a/b", "vendor/a", "vendor", "sub/vendor/c")
NAMES = st.sets(st.sampled_from(["x.md", "y z.sh", "é/w"]), max_size=2)
SHA = st.from_regex(r"[0-9a-f]{40}", fullmatch=True)
SHORT = st.from_regex(r"[0-9a-f]{7}", fullmatch=True)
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
    odd = VALUE | st.sampled_from(["", "main"])
    head: dict[str, object] = {}
    for key, good in (
        ("repo", st.just("https://github.com/o/r")),
        ("commit", SHA | SHA.map(str.upper) | SHORT),
        ("upstream_path", st.just("skills")),
    ):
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


trees = st.composite(draw_tree)


def rendered(at: str, manifest: Manifest, files: dict[str, bytes]) -> str:
    """Write a manifest's text.

    Returns:
        The TOML, or what stands in its place.

    """
    if manifest.state == "not TOML":
        return "repo = \n"
    if manifest.state == "no table":
        return toml_document({**manifest.head, "files": ["x.md"]})
    entries: dict[str, object] = dict.fromkeys(manifest.extra, "0" * 64)
    for name, how in manifest.entries.items():
        right = hashlib.sha256(files[f"{at}/{name}"]).hexdigest()
        if how == "no sha256":
            entries[name] = right.upper() if right.upper() != right else 1
        elif how != "unlisted":
            entries[name] = right if how == "right" else "0" * 64
    return toml_document({**manifest.head, "files": entries})


def of_head(head: dict[str, object]) -> list[str]:
    """Say what is wrong with a manifest's head.

    Returns:
        The words each finding holds, in order.

    """
    wrong = [
        f"missing required key '{key}'"
        for key in ("repo", "upstream_path")
        if not isinstance(head.get(key), str) or not head[key]
    ]
    commit = head.get("commit")
    if not isinstance(commit, str):
        return [*wrong, "missing required key 'commit'"]
    moves = len(commit) != len("0" * 40) or not set(commit) <= set("0123456789abcdef")
    return [*wrong, f"pins commit '{commit}'"] if moves else wrong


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


@pytest.fixture(scope="module")
def repository(
    tmp_path_factory: pytest.TempPathFactory, env: support.Env
) -> planted.Repository:
    """Give the module one repository.

    Returns:
        It, holding nothing.

    """
    return planted.Repository(tmp_path_factory.mktemp("vendored"), env)


# V and R: a finding a broken rule, and the rest counted.
@given(trees())
def test_the_findings_are_what_the_tree_breaks(
    repository: planted.Repository, tree: Tree
) -> None:
    """Each by its path and its words; the files that match are the count."""
    manifests = {
        f"{at}/PINNED.toml": rendered(at, manifest, tree.files)
        for at, manifest in tree.manifests.items()
    }
    unread = [
        f"{at}/PINNED.toml" for at, m in tree.manifests.items() if m.state == "gone"
    ]
    repository.hold({**tree.files, **manifests}, gone=[*tree.gone, *unread])
    ran = repository.run(TASK, lambda: vendored.main([]))
    if not tree.files and not manifests:
        skip = f"{TASK}: no tracked file under a vendor/ directory, skipped\n"
        assert ran == (0, skip, [])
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
        assert ran == (0, f"{TASK}: {counted}\n", [])
        return
    *found, summary = [finding.message for finding in ran.found]
    assert (ran.status, ran.out) == (1, "")
    assert summary == f"{counted}, {len(want)} problems above"
    assert len(found) == len(want), found
    for path, words in want:
        assert any(m.startswith(f"{path} ") and words in m for m in found), found
