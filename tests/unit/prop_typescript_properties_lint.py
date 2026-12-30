"""typescript_properties_lint.py's findings, on sources nobody wrote down.

The properties of `test_typescript_properties_lint.py`'s fixed rows
(#3658):

- Invariance (V): `masked` keeps a text's length and its line breaks, and
  blanks a comment, a string's body and a template's text and nothing of
  the code in a template's `${...}`.
- Invariance (V): over a property file drawn from tests and assertions
  that restate a bound of the belt's and ones that do not, `restated`
  names exactly the restatements, each at its line; over any other file
  `imported` names exactly the imports of fast-check.
- Refusal (R): any text is answered, on lines the file has; the command
  names a file that is not UTF-8, and is red for it.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import re

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import typescript_properties
from belt import typescript_properties_lint as lint
from tests.support import trees
from tests.support.ended import ended

TASK = lint.LABEL
SEED = "seed"
RUNS = "numRuns"
THIRD = "a per-test timeout (test()'s third argument)"
OPTION = "vitest's timeout option"
CHECKS = "fast-check's timeout"
# A piece of a property file: its text, and what it restates, by the
# line of the piece it is on.
Piece = tuple[str, list[tuple[int, str]]]
RESTATING: list[Piece] = [
    ("fc.assert(p, { seed: 1 });", [(0, SEED)]),
    ("fc.assert(p, { numRuns: 1, seed });", [(0, RUNS), (0, SEED)]),
    ("fc.configureGlobal({});", [(0, "configureGlobal()")]),
    ("p.use(fc . timeout(5));", [(0, "fc.timeout()")]),
    ("vi.setConfig({});", [(0, "vi.setConfig()")]),
    ("fc.assert(p,\n { timeout: 5 });", [(1, CHECKS)]),
    ("test('a', () => {}, 5);", [(0, THIRD)]),
    ("it.concurrent('a', () => {},\n  5);", [(1, THIRD)]),
    ("test.prop([a])('b', (x) => f(x, 1), 5_000);", [(0, THIRD)]),
    ("test.each<[a, () => b]>(rows)('c', f, 5);", [(0, THIRD)]),
    ("test.each`a ${b(')')}`('c', f, 5);", [(0, THIRD)]),
    ("test('a', { timeout: 5 }, () => {});", [(0, OPTION)]),
    ("test('a', () => {}, { timeout });", [(0, OPTION)]),
    ("test.prop([a], { timeout: 5 })('b', f);", [(0, CHECKS)]),
]
PLAIN: list[Piece] = [
    ("fc.assert(p);", []),
    ("test('a, b, c', () => {});", []),
    ("test('a', () => { g(1, 2, 3); },);", []),
    ("test('a', { retry: 1 }, () => {});", []),
    ("latest('a', f, 5);", []),
    ("a.test('b', f, 5);", []),
    ("test;", []),
    ("// it's\n/* ( */", []),
    ("x = 'a\\\n(';", []),
    ("/* \f\x85\u2028\r */", []),
    ("x = `(${ {a: '}'}.a }(`;", []),
]
PIECES = st.lists(st.sampled_from([*RESTATING, *PLAIN]), max_size=6)


def finding(name: str, line: int, what: str) -> str:
    """Say a restatement as the lint does.

    Returns:
        The finding.

    """
    return (
        f"{name}:{line}: restates {what}; the belt's seed, run count and"
        " time bound own every property"
    )


def joined(pieces: list[Piece]) -> tuple[str, list[tuple[int, str]]]:
    """Write the pieces, a line break after each.

    Returns:
        The text, and what it restates, by line.

    """
    text = ""
    found: list[tuple[int, str]] = []
    for piece, said in pieces:
        line = text.count("\n") + 1
        text += f"{piece}\n"
        found += [(line + at, what) for at, what in said]
    return text, found


@given(PIECES)
@example([*RESTATING, *PLAIN])
@example([PLAIN[-2], RESTATING[0]])
def test_exactly_the_bounds_restated(pieces: list[Piece]) -> None:
    """Each once, at its own line."""
    text, found = joined(pieces)
    expected = [finding("a", line, what) for line, what in found]
    assert sorted(lint.restated("a", text)) == sorted(expected)


IMPORTS = {
    "import fc from 'fast-check';": "fast-check",
    'import "@fast-check/vitest/worker";': "@fast-check/vitest",
    "const a = await import( 'fast-check');": "fast-check",
    "const b = require('fast-check/x');": "fast-check",
    "import a from 'slow-check';": None,
    "import a from 'fast-checks';": None,
    "x; // \f\x85\u2028\r;": None,
}


@given(st.lists(st.sampled_from(sorted(IMPORTS)), max_size=6))
@example(sorted(IMPORTS))
def test_exactly_the_imports_of_fast_check(lines: list[str]) -> None:
    """Each at its line."""
    assert lint.imported("a", "\n".join(lines)) == [
        f"a:{at}: imports {IMPORTS[line]}"
        " but is not a *.prop.test.{ts,tsx,mts,cts} file"
        for at, line in enumerate(lines, 1)
        if IMPORTS[line]
    ]


# Text that opens and closes a language's marks at random.
SHAPED = st.text("'\"`\\/*${}()[]<>=,. \n\f\u2028\rab", max_size=80)
CALLS = st.lists(
    st.sampled_from([
        "test",
        "it",
        ".a",
        "(",
        ")",
        ",",
        "`",
        "${",
        "}",
        "<",
        ">",
        "{",
        "timeout",
        ":",
        "\n",
        "'",
    ]),
    max_size=20,
).map("".join)


@given(st.one_of(SHAPED, CALLS))
@example("test(")
@example("`${`")
def test_any_text_is_answered(text: str) -> None:
    """The mask lines up with the text, and every finding is on a line of it."""
    code = lint.masked(text)
    assert len(code) == len(text)
    assert all(
        there == here or (there == " " and here != "\n")
        for there, here in zip(code, text, strict=True)
    )
    lines = text.count("\n") + 1
    for spans in lint.test_calls(code):
        assert all(0 <= start <= end <= len(text) for start, end in spans)
    for found in [*lint.restated("a", text), *lint.imported("a", text)]:
        said = re.match(r"a:(\d+): ", found)
        assert said is not None
        assert 1 <= int(said[1]) <= lines


BODY = "import fc from 'fast-check';\nfc.assert(p, { seed: 1 });\n"
FILES = {
    "a.prop.test.ts": finding("a.prop.test.ts", 2, SEED),
    "d/b.prop.test.mts": finding("d/b.prop.test.mts", 2, SEED),
    "c.test.ts": (
        "c.test.ts:1: imports fast-check but is not a *.prop.test.{ts,tsx,mts,cts} file"
    ),
}


@given(
    states=st.dictionaries(
        st.sampled_from(sorted(FILES)),
        st.sampled_from(["said", "clean", "not UTF-8", "gone", "submodule"]),
    ),
    adopted=st.booleans(),
)
@example(states={}, adopted=True)
@example(states={"c.test.ts": "clean"}, adopted=True)
@example(states={"c.test.ts": "said"}, adopted=False)
def test_the_command_names_every_finding(
    *, states: dict[str, str], adopted: bool
) -> None:
    """Red for each file that breaks a condition or cannot be read."""
    bodies = {"said": BODY.encode(), "clean": b"x;\n", "not UTF-8": b"\xff"}
    files = {
        name: bodies.get(state)
        for name, state in states.items()
        if state != "submodule"
    }
    submodules = [name for name, state in states.items() if state == "submodule"]
    pins = {"vitest", "fast-check"} if adopted else {"vitest"}
    with (
        trees.standing(files, submodules=submodules),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(typescript_properties, "lock_pins", lambda: pins)
        ran = ended(TASK, lambda: lint.main([]))
    read = {name: state for name, state in sorted(states.items()) if state in bodies}
    if not adopted or not read:
        assert (ran.status, ran.err) == (0, "")
        assert ran.out.endswith(", skipped\n")
        return
    detail = ran.err.splitlines()[1:]
    red = {name: state for name, state in read.items() if state != "clean"}
    assert len(detail) == len(red)
    for line, (name, state) in zip(detail, red.items(), strict=True):
        assert line.startswith(f"  {name}:")
        assert state != "said" or line == f"  {FILES[name]}"
    clean = f"{TASK}: {len(read)} file(s) clean\n"
    assert (ran.status, ran.out) == ((1, "") if red else (0, clean))
