"""Tests for rust_suppressions.py, one row per reader and manifest branch (#1857).

`test_rust_lint.py` runs the task over planted trees; these rows hold
the helper's own branches: where text that reads `#![allow(` is not an
attribute (a comment, a doc comment, a string, a raw string, a char),
where an attribute's own literal holds `allow(`, each manifest shape
that is or is not a lint table, each form an expectation of a lint
the ladder allows can take (#3215), and each item an expectation can
stand on (#3230).
"""

from typing import TYPE_CHECKING

import pytest

from belt import decoded
from belt import rust_suppressions as rsup

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:rust"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


Found = list[tuple[int, str]]


def allows(text: str) -> Found:
    """Read a source for its inner attributes that allow.

    Returns:
        The line and the words of each one `inner_allows` found.

    """
    found = rsup.inner_allows(rsup.attributes(text))
    return [(each.line, each.said) for each in found]


# Every attribute is read once, whole, inner or outer.
def test_inner_and_outer_attributes_are_read_in_source_order() -> None:
    """Each with its line, its kind, its bare code and its own words."""
    text = (
        '#![doc = "a]b"]\n'
        "#[derive(Debug)] #[cfg(\n    test, // why\n)]\n"
        "struct S([u8; 2]);\n"
    )
    assert rsup.attributes(text) == [
        rsup.Attribute(
            1,
            inner=True,
            module=True,
            code="#![doc =      ]",
            said='#![doc = "a]b"]',
        ),
        rsup.Attribute(
            2,
            inner=False,
            module=False,
            code="#[derive(Debug)]",
            said="#[derive(Debug)]",
        ),
        rsup.Attribute(
            2,
            inner=False,
            module=False,
            code="#[cfg(\n    test,       \n)]",
            said="#[cfg( test, // why )]",
        ),
    ]


def test_a_comment_inside_the_opener_is_whitespace() -> None:
    """`# /* a */ ! /* b */ [allow(x)]` is the same attribute to rustc."""
    text = "# /* a */ ! /* b */ [allow(x)]"
    assert allows(text) == [(1, text)]


# Only a real inner attribute that allows is found.
def test_plain_and_cfg_attr_allows_are_found() -> None:
    """Both shapes, with their lines, in source order."""
    text = "#![allow(dead_code)]\nfn f() {}\n#![cfg_attr(test, allow(x))]\n"
    want = [
        (1, "#![allow(dead_code)]"),
        (3, "#![cfg_attr(test, allow(x))]"),
    ]
    assert want == allows(text)


def test_spacing_inside_the_opener_is_still_an_attribute() -> None:
    """`# ! [allow (x)]` is the same attribute to rustc."""
    assert allows("# ! [allow (x)]\n") == [(1, "# ! [allow (x)]")]


def test_an_inner_attribute_in_a_module_body_is_found() -> None:
    """Inner attributes open any module or fn body, not only a file."""
    text = "mod m {\n    #![allow(unused)]\n}\n"
    assert allows(text) == [(2, "#![allow(unused)]")]


def test_expect_and_outer_allow_are_not_this_checks() -> None:
    """An expect allows nothing; an outer allow is clippy's to refuse."""
    text = (
        '#![expect(clippy::unwrap_used, reason = "x")]\n'
        "#![cfg_attr(test, expect(dead_code))]\n"
        "#[allow(dead_code)]\nfn f() {}\n"
        "#![deny(clippy::allow_attributes)]\n"
    )
    assert allows(text) == []


# Text that is not code, each closed exactly where Rust closes it: the
# allow written right after it is found, at its line, and nothing in it.
DECOYS = [
    "//! #![allow(dead_code)]\n",
    "// #![allow(dead_code)]\n",
    "/* outer /* #![allow(x)] */ still #![allow(y)] */",
    "/* ends where its close does *//",
    "/**/",
    '"#![allow(x)] \\" #![allow(y)]"',
    '"a\\\\"',
    '"two\nlines #![allow(x)]"',
    'r"#![allow(x)]"',
    'r#"#![allow(x)] " #![allow(y)]"#',
    'br"#![allow(x)]"',
    'cr##"#![allow(x)] "# #![allow(y)]"##',
    "'#'",
    "'\"'",
    "'\\''",
    "'\\\\'",
    "'\\u{1F600}'",
    "b'\"'",
    "fn g<'a>(x: &'a str) -> &'a str { x }",
    "'outer: loop {}",
    "let é = 1;\n",
]


