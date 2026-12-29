"""Read a workflow or an action through yq, the belt's one YAML parser (#1840).

Every law that reads a workflow reads it here. Before this module each
test file carried its own reader, a guess at the grammar made line by
line from indentation, and each guess was wrong somewhere: a `needs:`
list read as steps, a single-quoted `run:` kept its quotes, and a step
whose block header carried a comment was read by no law (#1837). yq
is pinned in the belt (`mise/include/base.toml`), so every reader parses the
same YAML the same way, and a file it cannot parse is refused by name,
never read as empty.

- `document(path)` is the file as yq decodes it, JSON-shaped, and
  `load_document(source)` the same of bytes that are no file
  here, an API's answer.
- `jobs(document)` is its `jobs` mapping, in file order.
- `steps(job)` is a job's `steps`, each the mapping YAML holds.
- `runs(path)` is one record per `run:` value: where it is, how it was
  written, and the text bash receives after folding and chomping. A step
  or a value that is an alias counts, and each script is given once,
  where it is written.
- `remarks(path)` is every comment of the file where it stands, its
  line and column, checked against the comments yq reads: where a
  marker is read, and one in a place its law does not accept is found
  (#3452).
- `nodes(path)` is every key and value with its line and column, an
  item of a list at its `-`: what a marker's place is judged against.
- `uses(path)` is one record per `uses:` of a job or a step: its
  reference, its line comment, and the job or step that holds it.
- `scalars(path)` is every scalar, a key or a value, with its line.
- `events(document)` is what a workflow's `on` names, however written.
- `held(document)` is what each job holds, each scope and its level:
  its own `permissions`, or the workflow's where it states none,
  `write-all` and `read-all` expanded.
- `runs_on(job)` is the runner group and the labels a job's `runs-on`
  names, in any of its three forms.
- `block(mapping)` is the other direction: a mapping written as block
  YAML (#3442).

A file is read as the belt reads any text (`decoded.text_file`): one
that is not UTF-8 is refused in the same words, and a CRLF ends a line.
yq is given that text, so no comment ends in a CR. YAML ends a line at a
lone CR, U+0085, U+2028 and U+2029 too, and git does not, so a text that
holds one is refused by git's line (#3566): the line yq numbers is then
the line the belt reads. A byte order mark at its start is no part of it,
for yq as for GitHub's own readers, and stands in no column.

stdlib plus the yq binary on PATH.
"""

import bisect
import functools
import itertools
import json
import re
import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from belt import decoded, pinned

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

# Every step holding a scalar `run` value: a workflow job's step, a
# composite action's step, in block or flow style, under a quoted key
# or through an alias, of the value, the step or its list. The aliases
# are resolved first, as USES does it, so a list anchored outside every
# `steps` is found where a job takes it (#3654), and what one names has
# its anchor's line. A step is a mapping two below a `steps` key, so
# `defaults: run:` (a mapping, not a command) and an action input named
# `run` under `with:` are left out (#1861). The text is read through
# to_string, so a value YAML reads as a boolean or a number (`run: true`,
# `run: 1.10`, or an alias of one) is the text written, as GitHub runs
# it; a null (`run:`, `run: ~`) is no command. A value that is itself an
# alias stands at its `*name`, and the anchors say where that is written.
RUNS = """{
  "anchors": [... | select(anchor != "")
    | {"name": anchor, "line": line, "column": column}],
  "runs": (explode(.) | [.. | select(tag == "!!map" and has("run"))
    | select((path | length) >= 2) | select((path | .[-2]) == "steps")
    | select((.run | kind) == "scalar")
    | {"line": (.run | line), "column": (.run | column),
       "style": (.run | style), "shell": .shell, "name": .name,
       "path": (path | join("/")), "null": (.run | tag == "!!null"),
       "run": (.run | to_string)}])}"""


# What a file's comments are read with (`...` is every node, a key and
# its value apart): where each scalar stands, since a `#` in a quoted or
# a block one opens no comment; and every comment yq reads, whichever
# side of a node it attaches it to.
REMARKS = """{
  "scalars": [... | select(kind == "scalar" and line > 0)
    | {"line": line, "column": column, "text": to_string}],
  "comments": [... | (headComment, lineComment, footComment) | select(. != "")]}"""

