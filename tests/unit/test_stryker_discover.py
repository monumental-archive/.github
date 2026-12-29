"""The mutation server's client, against its recorded exchange (#2996).

`testdata/stryker-10.1.1-probe/` holds what StrykerJS 10.1.1's `serve
stdio` was sent and what it answered (`testdata/SOURCE.md`). A stub in
its place keeps what it is sent, logs one file of bytes, answers with
another and then waits, as the real server does, so a row ends only when
the client ends the server.
"""

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, stryker_discover
from belt.stryker_discover import Mutant

if TYPE_CHECKING:
    from tests.support import standins

RECORDED = Path(__file__).parents[1] / "testdata" / "stryker-10.1.1-probe"
CONFIG = "stryker.config.json"
SERVER = """#!/usr/bin/env bash
printf '%s\\n' "$*" > called
printf '%s\\n' "$$" > pid
cat > sent
cat logged >&2
cat received
exec sleep 600
"""


@pytest.fixture
def server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> str:
    """Work in a directory of its own, a stub of the server in it.

    Returns:
        The stub, as the client is given it.

    """
    monkeypatch.chdir(tmp_path)
    store.plant(tmp_path / "stryker", SERVER)
    Path("logged").touch()
    return "./stryker"


def recorded(part: str) -> bytes:
    """Read one side of the recorded exchange.

    Returns:
        The bytes, as they were on the stream.

    """
    exchange = decoded.load_json((RECORDED / "exchange.json").read_bytes())
    return decoded.as_str(decoded.as_object(exchange, "it")[part], part).encode()


def answering(*messages: dict[str, object]) -> None:
    """Plant what the stub answers, each message framed."""
    bodies = [json.dumps(message).encode() for message in messages]
    Path("received").write_bytes(
        b"".join(b"Content-Length: %d\r\n\r\n%b" % (len(b), b) for b in bodies)
    )


def test_the_recorded_exchange(server: str) -> None:
    """A line range, a whole file with a reasoned exclusion, and a file of types.

    The requests are the recorded ones to the byte, and the server is
    ended once it has answered.
    """
    Path("received").write_bytes(recorded("received"))
    files = stryker_discover.discover(
        server,
        CONFIG,
        {"src/grade.ts": [range(5, 8)], "src/site.ts": (), "src/types.ts": ()},
    )
    assert Path("sent").read_bytes() == recorded("sent")
    assert Path("called").read_text() == "serve stdio\n"
    with pytest.raises(ProcessLookupError):
        os.kill(int(Path("pid").read_text()), 0)
    grade, site = "src/grade.ts", "src/site.ts"
    compared = (5, 7, 5, 18)
    positive = (4, 10, 4, 17)
    assert stryker_discover.read_listing(files.files) == {
        Mutant(grade, *compared, "ConditionalExpression", "true"): None,
        Mutant(grade, *compared, "ConditionalExpression", "false"): None,
        Mutant(grade, *compared, "EqualityOperator", "score > 90"): None,
        Mutant(grade, *compared, "EqualityOperator", "score < 90"): None,
        Mutant(grade, 5, 20, 7, 4, "BlockStatement", "{}"): None,
        Mutant(grade, 6, 12, 6, 18, "StringLiteral", '""'): None,
        Mutant(site, 1, 57, 5, 2, "BlockStatement", "{}"): None,
        Mutant(site, 3, 15, 3, 20, "ArithmeticOperator", "a - b"): "probe reason",
        Mutant(site, *positive, "ConditionalExpression", "true"): None,
        Mutant(site, *positive, "ConditionalExpression", "false"): None,
        Mutant(site, *positive, "EqualityOperator", "sum >= 0"): None,
        Mutant(site, *positive, "EqualityOperator", "sum <= 0"): None,
    }


