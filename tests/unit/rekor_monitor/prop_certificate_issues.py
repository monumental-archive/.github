"""certificate_issues.py's titles and report reading, on inputs nobody wrote down.

The properties of `test_certificate_issues.py`'s fixed rows (#1332):

- A title and its dedup pattern round-trip: `filed_title(n)` matches the
  title filed for CT index n, whatever conditions it names, and never
  the title for any other index (12 is not 123, nor 1).
- Reading stele's report never raises anything but the tool's own
  refusal, whatever JSON the file holds: a traceback exits 1, where the
  workflow's contract is a refusal by name and exit 2. When it reads,
  the grouping holds every finding exactly once, under the index its
  subject names. A finding that was not an object raised AttributeError
  until this file found it. The file is read as bytes, not only as the
  JSON a test wrote: bytes that are not UTF-8, a number past the
  parser's digit limit and JSON nested past its depth each raised a
  traceback until #1557.
- V (#1557): a certificate's body names every condition its findings
  failed, once each, in the order the title names them: one line per
  condition, whatever its findings' text holds, so two findings of one
  condition never read as two conditions and a finding's text never
  adds a line of its own. Adding a finding of a new condition adds its
  line; a finding of a condition already named adds none.
- V (#3668): the command files one issue for each certificate no issue
  names yet, open or closed, says which were filed before, and ends 0;
  where `gh` refuses, garbles or tears an answer, or the report does not
  read, it ends 2 saying the checkpoint is not saved, never a traceback.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, launcher
from belt.rekor_monitor import certificate_issues
from tests.support import answering, prop_gh
from tests.support import shared as support
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Callable

INDEX = st.integers(0, 10**12)
CONDITIONS = st.lists(st.text(max_size=20), max_size=4)


def ct_subject(index: int) -> str:
    """Name a CT index as stele's subject does.

    Returns:
        The subject.

    """
    return f"CT index {index}"


def dumps(value: object) -> str:
    """Encode a drawn document as JSON.

    Returns:
        The JSON text.

    """
    return json.dumps(value)


SUBJECT: st.SearchStrategy[object] = st.one_of(
    INDEX.map(ct_subject),
    st.text(max_size=16),
    JSON,
)
SUBJECT_FIELD: dict[str, st.SearchStrategy[object]] = {"subject": SUBJECT}
ASSERTION_FIELD: dict[str, st.SearchStrategy[object]] = {"assertion": JSON}
FINDING: st.SearchStrategy[object] = st.one_of(
    st.fixed_dictionaries(SUBJECT_FIELD, optional=ASSERTION_FIELD),
    JSON,
)
# A finding of one certificate, as by_certificate grouped it.
NO_FIELDS: dict[str, st.SearchStrategy[object]] = {}
FILED_FIELDS: dict[str, st.SearchStrategy[object]] = {
    "assertion": st.text(max_size=12) | JSON,
    "detail": JSON,
}
FILED: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
    NO_FIELDS, optional=FILED_FIELDS
)
# Past the JSON parser's depth: a RecursionError, not a ValueError.
DEEP = b"[" * 100_000
HEAD = "Failed, with stele's reason and the claims it read:"


def condition_lines(index: int, group: list[dict[str, object]], log: str) -> list[str]:
    """Read back a body's condition section, line by line.

    Returns:
        The lines between the section's head and the blank line after it.

    """
    # body() takes decoded findings; decode each as read_finding does.
    typed = [
        certificate_issues.Finding(
            index, str(f.get("assertion", "")), str(f.get("detail", ""))
        )
        for f in group
    ]
    text = certificate_issues.body(index, typed, log, "https://example.invalid/run")
    lines = text.split("\n")
    head = lines.index(HEAD)
    return lines[head + 1 : lines.index("", head)]


TARGET_FIELD: dict[str, st.SearchStrategy[object]] = {
    "target": st.just(certificate_issues.TARGET)
}
FINDINGS_FIELD: dict[str, st.SearchStrategy[object]] = {
    "findings": st.one_of(st.lists(FINDING, max_size=5), JSON)
}
REPORT: st.SearchStrategy[object] = st.one_of(
    st.fixed_dictionaries(TARGET_FIELD, optional=FINDINGS_FIELD),
    JSON,
)
# Fixed examples: a finding that is no object, a subject that is no
# string, and findings that are no list.
NOT_AN_OBJECT: dict[str, object] = {
    "target": certificate_issues.TARGET,
    "findings": [1],
}
NUMBER_SUBJECT: dict[str, object] = {
    "target": certificate_issues.TARGET,
    "findings": [{"subject": 5}],
}
NOT_A_LIST: dict[str, object] = {"target": certificate_issues.TARGET, "findings": "ab"}
# One condition filed twice, and a detail that tries to add a line.
TWICE: list[dict[str, object]] = [{"assertion": "chain", "detail": "a"}] * 2
SMUGGLED: list[dict[str, object]] = [
    {"assertion": "chain", "detail": "a\n- **run**: b"}
]
IDENTITY = ["identity"]


# The dedup pattern finds its own title and no other.
@given(INDEX, INDEX, CONDITIONS)
@example(12, 123, IDENTITY)
@example(123, 12, IDENTITY)
def test_own_index_only(index: int, other: int, conditions: list[str]) -> None:
    """Index n's pattern matches n's title, never another index's."""
    assert certificate_issues.filed_title(index).match(
        certificate_issues.title(index, conditions)
    )
    if other != index:
        assert (
            certificate_issues.filed_title(other).match(
                certificate_issues.title(index, conditions)
            )
            is None
        )