@pytest.mark.parametrize("decoy", DECOYS)
def test_text_in_comments_and_literals_is_not_an_attribute(decoy: str) -> None:
    """Comments, strings, raw strings, chars, lifetimes, Unicode words."""
    assert allows(f"{decoy}#![allow(z)]") == [(decoy.count("\n") + 1, "#![allow(z)]")]


def test_brackets_inside_an_attribute_are_its_own() -> None:
    """The attribute ends at the `]` that closes its own `[`."""
    text = "#![cfg_attr(any(), allow(x), x = [[1], [2]])]\nfn f() {}\n"
    assert allows(text) == [(1, "#![cfg_attr(any(), allow(x), x = [[1], [2]])]")]


def test_an_inner_opener_inside_an_attribute_opens_its_own_bracket() -> None:
    """`#![` in an attribute's tokens is a `[` of the attribute's own.

    Its `]` does not close the attribute, and the `allow(` after it is
    the attribute's.
    """
    text = "#![attr(#![x], allow(y))]\n"
    assert allows(text) == [(1, "#![attr(#![x], allow(y))]")]


def test_allow_inside_an_attributes_own_literal_is_not_an_allow() -> None:
    """`allow(` in a reason or a doc string is not the attribute's."""
    text = (
        '#![expect(dead_code, reason = "we never allow(x) here")]\n'
        '#![doc = "allow(x)"]\n'
        '#![doc = r#"allow(]x"#]\n'
        "#![expect(dead_code /* allow(x) */)]\n"
    )
    assert allows(text) == []


def test_a_raw_identifier_is_not_a_raw_string() -> None:
    """`r#allow` is a name; the attribute after it is still read."""
    text = "fn r#allow() {}\n#![allow(x)]\n"
    assert allows(text) == [(2, "#![allow(x)]")]


def test_a_word_is_read_whole() -> None:
    """A raw string cannot open inside a word, as rustc reads it.

    Before edition 2021 `xr"…"` is the name `xr` and a plain string,
    whose escaped quote does not end it; read from the `r`, it would be
    a raw string that ends there, and `allow(x)` after it code.
    """
    text = '#![attr(xr"\\"allow(x)")]\n#![allow(z)]\n'
    assert allows(text) == [(2, "#![allow(z)]")]


@pytest.mark.parametrize(
    ("text", "attribute"),
    [
        ("#![allow /* c */ (x)]\n", "#![allow /* c */ (x)]"),
        ("#![allow // c\n(x)]\n", "#![allow // c (x)]"),
    ],
    ids=["block comment", "line comment"],
)
def test_a_comment_between_allow_and_its_list_is_still_an_allow(
    text: str, attribute: str
) -> None:
    """A comment is whitespace to rustc: `allow /* c */ (x)` allows."""
    assert allows(text) == [(1, attribute)]


@pytest.mark.parametrize(
    "text",
    [
        "/* open #![allow(x)]",
        '"open #![allow(x)]',
        "'\\",
        'r#"open " #![allow(x)]',
        "#![allow(x",
    ],
)
def test_unterminated_input_ends_the_scan(text: str) -> None:
    """An unclosed comment, string, char or attribute ends cleanly."""
    want = [(1, "#![allow(x")]
    assert (want if text.startswith("#!") else []) == allows(text)


# Every `allow` level in every lint table, nothing else.
def test_every_table_and_both_forms_are_found() -> None:
    """`[lints.*]` and `[workspace.lints.*]`, string and table form.

    `workspace = true` comes first in `[lints]`, and the tool tables
    after it are still read.
    """
    manifest = decoded.load_toml(
        b"[lints]\nworkspace = true\n"
        b'[lints.rust]\ndead_code = "allow"\nunused = "warn"\n'
        b'[lints.rustdoc]\nbroken = { level = "allow" }\n'
        b'[workspace.lints.clippy]\nx = { level = "allow", priority = 1 }\n'
        b'y = { level = "deny" }\n'
    )
    want = [
        '[lints.rust] dead_code = "allow"',
        '[lints.rustdoc] broken = "allow"',
        '[workspace.lints.clippy] x = "allow"',
    ]
    assert want == rsup.manifest_allows(manifest)