def test_a_file_is_named_literally_and_once_per_run_of_lines(server: str) -> None:
    """The server reads a path as a glob; each run of lines is an entry."""
    answering({"id": 1, "result": {}}, {"id": 2, "result": {"files": {}}})
    selection = {"src/[id].ts": [range(1, 2), range(4, 9)]}
    assert stryker_discover.discover(server, CONFIG, selection) == ({}, "")
    asked = Path("sent").read_bytes().split(b"\r\n\r\n")[-1]
    params = decoded.as_object(decoded.load_json(asked), "sent")["params"]
    path = "src/\\[id\\].ts"
    assert params == {
        "files": [
            {
                "path": path,
                "range": {
                    "start": {"line": first, "column": 1},
                    "end": {"line": after, "column": 1},
                },
            }
            for first, after in ((1, 2), (4, 9))
        ]
    }


def test_what_the_server_logs_is_the_jobs_log_and_the_callers(
    server: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A plugin speaks there (#3154); a byte that is no UTF-8 is replaced."""
    answering({"id": 1, "result": {}}, {"id": 2, "result": {"files": {}}})
    Path("logged").write_bytes(b"a plugin\xff\n")
    said = "a plugin\ufffd\n"
    assert stryker_discover.discover(server, CONFIG, {}) == ({}, said)
    assert capfd.readouterr() == ("", said)


def test_what_a_refused_server_logged_is_the_jobs_log(
    server: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Its own words on why are not lost with its answer."""
    answering({"id": 2})
    Path("logged").write_text("why\n")
    assert refused(server) == "it answered request 2, not 1"
    assert capfd.readouterr() == ("", "why\n")


def refused(server: str) -> str:
    """Ask a server whose answer does not read.

    Returns:
        Why the client refused it, the server ended.

    """
    with pytest.raises(findings.RefusedError) as raised:
        stryker_discover.discover(server, CONFIG, {"src/grade.ts": ()})
    with pytest.raises(ProcessLookupError):
        os.kill(int(Path("pid").read_text()), 0)
    said = str(raised.value)
    head = f"`{server} serve stdio` did not list the mutants: "
    assert said.startswith(head)
    return said.removeprefix(head)


def test_a_server_error_is_refused_in_its_words(server: str) -> None:
    """The recorded refusal of a config that is not there."""
    Path("received").write_bytes(recorded("refused"))
    assert refused(server) == (
        'it refused: Invalid config file "none.json". File does not exist!'
    )


@pytest.mark.parametrize(
    ("answers", "why"),
    [
        ([{"id": 2, "result": {}}], "it answered request 2, not 1"),
        ([{"result": {}}], "it answered request None, not 1"),
        ([{"id": 1}], "its result is not an object"),
        ([{"id": 1, "error": "no"}], "its error is not an object"),
        ([{"id": 1, "error": {"code": 0}}], "its error.message is not a string"),
    ],
    ids=["another", "unnumbered", "no-result", "bare-error", "wordless-error"],
)
def test_an_answer_of_another_shape_is_refused_by_name(
    answers: list[dict[str, object]], why: str, server: str
) -> None:
    """Each thing an answer must hold, missing or of another shape."""
    answering(*answers)
    assert refused(server) == why


@pytest.mark.parametrize(
    ("received", "why"),
    [
        (b"Hello\n\n", "its message does not begin as one: b'Hello\\n\\n'"),
        (
            b"Content-Length: 2\r\nX: y\r\n\r\n{}",
            "its message does not begin as one: b'Content-Length: 2\\r\\nX: y\\r\\n'",
        ),
        (
            b"Content-Length: 9999999999999999999\r\n\r\n{}",
            (
                "its message does not begin as one:"
                " b'Content-Length: 9999999999999999999\\r\\n\\r\\n'"
            ),
        ),
        (b"Content-Length: 2\r\n\r\n[]", "its answer is not an object"),
        (
            b"Content-Length: 2\r\n\r\n{]",
            (
                "Expecting property name enclosed in double quotes:"
                " line 1 column 2 (char 1)"
            ),
        ),
    ],
    ids=["no-header", "another-header", "too-long", "a-list", "not-json"],
)
def test_bytes_that_are_no_message_are_refused(
    received: bytes, why: str, server: str
) -> None:
    """A header of another form, and a body that is no JSON object."""
    Path("received").write_bytes(received)
    assert refused(server) == why


def test_a_server_that_ends_unanswered_is_refused(
    server: str, store: standins.Store
) -> None:
    """It answers the first request and dies: named, never waited for."""
    answering({"id": 1, "result": {}})
    store.plant(Path("stryker"), SERVER.removesuffix("exec sleep 600\n"))
    assert refused(server) == "it ended before it answered"


@pytest.mark.usefixtures("server")
def test_a_server_that_cannot_start_is_refused() -> None:
    """No such command: the system's words, never a traceback."""
    with pytest.raises(findings.RefusedError) as raised:
        stryker_discover.discover("./none", CONFIG, {})
    assert str(raised.value) == (
        "`./none serve stdio` did not list the mutants:"
        " [Errno 2] No such file or directory: './none'"
    )


def listed(**changed: object) -> dict[str, object]:
    """Spell a `files` object of one mutant, some of its fields changed.

    Returns:
        The object, as a server answers with it.

    """
    place = {"start": {"line": 1, "column": 2}, "end": {"line": 3, "column": 4}}
    mutant: dict[str, object] = {
        "id": "0",
        "location": place,
        "mutatorName": "BlockStatement",
        "replacement": "{}",
    }
    return {"a.ts": {"mutants": [mutant | changed]}}


ONE = Mutant("a.ts", 1, 2, 3, 4, "BlockStatement", "{}")


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        ({}, None),
        ({"status": "Ignored", "statusReason": "why"}, "why"),
        ({"status": "Ignored"}, ""),
    ],
    ids=["to-judge", "reasoned", "no-reason"],
)
def test_a_listed_mutant_and_its_reason(
    changed: dict[str, object], reason: str | None
) -> None:
    """None to be judged, the reason of an exclusion, or "" for none given."""
    assert stryker_discover.read_listing(listed(**changed)) == {ONE: reason}


AT = 'files["a.ts"]'


@pytest.mark.parametrize(
    ("files", "why"),
    [
        (None, "files is not an object"),
        ({"a.ts": 3}, f"{AT} is not an object"),
        ({"a.ts": {}}, f"{AT}.mutants is not a list"),
        ({"a.ts": {"mutants": [1]}}, f"{AT}.mutants[0] is not an object"),
        (listed(location=1), f"{AT}.mutants[0].location is not an object"),
        (
            listed(location={"end": {}}),
            f"{AT}.mutants[0].location.start is not an object",
        ),
        (
            listed(location={"start": {}}),
            f"{AT}.mutants[0].location.end is not an object",
        ),
        (
            listed(location={"start": {"column": 1}, "end": {}}),
            f"{AT}.mutants[0].location.start.line is not an integer",
        ),
        (
            listed(location={"start": {"line": 1}, "end": {}}),
            f"{AT}.mutants[0].location.start.column is not an integer",
        ),
        (
            listed(location={"start": {"line": 1, "column": 1}, "end": {}}),
            f"{AT}.mutants[0].location.end.line is not an integer",
        ),
        (
            listed(location={"start": {"line": 1, "column": 1}, "end": {"line": 1}}),
            f"{AT}.mutants[0].location.end.column is not an integer",
        ),
        (listed(mutatorName=1), f"{AT}.mutants[0].mutatorName is not a string"),
        (listed(replacement=None), f"{AT}.mutants[0].replacement is not a string"),
        (listed(status="Killed"), f"{AT}.mutants[0].status is not Ignored: 'Killed'"),
        (
            listed(status="Ignored", statusReason=1),
            f"{AT}.mutants[0].statusReason is not a string",
        ),
    ],
)
def test_a_listing_of_another_shape_is_refused_by_name(files: object, why: str) -> None:
    """The field, where it is in the answer."""
    with pytest.raises(decoded.UndecodableError) as raised:
        stryker_discover.read_listing(files)
    assert str(raised.value) == why


def test_mutants_are_ordered_by_file_then_place() -> None:
    """The order a verdict prints them in."""
    first = ONE._replace(path="a.ts", line=9)
    second = ONE._replace(path="b.ts", line=1)
    assert sorted([second, first, ONE]) == [ONE, first, second]
