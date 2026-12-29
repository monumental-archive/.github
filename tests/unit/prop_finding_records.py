"""finding_records.py, on any tree of files a run's jobs left.

The properties of `test_finding_records.py`'s fixed rows (#3665), over
generated records, lines and directories:

- Round trip (T): what the writer encodes, the reader gives back.
- Refusal (R): a line that is not a record is refused by name, whatever
  JSON or bytes it is, and one field of another type is too.
- Conservation (C): of any tree, every record is read, in name order,
  under the id its directory is named for, and every other line, file
  and entry is named once; a blank line is neither.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, finding_records, findings
from tests.support.prop_json import JSON

FOUND = st.builds(
    finding_records.Finding,
    st.integers(min_value=1, max_value=10**12),
    *([st.text()] * 3),
    st.lists(st.text(), max_size=3).map(tuple),
)


def written(found: finding_records.Finding) -> bytes:
    """Write a finding's line as belt/findings.py does.

    Returns:
        The line.

    """
    return findings.record(
        found.task, found.subject, found.message, found.detail
    ).encode()


@given(FOUND)
def test_a_record_reads_back(found: finding_records.Finding) -> None:
    """The five keys, each as written."""
    assert finding_records.record(found.leg, written(found)) == found


@given(JSON)
def test_no_other_document_is_a_record(value: object) -> None:
    """A value of JSON's own shapes has not the five keys."""
    with pytest.raises(decoded.UndecodableError):
        finding_records.record(1, json.dumps(value).encode())


@given(
    FOUND,
    st.sampled_from(sorted(findings.Record.__required_keys__)),
    st.integers(min_value=-1, max_value=2) | JSON,
    st.sampled_from(["drop", "replace"]),
)
def test_one_wrong_field_refuses_the_record(
    found: finding_records.Finding, key: str, value: object, how: str
) -> None:
    """Dropped, or of another type; a value of its own type is read."""
    document = decoded.as_object(decoded.load_json(written(found)), "record")
    if how == "drop":
        del document[key]
    else:
        document[key] = value
    fits = {
        "v": type(value) is int and value == findings.VERSION,
        "detail": decoded.is_strings(value),
    }.get(key, isinstance(value, str))
    line = json.dumps(document).encode()
    if fits and how == "replace":
        read = finding_records.record(found.leg, line)
        assert read.leg == found.leg
    else:
        with pytest.raises(decoded.UndecodableError):
            finding_records.record(found.leg, line)


class Line(NamedTuple):
    """One line of a findings file, and what it is."""

    text: bytes
    kind: str


LINES = st.lists(
    st.one_of(
        FOUND.map(lambda found: Line(written(found), "record")),
        JSON.map(lambda value: Line(json.dumps(value).encode(), "other")),
        # 0xff starts no JSON, and no line break is drawn.
        st
        .binary(max_size=8)
        .filter(lambda some: not {*some} & {*b"\r\n"})
        .map(lambda some: Line(b"\xff" + some, "other")),
        st.sampled_from([b"", b"  ", b"\t"]).map(lambda some: Line(some, "blank")),
    ),
    max_size=5,
)
FILES = st.dictionaries(
    st.sampled_from(["a.jsonl", "b.jsonl", "c.jsonl"]), st.none() | LINES
)
LEG = st.integers(min_value=1, max_value=999).map(str)
OTHER = st.from_regex(r"[a-z]{1,4}-?[0-9]{0,2}", fullmatch=True)


@given(
    st.dictionaries(LEG, FILES, max_size=3),
    st.dictionaries(OTHER, st.booleans(), max_size=3),
)
def test_every_line_of_a_tree_is_read_or_named(
    legs: dict[str, dict[str, list[Line] | None]], others: dict[str, bool]
) -> None:
    """A file that is a directory cannot be read; an odd entry is named."""
    records: list[finding_records.Finding] = []
    refused: list[str] = []
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        for name in sorted({*legs, *others}):
            if name in others:
                if others[name]:
                    (root / name).mkdir()
                    refused.append(f"{name}: a directory not named for a job's id")
                else:
                    (root / name).touch()
                    refused.append(f"{name}: not in a job's directory")
                continue
            (root / name).mkdir()
            (root / name / "notes.txt").write_text("not a findings file")
            for file, lines in sorted(legs[name].items()):
                path = root / name / file
                if lines is None:
                    path.mkdir()
                    refused.append(f"{name}/{file}: Is a directory")
                    continue
                path.write_bytes(b"".join(line.text + b"\n" for line in lines))
                for number, line in enumerate(lines, start=1):
                    if line.kind == "record":
                        records.append(finding_records.record(int(name), line.text))
                    elif line.kind == "other":
                        refused.append(f"{name}/{file}:{number}")
        found = finding_records.read_findings(root)
    assert found.records == tuple(records)
    assert len(found.refused) == len(refused)
    for said, start in zip(found.refused, refused, strict=True):
        assert said.startswith(start)
