"""The one generator of workflow documents, and what each says (#3567, #3654).

`workflows()` draws a workflow or an action, writes it as YAML in a drawn
form, and keeps what the file then says: the document, and every record
`belt/workflow_yaml.py` reads from it. A property of a law on workflows
draws from here and writes no YAML of its own:

    from tests.support import prop_workflows as drawn

    @given(drawn.workflows())
    def test_a_law(workflow: drawn.Workflow) -> None:
        with workflow.planted() as path:
            ...

- `documents` is any strategy of a workflow's mapping: DOCUMENT, or one a
  law builds from the parts here (`steps`, `called`, PERMISSIONS, EVENTS,
  RUNS_ON) with the references, inputs and jobs it judges.
- `comments` is any strategy of a comment's text: a law's own markers.
  Each is placed where a comment can stand: above a key or an item, at
  any indent, and at the end of a line.
- `lost()` asks yq which comments of the file it loses, as it does at
  times where a blank line or an anchor is near one. `remarks` refuses
  such a file by name (#3453), and gives every comment of any other: a
  law that reads comments holds itself to the one or to the other.

What is drawn of the form: block and flow style, each of the five scalar
styles, every block header, a scalar broken over lines or put under its
key, a quoted key, the indent of every level, a list at its key's own
indent, an item under its dash, an anchor and its aliases, blank lines, a
CRLF file, a byte order mark, a `---`, and the last line break left out. A
file holds no lone carriage return, U+0085, U+2028 or U+2029, which end a
line for yq and not for git: a workflow that holds one is refused (#3566).
A string with one has it as an escape.

What it promises, held by this file's properties: yq reads the file as the
document drawn, and Hypothesis prints a drawn file as its bytes, so that a
failing case shows the file and nothing worked out from it (#3795). That
every other record is what the parser gives is held by
prop_workflow_yaml.py's, reader by reader.

Hypothesis is imported by `prop_*.py` files alone (`belt/python_properties.py`),
so what two of them share lives in one.
"""

import codecs
import json
import re
import subprocess
import tempfile
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cached_property
from itertools import starmap
from pathlib import Path
from typing import TYPE_CHECKING, Literal, override

from hypothesis import given
from hypothesis import strategies as st
from hypothesis.vendor.pretty import pretty

from belt import decoded, pinned, workflow_yaml

if TYPE_CHECKING:
    from collections.abc import Generator

type At = tuple[str, ...]
type Place = tuple[int, int]

# A step, and a job or a step, by the path of its mapping.
STEP = re.compile(r"(?:jobs/[^/]+|runs)/steps/\d+")
HOLDER = re.compile(rf"jobs/[^/]+|{STEP.pattern}")

# A string YAML reads as itself unquoted, in block and in flow style: no
# indicator opens it, no `: ` and no ` #` is in it, no blank ends it.
PLAIN = re.compile(
    r"(?:[A-Za-z_/$]|\.(?=/))(?:[\w./$@=+-]|[:#](?=[\w./$@])|\ (?=[\w./$@=+]))*"
)
# The words YAML reads as something else, and those 1.1 did.
RESOLVED = {"true", "false", "null", "yes", "no", "on", "off", "y", "n"}


def unresolved(name: str) -> bool:
    """Tell whether YAML reads a plain name as a string.

    Returns:
        True when it does.

    """
    return name.lower() not in RESOLVED


NAME = (
    st
    .from_regex(r"[A-Za-z][A-Za-z0-9 ]{0,12}", fullmatch=True)
    .map(str.strip)
    .filter(unresolved)
)


@dataclass(frozen=True)
class Written:
    """One scalar as the file holds it.

    `line` is its own (a block's header, past an anchor), `text` what it
    holds, `style` yq's name for its form, and `source` a block's lines as the
    file has them.
    """

    line: int
    style: str
    text: str
    source: str


# Every comment yq reads of a file, on whichever side of a node.
COMMENTS = """[... | (headComment, lineComment, footComment) | select(. != "")]"""


def words(comment: str) -> str:
    """Take off what yq may or may not leave of a comment's opening.

    Returns:
        What the comment says.

    """
    return comment.lstrip("# \t").rstrip()


def unread(source: bytes, remarks: list[workflow_yaml.Remark]) -> list[str]:
    """Ask yq which of a file's comments it does not read.

    yq is given the text the belt gives it, a CRLF read as a line feed:
    a CR it is left would be the end of what a comment says. A byte order
    mark is taken off: behind one yq loses a comment it reads without.

    Returns:
        What each says, in file order; a `#` alone says nothing.

    """
    text = source.removeprefix(codecs.BOM_UTF8).replace(b"\r\n", b"\n")
    asked = [pinned.tool("yq"), "-o=json", "-I=0", COMMENTS, "-"]
    answer = decoded.load_json(subprocess.check_output(asked, input=text))
    read = [
        words(line)
        for comment in decoded.as_array(answer, "comments")
        for line in decoded.as_str(comment, "comment").split("\n")
    ]
    held = Counter(words(remark.text) for remark in remarks)
    held -= Counter(read)
    return [one for one in held.elements() if one]


