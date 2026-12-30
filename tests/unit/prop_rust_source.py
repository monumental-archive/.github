"""rust_source.py's attributes, on sources nobody wrote down (#3838).

- Invariance (V): over a source drawn from attributes, in every layout,
  and from decoys (the text `#![allow(` or `#[expect(` inside a line
  comment, a doc comment, a block comment, a string, a raw string),
  `attributes` reads exactly the attributes, inner and outer, at their
  lines and as written, and never a decoy.
- Invariance (V): over any text of the language's own marks, every
  attribute read opens on its line, and the scan ends.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import example, given
from hypothesis import strategies as st

from belt.rust_source import attributes

# Pieces that hold no attribute.
DECOYS = (
    "// #![allow(x)]",
    "//! #![allow(x)]",
    "/// #[expect(x)]",
    "/* #![allow(x) /* nested */ #[expect(x)] */",
    'const S: &str = "#![allow(x)] \\" #[expect(x)]";',
    'const R: &str = r##"#![allow(x)] "#[expect(x)]"##;',
    "// \f\x85\u2028\r #[expect(x)]",
    "fn f<'a>(x: &'a [char]) -> [char; 2] { ['#', '['] }",
)
ATTRIBUTES = (
    "#![allow(x)]",
    "#[expect(unused, x /* ] */)]",
    '#![expect(\n    x,\n    reason = "never ] allow(x) here"\n)]',
    "# ! [ cfg_attr(any(test, x), // ]\n expect(x)) ]",
    '#[doc = r#"]"#]',
)


# Exactly the attributes.
@given(st.lists(st.sampled_from([*DECOYS, *ATTRIBUTES]), max_size=12), st.data())
def test_every_attribute_and_no_decoy(drawn: list[str], data: st.DataObject) -> None:
    """Each attribute at its line, beside code or alone; every decoy passed over."""
    text = ""
    expected: list[tuple[int, str]] = []
    for piece in drawn:
        if piece in ATTRIBUTES:
            text += data.draw(st.sampled_from(["", "fn a() {} ", "mod a { "]))
            expected.append((text.count("\n") + 1, " ".join(piece.split())))
        text += f"{piece}\n"
    read = attributes(text)
    assert [(each.line, each.said) for each in read] == expected
    assert all(each.inner == ("!" in each.said[:3]) for each in read)


# Text that opens and closes comments, literals and brackets at random.
@given(st.text("#![]/*\"r'\\ (){}ab\n\f\u2028\r;", max_size=60))
@example("#![allow(")
@example("/* /* */ #[a]")
def test_any_text_is_answered(text: str) -> None:
    """Every attribute read opens on its line, and the scan ends."""
    lines = text.split("\n")
    for each in attributes(text):
        assert each.said.startswith("#")
        assert "#" in lines[each.line - 1]