# Every key and value, and whether it is an item of a sequence: yq places
# an item of a block one after its `-`.
NODES = """[... | select((path | length) > 0)
  | {"line": line, "column": column, "path": (path | join("/")), "key": is_key,
     "item": (parent | kind == "seq")}]"""

# Every job or step holding a `uses`, known by its path from the top of
# the file, so an input named `uses` under `with:`, a matrix entry's and
# a file that is no workflow or action have none. The aliases are
# resolved first, so a step or a job written `*name` is one too. A
# document with `jobs` or `runs` is a workflow's or an action's.
USES = """explode(.) | {
  "workflow": (tag == "!!map" and (has("jobs") or has("runs"))),
  "uses": [.. | select(tag == "!!map" and has("uses"))
  | select(path | join("/")
      | test("^(jobs/[^/]+(/steps/[0-9]+)?|runs/steps/[0-9]+)$"))
  | {"line": (.uses | line), "column": (.uses | column),
     "style": (.uses | style), "start": line, "path": (path | join("/")),
     "uses": .uses, "comment": (.uses | lineComment), "holder": .}]}"""

# Every scalar, a key and a value apart, as the text it is written with
# (`1.10`, not the number). An alias is its anchor's scalar, read there.
# An empty file's null stands on no line.
SCALARS = """[... | select(kind == "scalar" and line > 0)
  | {"line": line, "column": column, "path": (path | join("/")), "key": is_key,
     "style": style, "text": to_string}]"""

# What each shorthand grants. The scopes, and the levels each takes, are
# those of GitHub's schema of a workflow, `permissions-mapping` in
# https://github.com/actions/languageservices/blob/main/workflow-parser/src/workflow-v1.0.json
# and of the page that documents them, which leaves out `drives`,
# `models` and `repository-projects`:
# https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#permissions
# So `read-all` grants nothing where a scope has no `read`, `id-token`
# among them, and `write-all` grants `read` where a scope has no `write`.
READ_OR_WRITE = (
    "actions",
    "artifact-metadata",
    "attestations",
    "checks",
    "code-quality",
    "contents",
    "deployments",
    "discussions",
    "drives",
    "issues",
    "packages",
    "pages",
    "pull-requests",
    "repository-projects",
    "security-events",
    "statuses",
)
READ_ONLY = ("models", "vulnerability-alerts")
WRITE_ONLY = ("copilot-requests", "id-token")
SHORTHANDS: Mapping[str, Mapping[str, str]] = {
    "read-all": dict.fromkeys((*READ_OR_WRITE, *READ_ONLY), "read"),
    "write-all": dict.fromkeys((*READ_OR_WRITE, *WRITE_ONLY), "write")
    | dict.fromkeys(READ_ONLY, "read"),
}

# A mapping as block YAML: every style yq read dropped, so each value is
# plain or quoted as it needs, then a long string folded onto lines of
# its own, which the org's line caps would refuse beside its key.
BLOCK = '... style="" | (.. | select(tag == "!!str" and length > 80)) style="folded"'


@dataclass(frozen=True)
class Run:
    """One `run:` value, as yq reads it.

    `line` is the value's own line (a block's header), below its anchor's
    or its tag's where it is written there, `style` how it was written
    (`literal`, `folded`, `single`, `double`, or empty for plain),
    `text` what bash receives, `path` the `/`-joined path to the first step
    that runs it, and `alias` whether the value is a `*name` whose script
    another record gives, where it is written.
    """

    line: int
    style: str
    text: str
    name: str | None
    shell: str | None
    path: str
    alias: bool


@dataclass(frozen=True)
class Remark:
    """One line of comment, where it stands in the file.

    `line` and `column` are its `#`'s, `text` what follows that `#` and
    the blanks after it, so `#m` and `# m` are one text. `whole` says
    whether the comment is its whole line, or stands after YAML on it, a
    lone `-` or `---` included.
    `after` is what stands on the next line: a `blank` line, another
    `line`, or the file's `end`, a last line break opening no line.
    """

    line: int
    column: int
    text: str
    whole: bool
    after: Literal["blank", "line", "end"]


@dataclass(frozen=True)
class Node:
    """One key or value of a file, and where it stands.

    `path` is the `/`-joined path to it and `key` whether it is the key
    there or its value. An item of a block sequence, a step among them,
    stands at its `-`.
    """

    line: int
    column: int
    path: str
    key: bool