@dataclass(frozen=True)
class Workflow:
    """One drawn file, and what it says.

    `source` is its bytes, and `reading` the page it was written from. All
    else is worked out from the page, by none of the belt's readers, which
    it is held against. `document`, `runs`, `remarks`, `nodes`, `uses` and
    `scalars` are what the reader of that name in `belt/workflow_yaml.py`
    gives for the file. None is a field: Hypothesis prints each field of a
    dataclass, and a failing case is read by its file (#3795).
    """

    source: bytes
    reading: Reading

    @cached_property
    def lines(self) -> list[str]:
        """Give the file by its lines.

        Returns:
            Each, without its line break.

        """
        return self.reading.lines

    @cached_property
    def document(self) -> dict[str, object]:
        """Give the document drawn.

        Returns:
            Its mapping.

        """
        return self.reading.document

    @cached_property
    def ran(self) -> list[tuple[workflow_yaml.Run, str, int]]:
        """Read each script the steps run.

        Returns:
            What `Reading.runs` gives, worked out once for the three below.

        """
        return self.reading.runs()

    @cached_property
    def runs(self) -> list[workflow_yaml.Run]:
        """Give each script the steps run.

        Returns:
            One Run each, in file order.

        """
        return [run for run, _, _ in self.ran]

    @cached_property
    def sources(self) -> list[str]:
        """Give the lines of each of `runs`, for the line ceiling.

        Returns:
            Them, as the file holds them.

        """
        return [source for _, source, _ in self.ran]

    @cached_property
    def origins(self) -> list[int]:
        """Give the line the script of each of `runs` is written on.

        Returns:
            A value's own, and for an alias that of the value it names.

        """
        return [origin for _, _, origin in self.ran]

    @cached_property
    def remarks(self) -> list[workflow_yaml.Remark]:
        """Give each comment.

        Returns:
            One Remark each, in file order.

        """
        return self.reading.remarks()

    @cached_property
    def nodes(self) -> list[workflow_yaml.Node]:
        """Give each key and value.

        Returns:
            One Node each, in file order.

        """
        return self.reading.nodes()

    @cached_property
    def uses(self) -> list[workflow_yaml.Uses]:
        """Give the `uses` of each job and step.

        Returns:
            One Uses each, in the document's order.

        """
        return self.reading.uses()

    @cached_property
    def scalars(self) -> list[workflow_yaml.Scalar]:
        """Give each scalar, a key among them, and no alias.

        Returns:
            One Scalar each, in file order.

        """
        return self.reading.scalars()

    @contextmanager
    def planted(self) -> Generator[Path]:
        """Hold the file on disk.

        Yields:
            Its path.

        """
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "w.yml"
            path.write_bytes(self.source)
            yield path

    def lost(self) -> list[str]:
        """Ask yq which of the file's comments it does not read.

        Returns:
            What each says, as `unread` gives it.

        """
        return unread(self.source, self.remarks)


# A tree of drawn files, each by its path.
type Tree = dict[str, Workflow]


def printable(char: str) -> bool:
    """Say whether YAML takes a character as it is.

    Returns:
        True when it does; a line break is not one here.

    """
    return char == "\t" or (char.isprintable() and char != "\ufeff")


def escaped(char: str) -> str:
    """Write one character of a double-quoted scalar.

    Returns:
        The character, or its escape.

    """
    if char in '"\\':
        return f"\\{char}"
    if printable(char):
        return char
    return "\\n" if char == "\n" else f"\\U{ord(char):08x}"


def raw(text: str) -> bool:
    """Say whether a string can stand between quotes with no escape.

    Returns:
        True when it can.

    """
    return all(map(printable, text))


def solid(around: str) -> bool:
    """Say whether both neighbours of a character are neither blank nor break.

    Returns:
        True when both are.

    """
    return all(printable(char) and char not in " \t" for char in around[::2])


def key_of(value: object) -> str:
    """Put a value in the form two are compared in, `1`, `1.0` and `true` apart.

    Returns:
        The value as JSON.

    """
    return json.dumps(value)


def recurring(document: object) -> frozenset[str]:
    """Find the values a document holds more than once.

    Returns:
        Each, as `key_of` gives it.

    """
    counted: Counter[str] = Counter()
    left = [document]
    while left:
        value = left.pop()
        counted[key_of(value)] += 1
        if isinstance(value, dict):
            left += value.values()
        elif isinstance(value, list):
            left += value
    return frozenset(one for one, count in counted.items() if count > 1)


def anchor(at: At) -> str:
    """Name the anchor of a value.

    Returns:
        A name no other path has.

    """
    return "a" + "/".join(at).encode().hex()


