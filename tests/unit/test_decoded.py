"""decoded.py's refusals and readers (#1676, #2706).

The rows: each refusal of `load_json` and `load_toml` by its message
(a duplicate key, `NaN`, `Infinity`, overflow, a lone surrogate, depth,
bytes that are not UTF-8, a syntax error), `load_text` folding a CRLF
alone beside each parser judging its own line breaks, `lines` and
`ended_lines` ending a line at a newline alone and `universal_lines` at
a carriage return too (#3566), each reader narrowing or
refusing by `where`, the XML reader, and the four file readers, whose
refusal carries the path (#3116). A refusal is
`findings.RefusedError` (#2706): its words, no subject and status 1,
and a command that lets it go is ended by the launcher as its one
finding, never a traceback. The law that it alone parses is
tests/repo/test_decoded.py's.
"""

import json
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from belt import decoded, findings, launcher

DEEP = 100_000
# Each character but a newline that `str.splitlines` ends a line at, and
# git, Go and rustc do not.
INSIDE = "\r\v\f\x1c\x1d\x1e\x85\u2028\u2029"
# A raising reader: a decoded value and where it came from.
Reader = Callable[[object, str], object]
# A reader of a file that is one document.
FileReader = Callable[[Path], object]


# Strict JSON: every input is a value or one named refusal.
def refused(source: bytes) -> str:
    """Load source and return the refusal's text.

    Returns:
        The message of the UndecodableError.

    """
    with pytest.raises(decoded.UndecodableError) as caught:
        decoded.load_json(source)
    return str(caught.value)


def test_a_document_decodes() -> None:
    """Strict JSON in, the same value out."""
    source = b'{"a": [1, 2.5, "x", true, null], "b": {}}'
    want = {"a": [1, 2.5, "x", True, None], "b": {}}
    assert want == decoded.load_json(source)


@pytest.mark.parametrize(
    ("load", "source"),
    [
        (decoded.load_json, "{}"),
        (decoded.load_toml, ""),
        (decoded.load_text, ""),
        (decoded.load_xml, "<a/>"),
    ],
)
def test_the_loaders_take_bytes_alone(
    load: Callable[[str], object], source: str
) -> None:
    """Text is refused: the loader alone turns bytes into text (#1676)."""
    with pytest.raises(AttributeError, match="decode"):
        load(source)
    assert decoded.load_json(b"{}") == {}


def test_a_duplicate_key_is_refused() -> None:
    """I-JSON's unique keys (RFC 7493), at any depth."""
    assert refused(b'{"a": 1, "a": 2}') == 'duplicate key "a"'
    assert refused(b'[{"b": 1, "b": 1}]') == 'duplicate key "b"'


@pytest.mark.parametrize("name", ["NaN", "Infinity", "-Infinity"])
def test_nan_and_the_infinities_are_refused(name: str) -> None:
    """JSON has no NaN, Infinity or -Infinity."""
    assert f"{name} is not a JSON number" == refused(f"[{name}]".encode())


def test_a_number_past_a_finite_float_is_refused() -> None:
    """1e999 would decode to inf; it is refused instead."""
    assert refused(b"[1e999]") == "1e999 does not fit a finite number"


@pytest.mark.parametrize(
    ("source", "where"),
    [
        (rb'"\udc80"', "$"),
        (rb'{"a": ["x", "b\ud800c"]}', '$["a"][1]'),
        (rb'{"a": {"\ud800": 1}}', r'$["a"]["\ud800"]'),
        (rb'["\ud800", [1]]', "$[0]"),
        (rb'{"a": "\ud800", "b": {"c": 1}}', '$["a"]'),
    ],
    ids=["document", "string", "key", "before a list", "before an object"],
)
def test_a_lone_surrogate_is_refused_where_it_is(source: bytes, where: str) -> None:
    """Half a pair is no text: the string or the key that holds it is named."""
    assert refused(source) == f"{where} holds a lone surrogate"


def test_a_surrogate_pair_is_its_character() -> None:
    """Two escapes spell one character, in a key and in a string."""
    source = rb'{"\ud83d\ude00": "\ud83d\ude00"}'
    assert decoded.load_json(source) == {"\U0001f600": "\U0001f600"}


def test_nesting_past_the_bound_is_refused() -> None:
    """MAX_DEPTH decodes and one more is refused, on every machine."""
    bound = decoded.MAX_DEPTH
    assert bound == 512
    deepest = b"[" * bound + b"]" * bound
    assert decoded.load_json(deepest) is not None
    message = f"nested deeper than {bound} levels"
    assert message == refused(b"[" * (bound + 1) + b"]" * (bound + 1))
    objects = b'{"a":' * (bound + 1) + b"1" + b"}" * (bound + 1)
    assert message == refused(objects)
    assert message == refused(b"[" * DEEP)