@dataclass(frozen=True)
class Uses:
    """One `uses:` of a job or a step.

    `path` is the `/`-joined path to the job or the step holding it
    (`jobs/<id>`, `jobs/<id>/steps/<n>`, `runs/steps/<n>`), `start` that
    holder's first line and `line` the reference's own, `written` that
    line as the file holds it. `comment` is the text of the comment
    ending it, as a Remark's, empty for none, and `holder` the job's or
    the step's whole mapping, `with` and all. A `docker://` image is a
    reference too.
    """

    line: int
    start: int
    path: str
    reference: str
    comment: str
    written: str
    holder: dict[str, object]

    @property
    def pin(self) -> str:
        """The ref the reference names after its `@`, empty for none."""
        return self.reference.partition("@")[2]


@dataclass(frozen=True)
class Scalar:
    """One scalar: a key, or a value that holds no other.

    `line` is its own line (a block's header), `style` how it was
    written, as `Run`'s, and `text` a block's lines after folding and
    chomping.
    """

    line: int
    path: str
    key: bool
    style: str
    text: str


@dataclass(frozen=True)
class RunsOn:
    """What a `runs-on` names: a runner group, or None, and the labels.

    Neither, where it is written with no value.
    """

    group: str | None
    labels: list[str]


# A line and a column of a file, as yq counts them, each from 1.
type Place = tuple[int, int]

# A comment's `#`: it starts its line, or follows a blank.
OPENS = re.compile(r"(?<!\S)#")
# What stands before an item of a block sequence on the line of its `-`:
# that `-`, and any an outer item opens with. A `?` or a `:` may too, the
# item being in a key or a value of that form.
DASH = re.compile(r"[\s?:-]*-")
# A scalar from where yq says it stands: its anchor, its tag and a comment
# after either, then what it holds, in quotes, in a block, or plain.
SCALAR = re.compile(
    r"""(?:(?:[&!]\S*|[#].*)\s+)*
    (?P<held>"(?:[^"\\]|\\[\s\S])*"|'(?:[^']|'')*'|[|>]|)""",
    re.VERBOSE,
)
# An alias, the characters of a name being YAML's.
ALIAS = re.compile(r"\*(?P<name>[^\s,\[\]{}]+)")
# What ends a line in YAML and not in git: yq numbers by it, and so does
# arbitre, whose findings `arbitre_findings.source` reads.
BREAK = re.compile(r"[\r\x85\u2028\u2029]")
STYLES = {'"': "double", "'": "single", "|": "literal", ">": "folded"}
# yq's styles for a scalar that no quote and no `|` or `>` opens.
UNQUOTED = {"", "tagged"}


@dataclass(frozen=True)
class _Form:
    """How a scalar is written, past its anchor and its tag.

    `style` is as `Run`'s, `line` where what it holds opens and `last`
    where its quotes close, and `span` what they hold, the quotes too.
    """

    style: str
    line: int
    last: int
    span: range