def pieces_of(value: str, style: str) -> list[str]:
    """Spell each character of a string in a style.

    Returns:
        The characters, each as the file holds it.

    """
    if style == "single":
        return ["''" if char == "'" else char for char in value]
    if style == "double":
        return [escaped(char) for char in value]
    return list(value)


def blockable(text: str) -> bool:
    """Say whether a block scalar can hold a string.

    Returns:
        True for an empty one, and for one with some text, each of its
        lines as it is.

    """
    return not text or (bool(text.strip(" \t\n")) and all(map(raw, text.split("\n"))))


@dataclass
class Page:
    """A file being written, and where each thing on it stands."""

    draw: st.DrawFn
    comments: st.SearchStrategy[str]
    # Each value the document holds more than once, which an alias can be.
    recurring: frozenset[str]
    text: str = ""
    line: int = 1
    column: int = 1
    # What stands where, by path: a key, a value (at its anchor), an
    # item's dash; and each node in yq's order, with whether it is a key.
    keys: dict[At, Place] = field(default_factory=dict)
    values: dict[At, Place] = field(default_factory=dict)
    dashes: dict[At, Place] = field(default_factory=dict)
    order: list[tuple[At, bool]] = field(default_factory=list)
    # The scalars, each alias to the path of what it names, and the comment
    # that ends the line of either.
    key_text: dict[At, Written] = field(default_factory=dict)
    written: dict[At, Written] = field(default_factory=dict)
    aliases: dict[At, At] = field(default_factory=dict)
    beside: dict[At, str] = field(default_factory=dict)
    anchors: dict[str, At] = field(default_factory=dict)
    remarks: list[tuple[int, int, str]] = field(default_factory=list)
    # The indent of the block scalar the file ends in so far, or None: a
    # comment as deep is its text, and `kept` says a blank line is too.
    block: int | None = None
    kept: bool = False

    def pick[T](self, *options: T) -> T:
        """Draw one of the options, the first the simplest.

        Returns:
            The one drawn.

        """
        return self.draw(st.sampled_from(options))

    def half(self) -> bool:
        """Draw one of two ways.

        Returns:
            True half the time.

        """
        return self.draw(st.booleans())

    def rarely(self) -> bool:
        """Draw whether to do what most of a file does not.

        Returns:
            True one time in five.

        """
        return self.draw(st.integers(0, 4)) == 4

    def here(self) -> Place:
        """Say where the next character goes.

        Returns:
            Its line and column.

        """
        return self.line, self.column

    def put(self, text: str) -> None:
        """Write text at the end of the file so far."""
        self.text += text
        *ended, rest = text.split("\n")
        self.line += len(ended)
        self.column = len(rest) + 1 + (0 if ended else self.column - 1)

    def comment(self) -> str:
        """Write a comment from its `#` to the end of its line.

        Returns:
            Its text.

        """
        text = self.draw(self.comments)
        self.remarks.append((*self.here(), text))
        self.put("#" + self.pick(" ", "", "  ", "\t") + text + self.pick("", " "))
        return text

    def end(self) -> str:
        """End a line of YAML, a comment perhaps after it.

        Returns:
            The comment's text, empty for none.

        """
        said = ""
        if self.rarely():
            self.put(self.pick(" ", "  ", "\t"))
            said = self.comment()
        self.put("\n")
        self.block, self.kept = None, False
        return said

    def above(self, indent: int) -> None:
        """Write what may stand above a key or an item: blanks and comments."""
        for what in self.pick(
            "", "", "", "", "", "#", "#", "-", "##", "#-", "-#", "#-#"
        ):
            if what == "-":
                if not self.kept:
                    # A blank under a block, deeper than it, is its text.
                    self.put(self.pick("", "  " if self.block is None else "") + "\n")
                continue
            deepest = indent if self.block is None else min(indent, self.block - 1)
            self.put(" " * self.pick(deepest, 0))
            self.comment()
            self.put("\n")
            self.block, self.kept = None, False


