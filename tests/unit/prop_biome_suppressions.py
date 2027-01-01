"""biome_suppressions.py's check, on sources nobody wrote down.

The properties of `test_biome_suppressions.py`'s fixed rows (#3658):

- Invariance (V): a file is refused exactly where a line of it holds a wide
  form, for any text around the words (#3863); a longer word and the
  one-line form are none, and a character that ends a line for Python's own
  split and not for git moves no line.
- Refusal (R): the command names each wide ignore in the files piped to
  it, and each file that is not UTF-8, all in one run; a path gone from
  the tree is passed over.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import io

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import biome_suppressions as bs
from tests.support import trees
from tests.support.ended import ended

TASK = "lint:biome"
FORMS = ["biome-ignore-all", "biome-ignore-start", "biome-ignore-end"]
# Words that are no wide form, or are one with more behind it.
OTHERS = ["", "biome-ignore", "biome-ignore-", "biome-ignore-allx", "biome-ignore-end-"]
# What may stand around the words: no letter and no `-`, so that no text here
# holds or breaks a form, and every mark that opens or closes a literal or a
# comment in a language biome reads.
AROUND = st.text("/*#'\"`\\<>{}()$; \t\f\x85\u2028\r", max_size=12)
# A line: the text before the words, the words, the text after.
type Line = tuple[str, str, str]
LINES = st.lists(st.tuples(AROUND, st.sampled_from(FORMS + OTHERS), AROUND), max_size=8)
IN_A_STRING: list[Line] = [("", "", ""), ('"', "biome-ignore-all", '"')]


def written(drawn: list[Line]) -> tuple[str, list[tuple[int, str]]]:
    """Write the lines, each ended by a newline.

    Returns:
        The source, and the line and form of each wide ignore in it.

    """
    text = "".join(f"{before}{words}{after}\n" for before, words, after in drawn)
    wide = [
        (number, words)
        for number, (_, words, _) in enumerate(drawn, start=1)
        if words in FORMS
    ]
    return text, wide


@given(LINES)
@example(IN_A_STRING)
def test_a_line_is_refused_exactly_where_it_holds_a_form(drawn: list[Line]) -> None:
    """Whatever the words stand in, and nothing where there are none."""
    text, wide = written(drawn)
    assert bs.wide_ignores(text) == wide


@given(
    st.lists(st.one_of(LINES, st.sampled_from(["gone", "not UTF-8"])), max_size=4),
)
@example(["gone", "not UTF-8", IN_A_STRING])
def test_every_path_is_judged_in_one_run(drawn: list[list[Line] | str]) -> None:
    """A refusal hides no other file's; what is no file is passed over."""
    files: dict[str, bytes] = {}
    names: list[str] = []
    expected: list[str] = []
    unread: list[str] = []
    for at, each in enumerate(drawn):
        name = f"{at}.ts"
        names.append(name)
        if isinstance(each, list):
            text, wide = written(each)
            files[name] = text.encode()
            expected += [f"  {name}:{line}: {form}" for line, form in wide]
        elif each == "not UTF-8":
            files[name] = b"// biome-ignore-all\xff"
            unread.append(f"{TASK}: {name}: not UTF-8: byte 19 cannot be decoded")
    piped = io.StringIO("".join(f"{name}\0" for name in names))
    with trees.standing(files), pytest.MonkeyPatch.context() as patched:
        patched.setattr("sys.stdin", piped)
        ran = ended(TASK, lambda: bs.main([]))
    said = ran.err.splitlines()
    assert (ran.status, ran.out) == (int(bool(expected or unread)), "")
    assert said[: len(unread)] == unread
    assert [line for line in said if line in expected] == expected
    assert (f"{TASK}: {bs.HEAD}" in said) == bool(expected)