@dataclass(frozen=True)
class _Source:
    """A file's lines, and the places in them."""

    lines: list[str]

    @functools.cached_property
    def text(self) -> str:
        """The lines as one text, with no break after the last."""
        return "\n".join(self.lines)

    @functools.cached_property
    def starts(self) -> list[int]:
        """Where each line starts in the text."""
        return [0, *itertools.accumulate(len(line) + 1 for line in self.lines)]

    def place(self, record: Mapping[str, object], where: str = "") -> Place:
        """Read where one record of an answer says it stands.

        Returns:
            Its line and its column.

        Raises:
            UndecodableError: either is no integer, or the file has no
                such place.

        """
        line = decoded.as_int(record.get("line"), f"{where}line")
        column = decoded.as_int(record.get("column"), f"{where}column")
        # A value of nothing at all stands past its line's last character.
        if not (
            0 < line <= len(self.lines) and 0 < column <= len(self.lines[line - 1]) + 1
        ):
            raise decoded.UndecodableError(
                f"{where}line {line}, column {column} is no place in the file"
            )
        return line, column

    def form(self, place: Place, *, empty: bool = False) -> _Form:
        """Read how the scalar standing at a place is written.

        An `empty` one is written with nothing at all, and stands where its
        anchor, its tag or its key's colon does: what follows is another
        node's.

        Returns:
            Its form.

        """
        line, column = place
        at = self.starts[line - 1] + column - 1
        # Its every part can be empty, so the first match is at the place.
        opened = next(SCALAR.finditer(self.text, at, at if empty else len(self.text)))
        start, end = opened.span("held")
        return _Form(
            style=STYLES.get(self.text[start:end][:1], ""),
            line=bisect.bisect(self.starts, start),
            last=bisect.bisect(self.starts, end),
            span=range(start, end),
        )

    def rest(self, form: _Form) -> str:
        """Read what is left of the line a scalar ends, past its quotes.

        Returns:
            The rest of the line, a plain scalar's own text in it.

        """
        return self.lines[form.last - 1][form.span.stop - self.starts[form.last - 1] :]

    def anchored(self, at: Place, anchors: Mapping[str, list[Place]]) -> Place:
        """Find where the value at a place is written.

        Returns:
            For an alias, the place of the last anchor of its name above
            it; any other value's own.

        Raises:
            UndecodableError: yq names no such anchor.

        """
        line, column = at
        opened = ALIAS.match(self.text, self.starts[line - 1] + column - 1)
        if opened is None:
            return at
        named = anchors.get(opened["name"], [])
        above = named[: bisect.bisect(named, at)]
        if not above:
            raise decoded.UndecodableError(f"no anchor stands above {opened[0]}")
        return above[-1]


def _empty(record: Mapping[str, object], text: str) -> bool:
    """Say whether the scalar of one record is written with nothing at all.

    Returns:
        True for one with no text and no quote, `|` or `>` to hold it.

    """
    style = decoded.as_str(record.get("style"), "style")
    return not text and style in UNQUOTED


def _agreed(text: str, subject: str) -> str:
    """Refuse a text whose lines YAML and git count two ways (#3566).

    Returns:
        The text.

    Raises:
        UndecodableError: it holds a character that ends a line in YAML
            alone, named with git's line; the subject is the caller's.

    """
    found = BREAK.search(text)
    if found is None:
        return text
    line = len(decoded.lines(text[: found.end()]))
    raise decoded.UndecodableError(
        f"line {line} holds a U+{ord(found[0]):04X}, which ends a line in YAML"
        " and not in git",
        subject=subject,
    )


def text_file(path: Path | str) -> str:
    """Read a workflow's or an action's text, as yq is given it.

    Returns:
        The text, in which a line YAML's readers number is git's, with no
        byte order mark.

    Raises:
        UndecodableError: the file cannot be read, in the system's
            words, is not UTF-8, or holds what `_agreed` refuses; the
            subject is the file.

    """
    try:
        text = decoded.text_file(Path(path)).removeprefix("\ufeff")
    except OSError as err:
        raise decoded.UndecodableError(str(err), subject=str(path)) from None
    return _agreed(text, str(path))


def _only[T](answers: list[T]) -> T:
    """Take the answer of a file that is to be one YAML document.

    Returns:
        The one document's answer.

    Raises:
        UndecodableError: the file holds several, or yq answered nothing.

    """
    if len(answers) != 1:
        raise decoded.UndecodableError(
            f"holds {len(answers)} YAML documents, and a workflow or an action is one"
        )
    return answers[0]


def _answer(argv: list[str], source: bytes, subject: str) -> bytes:
    """Start yq, with `source` as its standard input.

    Returns:
        What it printed.

    Raises:
        UndecodableError: yq failed, in its own words; the subject is
            the file the caller names, or empty.

    """
    done = subprocess.run([pinned.tool("yq"), *argv], input=source, capture_output=True)
    if done.returncode != 0:
        message = (
            decoded.shown_text(done.stderr).strip() or f"yq exited {done.returncode}"
        )
        raise decoded.UndecodableError(message, subject=subject)
    return done.stdout


def _every[T](
    expression: str,
    text: str,
    subject: str,
    narrow: Callable[[list[object], list[str]], T],
) -> T:
    """Evaluate one yq expression over each YAML document of a text.

    `narrow` is given each document's answer, an empty text being one
    document, and the text's lines, a last line break opening none. Text
    yq cannot parse is `_answer`'s refusal, on the same subject.

    Returns:
        What `narrow` reads of the answers.

    Raises:
        UndecodableError: the answer is not of `narrow`'s shape; the
            subject is the caller's.

    """
    # -I=0 is no indent: each document's answer is one line.
    printed = _answer(["-o=json", "-I=0", expression, "-"], text.encode(), subject)
    try:
        answers = [decoded.load_json(line) for line in decoded.lines(printed)]
        return narrow(answers, decoded.lines(text))
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(str(err), subject=subject) from None