class Writer(Page):
    """The YAML of a document, written on a page in drawn forms."""

    def mapping(self, held: dict[str, object], at: At, indent: int) -> None:
        """Write a block mapping, each key at `indent`."""
        for name, value in held.items():
            self.opened(at, indent)
            self.key((*at, name))
            self.put(self.pick("", "", "", " ") + ":")
            self.after(value, (*at, name), indent)

    def sequence(self, held: list[object], at: At, indent: int) -> None:
        """Write a block sequence, each dash at `indent`."""
        for i, value in enumerate(held):
            self.opened(at, indent)
            self.dashes[*at, str(i)] = self.here()
            self.put("-")
            self.after(value, (*at, str(i)), indent)

    def opened(self, at: At, indent: int) -> None:
        """Open an entry of a block collection, on its line or on a new one."""
        if self.column == 1:
            self.above(indent)
            self.put(" " * indent)
        self.values.setdefault(at, self.here())

    def key(self, at: At) -> None:
        """Write a key, plain or quoted."""
        self.order.append((at, True))
        self.keys[at] = self.here()
        self.key_text[at] = self.inline(at[-1], None)

    def after(self, value: object, at: At, indent: int) -> None:
        """Write what follows a key's colon or an item's dash, to its line's end."""
        self.order.append((at, False))
        named = self.anchors.get(key_of(value))
        if named is not None and self.half():
            self.put(" ")
            self.alias(at, named)
            self.commented(at)
            return
        anchored = self.half() if key_of(value) in self.recurring else self.rarely()
        if anchored:
            self.put(" ")
            self.values[at] = self.here()
            self.put(f"&{anchor(at)}")
        if isinstance(value, dict | list) and value and not self.rarely():
            self.nest(value, at, indent, anchored=anchored)
        else:
            self.single(value, at, indent)
        if anchored:
            self.anchors[key_of(value)] = at

    def alias(self, at: At, named: At) -> None:
        """Write an alias of an anchored value."""
        self.values[at] = self.here()
        self.aliases[at] = named
        self.put(f"*{anchor(named)}")

    def nest(
        self,
        value: dict[str, object] | list[object],
        at: At,
        indent: int,
        *,
        anchored: bool,
    ) -> None:
        """Write a block collection: beside its dash, or under its key or dash."""
        item = at in self.dashes
        if item and not anchored and not self.rarely():
            self.put(" " * self.pick(1, 2, 3))
            deeper = self.column - 1
        else:
            self.end()
            # A list may stand at its key's own indent.
            own = isinstance(value, list) and not item and self.half()
            deeper = indent if own else indent + self.pick(2, 4, 1)
        if isinstance(value, dict):
            self.mapping(value, at, deeper)
        else:
            self.sequence(value, at, deeper)

    def single(self, value: object, at: At, indent: int) -> None:
        """Write a value that is no block collection, and end its line."""
        if value is None and self.half():
            self.values.setdefault(at, self.here())
            self.written[at] = Written(self.line, "", "", "\n")
            self.commented(at)
            return
        if self.rarely():
            self.end()
            self.put(" " * (indent + self.pick(2, 1)))
        else:
            self.put(self.pick(" ", " ", "  ", " \t"))
        self.values.setdefault(at, self.here())
        if isinstance(value, dict | list):
            self.flow(value, at, indent)
            self.end()
        elif isinstance(value, str) and blockable(value) and self.half():
            if value:
                self.block_scalar(value, at, indent)
            else:
                self.empty_block(at, indent)
        else:
            self.written[at] = self.inline(value, indent)
            self.commented(at)

    def commented(self, at: At) -> None:
        """End a line, keeping the comment beside the scalar or alias on it."""
        self.beside[at] = self.end()

    def inline(self, value: object, indent: int | None) -> Written:
        """Write a scalar on one line, or broken where `indent` allows it.

        `indent` is its parent's, and None for a key, which is one line.

        Returns:
            The scalar as written.

        """
        line = self.line
        if not isinstance(value, str):
            text = self.spelled(value)
            self.put(text)
            return Written(line, "", text, f"{text}\n")
        forms = ["double"]
        if raw(value):
            forms.insert(0, "single")
        if PLAIN.fullmatch(value) and unresolved(value):
            forms = ["", "", *forms]
        style = self.pick(*forms)
        pieces = pieces_of(value, style)
        if indent is not None and self.rarely():
            self.break_one(pieces, style, indent)
        quote = {"single": "'", "double": '"'}.get(style, "")
        self.put(quote + "".join(pieces) + quote)
        return Written(line, style, value, value.rstrip("\n") + "\n")

    def break_one(self, pieces: list[str], style: str, indent: int) -> None:
        """Break a scalar's line at a blank of it, or anywhere behind a backslash."""
        inner = range(1, len(pieces) - 1)
        blanks = [
            i
            for i in inner
            if pieces[i] == " " and solid(pieces[i - 1][-1] + " " + pieces[i + 1][0])
        ]
        pad = " " * (indent + self.pick(2, 1))
        if blanks:
            pieces[self.pick(*blanks)] = "\n" + pad
        elif style == "double":
            anywhere = [i for i in inner if pieces[i] not in {" ", "\t"}]
            if anywhere:
                at = self.pick(*anywhere)
                pieces[at] = "\\\n" + pad + pieces[at]

    def spelled(self, value: object) -> str:
        """Spell a value that is no string.

        Returns:
            Its text.

        """
        if value is None:
            return self.pick("~", "null")
        if isinstance(value, bool):
            return self.pick(str(value).lower(), str(value))
        if isinstance(value, float):
            return self.pick(str(value), f"{value}0")
        return str(value)

    def flow(self, value: object, at: At, indent: int) -> None:
        """Write a value in flow style, its collections in brackets."""
        self.values.setdefault(at, self.here())
        if isinstance(value, dict):
            self.put("{" + self.pick("", " "))
            for i, (name, held) in enumerate(value.items()):
                self.key((*at, name))
                self.put(": ")
                self.member(held, (*at, name), indent)
                self.comma((*at, name), indent, last=i == len(value) - 1)
            self.put("}")
        elif isinstance(value, list):
            self.put("[" + self.pick("", " "))
            for i, held in enumerate(value):
                self.member(held, (*at, str(i)), indent)
                self.comma((*at, str(i)), indent, last=i == len(value) - 1)
            self.put("]")
        else:
            self.written[at] = self.inline(value, indent)

    def comma(self, at: At, indent: int, *, last: bool) -> None:
        """Part a flow collection's members, a line perhaps ended between two."""
        if last:
            return
        self.put(",")
        if self.rarely():
            self.commented(at)
            self.put(" " * (indent + self.pick(2, 1)))
        else:
            self.put(" ")

    def member(self, value: object, at: At, indent: int) -> None:
        """Write one member of a flow collection."""
        self.order.append((at, False))
        named = self.anchors.get(key_of(value))
        if named is not None and self.half():
            self.alias(at, named)
            self.put(" ")
        else:
            self.flow(value, at, indent)

    def empty_block(self, at: At, indent: int) -> None:
        """Write an empty string as a block that holds none but blank lines."""
        style = self.pick("literal", "folded")
        self.written[at] = Written(self.line, style, "", "\n")
        self.put({"literal": "|", "folded": ">"}[style] + self.pick("", "-"))
        self.commented(at)
        self.put("\n" * self.pick(0, 1, 2))
        self.block = indent + 1

    def block_scalar(self, text: str, at: At, indent: int) -> None:
        """Write a string as a literal or a folded block, and its last line's end."""
        body = text.rstrip("\n")
        breaks = len(text) - len(body)
        foldable = text[0] != "\n" and not re.search(r"(?m)^[ \t]", text)
        style = self.pick("literal", "folded") if foldable else "literal"
        margin = self.pick(2, 4, 1)
        # YAML finds the indent from the first line with text; a digit says
        # it where that line, or a blank one above it, opens with a blank.
        told = bool(re.match(r"\n*[ \t]", text)) or self.rarely()
        digit = str(margin) if told else ""
        chomp = ["-", self.pick("", "+"), "+"][min(breaks, 2)]
        header = {"literal": "|", "folded": ">"}[style]
        header += self.pick(digit + chomp, chomp + digit)
        line = self.line
        self.put(header)
        self.commented(at)
        lines = body.split("\n") if style == "literal" else self.folded(body)
        pad = " " * (indent + margin)
        for held in lines:
            self.put((pad + held if held else self.pick("", pad)) + "\n")
        more = breaks - 1 if chomp == "+" else self.pick(0, 0, 1, 2)
        self.put("\n" * more)
        self.block, self.kept = indent + margin, chomp == "+"
        source = "\n".join(held.strip() for held in lines) + "\n"
        self.written[at] = Written(
            line,
            style,
            text,
            source if style == "folded" else body + "\n",
        )

    def folded(self, body: str) -> list[str]:
        """Lay a string out so that folding gives it back.

        Returns:
            Its lines: each run of line breaks one longer, and a blank
            between two words perhaps a break.

        """
        spread = re.sub(r"\n+", lambda breaks: breaks[0] + "\n", body)
        blanks = [one.start() for one in re.finditer(r"(?<=\S) (?=\S)", spread)]
        for at in blanks:
            if self.rarely():
                spread = f"{spread[:at]}\n{spread[at + 1 :]}"
        return spread.split("\n")


