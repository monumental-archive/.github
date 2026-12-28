"""image_notices.py's judgment, on any tree copied out of an image.

The property of `test_image_notices.py`'s fixed rows (#3449), over the
trees a caller's Dockerfile can leave in a directory:

- V: `holds_a_file` is true exactly when a regular file is somewhere in
  the tree, however many directories and links stand beside it and
  whatever a link points at.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt.release import image_notices

KIND = st.sampled_from(["file", "directory", "link to a file", "link to a directory"])
# How deep each entry stands, and what it is.
ENTRIES = st.lists(st.tuples(st.integers(0, 3), KIND), max_size=6)


def plant(entry: Path, kind: str, outside: Path) -> None:
    """Make one entry of the tree, its links pointing at real things outside it."""
    entry.parent.mkdir(parents=True, exist_ok=True)
    if kind == "file":
        entry.write_text("")
    elif kind == "directory":
        entry.mkdir()
    elif kind == "link to a file":
        entry.symlink_to(outside / "text")
    else:
        entry.symlink_to(outside)


@given(ENTRIES)
@example([])
@example([(0, "link to a directory"), (2, "link to a file"), (3, "directory")])
@example([(3, "file"), (0, "link to a file")])
def test_a_tree_holds_a_file_when_one_is_in_it(entries: list[tuple[int, str]]) -> None:
    """The answer is whether any entry planted was a file."""
    with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as other:
        outside = Path(other)
        (outside / "text").write_text("")
        for number, (depth, kind) in enumerate(entries):
            above = Path(root, *(["nested"] * depth))
            plant(above / f"{number}", kind, outside)
        held = image_notices.holds_a_file(Path(root))
    assert held == any(kind == "file" for _, kind in entries)