def _yq[T](
    expression: str, path: Path | str, narrow: Callable[[object, list[str]], T]
) -> T:
    """Evaluate one yq expression over a file of one document.

    A file of several is an UndecodableError on the file, as is one
    `_every` refuses.

    Returns:
        What `narrow` reads of the answer and the file's lines.

    """
    return _every(
        expression,
        text_file(path),
        str(path),
        lambda answers, lines: narrow(_only(answers), lines),
    )


def document(path: Path | str) -> dict[str, object]:
    """Read a workflow or an action file.

    A file yq cannot parse, or one holding no mapping, is an
    UndecodableError on the file, never an empty document.

    Returns:
        The file's top-level mapping, keys in file order.

    """
    return _document(text_file(path), str(path))


def load_document(source: bytes) -> dict[str, object]:
    """Read a workflow's or an action's bytes, for what is not a file here.

    They are refused as `document()` refuses a file's, with no subject:
    what the bytes are is the caller's to say, as with `decoded`'s
    loaders.

    Returns:
        The top-level mapping, keys in the order written.

    """
    return _document(_agreed(decoded.load_text(source), ""), "")


def _document(text: str, subject: str) -> dict[str, object]:
    """Read the one mapping a text holds.

    Returns:
        The mapping.

    """
    return _every(
        ".",
        text,
        subject,
        lambda answers, _lines: decoded.as_object(_only(answers), "the document"),
    )


def jobs(document: dict[str, object]) -> dict[str, dict[str, object]]:
    """Read a workflow's jobs.

    Returns:
        Job id to the job's mapping, in file order.

    """
    found = decoded.as_object(document.get("jobs", {}), "jobs")
    return {key: decoded.as_object(job, f"jobs.{key}") for key, job in found.items()}


def steps(job: dict[str, object]) -> list[dict[str, object]]:
    """Read a job's steps, or an action's `runs`.

    A job with no `steps`, a reusable-workflow caller, has none.

    Returns:
        Each step's mapping, in order; `with` is a mapping of its own.

    """
    found = decoded.as_array(job.get("steps", []), "steps")
    return [decoded.as_object(step, f"steps[{i}]") for i, step in enumerate(found)]


def events(document: dict[str, object]) -> dict[str, object]:
    """Read the events a workflow's `on` names, in any of its three forms.

    Returns:
        Each event to its configuration, an empty mapping where it has
        none; an action, which has no `on`, names no event, and nor does
        an `on` with no value.

    """
    on = document.get("on")
    if on is None:
        return {}
    if isinstance(on, str):
        return {on: {}}
    if decoded.is_strings(on):
        return {event: {} for event in on}
    named = decoded.as_object(on, "on")
    return {event: {} if held is None else held for event, held in named.items()}


def _grants(stated: object) -> Mapping[str, str]:
    """Read what one `permissions` block grants.

    `write-all` and `read-all` are the scopes they grant (SHORTHANDS); a
    scope that is not named is granted nothing.

    Returns:
        Each scope named to its level (`write`, `read` or `none`); empty
        for `permissions: {}`, which grants nothing, and for one with no
        value, which GitHub refuses to run.

    """
    if stated is None:
        return {}
    if isinstance(stated, str) and stated in SHORTHANDS:
        return SHORTHANDS[stated]
    return {
        scope: decoded.as_str(level, f"permissions.{scope}")
        for scope, level in decoded.as_object(stated, "permissions").items()
    }


def held(document: dict[str, object]) -> dict[str, Mapping[str, str]]:
    """Read what each job of a workflow holds.

    A job holds what its own `permissions` grant, or the workflow's
    where it states none.

    Returns:
        Job id to each scope named and its level, in file order; empty
        for a workflow with no job.

    Raises:
        UndecodableError: a job states none and neither does the
            workflow, so the file does not say what the job holds: it is
            the repository's or the organisation's default.

    """
    found: dict[str, Mapping[str, str]] = {}
    for name, job in jobs(document).items():
        holder = job if "permissions" in job else document
        if "permissions" not in holder:
            raise decoded.UndecodableError(
                f"jobs.{name} states no permissions, and neither does the workflow"
            )
        found[name] = _grants(holder["permissions"])
    return found


