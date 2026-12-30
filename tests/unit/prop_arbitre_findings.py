"""arbitre_findings.py, on output and trees nobody wrote down (#3569, #3681).

- Refusal (R): whatever arbitre prints as its report is read or refused
  by name, and never a traceback.
- Record (F): a result is recorded by the file its URI names, whatever
  the file's name and lines are, and the run ends with arbitre's status,
  or is refused where that says arbitre did not finish.
- Start (S): no file is a skip, and no GH_TOKEN a refusal, before arbitre
  is started; else it is started once, on every file.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import errno
import json
import os
import tempfile
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote

from hypothesis import example, given
from hypothesis import strategies as st

from belt import arbitre, arbitre_findings, findings
from tests.support import git_lists
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.prop_json import JSON

TASK = "audit:actions"
WORKFLOW = ".github/workflows/a.yml"
# What ends a line in YAML and not in git, so arbitre and the belt number the
# lines after one two ways, and the file is refused (.github#3566).
YAML_ENDS = "\r\x85\u2028\u2029"
STATUS = st.sampled_from([0, arbitre.REPORTED]) | st.integers(-64, 255)
URI = st.sampled_from([WORKFLOW, ".", "%00", "gone.yml"]) | JSON
LOCATION = st.fixed_dictionaries({
    "physicalLocation": JSON
    | st.fixed_dictionaries({
        "artifactLocation": JSON | st.fixed_dictionaries({"uri": URI}),
        "region": JSON
        | st.fixed_dictionaries({"startLine": st.integers(-1, 3) | JSON}),
    })
})
RESULT = st.fixed_dictionaries(
    {},
    optional={
        "ruleId": st.text() | JSON,
        "message": st.fixed_dictionaries({"text": st.text() | JSON}) | JSON,
        "locations": st.lists(LOCATION, max_size=2) | JSON,
    },
)
REPORT = st.fixed_dictionaries({
    "version": st.just(arbitre_findings.VERSION) | JSON,
    "runs": JSON
    | st.lists(
        st.fixed_dictionaries({"results": st.lists(RESULT, max_size=3)}), max_size=2
    ),
})
PRINTED = st.binary(max_size=40) | (JSON | REPORT).map(
    lambda value: json.dumps(value).encode()
)
# A line of a file, by git's count: any character but a newline.
LINE = st.text(
    st.characters(codec="utf-8", exclude_characters="\n") | st.sampled_from(YAML_ENDS),
    max_size=12,
)
# A file's name: no path holds a NUL, and a `/` would name a directory. macOS
# makes no file by a character that Unicode has not assigned.
NAME = st.text(
    st.characters(
        codec="utf-8", exclude_categories=["Cn", "Co"], exclude_characters="\0/"
    ),
    min_size=1,
    max_size=12,
).filter(lambda name: name not in {".", ".."})


@given(PRINTED, st.binary(max_size=20))
@example(b'{"version": "2.1.0", "runs": [{"results": [{"locations": [0]}]}]}', b"")
@example(b'{"version": "2.2.0"}', b"")
@example(
    b'{"version": "2.1.0", "runs": [{"results": [{"message": {"text": ""},'
    b' "locations": []}]}]}',
    b"",
)
@example(
    b'{"version": "2.1.0", "runs": [{"results": [{"message": {"text": ""},'
    b' "ruleId": "", "locations": [{"physicalLocation": {"artifactLocation":'
    b' {"uri": "gone.yml"}, "region": {"startLine": 1}}}]}]}]}',
    b"",
)
def test_any_output_is_read_or_refused(printed: bytes, held: bytes) -> None:
    """R, whatever the file a result names holds."""
    with tempfile.TemporaryDirectory() as made, contextlib.chdir(made):
        Path(WORKFLOW).parent.mkdir(parents=True)
        Path(WORKFLOW).write_bytes(held)
        with contextlib.suppress(findings.RefusedError):
            arbitre_findings.read_report(printed)


def unstartable(code: int) -> OSError:
    """Make the system's own error for a program it does not start.

    Returns:
        The error, of the kind its number has.

    """
    return OSError(code, os.strerror(code))


def ending(end: int | OSError) -> int:
    """Say what the command ends with, by how arbitre ended or did not start.

    Returns:
        Its status.

    """
    if isinstance(end, FileNotFoundError):
        return 127
    if isinstance(end, OSError):
        return 126
    return end if end in {0, arbitre.REPORTED} else 1


class Result(NamedTuple):
    """What arbitre says of one line."""

    line: int
    rule: str
    text: str


def report(uri: str, said: Result) -> bytes:
    """Write a report of one result, as arbitre does.

    Returns:
        The SARIF log.

    """
    physical = {"artifactLocation": {"uri": uri}, "region": {"startLine": said.line}}
    result = {
        "ruleId": said.rule,
        "message": {"text": said.text},
        "locations": [{"physicalLocation": physical}],
    }
    doc = {"version": arbitre_findings.VERSION, "runs": [{"results": [result]}]}
    return json.dumps(doc).encode()


@given(
    NAME,
    st.lists(LINE, max_size=4),
    st.builds(Result, st.integers(-1, 6), LINE, LINE),
    STATUS,
)
@example("a b.yml", ["on: push"], Result(1, "rule", "said"), 1)
def test_a_result_is_recorded_by_its_file(
    name: str, lines: list[str], result: Result, status: int
) -> None:
    """F; a line the file has not is refused, by the file."""
    at, rule, text = result
    printed = report(quote(name), result)
    with (
        tempfile.TemporaryDirectory() as made,
        contextlib.chdir(made),
        answering(lambda _: Answer(status, printed)),
    ):
        source = "".join(f"{line}\n" for line in lines).replace("\r\n", "\n")
        Path(name).write_bytes(source.encode())
        said = ended(TASK, lambda: arbitre_findings.recorded(["arbitre"]))
        if any(end in source for end in YAML_ENDS):
            assert (said.status, said.out) == (1, "")
            assert "which ends a line in YAML and not in git" in said.err
            return
        if not 1 <= at <= len(lines):
            assert (said.status, said.out) == (1, "")
            assert f"has no line {at}" in said.err
            return
        message = f"{rule}: {lines[at - 1].strip()}"
        want = arbitre_findings.Found(name, message, (text, f"line {at}"))
        assert arbitre_findings.read_report(printed) == (want,)
    # A finding written ends the command red, whatever arbitre's status.
    assert said.status == 1
    finished = status in {0, arbitre.REPORTED}
    assert said.out == f"{TASK}: arbitre: 1 finding(s)\n"
    assert ("not every action was judged" in said.err) is not finished


@given(
    st.lists(NAME, max_size=2),
    st.lists(NAME, max_size=2),
    st.none() | st.sampled_from(["", "token"]),
    STATUS
    | st.sampled_from([errno.ENOENT, errno.ENOTDIR, errno.EACCES]).map(unstartable),
)
@example(["a"], [], "token", unstartable(errno.ENOTDIR))
@example(["a"], [], "token", unstartable(errno.ENOENT))
def test_arbitre_is_started_once_on_every_file(
    actions: list[str],
    templates: list[str],
    token: str | None,
    end: int | OSError,
) -> None:
    """S; one the system cannot start is a refusal."""
    listings = iter([actions, templates])

    def answer(call: Call) -> Answer:
        if "--literal-pathspecs" in call.argv:
            return git_lists.holds(call, tracked=True)
        if call.program == "git":
            return git_lists.listed(call, next(listings))
        if isinstance(end, OSError):
            raise end
        return Answer(end, json.dumps({"version": "2.1.0", "runs": []}).encode())

    env = {} if token is None else {"GH_TOKEN": token}
    with answering(answer, **env) as tools:
        said = ended(TASK, lambda: arbitre_findings.main([]))
    started = [call.argv for call in tools.calls if call.program != "git"]
    files = [*actions, *templates]
    if not files:
        skipped = f"{TASK}: no workflows, actions or templates, skipped\n"
        assert (said, started) == ((0, skipped, ""), [])
    elif not token:
        assert (said.status, started) == (1, [])
        assert "GH_TOKEN is unset" in said.err
    else:
        assert said.status == ending(end)
        assert started == [[*arbitre_findings.ONLINE, *files]]
