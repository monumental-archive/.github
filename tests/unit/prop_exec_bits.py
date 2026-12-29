"""exec_bits.py's two readings, on files and indexes nobody wrote down.

The properties of `test_exec_bits.py`'s fixed rows (#3658):

- Invariance (V): a file has a shebang exactly when its bytes open with
  `#!`, spaces or tabs, and `/`; a path that is no file has none.
- Invariance (V): over an index of any modes, the command is red exactly
  for the regular files with a shebang whose mode is not executable, each
  named with its mode.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import re
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import exec_bits
from tests.support import trees
from tests.support.ended import ended

TASK = "lint:exec-bits"
SHEBANG = b"#!/bin/sh\n"
# Bytes that open like a shebang, or nearly.
OPENING = st.lists(
    st.sampled_from([b"#!", b"#", b"!", b" ", b"\t", b"\n", b"/", b"[", b"\xff"]),
    max_size=6,
).map(b"".join)


@given(OPENING | st.binary(max_size=8))
@example(b"#! \t/bin/sh")
@example(b"#!\n/")
@example(b"#![allow(x)]")
def test_a_shebang_is_its_opening_bytes(data: bytes) -> None:
    """On its first line alone, whatever follows."""
    with trees.standing({"a": data}):
        found = exec_bits.has_shebang(Path("a"))
        assert found == (re.match(rb"#![ \t]*/", data) is not None)
        assert not exec_bits.has_shebang(Path("gone"))
        assert not exec_bits.has_shebang(Path())


# How a path is held: a file and its mode, a link to a script, a
# submodule, or a script gone from the working tree.
STATES = ("100644", "100755", "link", "submodule", "gone")


@given(
    st.dictionaries(
        st.sampled_from(["a", "b c", "d\te", "f\ng"]),
        st.tuples(st.sampled_from(STATES), st.sampled_from([SHEBANG, b"text\n"])),
    )
)
@example({"a": ("gone", SHEBANG)})
@example({"a": ("link", SHEBANG)})
@example({"d\te": ("100644", SHEBANG)})
def test_red_exactly_for_a_script_that_cannot_run(
    index: dict[str, tuple[str, bytes]],
) -> None:
    """Each with its mode in the index, in git's order."""
    files = {
        name: None if state == "gone" else data
        for name, (state, data) in index.items()
        if state not in {"link", "submodule"}
    }
    held = {
        state: sorted(name for name in index if index[name][0] == state)
        for state in STATES
    }
    script = {"target": SHEBANG}
    with trees.standing(files, untracked=script, submodules=held["submodule"]) as root:
        for name in held["100755"]:
            trees.git(root, "update-index", "--chmod=+x", "--", name)
        for name in held["link"]:
            (root / name).symlink_to("target")
            trees.git(root, "add", "--", name)
        ran = ended(TASK, lambda: exec_bits.main([]))
    bad = [f"{name}(100644)" for name in held["100644"] if index[name][1] == SHEBANG]
    scripts = len(bad) + sum(index[name][1] == SHEBANG for name in held["100755"])
    if not scripts:
        assert ran == (0, f"{TASK}: no file with a shebang tracked, skipped\n", "")
    elif bad:
        said = " ".join(bad).replace("\n", "\\n")
        head = f"{TASK}: tracked scripts missing the executable bit: {said}"
        assert (ran.status, ran.err.splitlines()[0]) == (1, head)
    else:
        assert ran == (0, f"{TASK}: {scripts} scripts executable\n", "")