class Reading:
    """What a finished page says, record by record.

    No dataclass: Hypothesis would print its page whole (#3795).
    """

    def __init__(
        self, page: Page, document: dict[str, object], lines: list[str]
    ) -> None:
        """Hold the page, the document it was written from and its lines."""
        self.page = page
        self.document = document
        self.lines = lines

    @override
    def __repr__(self) -> str:
        """Name it, and leave the page to the file beside it.

        Returns:
            The name.

        """
        return "Reading()"

    def origin(self, at: At) -> At:
        """Follow the aliases above a path to where its value is written.

        Returns:
            The path of the value itself.

        """
        for size in range(len(at), 0, -1):
            named = self.page.aliases.get(at[:size])
            if named is not None:
                return self.origin((*named, *at[size:]))
        return at

    def remarks(self) -> list[workflow_yaml.Remark]:
        """Place each comment.

        Returns:
            One Remark each, in file order.

        """
        return list(starmap(self.remark, self.page.remarks))

    def remark(self, line: int, column: int, text: str) -> workflow_yaml.Remark:
        """Say what stands before a comment and on the line after it.

        Returns:
            The Remark.

        """
        after: Literal["blank", "line", "end"] = "end"
        if line < len(self.lines):
            after = "line" if self.lines[line].strip() else "blank"
        whole = not self.lines[line - 1][: column - 1].strip()
        return workflow_yaml.Remark(line, column, text, whole, after)

    def nodes(self) -> list[workflow_yaml.Node]:
        """Place each key and value, an item of a block sequence at its dash.

        Returns:
            One Node each, in file order.

        """
        page = self.page
        return [
            workflow_yaml.Node(
                *(page.keys[at] if key else page.dashes.get(at, page.values[at])),
                "/".join(at),
                key=key,
            )
            for at, key in page.order
        ]

    def scalars(self) -> list[workflow_yaml.Scalar]:
        """Read each scalar, a key among them, and no alias.

        Returns:
            One Scalar each, in file order.

        """
        page = self.page
        return [
            workflow_yaml.Scalar(
                held.line, "/".join(at), key=key, style=held.style, text=held.text
            )
            for at, key in page.order
            if (held := (page.key_text if key else page.written).get(at)) is not None
        ]

    def held(self, at: At) -> object:
        """Read the value a path names in the document.

        Returns:
            The value.

        """
        value: object = self.document
        for name in at:
            value = (
                value[name] if isinstance(value, dict) else as_list(value)[int(name)]
            )
        return value

    def runs(self) -> list[tuple[workflow_yaml.Run, str, int]]:
        """Read each script the steps run, once, where it is written.

        A `run` that is an alias is a record of its own where a step before
        it has given its script.

        Returns:
            Each Run, its lines as the file holds them and the line its
            script is written on, in file order.

        """
        page = self.page
        steps: dict[At, At] = {}
        for at in self.holders():
            if STEP.fullmatch("/".join(at)) and "run" in as_dict(self.held(at)):
                steps.setdefault((*self.origin(at), "run"), at)
        out: dict[Place, tuple[workflow_yaml.Run, str, int]] = {}
        for one, at in steps.items():
            written = self.origin(one)
            if one == written and page.values[one] in out:
                continue
            alias = page.values[written] in out
            held = page.written[written]
            place = page.values[one if alias else written]
            step = as_dict(self.held(at))
            run = workflow_yaml.Run(
                line=place[0] if alias else held.line,
                style="" if alias else held.style,
                text="" if step["run"] is None else held.text,
                name=optional(step.get("name")),
                shell=optional(step.get("shell")),
                path="/".join(at),
                alias=alias,
            )
            script = held.text.rstrip("\n") + "\n"
            out[place] = (run, script if alias else held.source, held.line)
        return [out[place] for place in sorted(out)]

    def holders(self) -> list[At]:
        """List the jobs and the steps, those an alias names among them.

        Returns:
            The path of each, in the document's order.

        """
        out: list[At] = []
        for job, held in as_dict(self.document.get("jobs", {})).items():
            at = ("jobs", job)
            count = len(as_list(as_dict(held).get("steps", [])))
            out += [at, *((*at, "steps", str(i)) for i in range(count))]
        count = len(as_list(as_dict(self.document.get("runs", {})).get("steps", [])))
        return [*out, *(("runs", "steps", str(i)) for i in range(count))]

    def uses(self) -> list[workflow_yaml.Uses]:
        """Read the `uses` of each job and step, through every alias.

        Returns:
            One Uses each, in the document's order.

        """
        page = self.page
        out = []
        for at in self.holders():
            holder = as_dict(self.held(at))
            if "uses" not in holder:
                continue
            one = (*self.origin(at), "uses")
            held = page.written[self.origin(one)]
            alias = one in page.aliases
            line = page.values[one][0] if alias else held.line
            # The holder as its list or mapping has it: an alias, at its name.
            start = (*self.origin(at[:-1]), at[-1])
            out.append(
                workflow_yaml.Uses(
                    line=line,
                    start=page.values[start][0],
                    path="/".join(at),
                    reference=held.text,
                    comment=page.beside.get(one, ""),
                    written=self.lines[line - 1],
                    holder=holder,
                )
            )
        return out


