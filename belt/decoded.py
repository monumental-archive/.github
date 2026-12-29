"""The one place the canon's Python parses a document (#1676).

Every input is a typed value or one named refusal, `UndecodableError`,
a kind of `findings.RefusedError`.
JSON is read strictly (RFC 8259, with I-JSON's unique keys, RFC 7493):
bytes that are not UTF-8, a syntax error, a duplicate key, `NaN` or
`Infinity`, a number that does not fit a finite float, a string or a
key that holds a lone surrogate, and nesting deeper than MAX_DEPTH are
each refused. The depth is this module's own bound, counted before
decoding: the interpreter's stack is not the same on every machine
(100,000 open brackets overflow it on macOS and not on the runner), and
a document must read the same everywhere. TOML
refuses the same bytes, its own errors and nesting too deep for its
pure-Python reader, whose limit is the same everywhere; its `nan` and
`inf` are TOML and stay. Plain text is the bytes decoded as UTF-8, the
same bytes refused, a CRLF read as LF and every other character kept.
Every file the belt reads as text is read through `text_file`, so a
file that is not UTF-8 is refused in one wording wherever it is met,
and a CRLF file reads as an LF one (#2638). A failed tool's words,
which the belt repeats and reads nothing from, are `shown_text`'s,
which refuses nothing (#3685), and what it gives GitHub to show goes
through `markdown_text` (#3721).

A line ends at a newline and at nothing else, as git, Go and rustc
count it (#3566): a form feed, a U+2028 or a carriage return that
stands alone is a character of its line. `lines` splits text so, and
`ended_lines` the same with each line's end kept: a line the belt
numbers is git's, and a record of a tool's output is never cut in two.
Text read beside a tool that ends a line at a lone carriage return too
is split by that rule, `universal_lines`.

JSON and TOML are parsed from the decoded bytes with their line breaks
untouched: each parser judges its own, so the lone CR TOML refuses
stays refused, and a refusal's position counts the document's own
characters.

Each loader has a reader that takes a path, `json_file`, `toml_file`,
`text_file` and `xml_file`, whose refusal carries the file as its
subject (#3116). A file that cannot be read is a refusal too, in the
system's words, and one that is not there a kind of its own (#3712). The
loaders take bytes, for what is not a file the caller reads: a tool's
output, a request's answer, a member of an archive.

XML is read for its elements alone (#2664): each element's name and
attributes, in document order, which is all a test runner's JUnit
report carries that the belt reads. A document type declaration is
refused, and with it every entity a document could declare, so no
entity expands and none is fetched: the attacks a DTD carries cannot be
written in a document this reads.

A decoded value is `object`, never `Any`: a caller narrows it with the
readers here (`is_object`, `as_object`, ...) into its own dataclass, so
a wrong shape is refused where it is read, by name. A string that names
a file is read with `as_path`, which refuses one no path can hold.
There is no reader for a helper's own record: each helper decodes its
shape itself.

Stdlib and the refusal (`belt/findings.py`) only; a module of the belt
package, imported as `from belt import decoded` (#2177).
"""

import contextlib
import io
import json
import math
import os
import re
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, TypeIs
from xml.parsers import expat

from belt import findings

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

# The deepest JSON nesting load_json reads. The deepest document the
# canon reads today, a CycloneDX SBOM's nested components, is under 40.
MAX_DEPTH = 512
# Half of a pair, which a JSON escape can spell alone and UTF-8 cannot carry.
SURROGATE = re.compile(r"[\ud800-\udfff]")


class UndecodableError(findings.RefusedError, ValueError):
    """A document refused: the words say what was wrong.

    The subject is the file where one was read (`json_file` and its
    siblings), and empty where the bytes were handed in (#3116). A
    refusal (#2706): a command that lets it go is ended by the
    launcher with its words as one finding, never a traceback. It is a
    `ValueError` too, as it was first: a catcher that names
    `ValueError` catches it still.
    """


class UnreadableError(UndecodableError):
    """A file that cannot be read, in the system's own words (#3712).

    `why` is the system's error, for a caller that says it in part.
    """

    def __init__(self, path: Path, why: OSError) -> None:
        """Refuse the file for the system's reason."""
        super().__init__(str(why), subject=str(path))
        self.why = why