def _labels(value: object, where: str) -> list[str]:
    """Read one label, or a list of them.

    Returns:
        The labels, in the order written.

    """
    if isinstance(value, str):
        return [value]
    found = decoded.as_array(value, where)
    return [decoded.as_str(label, f"{where}[{i}]") for i, label in enumerate(found)]


def runs_on(job: dict[str, object]) -> RunsOn | None:
    """Read a job's `runs-on`: a label, a list of them, or a group and labels.

    Returns:
        What it names, or None for a job that has no `runs-on`, a
        reusable-workflow caller.

    """
    if "runs-on" not in job:
        return None
    named = job["runs-on"]
    if named is None:
        return RunsOn(None, [])
    if not decoded.is_object(named):
        return RunsOn(None, _labels(named, "runs-on"))
    return RunsOn(
        _optional(named.get("group"), "runs-on.group"),
        _labels(named.get("labels", []), "runs-on.labels"),
    )


def _optional(value: object, where: str) -> str | None:
    """Narrow a decoded value to a string, or None where it is absent.

    Returns:
        The string, or None.

    """
    return None if value is None else decoded.as_str(value, where)


def runs(path: Path | str) -> list[Run]:
    """Read every `run:` value in a workflow or an action file.

    A file yq cannot parse is refused as `document()` refuses it.

    Returns:
        One record per value, in file order.

    """
    return _yq(RUNS, path, _runs)


def _runs(answer: object, lines: list[str]) -> list[Run]:
    """Read yq's answer to RUNS, one record per value written.

    A step an alias names is its anchor's, given once. A value that is an
    alias gives its script where that is written, and where a step before
    it has given that, is an `alias` record of its own.

    Returns:
        One Run per record, in file order. An answer not of RUNS's shape
        is `decoded`'s refusal, naming where.

    """
    source = _Source(lines)
    read = decoded.as_object(answer, "the answer")
    anchors: dict[str, list[Place]] = {}
    for i, raw in enumerate(decoded.as_array(read.get("anchors"), "anchors")):
        anchor = decoded.as_object(raw, f"anchors[{i}]")
        name = decoded.as_str(anchor.get("name"), f"anchors[{i}].name")
        anchors.setdefault(name, []).append(source.place(anchor, f"anchors[{i}]."))
    found: dict[Place, dict[str, object]] = {}
    for i, raw in enumerate(decoded.as_array(read.get("runs"), "runs")):
        record = decoded.as_object(raw, f"runs[{i}]")
        found.setdefault(source.place(record), record)
    out: dict[Place, Run] = {}
    for at, record in found.items():
        written = source.anchored(at, anchors)
        alias = written in out
        place = at if alias else written
        text = decoded.as_str(record.get("run"), "run")
        form = source.form(place, empty=_empty(record, text))
        run = Run(
            line=form.line,
            style=form.style,
            text="" if decoded.as_bool(record.get("null"), "null") else text,
            name=_optional(record.get("name"), "name"),
            shell=_optional(record.get("shell"), "shell"),
            path=decoded.as_str(record.get("path"), "path"),
            alias=alias,
        )
        # A value a step has given by an alias is not given again by its own.
        out.setdefault(place, run)
    return [out[place] for place in sorted(out)]


def remarks(path: Path | str) -> list[Remark]:
    """Read every comment of a file, where it stands.

    The text says where: a comment opens at a `#` that starts its line
    or follows a blank, outside every quoted and every block scalar, and
    yq says where those are. yq is the check on it: each comment it
    reads is one the text holds, and none is left over, or the file is
    refused. A line of a `run:` value is no comment, whatever it opens
    with. A file yq cannot parse is refused as `document()` refuses it.

    Returns:
        One record per comment, in file order.

    """
    return _yq(REMARKS, path, _remarks)


def _indent(line: str) -> int:
    """Count the spaces a line opens with.

    Returns:
        How many.

    """
    return len(line) - len(line.lstrip(" "))