def as_dict(value: object) -> dict[str, object]:
    """Take a mapping of a drawn document.

    Returns:
        The mapping.

    """
    assert isinstance(value, dict)
    return value


def as_list(value: object) -> list[object]:
    """Take a list of a drawn document.

    Returns:
        The list.

    """
    assert isinstance(value, list)
    return value


def optional(value: object) -> str | None:
    """Take a string of a drawn document, or None where it holds none.

    Returns:
        The string, or None.

    """
    assert value is None or isinstance(value, str)
    return value


def shuffled(
    held: st.SearchStrategy[dict[str, object]],
) -> st.SearchStrategy[dict[str, object]]:
    """Put a mapping's keys in any order.

    Returns:
        The strategy.

    """
    return held.flatmap(lambda one: st.permutations(list(one.items())).map(dict))


# Any string: what a shell, an expression and YAML itself read as syntax,
# a blank at either end, a tab, a character no line shows, a line break of
# YAML 1.1, one outside the basic plane; and the words that resolve.
CHARACTERS = (
    "aZ09 #:-'\"\\{}[],&*!|>%@`?=~<$_./\t\n\x07\x7f\x85\xa0é\u2028\u2029\ufeff😀"
)
TEXT = st.one_of(
    NAME,
    st.sampled_from(["", " "]),
    st.sampled_from(["true", "No", "null", "~", "1.10", "# x", "a: b", "- a"]),
    st.sampled_from(["a # b", "a #b", "x\u2028y", "x\u2029# y", "it's", "${{ a }}"]),
    st.text(CHARACTERS, max_size=10),
)
# A comment's text as a Remark gives it: no `#` and no blank opens it, and
# none ends it. A second `#` can.
COMMENT = st.one_of(
    st.sampled_from(["why", "v1.2.3", "a: b", "- run: x", "# x", "#x", "it's", ""]),
    st.text("a1 #:'\"-é", max_size=8).map(str.strip),
)
LINE = st.sampled_from([
    "echo a",
    "echo a b c",
    "  echo in",
    "\techo tab",
    "",
    "  ",
    "# a note",
    "cat <<'E' # x",
    "- a",
    "é: 1",
])
SCRIPT = st.tuples(
    st.lists(LINE, min_size=1, max_size=5).map("\n".join),
    st.sampled_from(["\n", "", "\n\n"]),
).map("".join)
NUMBER: st.SearchStrategy[object] = st.integers(-3, 99) | st.integers(0, 99).map(
    lambda hundredths: hundredths / 100
)
VALUE: st.SearchStrategy[object] = st.one_of(
    TEXT, SCRIPT, st.booleans(), st.none(), NUMBER
)
REFERENCE = st.sampled_from([
    "actions/checkout@v7",
    "a/b/c@0123456789abcdef0123456789abcdef01234567",
    "./.github/actions/x",
    "$/.github/actions/canon",
    "docker://alpine:3.23",
    "a/b@x@y",
])
CALLED = st.sampled_from([
    "$/.github/workflows/x.yml",
    "o/r/.github/workflows/ci.yml@0123456789abcdef0123456789abcdef01234567",
])
SHELL = st.sampled_from(["bash", "sh", "python", "bash -e {0}", " Bash ", "pwsh"])
KEY = st.sampled_from(["path", "run", "uses", "steps", "a b", "é", "1", "#x", "- y"])
INPUTS = st.dictionaries(KEY, VALUE, max_size=3)


