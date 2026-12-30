r"""List the mutants StrykerJS would make, running no test (#2996).

StrykerJS names its mutants in the report of a run, and a run whose
tests reach none of the mutated files writes no report. So the
TypeScript mutation leg asks first: `stryker serve stdio` speaks the
mutation server protocol, and its `discover` method instruments the
files it is given and answers with every mutant, running no test and
leaving the tree unchanged (measured, 10.1.1).

THE EXCHANGE is two JSON-RPC 2.0 requests, `configure` (the config's
path) and `discover` (the files, each whole or by its lines, or no
`files` for every file of the config's `mutate` list), and an answer to
each, every message framed `Content-Length: <n>\r\n\r\n`. The requests
are known before the server starts, so they are its standard input as a
file, and no pipe to it can fill or break. The server does not end when
its input does, so this ends it, whatever it answered: it has nothing to
write back.

WHAT IT ANSWERS IS INPUT, read through belt/decoded.py. An error, an
answer to another request, a header or a mutant of another shape and a
server that ends without answering are each refused by name. What the
server logs, on its standard error, is copied to the job's log when it has
ended, and handed on with the answer: it is where a plugin speaks
(belt/stryker_dealt.mjs, #3154). It is written to a file, which Node waits
for, so what was logged before the answer is there when the answer is.

`mutants` reads a `files` object of the schema the listing and a run's
report share, so one mutant is the same `Mutant` wherever it is read.

Imported, never run; stdlib only.
"""

import io
import json
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from typing import IO, NamedTuple

from belt import decoded, findings, workflow_command

# What a run or a listing is asked to mutate: each file and the lines of
# it, or no lines for the whole of it. StrykerJS mutates those of them that
# the config's `mutate` list holds.
type Selection = Mapping[str, Sequence[range]]
# What comes before each message: how long it is, under a gigabyte, since a
# read makes room for all of it first, and an empty line.
HEADER = re.compile(rb"Content-Length: (\d{1,9})\r\n\r\n")
# What minimatch reads as syntax; each is written as a class of it alone.
SYNTAX = re.compile(r"[*?\[({]")
# What no pattern names literally: StrykerJS reads a backslash as a `/`, and
# braces that hold a comma are a list to minimatch, a class in them or not.
UNNAMEABLE = re.compile(r"\\|\{.*,.*\}", re.DOTALL)


class Mutant(NamedTuple):
    """One change StrykerJS makes: what tells it from every other.

    Ordered as a reader meets them: by file, then by place.
    """

    path: str
    line: int
    column: int
    end_line: int
    end_column: int
    mutator: str
    replacement: str


# Each mutant, and why its site excludes it: None where it does not, ""
# where it gives no reason.
type Listing = dict[Mutant, str | None]


def literal(path: str) -> str:
    """Spell a file so that StrykerJS reads its name literally.

    A backslash escapes nothing there: StrykerJS makes each one a `/`
    before minimatch reads the pattern (`normalizeFileName`, 10.1.1). The
    `./` keeps a name's own `!` from beginning an entry of `mutate`, where
    StrykerJS reads an exclusion.

    Returns:
        The name after `./`, each character of minimatch's syntax in a class
        of its own.

    Raises:
        findings.RefusedError: no pattern names the file.

    """
    if UNNAMEABLE.search(path):
        raise findings.RefusedError(
            f"{path}: no pattern of StrykerJS's names this file (braces that hold a"
            " comma, or a backslash)"
        )
    return f"./{SYNTAX.sub(r'[\g<0>]', path)}"


def read_mutant(path: str, mutant: dict[str, object], where: str) -> Mutant:
    """Decode what tells one mutant from every other.

    Returns:
        The mutant.

    """
    location = decoded.as_object(mutant.get("location"), f"{where}.location")
    start = decoded.as_object(location.get("start"), f"{where}.location.start")
    end = decoded.as_object(location.get("end"), f"{where}.location.end")
    return Mutant(
        path,
        line=decoded.as_int(start.get("line"), f"{where}.location.start.line"),
        column=decoded.as_int(start.get("column"), f"{where}.location.start.column"),
        end_line=decoded.as_int(end.get("line"), f"{where}.location.end.line"),
        end_column=decoded.as_int(end.get("column"), f"{where}.location.end.column"),
        mutator=decoded.as_str(mutant.get("mutatorName"), f"{where}.mutatorName"),
        replacement=decoded.as_str(mutant.get("replacement"), f"{where}.replacement"),
    )


def mutants(files: object) -> Iterator[tuple[Mutant, dict[str, object], str]]:
    """Read every mutant of a `files` object, a listing's or a report's.

    Yields:
        The mutant, the object it was read from, and where that is.

    """
    for path, entry in decoded.as_object(files, "files").items():
        file = f'files["{path}"]'
        listed = decoded.as_object(entry, file).get("mutants")
        for index, item in enumerate(decoded.as_array(listed, f"{file}.mutants")):
            where = f"{file}.mutants[{index}]"
            mutant = decoded.as_object(item, where)
            yield read_mutant(path, mutant, where), mutant, where


