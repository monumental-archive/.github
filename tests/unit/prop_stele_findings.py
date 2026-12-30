"""stele_findings.py, on any report and any status.

The properties of `test_stele_findings.py`'s fixed rows (#3665), over
generated reports, `stele` answered in this process:

- Round trip (T): every finding of a report is read as it was written,
  in order, each optional field where it is there.
- Refusal (R): one field the reader reads, of another type, refuses the
  whole report by that field's name; so does any other output.
- Conservation (C): the command ends with stele's status, and 1 where
  that is 0 and a finding or a verdict but PASS came, or the output is
  no report.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import stele_findings, workflow_command
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.prop_json import JSON

TASK = "audit:inventory"
STATUS = st.integers(min_value=-15, max_value=255)
VERDICT = st.one_of(
    st.sampled_from(["PASS", "FAIL", "CANNOT_JUDGE"]), st.text(min_size=1)
)
# A finding as stele writes it: an optional field is absent or null.
ENTRY: st.SearchStrategy[dict[str, str | None]] = st.fixed_dictionaries(
    {"subject": st.text(), "assertion": st.text()},
    optional=dict.fromkeys(["detail", "expected", "actual"], st.none() | st.text()),
)
ENTRIES = st.lists(ENTRY, max_size=4)


def found(entry: dict[str, str | None]) -> stele_findings.Found:
    """Say what the reader owes for one finding.

    Returns:
        The finding as it is recorded.

    """
    said = entry.get("detail")
    head = f"{entry['assertion']}: {said}" if said else str(entry["assertion"])
    lines = [
        f"{key}: {entry[key]}"
        for key in ("expected", "actual")
        if entry.get(key) is not None
    ]
    return stele_findings.Found(str(entry["subject"]), head, tuple(lines))


def report(
    subject: str, verdict: str, entries: list[dict[str, str | None]] | None
) -> bytes:
    """Write a report as stele prints it, with a field this does not read.

    Returns:
        The document.

    """
    document = {"subject": subject, "verdict": verdict, "facts": [1]}
    return json.dumps(document | {"findings": entries}).encode()


@given(st.text(), VERDICT, st.none() | ENTRIES)
def test_a_report_reads_back(
    subject: str, verdict: str, entries: list[dict[str, str | None]] | None
) -> None:
    """Its subject, its verdict and every finding; null findings are none."""
    want = stele_findings.Report(
        subject, verdict, tuple(found(entry) for entry in entries or [])
    )
    assert stele_findings.read_report(report(subject, verdict, entries)) == want


@given(
    ENTRY,
    st.sampled_from(["subject", "assertion", "detail", "expected", "actual"]),
    JSON.filter(lambda value: not isinstance(value, str)),
)
def test_a_field_of_another_type_refuses_the_report(
    entry: dict[str, str | None], key: str, value: object
) -> None:
    """Named by its finding and its key; null is an optional field's absence."""
    document = {
        "subject": "s",
        "verdict": "FAIL",
        "findings": [entry, {**entry, key: value}],
    }
    output = json.dumps(document).encode()
    if value is None and key not in {"subject", "assertion"}:
        assert stele_findings.read_report(output).verdict == "FAIL"
        return
    with pytest.raises(stele_findings.NotAReportError, match=rf"findings\[1\]: {key} "):
        stele_findings.read_report(output)


@given(
    STATUS,
    st.one_of(
        st.tuples(st.text(), VERDICT, ENTRIES),
        JSON.map(lambda value: json.dumps(value).encode()),
        st.binary(),
    ),
)
def test_the_command_ends_with_stele_s_status(
    status: int, said: tuple[str, str, list[dict[str, str | None]]] | bytes
) -> None:
    """The verdict on standard output; a run it could not judge is refused."""
    output = said if isinstance(said, bytes) else report(*said)

    def answer(call: Call) -> Answer:
        assert call.argv[1:] == ["assert", "inventory", "--json", "--scan", "x"]
        return Answer(status, output)

    argv = ["assert", "inventory", "--", "--scan", "x"]
    with answering(answer):
        got = ended(TASK, lambda: stele_findings.main(argv))
    if isinstance(said, bytes):
        assert (got.status, got.out) == (1, "")
        assert got.err.startswith(
            f"{TASK}: stele assert inventory exited {status}:"
            " the output is not stele's report: "
        )
        return
    _, verdict, entries = said
    red = bool(entries) or verdict != "PASS"
    assert got.status == (status or int(red))
    line = workflow_command.plain(f"{TASK}: stele: {verdict}")
    assert got.out == f"{line}\n"
    assert bool(got.err) == red
