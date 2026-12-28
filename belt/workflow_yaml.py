"""Read a workflow or an action through yq, the belt's one YAML parser (#1840).

Every law that reads a workflow reads it here. Before this module each
test file carried its own reader, a guess at the grammar made line by
line from indentation, and each guess was wrong somewhere: a `needs:`
list read as steps, a single-quoted `run:` kept its quotes, and a step
whose block header carried a comment was read by no law (#1837). yq
is pinned in the belt (`mise/config.toml`), so every reader parses the
same YAML the same way, and a file it cannot parse is refused by name,
never read as empty.

- `document(path)` is the file as yq decodes it, JSON-shaped.
- `jobs(document)` is its `jobs` mapping, in file order.
- `steps(job)` is a job's `steps`, each the mapping YAML holds.
- `runs(path)` is one record per `run:` value: where it is, how it was
  written, and the text bash receives after folding and chomping.
- `comments(path)` is each job id's own comments, the lines above it
  and those yq leaves below it, in file order: where a `# phase:`
  marker is read (#2191).
- `block(mapping)` is the other direction: a mapping written as block
  YAML (#3442).

stdlib plus the yq binary on PATH.
"""

import json
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING

from belt import decoded

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# Every step holding a scalar `run` value: a workflow job's step, a
# composite action's step, in block or flow style, under a quoted key
# or through an alias. A step is a mapping two below a `steps` key, so
# `defaults: run:` (a mapping, not a command) and an action input named
# `run` under `with:` are left out (#1861). The text is the value with
# its aliases resolved (explode) and read through to_string, so a value
# YAML reads as a boolean or a number (`run: true`, `run: 1.10`, or an
# alias of one) is the text written, as GitHub runs it; a null (`run:`,
# `run: ~`) is no command, and its text is empty. `style` and `kind`
# are the node as written, read before the text.
RUNS = """[.. | select(tag == "!!map" and has("run"))
  | select((path | length) >= 2) | select((path | .[-2]) == "steps")
  | select((.run | kind) == "scalar" or (.run | kind) == "alias")
  | {"line": (.run | line), "style": (.run | style),
     "kind": (.run | kind), "shell": .shell, "name": .name,
     "path": (path | join("/")),
     "run": (.run | explode(.)
       | if tag == "!!null" then "" else to_string end)}]"""


# Each job id's comments: the head comment yq attaches to the key (the
# lines above it, `# ` taken off each, a blank line as an empty one)
# and its foot comment (lines yq leaves below a job, as after the last).
COMMENTS = """[(.jobs // {}) | keys | .[]
  | {"id": ., "head": headComment, "foot": footComment}]"""

# A mapping as block YAML: every style yq read dropped, so each value is
# plain or quoted as it needs, then a long string folded onto lines of
# its own, which the org's line caps would refuse beside its key.
BLOCK = '... style="" | (.. | select(tag == "!!str" and length > 80)) style="folded"'


@dataclass(frozen=True)
class Comments:
    """One job id's comments, each a list of lines as yq reads them."""

    job: str
    head: list[str]
    foot: list[str]


@dataclass(frozen=True)
class Run:
    """One `run:` value, as yq reads it.

    `line` is the value's own line (a block's header), `style` how it
    was written (`literal`, `folded`, `single`, `double`, or empty for
    plain), `text` what bash receives, `path` the `/`-joined path to the
    mapping holding it, and `alias` whether the value is `*name`.
    """

    line: int
    style: str
    text: str
    name: str | None
    shell: str | None
    path: str
    alias: bool


def _answer(argv: list[str], source: bytes | None, subject: str) -> bytes:
    """Start yq, with `source` as its standard input where it reads one.

    Returns:
        What it printed.

    Raises:
        UndecodableError: yq failed, in its own words; the subject is
            the file the caller names, or empty.

    """
    done = subprocess.run(["yq", *argv], input=source, capture_output=True)
    if done.returncode != 0:
        message = done.stderr.decode().strip() or f"yq exited {done.returncode}"
        raise decoded.UndecodableError(message, subject=subject)
    return done.stdout


def _yq[T](expression: str, path: Path | str, narrow: Callable[[object], T]) -> T:
    """Evaluate one yq expression over one file, and narrow its answer.

    A file yq cannot read is `_answer`'s refusal, the file its subject.

    Returns:
        What `narrow` reads of the answer.

    Raises:
        UndecodableError: the answer is not of `narrow`'s shape; the
            subject is the file.

    """
    answer = _answer(["-o=json", expression, str(path)], None, str(path))
    try:
        return narrow(decoded.load_json(answer))
    except decoded.UndecodableError as err:
        raise decoded.UndecodableError(str(err), subject=str(path)) from None


def document(path: Path | str) -> dict[str, object]:
    """Read a workflow or an action file.

    A file yq cannot parse, or one holding no mapping, is an
    UndecodableError on the file, never an empty document.

    Returns:
        The file's top-level mapping, keys in file order.

    """
    return _yq(".", path, lambda value: decoded.as_object(value, "the document"))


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
    return _yq(RUNS, path, records)


def records(answer: object) -> list[Run]:
    """Read yq's answer to RUNS, one record per value.

    Returns:
        One Run per record, in the answer's order. An answer not of
        RUNS's shape is `decoded`'s refusal, naming where.

    """
    out = []
    for i, raw in enumerate(decoded.as_array(answer, "runs")):
        record = decoded.as_object(raw, f"runs[{i}]")
        out.append(
            Run(
                line=decoded.as_int(record.get("line"), "line"),
                style=decoded.as_str(record.get("style"), "style"),
                text=decoded.as_str(record.get("run"), "run"),
                name=_optional(record.get("name"), "name"),
                shell=_optional(record.get("shell"), "shell"),
                path=decoded.as_str(record.get("path"), "path"),
                alias=record.get("kind") == "alias",
            )
        )
    return out


def _lines(comment: str) -> list[str]:
    """Split one comment yq read into its lines.

    Returns:
        Its lines; none for no comment.

    """
    return comment.split("\n") if comment else []


def comments(path: Path | str) -> list[Comments]:
    """Read each job id's comments in a workflow.

    A file yq cannot parse is refused as `document()` refuses it.

    Returns:
        One record per job, in file order.

    """
    return _yq(COMMENTS, path, _comments)


def _comments(answer: object) -> list[Comments]:
    """Read yq's answer to COMMENTS, one record per job.

    Returns:
        One Comments per record, in the answer's order.

    """
    out = []
    for i, raw in enumerate(decoded.as_array(answer, "comments")):
        record = decoded.as_object(raw, f"comments[{i}]")
        out.append(
            Comments(
                job=decoded.as_str(record.get("id"), "id"),
                head=_lines(decoded.as_str(record.get("head"), "head")),
                foot=_lines(decoded.as_str(record.get("foot"), "foot")),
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
