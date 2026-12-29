"""lychee_findings.py, on any report and any status.

The properties of `test_lychee_findings.py`'s fixed rows (#3665), over
generated reports, `lychee` answered in this process:

- Round trip (T): every entry of the error map is one broken link, in
  the report's order, whatever else the report and its entries hold.
- Refusal (R): one field the reader reads, of another type, refuses the
  whole report by that field's name; so does any other output.
- Conservation (C): the command ends with lychee's status, and 1 where
  that is 0 and a link was broken or where the output is no report.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import errno
import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import lychee_findings
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.lychee_findings import TASK
from tests.support.prop_json import JSON

type Entry = tuple[str, str, int]
ENTRY: st.SearchStrategy[Entry] = st.tuples(st.text(), st.text(), st.integers())
ERRORS = st.dictionaries(st.text(), st.lists(ENTRY, max_size=3), max_size=3)
STATUS = st.integers(min_value=-15, max_value=255)
# Each field read of an entry, by its path, and the type it has to be.
FIELDS: list[tuple[tuple[str, ...], type]] = [
    (("url",), str),
    (("status",), dict),
    (("status", "text"), str),
    (("span",), dict),
    (("span", "line"), int),
]


def entry(found: Entry, more: object) -> dict[str, object]:
    """Write one entry as lychee does, with a field this does not read.

    Returns:
        The entry.

    """
    url, text, line = found
    return {
        "url": url,
        "status": {"text": text, "details": more},
        "span": {"line": line, "column": more},
        "duration": more,
    }


def report(errors: dict[str, list[Entry]], more: object) -> dict[str, object]:
    """Write a report whose error map lists these.

    Returns:
        The document.

    """
    listed = {name: [entry(e, more) for e in found] for name, found in errors.items()}
    return {"total": more, "excluded_map": more, "error_map": listed}


def broken(errors: dict[str, list[Entry]]) -> tuple[lychee_findings.Broken, ...]:
    """Say what the reader owes for these.

    Returns:
        One broken link for each entry.

    """
    return tuple(
        lychee_findings.Broken(name, f"{url}: {text}", (f"line {line}",))
        for name, found in errors.items()
        for url, text, line in found
    )


@given(ERRORS, JSON)
def test_every_entry_is_a_broken_link(
    errors: dict[str, list[Entry]], more: object
) -> None:
    """In the report's order, whatever stands beside what is read."""
    document = json.dumps(report(errors, more)).encode()
    assert lychee_findings.read_report(document) == broken(errors)


@given(ENTRY, st.sampled_from(FIELDS), JSON)
def test_a_field_of_another_type_refuses_the_report(
    found: Entry, field: tuple[tuple[str, ...], type], value: object
) -> None:
    """Named by its path; a value of its own type is read."""
    path, kind = field
    document: dict[str, object] = entry(found, None)
    held = document
    for key in path[:-1]:
        inner = held[key]
        assert isinstance(inner, dict)
        held = inner
    held[path[-1]] = value
    output = json.dumps({"error_map": {"a.md": [entry(found, None), document]}})
    if type(value) is kind and kind is not dict:
        assert len(lychee_findings.read_report(output.encode())) == len("ab")
        return
    named = r"error_map\[a\.md\]\[1\]: " + r"\.".join(path)
    with pytest.raises(lychee_findings.NotAReportError, match=named):
        lychee_findings.read_report(output.encode())


@given(
    st.lists(st.sampled_from(["a.md", "b/c.md", "é d.markdown"]), unique=True),
    st.one_of(STATUS, st.sampled_from([FileNotFoundError, NotADirectoryError])),
    st.one_of(
        ERRORS,
        JSON.map(lambda value: json.dumps(value).encode()),
        st.binary(),
    ),
)
def test_the_command_ends_with_lychee_s_status(
    names: list[str], status: int | type[OSError], said: dict[str, list[Entry]] | bytes
) -> None:
    """A skip with no markdown; a lychee that cannot start, and no report, refused."""
    good = isinstance(said, dict)
    output = json.dumps(report(said, None)).encode() if isinstance(said, dict) else said

    def answer(call: Call) -> Answer:
        if call.program == "git":
            return Answer(out="".join(f"{name}\0" for name in names).encode())
        assert call.argv[-len(names) :] == names
        if not isinstance(status, int):
            raise status(errno.ENOENT, "gone")
        return Answer(status, output)

    with answering(answer):
        got = ended(TASK, lambda: lychee_findings.main([]))
    if not names:
        assert got == (0, f"{TASK}: no markdown tracked, skipped\n", "")
    elif not isinstance(status, int):
        want = 127 if status is FileNotFoundError else 126
        assert got == (want, "", f"{TASK}: lychee: gone\n")
    elif good and isinstance(said, dict):
        count = len(broken(said))
        assert got.status == (status or int(count > 0))
        assert got.out == f"{TASK}: lychee: {count} broken link(s)\n"
        assert got.err.count(f"{TASK}: ") >= count
    else:
        assert (got.status, got.out) == (1, "")
        assert got.err.startswith(
            f"{TASK}: lychee exited {status}: the output is not lychee's report: "
        )
