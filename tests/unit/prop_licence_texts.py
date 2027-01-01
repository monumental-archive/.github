"""licence_texts.py, lint:licence, on any tree's declarations (#3652).

The properties of `test_licence_texts.py`'s fixed rows, over generated
SPDX expressions, annotations and tracked files. The listing is given in
place of git's.

- V: `identifiers` names each identifier of an expression once, in order,
  however its operators are cased, its parentheses and spaces laid out,
  and an or-later `+` placed.
- V: the lint is green exactly on a tree that tracks nothing, or its
  licence and the text of every identifier its annotations name; each
  text that is missing is one refusal, by name.
- R: any bytes in a `REUSE.toml` are read or refused.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import licence_texts, tracked
from tests.support.ended import Ended, ended
from tests.support.prop_json import JSON

OPERATORS = {"AND", "OR", "WITH"}


def no_operator(word: str) -> bool:
    """Say whether a word is an identifier, and not an operator in any case.

    Returns:
        True for an identifier.

    """
    return word.upper() not in OPERATORS


ID = st.sampled_from(["MIT", "0BSD", "Apache-2.0", "GPL-2.0"]) | st.from_regex(
    r"[A-Za-z0-9][A-Za-z0-9.-]{0,8}", fullmatch=True
).filter(no_operator)
SPACE = st.text(" \t\n", min_size=1, max_size=2)


class Expression(NamedTuple):
    """An SPDX expression, and the identifiers it was written from."""

    text: str
    names: list[str]


@st.composite
def expressions(draw: st.DrawFn) -> Expression:
    """Write an expression from identifiers, operators and parentheses.

    Returns:
        The expression.

    """
    names = draw(st.lists(ID, max_size=4))
    text = ""
    for name in names:
        if text:
            operator = draw(st.sampled_from(["AND", "or", "With", "OR"]))
            text += f"{draw(SPACE)}{operator}{draw(SPACE)}"
        later = draw(st.sampled_from(["", "+"]))
        shut = draw(st.sampled_from(["{}", "({})", "( {} )", "(({}))"]))
        text += shut.format(name + later)
    return Expression(text, names)


@given(expressions())
@example(Expression("(GPL-2.0+ with x) OR GPL-2.0", ["GPL-2.0", "x"]))
def test_each_identifier_is_named_once_in_order(expression: Expression) -> None:
    """V, against the identifiers it was written from."""
    want = list(dict.fromkeys(expression.names))
    assert licence_texts.identifiers(expression.text) == want


@given(st.text())
def test_any_text_names_whole_words_of_it(text: str) -> None:
    """No operator, parenthesis or space is an identifier, and none is twice."""
    names = licence_texts.identifiers(text)
    assert len(names) == len(set(names))
    for name in names:
        assert name in text
        assert not set(name) & set("() \t\n")


def listing(files: list[str]) -> object:
    """Stand git's listing in.

    Returns:
        `tracked.tracked`, over these files.

    """

    def tracks(*specs: str, root: Path) -> list[str]:
        assert root == Path.cwd()
        if specs == licence_texts.LICENCES:
            return [
                file
                for file in files
                if file == "LICENSE" or file.startswith(("LICENSE.", "LICENSES/"))
            ]
        outside = specs == (licence_texts.VENDOR,)
        assert outside or not specs
        return [f for f in files if not (outside and f.startswith("vendor/"))]

    return tracks


def linted(files: dict[str, bytes]) -> Ended:
    """Run the lint over a tree that tracks these files.

    Returns:
        How it ended.

    """
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        for name, content in files.items():
            path = Path(scratch, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        patched.chdir(scratch)
        patched.setattr(tracked, "tracked", listing(list(files)))
        return ended("lint:licence", lambda: licence_texts.main([]))


def annotations(declared: list[list[Expression]]) -> bytes:
    """Write a REUSE.toml, one expression as a string and more as a list.

    Returns:
        Its bytes.

    """
    lines = ["version = 1"]
    for each in declared:
        texts = [expression.text for expression in each]
        value: object = texts[0] if len(texts) == 1 else texts
        lines += [
            "[[annotations]]",
            f"SPDX-License-Identifier = {json.dumps(value)}",
        ]
    return "\n".join(lines).encode()


DECLARED = st.dictionaries(
    st.sampled_from(["REUSE.toml", "deep/REUSE.toml", "vendor/x/REUSE.toml"]),
    st.lists(st.lists(expressions(), max_size=2), max_size=2),
)
TEXTS = st.sets(ID, max_size=4)
LICENCE = st.sampled_from([None, "LICENSE", "LICENSE.md", "LICENSES/a/b"])


@given(DECLARED, TEXTS, LICENCE, st.sampled_from([None, "README.md"]))
@example({}, set(), None, None)
def test_red_exactly_on_a_text_that_is_not_tracked(
    declared: dict[str, list[list[Expression]]],
    texts: set[str],
    licence: str | None,
    other: str | None,
) -> None:
    """V, against the identifiers the annotations were written from."""
    files = {path: annotations(each) for path, each in declared.items()}
    files |= {f"LICENSES/{name}.txt": b"" for name in texts}
    if licence:
        files[licence] = b""
    if other:
        files[other] = b""
    did = linted(files)
    if not files:
        assert did == (0, "lint:licence: no tracked files, skipped\n", "")
        return
    want = [
        f"{path} names {name}, and LICENSES/{name}.txt is not tracked"
        for path, each in declared.items()
        if not path.startswith("vendor/")
        for name in dict.fromkeys(n for one in each for e in one for n in e.names)
        if name not in texts
    ]
    if not texts and not licence:
        assert did.status == 1
        assert did.err.startswith("lint:licence: no tracked LICENSE or LICENSES/ — ")
    elif want:
        said = "".join(f"lint:licence: {line}\n" for line in want)
        assert did == (1, "", said)
    else:
        assert did == (0, "lint:licence: ok\n", "")


@given(
    st.binary()
    | st.text().map(str.encode)
    | JSON.map(lambda v: f"annotations = {json.dumps(v)}".encode())
    | JSON.map(
        lambda v: f"[[annotations]]\nSPDX-License-Identifier = {json.dumps(v)}".encode()
    )
)
@example(f'x = "{licence_texts.PLACEHOLDER}"'.encode())
def test_any_reuse_toml_is_read_or_refused(content: bytes) -> None:
    """R: green, or every finding names the file."""
    did = linted({"LICENSE": b"", "REUSE.toml": content})
    if did.status == 0:
        assert did == (0, "lint:licence: ok\n", "")
    else:
        assert (did.status, did.out) == (1, "")
        _, *found = did.err.split("lint:licence: ")
        assert all(finding.startswith("REUSE.toml") for finding in found)
    if licence_texts.PLACEHOLDER.encode() in content:
        assert "placeholder" in did.err