def excluded(mutant: dict[str, object], where: str) -> str | None:
    """Read why a listed mutant's site excludes it.

    Returns:
        The reason, "" for none given, or None where it is to be judged.

    Raises:
        decoded.UndecodableError: it has a status no listing gives.

    """
    status = mutant.get("status")
    if status is None:
        return None
    if status != "Ignored":
        raise decoded.UndecodableError(f"{where}.status is not Ignored: {status!r}")
    reason = mutant.get("statusReason")
    return "" if reason is None else decoded.as_str(reason, f"{where}.statusReason")


def read_listing(files: object) -> Listing:
    """Decode the `files` a server's `discover` answered with.

    Returns:
        Every mutant of every file.

    """
    return {mutant: excluded(value, where) for mutant, value, where in mutants(files)}


def request(number: int, method: str, params: dict[str, object]) -> bytes:
    """Frame one JSON-RPC request.

    Returns:
        The message, its length before it.

    """
    message: dict[str, object] = {
        "jsonrpc": "2.0",
        "id": number,
        "method": method,
        "params": params,
    }
    body = json.dumps(message).encode()
    return b"Content-Length: %d\r\n\r\n%b" % (len(body), body)


def named(path: str, runs: Sequence[range]) -> list[dict[str, object]]:
    """Name one file to `discover`, whole or once per run of its lines.

    A range's end is exclusive in the protocol, so lines a to b end where
    line b + 1 begins.

    Returns:
        The file's entries.

    """
    file: dict[str, object] = {"path": literal(path)}
    return [
        file
        | {
            "range": {
                "start": {"line": run.start, "column": 1},
                "end": {"line": run.stop, "column": 1},
            }
        }
        for run in runs
    ] or [file]


def answer(server: IO[bytes], number: int) -> dict[str, object]:
    """Read the server's answer to one request.

    Returns:
        Its `result`.

    Raises:
        findings.RefusedError: the server ended, framed its message
            another way, answered another request, or refused this one.

    """
    header = server.readline() + server.readline()
    if not header:
        raise findings.RefusedError("it ended before it answered")
    length = HEADER.fullmatch(header)
    if length is None:
        raise findings.RefusedError(f"its message does not begin as one: {header!r}")
    body = server.read(int(length[1]))
    message = decoded.as_object(decoded.load_json(body), "its answer")
    if message.get("id") != number:
        raise findings.RefusedError(
            f"it answered request {message.get('id')!r}, not {number}"
        )
    if "error" in message:
        error = decoded.as_object(message["error"], "its error")
        why = decoded.as_str(error.get("message"), "its error.message")
        raise findings.RefusedError(f"it refused: {why}")
    return decoded.as_object(message.get("result"), "its result")


def exchange(stryker: str, requests: IO[bytes], log: IO[bytes]) -> object:
    """Hold the exchange with a server, and end it however that goes.

    Returns:
        The `files` of its answer to the second request, `discover`.

    """
    with subprocess.Popen(
        [stryker, "serve", "stdio"],
        stdin=requests,
        stdout=subprocess.PIPE,
        stderr=log,
    ) as server:
        try:
            said = server.stdout or io.BytesIO()
            answer(said, 1)
            return answer(said, 2).get("files")
        finally:
            server.kill()


class Discovered(NamedTuple):
    """What a server answered a listing with, and what it logged."""

    # The `files` of its answer, for `read_listing`.
    files: object
    log: str


def discover(stryker: str, config: str, selection: Selection | None) -> Discovered:
    """Ask StrykerJS for every mutant of a selection, or of its `mutate` list.

    `stryker` is the repository's own command, and `config` the config
    it reads.

    Returns:
        The server's answer.

    Raises:
        findings.RefusedError: it could not be started, or gave no
            answer that reads.

    """
    asked: dict[str, object] = {}
    if selection is not None:
        asked["files"] = [
            entry for path, runs in selection.items() for entry in named(path, runs)
        ]
    with tempfile.TemporaryFile() as requests, tempfile.TemporaryFile() as log:
        requests.write(request(1, "configure", {"configFilePath": config}))
        requests.write(request(2, "discover", asked))
        requests.seek(0)
        try:
            files = exchange(stryker, requests, log)
        except (OSError, findings.RefusedError) as err:
            raise findings.RefusedError(
                f"`{stryker} serve stdio` did not list the mutants: {err}"
            ) from err
        finally:
            log.seek(0)
            said = log.read().decode(errors="replace")
            workflow_command.say_lines(said, stream=sys.stderr)
    return Discovered(files, said)