class AbsentError(UnreadableError):
    """A file that is not there, for a caller to whom that is an answer."""


def _utf8(source: bytes) -> str:
    """Decode bytes as UTF-8, or refuse them.

    Returns:
        The decoded string, every character as it was.

    Raises:
        UndecodableError: the bytes are not UTF-8.

    """
    try:
        return source.decode()
    except UnicodeDecodeError as exc:
        raise UndecodableError(
            f"not UTF-8: byte {exc.start} cannot be decoded"
        ) from None


def load_text(source: bytes) -> str:
    """Decode bytes as UTF-8 text, or refuse them.

    A CRLF reads as LF, and nothing else is folded: a carriage return
    that stands alone stays in its line, as git and the compilers leave
    it (#3566). Bytes that are not UTF-8 are refused with the parsers'
    own `UndecodableError`, raised by `_utf8`.

    Returns:
        The text.

    """
    return _utf8(source).replace("\r\n", "\n")


def ended_lines[T: (str, bytes)](text: T) -> list[T]:
    """Split text at its newlines alone, each line keeping its end.

    Returns:
        The lines, which joined are the text; none for an empty text.

    """
    if isinstance(text, str):
        return io.StringIO(text).readlines()
    return io.BytesIO(text).readlines()


def lines[T: (str, bytes)](text: T) -> list[T]:
    """Split text at its newlines alone (#3566).

    A carriage return directly before a newline is part of that line's
    end; one that stands alone is a character of its line.

    Returns:
        The lines without their ends, no empty one after a final
        newline; none for an empty text.

    """
    if isinstance(text, str):
        return [
            line.removesuffix("\n") for line in ended_lines(text.replace("\r\n", "\n"))
        ]
    return [
        line.removesuffix(b"\n") for line in ended_lines(text.replace(b"\r\n", b"\n"))
    ]


def universal_lines(source: bytes) -> list[bytes]:
    """Split bytes at universal newlines: a LF, a CRLF or a lone CR (#3566).

    For bytes another tool reads by that rule, where the belt has to
    agree with it on what a line is.

    Returns:
        The lines without their ends, as `lines` gives them.

    """
    return lines(source.replace(b"\r\n", b"\n").replace(b"\r", b"\n"))


def shown_text(source: bytes) -> str:
    """Decode a tool's words that are only shown, such as why it failed.

    Nothing is refused, so the tool's own words are never lost to their
    encoding: a byte that is not UTF-8 is its backslash escape, as a
    finding is written (belt/findings.py, #1984). What the belt reads an
    answer from goes through `load_text`.

    Returns:
        The text, its lines read as `load_text` reads them.

    """
    return source.decode(errors="backslashreplace").replace("\r\n", "\n")