def steps(
    references: st.SearchStrategy[str] = REFERENCE,
    inputs: st.SearchStrategy[dict[str, object]] = INPUTS,
    commands: st.SearchStrategy[object] = SCRIPT,
) -> st.SearchStrategy[list[dict[str, object]]]:
    """Draw a job's or an action's steps, each with a `uses` or a `run`.

    A step's `env` may hold its own script, and two steps may run one
    script, each under a shell of its own: either can then be an alias.

    Returns:
        The strategy.

    """
    named: dict[str, st.SearchStrategy[object]] = {"name": TEXT}
    use = st.fixed_dictionaries({"uses": references}, optional=named | {"with": inputs})
    run = st.fixed_dictionaries(
        {"run": commands}, optional=named | {"shell": SHELL, "env": inputs}
    ) | commands.map(lambda script: {"env": {"SCRIPT": script}, "run": script})
    listed = st.lists(shuffled(st.one_of(run, use)), max_size=4)
    shared = st.builds(
        lambda held, script, shells: [
            *held,
            *({"run": script, "shell": shell} for shell in shells),
        ],
        listed,
        commands,
        st.lists(SHELL, min_size=2, max_size=3),
    )
    return st.one_of(listed, listed, shared)


SCOPE = st.sampled_from(["contents", "id-token", "packages", "models"])
PERMISSIONS: st.SearchStrategy[object] = st.one_of(
    st.dictionaries(SCOPE, st.sampled_from(["read", "write", "none"]), max_size=3),
    st.sampled_from(["read-all", "write-all"]),
    st.none(),
)
EVENT = st.sampled_from(["push", "pull_request", "workflow_call", "merge_group"])
DECLARED = st.dictionaries(
    st.sampled_from(["a", "b-c", "dry-run"]),
    st.fixed_dictionaries({}, optional={"type": st.just("string"), "default": VALUE}),
    max_size=3,
)
EVENTS: st.SearchStrategy[object] = st.one_of(
    EVENT,
    st.lists(EVENT, max_size=3),
    st.none(),
    st.dictionaries(
        EVENT,
        st.none()
        | st.fixed_dictionaries({}, optional={"inputs": DECLARED, "secrets": DECLARED}),
        max_size=3,
    ),
)
LABEL = st.sampled_from(["ubuntu-26.04", "self-hosted", "${{ matrix.os }}"])
LABELS: st.SearchStrategy[object] = LABEL | st.lists(LABEL, max_size=3)
RUNS_ON: st.SearchStrategy[object] = st.one_of(
    LABELS,
    st.fixed_dictionaries({}, optional={"group": st.just("large"), "labels": LABELS}),
    st.none(),
)
JOB = st.sampled_from(["build", "test", "a-b", "_x"])
NEEDS: st.SearchStrategy[object] = JOB | st.lists(JOB, max_size=2)