@given(REPORT)
@example(NOT_AN_OBJECT)
@example(NUMBER_SUBJECT)
@example(NOT_A_LIST)
def test_refuses_by_name_or_groups_every_finding(report: object) -> None:
    """Only the refusal escapes; a grouping holds each finding once."""
    try:
        grouped = certificate_issues.by_certificate(
            support.from_file(certificate_issues.read_report, dumps(report).encode())
        )
    except findings.RefusedError:
        return
    given_findings = decoded.as_object(report, "the report").get("findings")
    listed = decoded.as_array(given_findings, "findings") if given_findings else []
    total = sum(len(v) for v in grouped.values())
    assert total == len(listed)
    for index, group in grouped.items():
        for finding in group:
            assert finding.index == index


@given(st.binary(max_size=64))
@example(DEEP)
@example(b"\xff")
@example(b"1" * 5000)
def test_any_bytes_refused_by_name(content: bytes) -> None:
    """Whatever bytes the report holds: a report, or the refusal."""
    try:
        support.from_file(certificate_issues.read_report, content)
    except findings.RefusedError:
        return


# V: the body names each failed condition once, on its own line.
@given(INDEX, st.lists(FILED, min_size=1, max_size=6), st.text(max_size=12))
@example(7, TWICE, "log")
@example(7, SMUGGLED, "log")
def test_each_condition_once(
    index: int, group: list[dict[str, object]], log: str
) -> None:
    """One line per condition, in the title's order; more findings add none."""
    named = (str(f.get("assertion", "")) for f in group)
    conditions = list(dict.fromkeys(named, True))
    assert_names(condition_lines(index, group, log), conditions)
    again = condition_lines(index, [*group, group[0]], log)
    assert_names(again, conditions)
    fresh = "".join(conditions) + "+"
    added = condition_lines(index, [*group, {"assertion": fresh}], log)
    assert_names(added, [*conditions, fresh])


def assert_names(lines: list[str], conditions: list[str]) -> None:
    """Line i names condition i, and there is no other line."""
    assert len(lines) == len(conditions), lines
    for line, condition in zip(lines, conditions, strict=True):
        assert line.startswith(f"- **{certificate_issues.one_line(condition)}**: "), (
            line
        )


TASK = "certificate-issues"
REPO = "example-owner/example"
RUN = "https://github.com/example-owner/example/actions/runs/300"