def _block(lines: list[str], header: int, value: str) -> range:
    """Find the lines of one block scalar, from the line of its header.

    Its content is indented as its first line is, less the spaces that
    line keeps in the value, and it ends before the first line indented
    less.

    Returns:
        The numbers of its lines; none for a block that holds no text,
        which hides no comment.

    """
    kept = [line for line in decoded.lines(value) if line.strip()]
    held = [n for n in range(header, len(lines)) if lines[n].strip()]
    if not kept or not held:
        return range(header, header)
    margin = _indent(lines[held[0]]) - _indent(kept[0])
    ends = (n for n in held if _indent(lines[n]) < margin)
    return range(header + 1, next(ends, len(lines)) + 1)


def _remark(lines: list[str], line: int, column: int) -> Remark:
    """Build the record of the comment whose `#` stands at a place.

    Returns:
        The Remark.

    """
    after: Literal["blank", "line", "end"] = "end"
    if line < len(lines):
        after = "line" if lines[line].strip() else "blank"
    before, text = lines[line - 1][: column - 1], lines[line - 1][column:]
    return Remark(line, column, text.strip(), not before.strip(), after)


def _found(source: _Source, scalars: list[object]) -> list[Remark]:
    """Find every comment a file's text holds.

    Returns:
        One Remark per comment, in file order.

    """
    lines = source.lines
    quoted: set[int] = set()
    inside: set[int] = set()
    for i, raw in enumerate(scalars):
        record = decoded.as_object(raw, f"scalars[{i}]")
        form = source.form(source.place(record, f"scalars[{i}]."))
        value = decoded.as_str(record.get("text"), f"scalars[{i}].text")
        if form.style in {"literal", "folded"}:
            inside.update(_block(lines, form.line, value))
        else:
            quoted.update(form.span)
    return [
        _remark(lines, number, at[0] + 1)
        for number, line in enumerate(lines, start=1)
        if number not in inside
        and (
            at := [
                one.start()
                for one in OPENS.finditer(line)
                if source.starts[number - 1] + one.start() not in quoted
            ]
        )
    ]


def _said(comments: Iterable[str]) -> Counter[str]:
    """Put comments in the one form the text's and yq's are compared in.

    yq does not say whether it took a `# ` off a line, so every `#` a
    comment opens with is left out, and a comment of nothing else.

    Returns:
        What the comments say, counted.

    """
    return Counter(filter(None, (line.lstrip("# \t").rstrip() for line in comments)))


def _remarks(answer: object, lines: list[str]) -> list[Remark]:
    """Read a file's comments from its lines and yq's answer to REMARKS.

    Returns:
        One Remark per comment, in file order.

    Raises:
        UndecodableError: the text holds a comment yq does not read, or
            yq reads one it does not hold, each named; or the answer is
            not of REMARKS's shape.

    """
    read = decoded.as_object(answer, "remarks")
    found = _found(_Source(lines), decoded.as_array(read.get("scalars"), "scalars"))
    ours = _said(remark.text for remark in found)
    theirs = _said(
        line
        for i, comment in enumerate(decoded.as_array(read.get("comments"), "comments"))
        for line in decoded.lines(decoded.as_str(comment, f"comments[{i}]"))
    )
    if ours != theirs:
        raise decoded.UndecodableError(
            f"its comments and yq's differ: {[*(ours - theirs).elements()]} only"
            f" in the text, {[*(theirs - ours).elements()]} only in yq's"
        )
    return found


def nodes(path: Path | str) -> list[Node]:
    """Read where every key and value of a file stands.

    A file yq cannot parse is refused as `document()` refuses it.

    Returns:
        One record per key and per value, in file order.

    """
    return _yq(NODES, path, _nodes)


def _dashed(lines: list[str], line: int, column: int) -> Place | None:
    """Find the `-` that an item of a sequence opens at.

    The item may start on a later line than its `-`, below blank lines
    and comments.

    Returns:
        The line and the column of the `-`; None for an item of a flow
        sequence, which has none.

    """
    before = lines[line - 1][: column - 1]
    for number in range(line, 0, -1):
        opened = OPENS.search(before)
        ahead = before[: opened.start() if opened else None].rstrip()
        if ahead:
            return (number, len(ahead)) if DASH.fullmatch(ahead) else None
        before = lines[number - 2]
    return None