def markdown_text(text: str) -> str:
    """Write a text the belt gives GitHub to show, a body or a title.

    A NUL is U+FFFD, as GitHub's own format has every reader take it (GitHub
    Flavored Markdown 0.29, section 2.3), and an argument cannot hold one.

    Returns:
        The text, every other character as it is.

    """
    return text.replace("\0", "\ufffd")


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Build one JSON object, refusing a key it holds twice.

    Returns:
        The object.

    Raises:
        UndecodableError: a key appears twice.

    """
    out: dict[str, object] = {}
    for key, value in pairs:
        if key in out:
            raise UndecodableError(f"duplicate key {json.dumps(key)}")
        out[key] = value
    return out


def _constant(name: str) -> float:
    """Refuse `NaN`, `Infinity` and `-Infinity`, which JSON does not have.

    Raises:
        UndecodableError: always.

    """
    raise UndecodableError(f"{name} is not a JSON number")


def _finite(text: str) -> float:
    """Read a JSON number with a fraction or exponent, refusing overflow.

    Returns:
        The finite float.

    Raises:
        UndecodableError: the number does not fit a finite float.

    """
    value = float(text)
    if not math.isfinite(value):
        raise UndecodableError(f"{text} does not fit a finite number")
    return value


def _carried(document: object) -> None:
    """Refuse a string or a key that holds a lone surrogate.

    JSON can spell one as an escape (RFC 8259, section 8.2), and nothing
    can print it, write it or pass it to a program.

    Raises:
        UndecodableError: a string or a key holds one, named by the steps
            to it from the document, `$`.

    """
    rest: list[tuple[tuple[str | int, ...], object]] = [((), document)]
    while rest:
        steps, value = rest.pop()
        if isinstance(value, str) and SURROGATE.search(value):
            where = "".join(f"[{json.dumps(step)}]" for step in steps)
            raise UndecodableError(f"${where} holds a lone surrogate")
        if is_object(value):
            rest += [
                ((*steps, key), held)
                for key, inner in value.items()
                for held in (key, inner)
            ]
        elif is_array(value):
            rest += [((*steps, at), inner) for at, inner in enumerate(value)]


def within_depth(chars: Iterable[str]) -> None:
    """Refuse JSON nested deeper than MAX_DEPTH, counted outside strings.

    It reads the text's characters in order, once; any iterable of them
    will do, which is how a row counts that it read each once.

    One pass over the characters: a string is read to its closing quote
    from where it opened, a backslash taking the character after it, so
    it is linear in the text whatever the text holds: a scan that looked
    for a whole string at each quote started over at every quote of an
    unterminated one.

    Raises:
        UndecodableError: an array or object opens past the bound.

    """
    depth = 0
    rest = iter(chars)
    for char in rest:
        if char == '"':
            for inside in rest:
                if inside == "\\":
                    next(rest, None)
                elif inside == '"':
                    break
        elif char in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                raise UndecodableError(f"nested deeper than {MAX_DEPTH} levels")
        elif char in "]}":
            depth -= 1


def load_json(source: bytes) -> object:
    """Decode one strict JSON document.

    Returns:
        The value, to be narrowed by the caller.

    Raises:
        UndecodableError: the document is refused; the text says why.

    """
    text = _utf8(source)
    within_depth(text)
    try:
        value: object = json.loads(
            text,
            object_pairs_hook=_unique,
            parse_constant=_constant,
            parse_float=_finite,
        )
    except UndecodableError:
        raise
    except RecursionError:
        # The backstop: a stack smaller than MAX_DEPTH needs.
        raise UndecodableError("nested too deep to decode") from None
    except ValueError as exc:
        # A syntax error (json's own message, kept as it is) or an
        # integer past the interpreter's digit limit.
        raise UndecodableError(str(exc)) from None
    _carried(value)
    return value


def load_toml(source: bytes) -> dict[str, object]:
    """Decode one TOML document.

    Returns:
        The top-level table.

    Raises:
        UndecodableError: the document is refused; the text says why.

    """
    text = _utf8(source)
    try:
        table: object = tomllib.loads(text)
    except RecursionError:
        raise UndecodableError("nested too deep to decode") from None
    except ValueError as exc:
        raise UndecodableError(str(exc)) from None
    return as_object(
        table,
        "the document",  # pragma: no mutate -- tomllib's top level is always a table
    )


def _file[T](path: Path, load: Callable[[bytes], T]) -> T:
    """Decode a file's bytes with `load`, a refusal carrying the file.

    Returns:
        What `load` returns.

    Raises:
        AbsentError: there is no such file.
        UnreadableError: it cannot be read for another reason.
        UndecodableError: `load` refused the bytes, in its words; the
            subject is the path.

    """
    try:
        source = path.read_bytes()
    except FileNotFoundError as err:
        raise AbsentError(path, err) from err
    except OSError as err:
        raise UnreadableError(path, err) from err
    try:
        return load(source)
    except UndecodableError as err:
        raise UndecodableError(str(err), subject=str(path)) from None


def json_file(path: Path) -> object:
    """Read a file that is one strict JSON document (#3116).

    A file that cannot be read is `_file`'s refusal, which names it. Where
    a file that is not there is an answer, the caller catches `AbsentError`.

    Returns:
        The value, to be narrowed by the caller.

    """
    return _file(path, load_json)


def toml_file(path: Path) -> dict[str, object]:
    """Read a file that is one TOML document, as `json_file` reads JSON.

    Returns:
        The top-level table.

    """
    return _file(path, load_toml)


def text_file(path: Path) -> str:
    """Read a file that is UTF-8 text, as `json_file` reads JSON.

    Returns:
        The text, its line breaks as `load_text` reads them.

    """
    return _file(path, load_text)


type Element = tuple[str, dict[str, str]]


def _no_doctype(*_: object) -> None:
    """Refuse a document type declaration, and the entities it could declare.

    Raises:
        UndecodableError: always.

    """
    raise UndecodableError("a document type declaration is refused")


def load_xml(source: bytes) -> list[Element]:
    """Decode one XML document into its elements.

    Returns:
        Each element's name and attributes, in document order.

    Raises:
        UndecodableError: the bytes are not UTF-8, the document is not
            well-formed, or it declares a document type.

    """
    _utf8(source)
    elements: list[Element] = []
    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = _no_doctype
    parser.StartElementHandler = lambda name, attributes: elements.append((
        name,
        attributes,
    ))
    try:
        parser.ParseFile(io.BytesIO(source))
    except expat.ExpatError as exc:
        raise UndecodableError(str(exc)) from None
    return elements


def xml_file(path: Path) -> list[Element]:
    """Read a file that is one XML document, as `json_file` reads JSON.

    Returns:
        Each element's name and attributes, in document order.

    """
    return _file(path, load_xml)


def is_object(value: object) -> TypeIs[dict[str, object]]:
    """Say whether a decoded value is an object keyed by strings.

    Returns:
        True for a dict whose every key is a str.

    """
    return isinstance(value, dict) and all(isinstance(k, str) for k in value)


def is_array(value: object) -> TypeIs[list[object]]:
    """Say whether a decoded value is an array.

    Returns:
        True for a list.

    """
    return isinstance(value, list)


def is_strings(value: object) -> TypeIs[list[str]]:
    """Say whether a decoded value is an array of strings.

    Returns:
        True for a list whose every item is a str.

    """
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def as_object(value: object, where: str) -> dict[str, object]:
    """Narrow a decoded value to an object keyed by strings.

    Returns:
        The object.

    Raises:
        UndecodableError: it is not one, naming `where`.

    """
    if not is_object(value):
        raise UndecodableError(f"{where} is not an object")
    return value


def as_array(value: object, where: str) -> list[object]:
    """Narrow a decoded value to an array.

    Returns:
        The array.

    Raises:
        UndecodableError: it is not one, naming `where`.

    """
    if not is_array(value):
        raise UndecodableError(f"{where} is not a list")
    return value


def as_str(value: object, where: str) -> str:
    """Narrow a decoded value to a string.

    Returns:
        The string.

    Raises:
        UndecodableError: it is not one, naming `where`.

    """
    if not isinstance(value, str):
        raise UndecodableError(f"{where} is not a string")
    return value


def as_path(value: object, where: str) -> Path:
    """Narrow a decoded value to the path it names.

    Returns:
        The path, as it was written.

    Raises:
        UndecodableError: it is not a string, or no path can hold it, for
            a NUL or a character the file system's encoding cannot carry,
            naming `where`.

    """
    named = as_str(value, where)
    with contextlib.suppress(UnicodeEncodeError):
        if b"\0" not in os.fsencode(named):
            return Path(named)
    raise UndecodableError(f"{where} is not a path")


def as_bool(value: object, where: str) -> bool:
    """Narrow a decoded value to a boolean.

    Returns:
        The boolean.

    Raises:
        UndecodableError: it is not one, naming `where`.

    """
    if not isinstance(value, bool):
        raise UndecodableError(f"{where} is not a boolean")
    return value


def as_int(value: object, where: str) -> int:
    """Narrow a decoded value to an integer; a bool is not one.

    Returns:
        The integer.

    Raises:
        UndecodableError: it is not one, naming `where`.

    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise UndecodableError(f"{where} is not an integer")
    return value


def as_number(value: object, where: str) -> float:
    """Narrow a decoded value to a number; a bool is not one.

    Returns:
        The number, as a float.

    Raises:
        UndecodableError: it is not one, or is an integer no finite float
            holds, naming `where`.

    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise UndecodableError(f"{where} is not a number")
    try:
        return float(value)
    except OverflowError:
        raise UndecodableError(f"{where} does not fit a finite number") from None