def called(
    references: st.SearchStrategy[str] = CALLED,
) -> st.SearchStrategy[dict[str, object]]:
    """Draw a job that calls a reusable workflow.

    Returns:
        The strategy.

    """
    return shuffled(
        st.fixed_dictionaries(
            {"uses": references},
            optional={
                "needs": NEEDS,
                "permissions": PERMISSIONS,
                "with": INPUTS,
                "secrets": st.just("inherit") | st.dictionaries(KEY, TEXT, max_size=2),
            },
        )
    )


def built(
    held: st.SearchStrategy[list[dict[str, object]]],
) -> st.SearchStrategy[dict[str, object]]:
    """Draw a job that runs steps, its matrix perhaps holding them too.

    Its `steps` can then be an alias of a list that no `steps` holds.

    Returns:
        The strategy.

    """
    job = st.fixed_dictionaries(
        {"steps": held},
        optional={
            "needs": NEEDS,
            "runs-on": RUNS_ON,
            "permissions": PERMISSIONS,
            "env": INPUTS,
        },
    )
    both = held.map(lambda one: {"strategy": {"matrix": {"s": one}}, "steps": one})
    return shuffled(st.one_of(job, job, both))


def of_jobs(
    jobs: st.SearchStrategy[dict[str, object]],
) -> st.SearchStrategy[dict[str, object]]:
    """Draw a workflow of the jobs given, two of them perhaps one job's twice.

    Returns:
        The strategy.

    """
    several = st.dictionaries(JOB, jobs, max_size=3)
    twice = jobs.map(lambda job: {"build": job, "test": job})
    return shuffled(
        st.fixed_dictionaries(
            {"jobs": st.one_of(several, several, twice)},
            optional={"name": TEXT, "on": EVENTS, "permissions": PERMISSIONS},
        )
    )


def action(
    held: st.SearchStrategy[list[dict[str, object]]],
) -> st.SearchStrategy[dict[str, object]]:
    """Draw a composite action of the steps given.

    Returns:
        The strategy.

    """
    runs: st.SearchStrategy[object] = st.fixed_dictionaries({
        "using": st.just("composite"),
        "steps": held,
    })
    return shuffled(st.fixed_dictionaries({"runs": runs}, optional={"name": TEXT}))


DOCUMENT = st.one_of(of_jobs(st.one_of(built(steps()), called())), action(steps()))


def drawn(
    draw: st.DrawFn,
    documents: st.SearchStrategy[dict[str, object]] = DOCUMENT,
    comments: st.SearchStrategy[str] = COMMENT,
) -> Workflow:
    """Write a drawn document in a drawn form.

    Returns:
        The file, and what it says.

    """
    document = draw(documents)
    page = Writer(draw, comments, recurring(document))
    if page.rarely():
        page.above(0)
        page.put("---")
        page.end()
    page.mapping(document, (), 0)
    page.above(0)
    if page.block is None and page.rarely():
        page.text = page.text.removesuffix("\n")
    lines = page.text.removesuffix("\n").split("\n")
    mark = page.pick("", "", "\ufeff")
    ending = page.pick("\n", "\n", "\r\n")
    return Workflow(
        source=(mark + page.text.replace("\n", ending)).encode(),
        reading=Reading(page, document, lines),
    )


workflows = st.composite(drawn)


@given(workflows())
def test_a_drawn_file_reads_back_as_its_document(workflow: Workflow) -> None:
    """The promise: yq reads the mapping drawn, keys in the order drawn."""
    with workflow.planted() as path:
        assert key_of(workflow_yaml.document(path)) == key_of(workflow.document)


@given(workflows())
def test_a_drawn_file_prints_as_its_bytes(workflow: Workflow) -> None:
    """In Hypothesis's own words, whatever has been read of it (#3795)."""
    for name, value in vars(Workflow).items():
        if isinstance(value, cached_property):
            getattr(workflow, name)
    shown = f"Workflow(source={workflow.source!r}, reading=Reading())"
    assert pretty(workflow).replace(",\n ", ", ") == shown == repr(workflow)


def test_a_byte_order_mark_costs_no_comment(tmp_path: Path) -> None:
    """Given the mark, yq loses the first of these, and the belt gives none."""
    path = tmp_path / "w.yml"
    path.write_bytes(codecs.BOM_UTF8 + b"---\n# one\n\na:\n  - b\n# two\n")
    remarks = workflow_yaml.remarks(path)
    assert [remark.text for remark in remarks] == ["one", "two"]
    assert unread(path.read_bytes(), remarks) == []
