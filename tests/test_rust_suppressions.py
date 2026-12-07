"""Tests for rust_suppressions.py, one row per lexer and manifest branch (#1857).

`test_rust_lint.py` runs the task over planted trees; these rows hold
the helper's own branches: where text that reads `#![allow(` is not an
attribute (a comment, a doc comment, a string, a raw string, a char),
where an attribute's own literal holds `allow(`, and each manifest
shape that is or is not a lint table.
"""

import io
import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded
from belt import rust_suppressions as rsup
from belt.testing.typed_pytest import fixture

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:rust"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


Found = list[tuple[int, str]]
NOTHING: Found = []
NO_KEYS: list[str] = []


def allows(text: str) -> Found:
    """Run the source scan.

    Returns:
        What `inner_allows` found.

    """
    return rsup.inner_allows(text)


# Only a real inner attribute that allows is found.
def test_plain_and_cfg_attr_allows_are_found() -> None:
    """Both shapes, with their lines, in source order."""
    text = "#![allow(dead_code)]\nfn f() {}\n#![cfg_attr(test, allow(x))]\n"
    want: Found = [
        (1, "#![allow(dead_code)]"),
        (3, "#![cfg_attr(test, allow(x))]"),
    ]
    assert want == allows(text)


def test_spacing_inside_the_opener_is_still_an_attribute() -> None:
    """`# ! [allow (x)]` is the same attribute to rustc."""
    want: Found = [(1, "# ! [allow (x)]")]
    assert want == allows("# ! [allow (x)]\n")


def test_an_inner_attribute_in_a_module_body_is_found() -> None:
    """Inner attributes open any module or fn body, not only a file."""
    text = "mod m {\n    #![allow(unused)]\n}\n"
    want: Found = [(2, "#![allow(unused)]")]
    assert want == allows(text)


def test_expect_and_outer_allow_are_not_this_checks() -> None:
    """An inner expect is legal; an outer allow is clippy's to refuse."""
    text = (
        '#![expect(clippy::unwrap_used, reason = "x")]\n'
        "#![cfg_attr(test, expect(dead_code))]\n"
        "#[allow(dead_code)]\nfn f() {}\n"
        "#![deny(clippy::allow_attributes)]\n"
    )
    assert allows(text) == NOTHING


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
    want: Found = [(decoy.count("\n") + 1, "#![allow(z)]")]
    assert want == allows(f"{decoy}#![allow(z)]")


def test_brackets_inside_an_attribute_are_its_own() -> None:
    """The attribute ends at the `]` that closes its own `[`."""
    text = "#![cfg_attr(any(), allow(x), x = [[1], [2]])]\nfn f() {}\n"
    want: Found = [(1, "#![cfg_attr(any(), allow(x), x = [[1], [2]])]")]
    assert want == allows(text)


def test_an_inner_opener_inside_an_attribute_opens_its_own_bracket() -> None:
    """`#![` in an attribute's tokens is a `[` of the attribute's own.

    Its `]` does not close the attribute, and the `allow(` after it is
    the attribute's.
    """
    text = "#![attr(#![x], allow(y))]\n"
    want: Found = [(1, "#![attr(#![x], allow(y))]")]
    assert want == allows(text)


def test_allow_inside_an_attributes_own_literal_is_not_an_allow() -> None:
    """`allow(` in a reason or a doc string is not the attribute's."""
    text = (
        '#![expect(dead_code, reason = "we never allow(x) here")]\n'
        '#![doc = "allow(x)"]\n'
        '#![doc = r#"allow(]x"#]\n'
        "#![expect(dead_code /* allow(x) */)]\n"
    )
    assert allows(text) == NOTHING


def test_a_raw_identifier_is_not_a_raw_string() -> None:
    """`r#allow` is a name; the attribute after it is still read."""
    text = "fn r#allow() {}\n#![allow(x)]\n"
    want: Found = [(2, "#![allow(x)]")]
    assert want == allows(text)


def test_a_word_is_read_whole() -> None:
    """A raw string cannot open inside a word, as rustc reads it.

    Before edition 2021 `xr"…"` is the name `xr` and a plain string,
    whose escaped quote does not end it; read from the `r`, it would be
    a raw string that ends there, and `allow(x)` after it code.
    """
    text = '#![attr(xr"\\"allow(x)")]\n#![allow(z)]\n'
    want: Found = [(2, "#![allow(z)]")]
    assert want == allows(text)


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
    want: Found = [(1, attribute)]
    assert want == allows(text)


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
    want: Found = [(1, "#![allow(x")]
    assert (want if text.startswith("#!") else NOTHING) == allows(text)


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
    assert rsup.manifest_allows(decoded.load_toml(text.encode())) == NO_KEYS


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


