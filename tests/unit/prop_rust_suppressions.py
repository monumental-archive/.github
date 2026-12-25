"""rust_suppressions.py's findings, on sources and manifests nobody wrote down.

The properties of `test_rust_suppressions.py`'s fixed rows (#1857):

- Invariance (V): over a source drawn line by line from attributes and
  from decoys (the text `#![allow(` or `#[expect(` inside a line
  comment, a doc comment, a block comment, a string, a raw string, a
  reason), `attributes` reads exactly the attributes, inner and outer,
  at their lines and as written, and never a decoy;
  `inner_allows` finds exactly the inner ones that allow, plain or
  under `cfg_attr`; `wide_expectations` exactly the inner ones that
  expect; and `unheld_expectations` exactly the expectations, inner or
  outer, of a lint the ladder allows.
- Invariance (V): over an expectation on an item drawn from modules and
  others, ahead of it or opening its body, with any comments and
  attributes between the two and any items around them,
  `wide_expectations` finds it exactly when the item is a module.
- Invariance (V): over a manifest drawn from `[lints.*]` and
  `[workspace.lints.*]` tables with every level in both spellings,
  `manifest_allows` lists exactly the `allow` levels.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded
from belt import rust_suppressions as rsup

HELD = ("dead_code", "clippy::unwrap_used", "unused", "x")
ALLOWED = ("clippy::float_arithmetic", "clippy::multiple_crate_versions")
LINT = st.sampled_from([*HELD, *ALLOWED])
LEVEL = st.sampled_from(["allow", "warn", "deny", "forbid"])
NAME = st.from_regex(r"[a-z][a-z_]{0,8}", fullmatch=True)
# Lines that hold no attribute.
DECOYS = (
    "// #![allow({0})]",
    "//! #![allow({0})]",
    "/// #[expect({0})]",
    "/* #![allow({0}) /* nested */ #[expect({0})] */",
    'const S: &str = "#![allow({0})] \\" #[expect({0})]";',
    'const R: &str = r##"#![allow({0})] "#[expect({0})]"##;',
    "fn f<'a>(x: &'a [char]) -> [char; 2] {{ ['#', '['] }}",
)
# Attributes, each a whole line.
ALLOWS = ("#![allow({0})]", "#![cfg_attr(test, allow({0}))]")
EXPECTS = (
    '#![expect({0}, reason = "never allow({0}) here")]',
    "#![cfg_attr(test, expect({0}))]",
    "#[expect(unused, {0} /* ] */)]",
    "#[cfg_attr(any(test, x), expect({0}))]",
)
OTHERS = ("#[allow({0})]", '#[doc = "expect({0})"]', "#![deny({0})]")
# What can stand between an attribute and its item, and an item's head.
BETWEEN = (
    "// mod a;",
    "/* mod a { */",
    "#[cfg(any(a, b))]",
    '#[doc = "mod a;"]',
    "#[rustfmt::skip]",
)
MODULES = ("mod a", "pub mod r#mod", "pub(crate) mod a", "pub(in crate::b) mod a")
ITEMS = ("fn a()", "impl a", "pub fn r#mod(b: [u8; 2])", "extern", "trait mod_a")
AROUND = ("", "mod b;", "mod b {}", "fn b() {}", "use b::{c, d};")
LINES = st.sampled_from([*DECOYS, *ALLOWS, *EXPECTS, *OTHERS])
Line = tuple[str, str]
Manifest = tuple[str, list[str]]


def draw_manifest(draw: st.DrawFn) -> Manifest:
    """Draw a manifest's lint tables with every level in both forms.

    Returns:
        The TOML text and the findings expected, `[lints.*]` first.

    """
    text: list[str] = []
    expected: list[str] = []
    prefixes = draw(
        st.lists(st.sampled_from(["lints", "workspace.lints"]), unique=True)
    )
    # The helper reads `[lints.*]` before `[workspace.lints.*]`, whatever
    # order the document writes them in.
    for prefix in sorted(prefixes):
        for tool in draw(
            st.lists(st.sampled_from(["rust", "clippy", "rustdoc"]), unique=True)
        ):
            text.append(f"[{prefix}.{tool}]")
            for lint in draw(st.lists(NAME, max_size=4, unique=True)):
                level = draw(LEVEL)
                if draw(st.booleans()):
                    text.append(f'{lint} = "{level}"')
                else:
                    text.append(f'{lint} = {{ level = "{level}", priority = 1 }}')
                if level == "allow":
                    expected.append(f'[{prefix}.{tool}] {lint} = "allow"')
    return "\n".join(text) + "\n", expected


source = st.lists(st.tuples(LINES, LINT), max_size=12)
manifest = st.composite(draw_manifest)


def written(lines: list[Line], forms: tuple[str, ...]) -> list[tuple[int, str, str]]:
    """Name the lines drawn from `forms`.

    Returns:
        (line number, line, lint) for each.

    """
    return [
        (n, form.format(lint), lint)
        for n, (form, lint) in enumerate(lines, 1)
        if form in forms
    ]


# Exactly the attributes, and of them the suppressions clippy cannot see.
@given(source)
@example([(DECOYS[0], "x"), (ALLOWS[0], "x")])
@example([(EXPECTS[2], ALLOWED[0]), (EXPECTS[0], HELD[1]), (OTHERS[0], ALLOWED[1])])
def test_every_attribute_and_no_decoy(lines: list[Line]) -> None:
    """Each attribute at its line; every decoy passed over."""
    text = "".join(f"{form.format(lint)}\n" for form, lint in lines)
    read = rsup.attributes(text)
    assert [(each.line, each.said) for each in read] == [
        (n, line) for n, line, _ in written(lines, (*ALLOWS, *EXPECTS, *OTHERS))
    ]
    assert all(each.inner == each.said.startswith("#!") for each in read)
    assert [(each.line, each.said) for each in rsup.inner_allows(read)] == [
        (n, line) for n, line, _ in written(lines, ALLOWS)
    ]
    assert [(each.line, each.said) for each in rsup.wide_expectations(read)] == [
        (n, line) for n, line, _ in written(lines, EXPECTS) if line.startswith("#!")
    ]
    assert rsup.unheld_expectations(read) == [
        (n, lint) for n, _, lint in written(lines, EXPECTS) if lint in ALLOWED
    ]


# On a module, and on nothing else, whatever stands between and around.
@given(
    st.sampled_from([*MODULES, *ITEMS]),
    st.lists(st.sampled_from(BETWEEN), max_size=4),
    st.sampled_from(AROUND),
    st.sampled_from(AROUND),
)
@example("mod a", ["#[cfg(any(a, b))]"], "fn b() {}", "")
@example("fn a()", ["// mod a;"], "mod b;", "mod b {}")
def test_an_expectation_is_wide_on_a_module_alone(
    item: str, between: list[str], before: str, after: str
) -> None:
    """Both spellings of one scope, ahead of it and inside, get one answer."""
    opened = [line.replace("#[", "#![") for line in between]
    for lines in (
        [before, "#[expect(x)]", *between, f"{item} {{", "}", after],
        [before, f"{item} {{", *opened, "#![expect(x)]", "}", after],
    ):
        found = rsup.wide_expectations(rsup.attributes("\n".join(lines)))
        assert bool(found) == (item in MODULES)


@given(manifest())
@example((
    '[lints.rust]\ndead_code = "allow"\n',
    ['[lints.rust] dead_code = "allow"'],
))
def test_every_manifest_allow(drawn: Manifest) -> None:
    """Each `allow` level, in both forms, in every table."""
    text, expected = drawn
    assert expected == rsup.manifest_allows(decoded.load_toml(text.encode()))
