"""yaml_fix.py's rewrite, on files nobody wrote down (#3658).

- Round trip (T): a file that opens with comment and blank lines and then
  `---` is rewritten with the `---` first, every other byte as it was and
  in its order, and a second run changes nothing.
- Invariance (V): any other file keeps its bytes, one gone from the tree
  and a submodule are passed over, and the command ends 0.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import re

from hypothesis import example, given
from hypothesis import strategies as st

from belt import yaml_fix
from tests.support import trees
from tests.support.ended import ended

TASK = "fix:yaml"
START = b"---\n"
HEADER = st.lists(
    st.one_of(
        st.sampled_from([b"\n", b"  \n", b"\t# a: b\n", b"#\n", b"# ---\n"]),
        st
        .binary(max_size=5)
        .filter(lambda text: b"\n" not in text)
        .map(lambda text: b"#" + text + b"\n"),
    ),
    max_size=4,
).map(b"".join)
REST = st.sampled_from([b"", b"a: 1\n", b"# b\n---\nc: 2\n", b"\xff\r\n"])
# A line that ends the header with no document start.
UNSTARTED = st.sampled_from([
    b"",
    b"a: 1\n",
    b"--- \n",
    b"---",
    b"\r\n---\n",
    b" ---\n",
])


FILE = st.tuples(HEADER, UNSTARTED | st.just(START), REST)


@given(
    st.lists(FILE, max_size=3),
    st.sets(st.sampled_from(["gone.yml", "sub.yml"])),
)
@example([(b"# a\n", START, b"a: 1\n")], {"gone.yml", "sub.yml"})
@example([(b"# a\n", b"", b"a: 1\n")], set())
def test_the_document_start_opens_the_file(
    drawn: list[tuple[bytes, bytes, bytes]], absent: set[str]
) -> None:
    """Only the header moves, only below a `---`, and only once."""
    files = {f"{at}.yml": b"".join(each) for at, each in enumerate(drawn)}
    gone = dict.fromkeys(absent & {"gone.yml"})
    with trees.standing({**files, **gone}, submodules=absent & {"sub.yml"}) as root:
        ran = ended(TASK, lambda: yaml_fix.main([]))
        written = {name: (root / name).read_bytes() for name in files}
        again = ended(TASK, lambda: yaml_fix.main([]))
        assert written == {name: (root / name).read_bytes() for name in files}
    if not files:
        assert ran == (0, f"{TASK}: no hand-written YAML tracked, skipped\n", "")
        return
    moved: list[str] = []
    for name, before in files.items():
        opened = re.match(rb"(?:[ \t]*(?:#[^\n]*)?\n)*", before)
        header = opened[0] if opened else b""
        rest = before[len(header) :]
        if header and rest.startswith(START):
            moved.append(f"{TASK}: moved the header below `---` in {name}\n")
            assert written[name] == START + header + rest.removeprefix(START)
        else:
            assert written[name] == before
    assert ran == (0, "".join(moved), "")
    assert again == (0, "", "")