# The command: paths on stdin, findings and remedy on stderr.
@fixture
def listed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Callable[[dict[str, bytes], str], int]:
    """Plant files in the row's tree and run the command on a listing.

    Returns:
        A function that plants `files`, names `names` on stdin, and
        runs `main`, giving its status.

    """

    def run(files: dict[str, bytes], names: str) -> int:
        for name, raw in files.items():
            (tmp_path / name).write_bytes(raw)
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(sys, "stdin", io.StringIO(names))
        return rsup.main([])

    return run


REMEDY = (
    "lint:rust: a suppression clippy cannot see is not the org's exception"
    " mechanism\n"
    "  suppress one lint at the narrowest scope instead, with a reason:\n"
    '    #[expect(the_lint, reason = "why this code is right as written")]\n'
    '    #![expect(the_lint, reason = "…")] where a whole module needs it\n'
    "  an expect fails once it stops being needed; an allow rots silently\n"
)
GROUP_REMEDY = (
    "  a group allow silences every level this task sets and the gate still"
    " goes green\n"
    "  suppress one lint at the narrowest scope instead, with a reason:\n"
    '    #[expect(clippy::the_lint, reason = "why this code is right as'
    ' written")]\n'
    "  an expect fails once it stops being needed; an allow rots silently\n"
)


def test_findings_name_each_file_and_the_remedy(
    capfd: pytest.CaptureFixture[str],
    listed: Callable[[dict[str, bytes], str], int],
) -> None:
    """Both kinds reported together, a missing path passed over; exit 1."""
    files = {
        "Cargo.toml": b'[lints.rust]\nx = "allow"\n',
        "lib.rs": b"\n#![allow(y)]\n",
    }
    status = listed(files, "Cargo.toml\0\0lib.rs\0gone.rs\0")
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        "lint:rust: suppression clippy's allow_attributes cannot see:\n"
        '  Cargo.toml: [lints.rust] x = "allow"\n'
        "  lib.rs:2: #![allow(y)]\n" + REMEDY,
    )


def test_a_group_suppression_does_not_hide_the_per_item_ones(
    capfd: pytest.CaptureFixture[str],
    listed: Callable[[dict[str, bytes], str], int],
) -> None:
    """Every group suppression named on one line, then the rest (#2500)."""
    files = {
        "lib.rs": b'#![expect(clippy::pedantic, reason = "x")]\n',
        "main.rs": b"#![allow(clippy::all)]\n",
        "item.rs": b"#![allow(y)]\n",
    }
    status = listed(files, "lib.rs\0main.rs\0item.rs\0")
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        "lint:rust: crate-level suppression of a whole clippy group:"
        " lib.rs main.rs\n"
        + GROUP_REMEDY
        + "lint:rust: suppression clippy's allow_attributes cannot see:\n"
        "  main.rs:1: #![allow(clippy::all)]\n"
        "  item.rs:1: #![allow(y)]\n" + REMEDY,
    )


def test_an_undecodable_file_does_not_hide_the_next(
    capfd: pytest.CaptureFixture[str],
    listed: Callable[[dict[str, bytes], str], int],
) -> None:
    """A source that is not UTF-8 is refused by name; the next is judged."""
    status = listed(
        {"bad.rs": b"\xff\n", "lib.rs": b"#![allow(y)]\n"}, "bad.rs\0lib.rs\0"
    )
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        "lint:rust: bad.rs: not UTF-8: byte 0 cannot be decoded\n"
        "lint:rust: suppression clippy's allow_attributes cannot see:\n"
        "  lib.rs:1: #![allow(y)]\n" + REMEDY,
    )


def test_a_manifest_that_is_not_toml_is_refused_in_the_readers_words(
    capfd: pytest.CaptureFixture[str],
    listed: Callable[[dict[str, bytes], str], int],
) -> None:
    """The loader's own reason, after the manifest's name."""
    status = listed({"Cargo.toml": b"[lints\n"}, "Cargo.toml\0")
    out, err = capfd.readouterr()
    with pytest.raises(decoded.UndecodableError) as refused:
        decoded.load_toml(b"[lints\n")
    assert (status, out, err) == (1, "", f"lint:rust: Cargo.toml: {refused.value}\n")


def test_clean_input_prints_nothing(
    capfd: pytest.CaptureFixture[str],
    listed: Callable[[dict[str, bytes], str], int],
) -> None:
    """No finding: exit 0, silent."""
    status = listed({"lib.rs": b'#![expect(y, reason = "z")]\n'}, "lib.rs\0")
    assert (status, *capfd.readouterr()) == (0, "", "")


def test_the_help_says_what_the_command_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help, from the argv it is handed: the usage, then the one line."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        rsup.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt rust-suppressions [-h]",
        "",
        "Check every path on stdin and report what clippy cannot see",
    ]
