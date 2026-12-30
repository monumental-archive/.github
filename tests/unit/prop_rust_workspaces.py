"""rust_workspaces.py's roots and flags, on trees nobody wrote down.

The properties of `test_rust_workspaces.py`'s fixed rows (#3666), over
generated trees. git and cargo answer in this process
(tests/support/answering.py); the tree is on the disk, since a root is
compared by its physical path.

- V: the roots are the distinct ones cargo names, the top manifest first
  and the rest sorted, exactly when cargo places every manifest at a
  tracked one inside the tree. Otherwise every manifest it does not so
  place is one refusal, in git's order, whatever cargo printed and
  however it ended.
- V: a harness's flags are what the caller had, in the variable cargo
  reads, then cargo-fuzz's; no other crate has any.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, rust_workspaces, tracked
from tests.support.answering import Answer, Call, answering

DIRECTORY = st.sampled_from([".", "a", "a/b", "fuzz", "sp ace", "é", "z"])
# What a tracked manifest is: a file, or a link to one outside the tree.
KIND = st.sampled_from(["file", "file", "file", "link"])
FLAGS = st.sampled_from(["", "-Dwarnings", "-C\x1fopt-level=1", "-Cx -Cy"])
NOT_UTF8 = b"error: \xff\n"


def manifest(directory: str) -> str:
    """Spell a directory's manifest as git does.

    Returns:
        Its path from the tree's top.

    """
    return str(PurePosixPath(directory, "Cargo.toml"))


@dataclass(frozen=True)
class Placed:
    """What cargo says of one manifest: a root's directory, or how it failed.

    One that ends 0 and is a failure printed what no path can be.
    """

    # A manifest of the tree; None for one outside it.
    root: str | None
    failed: Answer | None


@dataclass(frozen=True)
class Tree:
    """The tracked manifests by directory, each a file or a link, and cargo's word."""

    kinds: dict[str, str]
    placed: dict[str, Placed]

    def refused(self) -> list[str]:
        """Say how each manifest cargo does not place at a file of the tree is refused.

        Returns:
            How each one's words open, in git's order.

        """
        words: list[str] = []
        for directory in self.kinds:
            path, said = manifest(directory), self.placed[directory]
            if said.failed and said.failed.status == 0:
                words.append(f"cargo locate-project names no root for {path}")
            elif said.failed:
                words.append(f"cargo locate-project failed for {path}")
            elif said.root is None or self.kinds[said.root] == "link":
                words.append(f"{path} belongs to a workspace outside this tree: ")
        return words


def draw_tree(draw: st.DrawFn) -> Tree:
    """Draw a tree, and cargo's word on each of its manifests.

    Returns:
        The tree.

    """
    kinds = draw(st.dictionaries(DIRECTORY, KIND, max_size=5))
    failures = st.builds(
        Answer,
        st.sampled_from([1, 101, -9]),
        st.binary(max_size=8),
        st.binary(max_size=8) | st.just(NOT_UTF8),
    )
    failures |= st.sampled_from([Answer(0, b"/a\xff"), Answer(0, b"/a\0b")])
    often = [None, *[*kinds] * 3]
    said = st.builds(
        Placed, st.sampled_from(often), st.none() | st.none() | st.none() | failures
    )
    return Tree(kinds, {directory: draw(said) for directory in kinds})


def answer(tree: Tree, top: Path, git: int, call: Call) -> Answer:
    """Answer for git and for cargo.

    Returns:
        The tree's top, its manifests, or a manifest's root.

    """
    if call.argv[:2] == ["git", "rev-parse"]:
        return Answer(git, os.fsencode(top) + b"\n", b"fatal: no")
    if call.program == "git":
        return Answer(
            out=b"".join(os.fsencode(manifest(d)) + b"\0" for d in tree.kinds)
        )
    said = tree.placed[str(PurePosixPath(call.after("--manifest-path")).parent)]
    if said.failed:
        return said.failed
    root = top.parent / "elsewhere" / "Cargo.toml"
    if said.root is not None:
        root = top / manifest(said.root)
    return Answer(out=os.fsencode(root) + b"\n")


@given(st.composite(draw_tree)(), st.sampled_from([0, 0, 0, 0, 128]))
@example(Tree({"a": "link"}, {"a": Placed("a", None)}), 0)
@example(Tree({"a": "file"}, {"a": Placed(None, Answer(101, b"", NOT_UTF8))}), 0)
def test_the_roots_or_every_manifest_that_has_none(tree: Tree, git: int) -> None:
    """The distinct roots, the top first; or one refusal for each misplaced one."""
    with tempfile.TemporaryDirectory() as scratch:
        top = Path(scratch, "repo")
        top.mkdir()
        outside = Path(scratch, "outside.toml")
        outside.touch()
        for directory, kind in tree.kinds.items():
            path = top / manifest(directory)
            path.parent.mkdir(parents=True, exist_ok=True)
            if kind == "link":
                path.symlink_to(outside)
            else:
                path.touch()
        refused = tree.refused()
        with (
            contextlib.chdir(top),
            answering(lambda call: answer(tree, top, git, call)),
        ):
            if git:
                with pytest.raises(tracked.GitUnanswerableError):
                    rust_workspaces.resolved()
            elif refused:
                with pytest.RaisesGroup(
                    *[findings.RefusedError] * len(refused)
                ) as raised:
                    rust_workspaces.resolved()
                for words, said in zip(refused, raised.value.exceptions, strict=True):
                    assert str(said).startswith(words)
            else:
                roots = {manifest(p.root) for p in tree.placed.values() if p.root}
                rest = sorted(roots - {"Cargo.toml"})
                want = ["Cargo.toml", *rest] if "Cargo.toml" in roots else rest
                assert rust_workspaces.resolved() == want


@given(
    environ=st.fixed_dictionaries(
        {},
        optional={
            "RUSTFLAGS": FLAGS,
            "CARGO_ENCODED_RUSTFLAGS": FLAGS,
            "PATH": st.just("/bin"),
        },
    ),
    harness=st.booleans(),
)
def test_a_harness_has_the_callers_flags_and_cargo_fuzzs(
    *, environ: dict[str, str], harness: bool
) -> None:
    """In the encoded variable where it is set at all; no other crate any."""
    got = rust_workspaces.rustflags(environ, harness=harness)
    if not harness:
        assert got == {}
        return
    encoded = "CARGO_ENCODED_RUSTFLAGS" in environ
    name = "CARGO_ENCODED_RUSTFLAGS" if encoded else "RUSTFLAGS"
    between = "\x1f" if encoded else " "
    had = environ.get(name, "")
    added = f"--cfg{between}fuzzing"
    assert got == {name: f"{had}{between}{added}" if had else added}