def test_a_bracket_inside_a_string_is_not_nesting() -> None:
    """Brackets in a string, past an escaped quote, do not count."""
    inside = "[" * (decoded.MAX_DEPTH + 1)
    assert [inside] == decoded.load_json(f'["{inside}"]'.encode())
    quoted = '"' + inside
    assert [quoted] == decoded.load_json(f'["\\{quoted}"]'.encode())


def test_a_backslash_that_ends_the_text_is_json_s_refusal() -> None:
    """A string cut after its backslash: no character left to escape."""
    message = "Unterminated string starting at: line 1 column 2 (char 1)"
    assert refused(b'["\\') == message


def test_an_unterminated_string_is_scanned_once() -> None:
    """2 MB of escaped quotes after one opening quote: one pass, json's refusal.

    The depth scan reads each character once, counted as it reads them,
    never by timing: a scan that looked for a whole string at each
    quote was quadratic on exactly this text.
    """
    text = '"' + '\\"' * 1_000_000
    assert (
        refused(text.encode())
        == "Unterminated string starting at: line 1 column 1 (char 0)"
    )
    visits: list[str] = []

    def counted() -> Iterator[str]:
        """Yield the text's characters, recording each.

        Yields:
            Each character, once.

        """
        for char in text:
            visits.append(char)
            yield char

    decoded.within_depth(counted())
    assert len(text) == len(visits)


def test_a_stack_too_small_for_the_bound_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The backstop: RecursionError under the bound is still a refusal."""

    def too_deep(*_args: object, **_kwargs: object) -> object:
        raise RecursionError

    monkeypatch.setattr("json.loads", too_deep)
    assert refused(b"[]") == "nested too deep to decode"


def test_bytes_that_are_not_utf8_are_refused() -> None:
    """Only UTF-8; json's own UTF-16 and UTF-32 detection is not used."""
    assert refused(b"[\xff]") == "not UTF-8: byte 1 cannot be decoded"
    # UTF-16 with its byte-order mark, which json.loads would accept.
    assert refused("[1]".encode("utf-16")) == "not UTF-8: byte 0 cannot be decoded"


def test_only_a_bracket_counts_toward_the_depth() -> None:
    """Any other character outside a string neither opens nor closes."""
    bound = decoded.MAX_DEPTH
    decoded.within_depth("X" * (bound + 1))
    with pytest.raises(decoded.UndecodableError) as caught:
        decoded.within_depth("X" + "[" * (bound + 1))
    assert str(caught.value) == f"nested deeper than {bound} levels"


def test_a_close_returns_exactly_one_level() -> None:
    """After a close at the bound, one open reaches it again and two pass it."""
    bound = decoded.MAX_DEPTH
    decoded.within_depth("[" * bound + "]" + "[")
    with pytest.raises(decoded.UndecodableError) as caught:
        decoded.within_depth("[" * bound + "]" + "[[")
    assert str(caught.value) == f"nested deeper than {bound} levels"


def test_load_text_decodes_utf8() -> None:
    """Text is the bytes read as UTF-8."""
    assert decoded.load_text("é\nb\n".encode()) == "é\nb\n"


def test_load_text_reads_crlf_as_a_newline() -> None:
    """A CRLF file reads as `Path.read_text()` read it (#2638)."""
    assert decoded.load_text(b"a\r\nb\r\n") == "a\nb\n"


@pytest.mark.parametrize("inside", INSIDE)
def test_load_text_keeps_every_other_character(inside: str) -> None:
    """A lone CR stays in its line, the last character included (#3566)."""
    text = f"a{inside}b\nc{inside}"
    assert decoded.load_text(text.encode()) == text


@pytest.mark.parametrize("inside", INSIDE)
def test_a_line_ends_at_a_newline_alone(inside: str) -> None:
    """Text and bytes alike: any other character is one of its line (#3566)."""
    text = f"a{inside}b\nc{inside}"
    assert decoded.lines(text) == [f"a{inside}b", f"c{inside}"]
    assert decoded.lines(text.encode()) == [
        f"a{inside}b".encode(),
        f"c{inside}".encode(),
    ]
    assert decoded.ended_lines(text) == [f"a{inside}b\n", f"c{inside}"]