@pytest.mark.parametrize(
    "text",
    [
        "[lints]\nworkspace = true\n",
        'workspace = "x"\nlints = 1\n',
        '[package]\nname = "a"\n',
    ],
)
def test_shapes_that_are_no_lint_table_are_passed_over(text: str) -> None:
    """`workspace = true`, a scalar workspace, no lints at all."""
    assert rsup.manifest_allows(decoded.load_toml(text.encode())) == []


# The whole-group grep, moved here from the task body.
def test_a_group_suppression_is_found_on_its_own_line(tmp_path: Path) -> None:
    """Allow and expect of a group; a lint named after one is not."""
    cases = {
        "allow.rs": (b"  #![allow(clippy::pedantic)]\n", True),
        "expect.rs": (b'#![expect(dead_code, clippy::all, reason = "x")]\n', True),
        "lint.rs": (b"#![expect(clippy::cargo_common_metadata)]\n", False),
        "split.rs": (b"#![allow(x,\n  clippy::pedantic)]\n", False),
        "latin.rs": (b"// \xe9\n#![allow(clippy::all)]\n", True),
    }
    for name, (raw, want) in cases.items():
        (tmp_path / name).write_bytes(raw)
        assert want == rsup.group_suppressed(tmp_path / name)
    (tmp_path / "Cargo.toml").write_text("#![allow(clippy::all)]\n")
    assert not rsup.group_suppressed(tmp_path / "Cargo.toml")
    assert not rsup.group_suppressed(tmp_path / "gone.rs")