def _nodes(answer: object, lines: list[str]) -> list[Node]:
    """Read yq's answer to NODES, one record per key and per value.

    Returns:
        One Node per record, in the answer's order.

    """
    source = _Source(lines)
    out = []
    for i, raw in enumerate(decoded.as_array(answer, "nodes")):
        record = decoded.as_object(raw, f"nodes[{i}]")
        place = source.place(record)
        if decoded.as_bool(record.get("item"), "item"):
            place = _dashed(lines, *place) or place
        out.append(
            Node(
                *place,
                path=decoded.as_str(record.get("path"), "path"),
                key=decoded.as_bool(record.get("key"), "key"),
            )
        )
    return out


def uses(path: Path | str) -> list[Uses]:
    """Read every `uses:` of a workflow's jobs and steps, or an action's steps.

    A file yq cannot parse is refused as `document()` refuses it, and so
    is a workflow or an action of several documents. A file that is
    neither, an empty one, a list, or one of several documents, has none.

    Returns:
        One record per job or step that has one, in file order.

    """
    return _every(USES, text_file(path), str(path), _uses)


def _comment(rest: str, said: str) -> str:
    """Put the comment yq reads beside a scalar in a Remark's one form.

    `rest` is the line it ends, past what the scalar holds. yq does not
    say whether it took a `# ` off, and gives one beside the scalar's
    anchor as well, on a line above.

    Returns:
        What follows the comment's `#` and the blanks after it; empty
        where the line has none that yq reads.

    """
    beside = _said([said.rpartition("\n")[2]])
    if not beside:
        return ""
    texts = (rest[one.end() :].strip() for one in OPENS.finditer(rest))
    return next((text for text in texts if _said([text]) == beside), "")


def _uses(answers: list[object], lines: list[str]) -> list[Uses]:
    """Read yq's answers to USES, one record per job or step.

    Returns:
        One Uses per record, in the answer's order. An answer not of
        USES's shape, and a workflow or an action that is one of several
        documents, is an UndecodableError.

    """
    found = [
        decoded.as_object(answer, f"answers[{i}]") for i, answer in enumerate(answers)
    ]
    if not any(decoded.as_bool(one.get("workflow"), "workflow") for one in found):
        return []
    source = _Source(lines)
    records = decoded.as_array(_only(found).get("uses"), "uses")
    out = []
    for i, raw in enumerate(records):
        record = decoded.as_object(raw, f"uses[{i}]")
        path = decoded.as_str(record.get("path"), "path")
        reference = decoded.as_str(record.get("uses"), f"{path}/uses")
        form = source.form(source.place(record), empty=_empty(record, reference))
        comment = decoded.as_str(record.get("comment"), "comment")
        out.append(
            Uses(
                line=form.line,
                start=decoded.as_int(record.get("start"), "start"),
                path=path,
                reference=reference,
                comment=_comment(source.rest(form), comment),
                written=lines[form.line - 1],
                holder=decoded.as_object(record.get("holder"), "holder"),
            )
        )
    return out


def scalars(path: Path | str) -> list[Scalar]:
    """Read every scalar of a file, its keys included and no comment.

    A file yq cannot parse is refused as `document()` refuses it.

    Returns:
        One record per scalar, in file order.

    """
    return _yq(SCALARS, path, _scalars)


def _scalars(answer: object, lines: list[str]) -> list[Scalar]:
    """Read yq's answer to SCALARS, one record per scalar.

    Returns:
        One Scalar per record, in the answer's order.

    """
    source = _Source(lines)
    out = []
    for i, raw in enumerate(decoded.as_array(answer, "scalars")):
        record = decoded.as_object(raw, f"scalars[{i}]")
        text = decoded.as_str(record.get("text"), "text")
        form = source.form(source.place(record), empty=_empty(record, text))
        out.append(
            Scalar(
                line=form.line,
                path=decoded.as_str(record.get("path"), "path"),
                key=decoded.as_bool(record.get("key"), "key"),
                style=form.style,
                text=text,
            )
        )
    return out


def block(mapping: dict[str, object]) -> str:
    """Write a mapping as block YAML, its keys in order.

    A yq that fails is `_answer`'s refusal.

    Returns:
        The YAML, ending in a newline.

    """
    source = json.dumps(mapping).encode()
    return _answer(["-p=json", "-o=yaml", BLOCK], source, "").decode()