@pytest.mark.parametrize(
    ("text", "lines", "ended"),
    [
        pytest.param("", [], [], id="empty"),
        pytest.param("\n", [""], ["\n"], id="one-empty-line"),
        pytest.param("a\n\nb", ["a", "", "b"], ["a\n", "\n", "b"], id="no-last-end"),
        pytest.param("a\n\n", ["a", ""], ["a\n", "\n"], id="last-line-empty"),
        pytest.param("a\r\nb\r\n", ["a", "b"], ["a\r\n", "b\r\n"], id="crlf"),
        pytest.param("a\r\r\n", ["a\r"], ["a\r\r\n"], id="one-cr-is-the-end-s"),
    ],
)
def test_the_lines_of_a_text(text: str, lines: list[str], ended: list[str]) -> None:
    """Without their ends and with them, as text and as bytes (#3566)."""
    assert (decoded.lines(text), decoded.ended_lines(text)) == (lines, ended)
    source = text.encode()
    assert decoded.lines(source) == [line.encode() for line in lines]
    assert decoded.ended_lines(source) == [line.encode() for line in ended]


@pytest.mark.parametrize("inside", INSIDE.replace("\r", ""))
def test_a_universal_newline_ends_a_line(inside: str) -> None:
    """A LF, a CRLF and a lone CR, each one end; no other character (#3566)."""
    held = f"d{inside}e".encode()
    source = b"a\nb\r\nc\r\r" + held + b"\r"
    assert decoded.universal_lines(source) == [b"a", b"b", b"c", b"", held]


def test_load_text_bytes_that_are_not_utf8_are_refused() -> None:
    """The loaders' own refusal, naming the first byte that is not UTF-8."""
    with pytest.raises(decoded.UndecodableError) as caught:
        decoded.load_text(b"ok\n\xff")
    assert str(caught.value) == "not UTF-8: byte 3 cannot be decoded"


def test_shown_text_writes_a_byte_that_is_not_utf8_as_its_escape() -> None:
    """The tool's own words kept, its lines read as a file's are."""
    said = decoded.shown_text("gh: Not Found \u2014 ".encode() + b"\xff\r\nx\ry\n")
    assert said == "gh: Not Found \u2014 \\xff\nx\ry\n"


def test_a_nul_is_written_as_markdown_reads_it() -> None:
    """U+FFFD in its place, and every other character as it is."""
    kept = "a\r\n\t\x1b\u2028<b>\ufffd\U0001f600"
    assert decoded.markdown_text(f"\0{kept}\0") == f"\ufffd{kept}\ufffd"


def test_a_syntax_error_keeps_json_s_message() -> None:
    """The decoder's own text, which says where."""
    assert refused(b"[") == "Expecting value: line 1 column 2 (char 1)"


def test_json_counts_a_crlf_document_s_own_characters() -> None:
    """CRLF reads as JSON whitespace; a refusal counts each CR (#2638)."""
    assert decoded.load_json(b'{"a":\r\n1}') == {"a": 1}
    message = "Illegal trailing comma before end of array: line 2 column 2 (char 4)"
    assert refused(b"[\r\n1,\r\n]") == message


# TOML: a table or one named refusal; TOML's nan and inf stay.
def load_toml_refused(source: bytes) -> str:
    """Load source and return the refusal's text.

    Returns:
        The message of the UndecodableError.

    """
    with pytest.raises(decoded.UndecodableError) as caught:
        decoded.load_toml(source)
    return str(caught.value)


def test_load_toml_a_document_decodes() -> None:
    """A table in, the same table out; inf is TOML's own."""
    table = decoded.load_toml(b'a = 1\n[b]\nc = "x"\nd = inf\n')
    assert {"a": 1, "b": {"c": "x", "d": float("inf")}} == table


def test_a_toml_error_keeps_tomllib_s_message() -> None:
    """The decoder's own text, which says where."""
    assert load_toml_refused(b"a =") == "Invalid value (at end of document)"


def test_toml_judges_its_own_line_breaks() -> None:
    """The TOML parser reads CRLF as LF and refuses a lone CR (#2638)."""
    assert decoded.load_toml(b'a = """x\r\ny"""\r\nb = 1\r\n') == {"a": "x\ny", "b": 1}
    message = "Expected newline or end of document after a statement"
    assert load_toml_refused(b"a = 1\rb = 2\n") == f"{message} (at line 1, column 6)"


def test_load_toml_bytes_that_are_not_utf8_are_refused() -> None:
    """TOML is UTF-8."""
    assert load_toml_refused(b'a = "\xff"') == "not UTF-8: byte 5 cannot be decoded"