# The check: the paths it is handed, findings and remedy on stderr.
@pytest.fixture
def plant(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Callable[[dict[str, bytes]], None]:
    """Stand in the row's tree.

    Returns:
        A function that plants `files` in it.

    """
    monkeypatch.chdir(tmp_path)

    def write(files: dict[str, bytes]) -> None:
        for name, raw in files.items():
            (tmp_path / name).write_bytes(raw)

    return write


ON_ITEM = (
    "  expect one lint on the one item it is for, with a reason true of that"
    " item:\n"
    '    #[expect(the_lint, reason = "why this code is right as written")]\n'
)
REMEDY = (
    "lint:rust: a suppression clippy cannot see is not the org's exception"
    " mechanism\n"
    + ON_ITEM
    + "  an expect fails once it stops being needed; an allow rots silently\n"
)
GROUP_REMEDY = (
    "  a group allow silences every level this task sets and the gate still"
    " goes green\n"
    "  suppress one lint at the narrowest scope instead, with a reason:\n"
    '    #[expect(clippy::the_lint, reason = "why this code is right as'
    ' written")]\n'
    "  an expect fails once it stops being needed; an allow rots silently\n"
)
WIDE = "lint:rust: expectation on a module or a crate:\n"
WIDE_REMEDY = (
    ON_ITEM
    + "  on a module or a crate, one site fulfils it and each new one is hidden\n"
)
UNHELD = "lint:rust: expectation of a lint the org's clippy ladder does not hold:\n"
UNHELD_REMEDY = (
    "  the ladder allows the lint, so the expectation excuses nothing: delete it\n"
)


# An expectation of a lint the ladder allows, in every form one takes.
@pytest.mark.parametrize(
    ("text", "found"),
    [
        (
            '#[expect(clippy::float_arithmetic, reason = "x")]\nfn f() {}\n',
            [(1, "clippy::float_arithmetic")],
        ),
        (
            '//! A crate.\n#![expect(clippy::pub_use, reason = "x")]\n',
            [(2, "clippy::pub_use")],
        ),
        (
            "#![cfg_attr(any(test, x), expect(clippy::pub_use))]\n",
            [(1, "clippy::pub_use")],
        ),
        (
            "#[cfg_attr(\nx,\nexpect(clippy::pub_use),\nexpect(clippy::implicit_return))]",
            [(1, "clippy::pub_use"), (1, "clippy::implicit_return")],
        ),
        (
            "#[expect(clippy::unwrap_used, clippy::min_ident_chars, dead_code)]\n",
            [(1, "clippy::min_ident_chars")],
        ),
        (
            "#[expect(\n    clippy /* c */ :: pub_use, // d\n)]\n",
            [(1, "clippy::pub_use")],
        ),
        (
            "#[expect(clippy::multiple_crate_versions)]\n",
            [(1, "clippy::multiple_crate_versions")],
        ),
        (
            "#[expect(clippy::blanket_clippy_restriction_lints)]\n",
            [(1, "clippy::blanket_clippy_restriction_lints")],
        ),
        (
            '#[expect(unknown_lints, reason = "x")]\n',
            [(1, "unknown_lints")],
        ),
        ("#[expect(clippy::pub_use", [(1, "clippy::pub_use")]),
    ],
    ids=[
        "outer, on a function",
        "inner, at the top of a file",
        "inner, under cfg_attr",
        "outer, two under one cfg_attr",
        "beside held lints",
        "a path with a comment in it",
        "a group's allow that is no exclusion",
        "the group's own blanket lint",
        "rustc's lint for a name it does not know",
        "an unclosed attribute",
    ],
)
def test_an_expectation_of_an_allowed_lint_is_refused(text: str, found: Found) -> None:
    """The attribute's line and the lint, and no held lint beside it."""
    assert rsup.unheld_expectations(rsup.attributes(text)) == found


# An expectation on a module or a crate, by either spelling (#3230).
@pytest.mark.parametrize(
    ("text", "line", "attribute"),
    [
        ("//! A crate.\n#![expect(x)]\nfn f() {}\n", 2, "#![expect(x)]"),
        (
            '#![expect(\n    clippy::indexing_slicing,\n    reason = "y"\n)]\n',
            1,
            '#![expect( clippy::indexing_slicing, reason = "y" )]',
        ),
        ("#![no_std]\n#![expect(dead_code)]\n", 2, "#![expect(dead_code)]"),
        ("mod m {\n    #![expect(x)]\n}\n", 2, "#![expect(x)]"),
        (
            "fn f() {}\npub(crate) mod r#fn { // {\n  #![doc(a)]\n  #![expect(x)]\n}",
            4,
            "#![expect(x)]",
        ),
        ("#![cfg_attr(test, expect(x))]\n", 1, "#![cfg_attr(test, expect(x))]"),
        ("#[expect(x)]\nmod m;\n", 1, "#[expect(x)]"),
        ("#[expect(x)] pub(crate) mod m { fn f() {} }\n", 1, "#[expect(x)]"),
        ("#[expect(x)]\npub(in crate::a) mod m;\n", 1, "#[expect(x)]"),
        ("#[expect(x)]\npub mod r#mod;\n", 1, "#[expect(x)]"),
        ("#[cfg_attr(test, expect(x))] mod m;\n", 1, "#[cfg_attr(test, expect(x))]"),
        (
            '#[expect(x)]\n#[cfg(any(a, b))]\n#[doc = include_str!("m")]\nmod m;\n',
            1,
            "#[expect(x)]",
        ),
        ("#[expect(x)]\n/// A module; {\n/* ! */ mod m;\n", 1, "#[expect(x)]"),
        (
            "macro_rules! m { ($v:vis $n:ident) => { #[expect(x)] $v mod $n; } }\n",
            1,
            "#[expect(x)]",
        ),
    ],
    ids=[
        "at a crate root, or the top of a file",
        "one rustfmt broke across lines",
        "after another inner attribute",
        "inside an inline module",
        "after an attribute and a comment in a raw-named module",
        "inner, under cfg_attr",
        "on a mod declaration",
        "on an inline mod",
        "on a mod visible in a path",
        "on a mod named mod",
        "outer, under cfg_attr",
        "attributes between it and the mod",
        "comments between it and the mod",
        "on a mod a macro writes",
    ],
)
def test_an_expectation_on_a_module_is_refused(
    text: str,
    line: int,
    attribute: str,
    capfd: pytest.CaptureFixture[str],
    plant: Callable[[dict[str, bytes]], None],
) -> None:
    """The attribute's file, line and words, whatever lint it names."""
    plant({"lib.rs": text.encode()})
    rsup.check(["lib.rs"])
    assert capfd.readouterr() == (
        "",
        f"{WIDE}  lib.rs:{line}: {attribute}\n{WIDE_REMEDY}",
    )


@pytest.mark.parametrize(
    "text",
    [
        '#[expect(x, reason = "mod m;")]\nfn f() {}\nmod m;\n',
        "#[expect(x)]\nimpl S {}\nmod m {}\n",
        "#[expect(x)]\nstruct S;\nmod m;\n",
        "enum E {\n    #[expect(x)]\n    A,\n}\nmod m;\n",
        "#[expect(x)]\nfn mod_f(r#mod: u8) {}\n",
        "#[expect(x)]\nmod_f!(mod m;);\n",
        "macro_rules! m { ($mod:ident) => { #[expect(x)] fn $mod() {} } }\n",
        "#[deny(x)]\nmod m;\n",
        "mod m { fn f()\n{\n    #![expect(x)]\n} }\n",
        "mod m;\nimpl S { #![cfg_attr(test, expect(x))] }\n",
        'const S: &str = "#![expect(x)]";\n',
        "// #![expect(x)]\n/* #[expect(x)] mod m; */\n",
    ],
    ids=[
        "on a function, a mod in its reason",
        "on an impl",
        "on a struct",
        "on a variant",
        "on a function whose names begin with mod or are it",
        "on a macro's call that holds a mod",
        "on a function a macro's variable names",
        "a level that is not expect",
        "inside a function's body",
        "inside an impl's body",
        "in a string",
        "in comments",
    ],
)
def test_what_is_no_expectation_on_a_module(
    text: str,
    capfd: pytest.CaptureFixture[str],
    plant: Callable[[dict[str, bytes]], None],
) -> None:
    """Nothing is said, though a module stands beside most of them."""
    plant({"lib.rs": text.encode()})
    rsup.check(["lib.rs"])
    assert capfd.readouterr() == ("", "")


@pytest.mark.parametrize(
    "text",
    [
        '#[expect(clippy::indexing_slicing, reason = "x")]\nfn f() {}\n',
        '#[expect(clippy::unwrap_used, reason = "not expect(clippy::pub_use)")]\n',
        "#[expect(clippy::unwrap_used /* , clippy::pub_use */)]\n",
        "// #[expect(clippy::pub_use)]\n",
        "/// #[expect(clippy::pub_use)]\nfn f() {}\n",
        "#[deny(clippy::pub_use)]\nfn f() {}\n",
        "#[expect(pub_use)]\nfn f() {}\n",
        "fn f() { expect(clippy::pub_use) }\n",
    ],
    ids=[
        "a held lint",
        "named in a reason",
        "named in a comment of the attribute's",
        "in a line comment",
        "in a doc comment",
        "a level that is not expect",
        "a rustc lint of the same name",
        "outside an attribute",
    ],
)
def test_what_is_no_expectation_of_an_allowed_lint(
    text: str,
    capfd: pytest.CaptureFixture[str],
    plant: Callable[[dict[str, bytes]], None],
) -> None:
    """Nothing is said."""
    plant({"lib.rs": text.encode()})
    rsup.check(["lib.rs"])
    assert capfd.readouterr() == ("", "")


def test_findings_name_each_file_and_the_remedy(
    capfd: pytest.CaptureFixture[str],
    plant: Callable[[dict[str, bytes]], None],
) -> None:
    """Both kinds reported together, a missing path passed over."""
    files = {
        "lib.rs": b"\n#![allow(y)]\n",
        "Cargo.toml": b'[lints.rust]\nx = "allow"\n',
        "main.rs": b"#![allow(z)]\n",
    }
    plant(files)
    rsup.check(["gone.rs", *files])
    assert capfd.readouterr() == (
        "",
        "lint:rust: suppression clippy's allow_attributes cannot see:\n"
        "  lib.rs:2: #![allow(y)]\n"
        '  Cargo.toml: [lints.rust] x = "allow"\n'
        "  main.rs:1: #![allow(z)]\n" + REMEDY,
    )


def test_an_expectation_of_an_allowed_lint_is_refused_by_name(
    capfd: pytest.CaptureFixture[str],
    plant: Callable[[dict[str, bytes]], None],
) -> None:
    """Each file, line and lint, after every other finding of theirs."""
    files = {
        "lib.rs": b"#![allow(y)]\n#![expect(clippy::pub_use)]\n",
        "item.rs": b"\n#[expect(clippy::unwrap_used, clippy::float_arithmetic)]\n",
    }
    plant(files)
    rsup.check([*files])
    assert capfd.readouterr() == (
        "",
        "lint:rust: suppression clippy's allow_attributes cannot see:\n"
        "  lib.rs:1: #![allow(y)]\n"
        + REMEDY
        + WIDE
        + "  lib.rs:2: #![expect(clippy::pub_use)]\n"
        + WIDE_REMEDY
        + UNHELD
        + "  lib.rs:2: clippy::pub_use\n"
        "  item.rs:2: clippy::float_arithmetic\n" + UNHELD_REMEDY,
    )


def test_a_group_suppression_does_not_hide_the_per_item_ones(
    capfd: pytest.CaptureFixture[str],
    plant: Callable[[dict[str, bytes]], None],
) -> None:
    """Every group suppression named on one line, then the rest (#2500)."""
    files = {
        "lib.rs": b'#![expect(clippy::pedantic, reason = "x")]\n',
        "main.rs": b"#![allow(clippy::all)]\n",
        "item.rs": b"#![allow(y)]\n",
    }
    plant(files)
    rsup.check([*files])
    assert capfd.readouterr() == (
        "",
        "lint:rust: crate-level suppression of a whole clippy group:"
        " lib.rs main.rs\n"
        + GROUP_REMEDY
        + "lint:rust: suppression clippy's allow_attributes cannot see:\n"
        "  main.rs:1: #![allow(clippy::all)]\n"
        "  item.rs:1: #![allow(y)]\n"
        + REMEDY
        + WIDE
        + '  lib.rs:1: #![expect(clippy::pedantic, reason = "x")]\n'
        + WIDE_REMEDY,
    )


def test_an_undecodable_file_does_not_hide_the_next(
    capfd: pytest.CaptureFixture[str],
    plant: Callable[[dict[str, bytes]], None],
) -> None:
    """A source that is not UTF-8 is refused by name; the next is judged."""
    files = {"bad.rs": b"\xff\n", "lib.rs": b"#![allow(y)]\n"}
    plant(files)
    rsup.check([*files])
    assert capfd.readouterr() == (
        "",
        "lint:rust: bad.rs: not UTF-8: byte 0 cannot be decoded\n"
        "lint:rust: suppression clippy's allow_attributes cannot see:\n"
        "  lib.rs:1: #![allow(y)]\n" + REMEDY,
    )


def test_a_manifest_that_is_not_toml_is_refused_in_the_readers_words(
    capfd: pytest.CaptureFixture[str],
    plant: Callable[[dict[str, bytes]], None],
) -> None:
    """The loader's own reason, after the manifest's name."""
    plant({"Cargo.toml": b"[lints\n"})
    rsup.check(["Cargo.toml"])
    out, err = capfd.readouterr()
    with pytest.raises(decoded.UndecodableError) as refused:
        decoded.load_toml(b"[lints\n")
    assert (out, err) == ("", f"lint:rust: Cargo.toml: {refused.value}\n")


def test_clean_input_prints_nothing(
    capfd: pytest.CaptureFixture[str],
    plant: Callable[[dict[str, bytes]], None],
) -> None:
    """No finding: silent."""
    plant({"lib.rs": b'#[expect(clippy::unwrap_used, reason = "z")]\nfn f() {}\n'})
    rsup.check(["lib.rs"])
    assert capfd.readouterr() == ("", "")