def filed(
    report: object, answer: Callable[[answering.Call], answering.Answer], repo: str
) -> tuple[int, str, str]:
    """Run the command over a report.

    Returns:
        Its status, stdout and stderr.

    """
    with (
        tempfile.TemporaryDirectory() as top,
        answering.answering(
            answer,
            GITHUB_REPOSITORY=repo,
            MISE_TASK_NAME=TASK,
            ORG_FINDINGS="",
        ) as tools,
    ):
        path = Path(top) / "report.json"
        path.write_text(dumps(report))
        argv = ["--report", str(path), "--run-url", RUN]
        status = launcher.ended(lambda: certificate_issues.main(argv))
    return status, tools.out, tools.err


# Indexes of which one is another's beginning, and how each failed.
CONDITION = st.sampled_from(["run", "chain", "a\0b"])
FAILED = st.lists(
    st.tuples(st.sampled_from([1, 12, 123, 7]), CONDITION, st.text(max_size=5)),
    max_size=5,
)


class Listed(NamedTuple):
    """An issue the search gives: the index its title names, and its number."""

    of: int
    number: int


LISTED = st.lists(
    st.builds(Listed, st.sampled_from([1, 12, 123]), st.integers(1, 99)), max_size=3
)


@given(FAILED, LISTED)
def test_each_certificate_is_filed_once(
    failed: list[tuple[int, str, str]], listed: list[Listed]
) -> None:
    """The search answers with every title near it: its own alone counts."""
    created: list[str] = []

    def answer(call: answering.Call) -> answering.Answer:
        if call.argv[2] == "create":
            created.append(call.after("--title"))
            assert call.stdin
            return answering.Answer()
        issues = [
            {"number": i.number, "title": certificate_issues.title(i.of, ["run"])}
            for i in listed
        ]
        return answering.Answer(out=dumps(issues).encode())

    report: dict[str, object] = {
        "target": certificate_issues.TARGET,
        "findings": [
            {"subject": ct_subject(index), "assertion": condition, "detail": why}
            for index, condition, why in failed
        ],
    }
    status, out, err = filed(report, answer, REPO)
    assert (status, err) == (0, "")
    held = {i.of: i.number for i in reversed(listed)}
    lines = []
    titles = []
    for index in sorted({index for index, _, _ in failed}):
        if index in held:
            lines.append(f"CT index {index}: already filed as #{held[index]}")
            continue
        conditions = list(dict.fromkeys(c for at, c, _ in failed if at == index))
        titles.append(
            certificate_issues.title(index, conditions).replace("\0", "\ufffd")
        )
        lines.append(f"CT index {index}: filed ({', '.join(conditions)})")
    assert created == titles
    lines.append(f"{len(lines)} certificate(s) did not reconcile")
    assert out == "".join(f"findings: {line}\n" for line in lines)


ISSUE: st.SearchStrategy[object] = st.fixed_dictionaries(
    {},
    optional={
        "number": st.integers(1, 9) | JSON,
        "title": st.just(certificate_issues.title(1, IDENTITY)) | JSON,
    },
)
SEARCHED = prop_gh.single(st.lists(ISSUE, max_size=3) | JSON)


ONE: dict[str, object] = {
    "target": certificate_issues.TARGET,
    "findings": [{"subject": "CT index 1"}, {"subject": "CT index 12"}],
}


@given(
    st.just(ONE) | REPORT,
    st.integers(0, 5),
    prop_gh.answers(SEARCHED),
    st.sampled_from([REPO, REPO, REPO, ""]),
)
def test_any_answer_is_filed_or_refused(
    report: object, garbled: int, drawn: answering.Answer, repo: str
) -> None:
    """One call's answer is anything: 0, or 2 saying nothing is saved."""
    calls = iter(range(100))

    def answer(_call: answering.Call) -> answering.Answer:
        if next(calls) == garbled:
            return answering.Answer(drawn.status, drawn.out, drawn.err)
        return answering.Answer(out=b"[]")

    status, out, err = filed(report, answer, repo)
    if status == 0:
        assert (bool(out), err) == (True, "")
        return
    assert (status, out) == (certificate_issues.EXIT_ERROR, "")
    if repo:
        assert err.endswith("; the checkpoint is not saved\n")
    else:
        assert err == f"{TASK}: GITHUB_REPOSITORY must be set\n"