def test_nesting_too_deep_is_refused() -> None:
    """A depth the decoder cannot reach is a refusal, not a crash."""
    depth = 10_000
    source = b"a = " + b"[" * depth + b"]" * depth
    assert load_toml_refused(source) == "nested too deep to decode"


# Each reader narrows a decoded value or refuses it by `where`.
def test_the_predicates() -> None:
    """is_object, is_array and is_strings, over every JSON kind."""
    values: list[object] = [{"a": 1}, {1: 1}, [1], ["a"], "a", 1, None]
    objects: list[bool] = [decoded.is_object(v) for v in values]
    arrays: list[bool] = [decoded.is_array(v) for v in values]
    strings: list[bool] = [decoded.is_strings(v) for v in values]
    no, yes = False, True
    assert [yes, no, no, no, no, no, no] == objects
    assert [no, no, yes, yes, no, no, no] == arrays
    assert [no, no, no, yes, no, no, no] == strings


def test_each_raising_reader_names_where() -> None:
    """A wrong kind is refused with `where` and the kind it is not."""
    empty: list[object] = []
    rows: list[tuple[str, Reader, object, str]] = [
        ("as_object", decoded.as_object, empty, "the doc is not an object"),
        ("as_object", decoded.as_object, {1: 1}, "the doc is not an object"),
        ("as_array", decoded.as_array, {"a": 1}, "the doc is not a list"),
        ("as_str", decoded.as_str, 1, "the doc is not a string"),
        ("as_path", decoded.as_path, 1, "the doc is not a string"),
        ("as_path", decoded.as_path, "a\0b", "the doc is not a path"),
        ("as_path", decoded.as_path, "a\ud800b", "the doc is not a path"),
        ("as_bool", decoded.as_bool, 1, "the doc is not a boolean"),
        ("as_int", decoded.as_int, "1", "the doc is not an integer"),
        ("as_int", decoded.as_int, True, "the doc is not an integer"),
        ("as_number", decoded.as_number, "1", "the doc is not a number"),
        ("as_number", decoded.as_number, True, "the doc is not a number"),
        (
            "as_number",
            decoded.as_number,
            10**400,
            "the doc does not fit a finite number",
        ),
    ]
    for _name, reader, value, message in rows:
        with pytest.raises(decoded.UndecodableError) as caught:
            reader(value, "the doc")
        assert message == str(caught.value)


def test_each_raising_reader_returns_its_kind() -> None:
    """The right kind comes back as it went in."""
    table: dict[str, object] = {"a": 1}
    items: list[object] = [1]
    assert table == decoded.as_object(table, "w")
    assert items == decoded.as_array(items, "w")
    assert decoded.as_str("a", "w") == "a"
    # A byte that is not UTF-8, as Python spells it in a file's name.
    for name in ("a/b.py", "a\udc80b"):
        assert decoded.as_path(name, "w") == Path(name)
    assert [decoded.as_bool(b, "w") for b in (True, False)] == [True, False]
    assert decoded.as_int(3, "w") == 3
    for number in (3, 0.5):
        got = decoded.as_number(number, "w")
        assert isinstance(got, float)
        assert got == pytest.approx(number, abs=0)


# XML: each element's name and attributes, and no document type (#2664).
def test_load_xml_reads_each_element_in_order() -> None:
    """Nested and sibling elements, attributes as written, text ignored."""
    source = b'<?xml version="1.0"?><s n="1"><c a="x" b="&amp;"/>text<c/></s>'
    assert decoded.load_xml(source) == [
        ("s", {"n": "1"}),
        ("c", {"a": "x", "b": "&"}),
        ("c", {}),
    ]


@pytest.mark.parametrize(
    ("source", "message"),
    [
        pytest.param(
            b"<!DOCTYPE s><s/>", "a document type declaration is refused", id="doctype"
        ),
        pytest.param(
            b'<!DOCTYPE s [<!ENTITY e "x">]><s>&e;</s>',
            "a document type declaration is refused",
            id="an-entity",
        ),
        pytest.param(
            b'<!DOCTYPE s SYSTEM "http://example.invalid/s.dtd"><s/>',
            "a document type declaration is refused",
            id="an-external-dtd",
        ),
        pytest.param(b"<s>", "no element found: line 1, column 3", id="unclosed"),
        pytest.param(b"\xff<s/>", "not UTF-8: byte 0 cannot be decoded", id="utf8"),
    ],
)
def test_load_xml_refuses_by_name(source: bytes, message: str) -> None:
    """A document type, a malformed document or bytes that are not UTF-8."""
    with pytest.raises(decoded.UndecodableError) as caught:
        decoded.load_xml(source)
    assert str(caught.value) == message


