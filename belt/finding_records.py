"""The reader of the findings a run recorded (#1890, #3099).

belt/findings.py writes a record, one JSON object to a line, and states
its keys (`Record`) and its `VERSION`; mise/findings.sh writes the same
record from shell. This module reads the lines back, and refuses by
name one that is not such a record. It is apart from the writer because
belt/decoded.py, which it reads JSON through, imports findings.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from belt import decoded, findings

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True)
class Finding:
    """One record a check wrote through a findings writer (#1890)."""

    task: str
    subject: str
    message: str
    detail: tuple[str, ...] = ()


@dataclass(frozen=True)
class Findings:
    """Every record in a run's findings files, and the lines that were not.

    `refused` names each line that is not a record, `<file>:<line>:
    <reason>`, and each file that could not be read, `<file>: <reason>`.
    """

    records: tuple[Finding, ...]
    refused: tuple[str, ...]


def record(line: bytes) -> Finding:
    """Read one line of a findings file as a record.

    Returns:
        The finding: the five keys, each of its type.

    Raises:
        UndecodableError: the line is not such a record, by name.

    """
    item = decoded.as_object(decoded.load_json(line), "the record")
    known = findings.Record.__required_keys__
    if item.keys() != known:
        keys, wanted = ", ".join(sorted(item)), ", ".join(sorted(known))
        raise decoded.UndecodableError(f"the record's keys are {keys}, not {wanted}")
    version = decoded.as_int(item["v"], "v")
    if version != findings.VERSION:
        raise decoded.UndecodableError(f"v is {version}, not {findings.VERSION}")
    detail = decoded.as_array(item["detail"], "detail")
    return Finding(
        decoded.as_str(item["task"], "task"),
        decoded.as_str(item["subject"], "subject"),
        decoded.as_str(item["message"], "message"),
        tuple(decoded.as_str(x, f"detail {at}") for at, x in enumerate(detail)),
    )


def read_findings(directory: Path) -> Findings:
    """Read every record in a run's findings files.

    Returns:
        The records, file by file in name order, and the lines (or files
        that could not be read) that were not records, each with its
        reason. A blank line is neither. A directory that is not there
        holds none.

    """
    records: list[Finding] = []
    refused: list[str] = []
    for path in sorted(directory.glob("*.jsonl")):
        try:
            data = path.read_bytes()
        except OSError as err:
            refused.append(f"{path.name}: {err.strerror}")
            continue
        for number, line in enumerate(data.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                records.append(record(line))
            except decoded.UndecodableError as err:
                refused.append(f"{path.name}:{number}: {err}")
    return Findings(tuple(records), tuple(refused))