@pytest.mark.parametrize(
    ("read", "load", "source"),
    [
        pytest.param(decoded.toml_file, decoded.load_toml, b"[a", id="toml"),
        pytest.param(decoded.json_file, decoded.load_json, b'{"a": ', id="json"),
        pytest.param(decoded.text_file, decoded.load_text, b"a\xff", id="text"),
        pytest.param(decoded.xml_file, decoded.load_xml, b"<a>", id="xml"),
    ],
)
def test_a_file_that_does_not_decode_carries_its_path(
    read: FileReader, load: Callable[[bytes], object], source: bytes, tmp_path: Path
) -> None:
    """The subject is the path, the words the loader's own (#3116)."""
    path = tmp_path / "document"
    path.write_bytes(source)
    with pytest.raises(decoded.UndecodableError) as words:
        load(source)
    with pytest.raises(decoded.UndecodableError) as caught:
        read(path)
    assert (caught.value.subject, str(caught.value)) == (str(path), str(words.value))


@pytest.mark.parametrize(
    ("read", "source", "document"),
    [
        pytest.param(decoded.toml_file, b"a = 1\n", {"a": 1}, id="toml"),
        pytest.param(decoded.json_file, b'{"a": 1}', {"a": 1}, id="json"),
        pytest.param(decoded.text_file, b"a\r\nb", "a\nb", id="text"),
        pytest.param(decoded.xml_file, b'<a b="1"/>', [("a", {"b": "1"})], id="xml"),
    ],
)
def test_a_file_that_decodes_is_its_document(
    read: FileReader, source: bytes, document: object, tmp_path: Path
) -> None:
    """What the file states (#3116)."""
    path = tmp_path / "document"
    path.write_bytes(source)
    assert read(path) == document


@pytest.mark.parametrize(
    "read",
    [decoded.toml_file, decoded.json_file, decoded.text_file, decoded.xml_file],
)
def test_a_file_that_is_not_there_is_refused_by_its_own_kind(
    read: FileReader, tmp_path: Path
) -> None:
    """In the system's own words, for a caller to whom it is an answer (#3712)."""
    path = tmp_path / "document"
    with pytest.raises(decoded.AbsentError) as caught:
        read(path)
    said = f"[Errno 2] No such file or directory: '{path}'"
    assert (caught.value.subject, str(caught.value)) == (str(path), said)
    assert isinstance(caught.value.why, FileNotFoundError)


@pytest.mark.parametrize(
    "read",
    [decoded.toml_file, decoded.json_file, decoded.text_file, decoded.xml_file],
)
def test_a_file_that_cannot_be_read_is_refused(
    read: FileReader, tmp_path: Path
) -> None:
    """A directory: there, so not the absent kind (#3712)."""
    with pytest.raises(decoded.UnreadableError) as caught:
        read(tmp_path)
    said = f"[Errno 21] Is a directory: '{tmp_path}'"
    assert (caught.value.subject, str(caught.value)) == (str(tmp_path), said)
    assert not isinstance(caught.value, decoded.AbsentError)


def test_a_document_round_trips_through_the_loader() -> None:
    """What the canon writes with json.dumps, decoded.py reads back."""
    value: object = {"a": [1, 2.5, "x", None], "b": {"c": True}}
    assert value == decoded.load_json(json.dumps(value).encode())


def test_a_refusal_is_the_belt_s_one_refusal() -> None:
    """Its words, no subject and status 1, as raised (#2706)."""
    with pytest.raises(findings.RefusedError) as caught:
        decoded.load_json(b'{"a": 1, "a": 2}')
    refused = caught.value
    assert (str(refused), refused.subject, refused.status) == (
        'duplicate key "a"',
        "",
        1,
    )


def test_a_refusal_a_command_lets_go_is_its_one_finding(
    as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """The launcher ends it as one finding, never a traceback (#2706)."""
    as_task("lint:x")
    status = launcher.ended(
        lambda: len(decoded.as_array(decoded.load_json(b"[NaN]"), "x"))
    )
    assert (status, capfd.readouterr()) == (
        1,
        ("", "lint:x: NaN is not a JSON number\n"),
    )


def test_a_refusal_is_a_value_error_still() -> None:
    """A catcher that names ValueError catches it, as before (#2706)."""
    with pytest.raises(ValueError, match=r"^not UTF-8: byte 0 cannot be decoded$"):
        decoded.load_text(b"\xff")
