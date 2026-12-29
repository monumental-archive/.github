"""coverage_figures.py's decisions, on any listing, run and file (#1622).

The properties of `test_coverage_figures.py`'s fixed rows, over
generated forge answers:

- C: `choose` names no artifact a run of another commit kept, none
  named for another commit and no expired one, and it names every other:
  each in the listing, named for the commit, unexpired and kept by a run
  of that commit, in the order of their run ids (#3640). An entry it was
  asked for whose run, ids or run head do not decode is refused, never
  passed over (#1676).
- J: `derive_coverage_floor.read`, the caller, on a listing of several
  artifacts of one name, any ids and any run states, reads one exactly
  when some run passes, and the one it reads is a passing run's (#3640).
- F: `figures` answers only leg lines: every line it returns is one,
  and it returns every non-blank line it was given.
- Z: a zip with a byte of it changed gives the figures it was packed
  from or a refusal: never other figures, nor a codec's own error (#3651).
- R: on any JSON document, any run and any bytes, each decision answers
  or refuses by name (`RefusedError`); none dies with anything else.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import functools
import io
import json
import re
import zipfile
from typing import TYPE_CHECKING

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, findings, pinned
from belt.release import coverage_figures as figures
from belt.release import derive_coverage_floor
from tests.support.outcome import outcome
from tests.unit.release.test_coverage_figures import (
    artifact,
    listing,
    run_record,
    zipped,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

SHA = "977d99f0ee27ca9d8a3c9c4cf5911105c88241bf"
SHAS = st.sampled_from([SHA, "2980f36dba6e88b75ecd97536850263c140a4103"])
SCALAR = st.none() | st.booleans() | st.integers() | st.text(max_size=8)
# Two levels of JSON, enough to put a wrong shape at every key the
# decisions read; recursion would type its strategies as Any.
FLAT = (
    SCALAR
    | st.lists(SCALAR, max_size=3)
    | st.dictionaries(st.text(max_size=6), SCALAR, max_size=3)
)
JSON = (
    FLAT
    | st.lists(FLAT, max_size=3)
    | st.dictionaries(st.text(max_size=6), FLAT, max_size=3)
)
ENTRY = st.fixed_dictionaries(
    {},
    optional={
        "id": st.integers(min_value=1, max_value=50) | SCALAR,
        "name": SHAS.map(figures.name) | SCALAR,
        "expired": st.booleans() | SCALAR,
        "workflow_run": st.fixed_dictionaries(
            {}, optional={"id": st.integers(min_value=1) | SCALAR, "head_sha": SHAS}
        )
        | JSON,
    },
)
# A run in any state GitHub gives one, of this commit or another.
RUN = st.builds(
    run_record,
    SHAS,
    event=st.sampled_from(["merge_group", "push", "pull_request", "schedule"]),
    status=st.sampled_from(["queued", "in_progress", "completed"]),
    conclusion=st.sampled_from([None, "success", "failure", "cancelled"]),
)
ID = st.integers(min_value=1)
LEG = st.from_regex(r"[a-z][a-z-]{0,12} [0-9]{1,3}(\.[0-9]{1,2})?", fullmatch=True)


def asked(entry: object) -> tuple[object, object, object] | None:
    """Read an entry `choose` is asked for: SHA's name, unexpired.

    Returns:
        Its id, its run's id and its run's head, both None where the
        run is not an object; None for any other entry.

    """
    if (
        not decoded.is_object(entry)
        or entry.get("name") != figures.name(SHA)
        or entry.get("expired") is not False
    ):
        return None
    run = entry.get("workflow_run")
    if not decoded.is_object(run):
        return entry.get("id"), None, None
    return entry.get("id"), run.get("id"), run.get("head_sha")


def whole(value: object) -> bool:
    """Say whether a decoded id reads as one.

    Returns:
        True when `as_int` takes it.

    """
    try:
        decoded.as_int(value, "id")
    except decoded.UndecodableError:
        return False
    return True


# C: every unexpired artifact of this commit's and no other; an
# asked-for entry whose ids do not decode refuses.
@given(st.lists(ENTRY, max_size=6))
def test_the_choice(entries: Sequence[object]) -> None:
    """Every eligible entry by its run's id, or a refusal when none is."""
    read = [got for got in map(asked, entries) if got is not None]
    broken = any(
        not whole(ident) or not whole(run) or not isinstance(head, str)
        for ident, run, head in read
    )
    ours = [(run, ident) for ident, run, head in read if head == SHA]
    try:
        got = figures.choose({"artifacts": list(entries)}, SHA)
    except findings.RefusedError:
        assert broken or not ours, "an eligible artifact was refused"
        return
    assert not broken, "an asked-for entry whose ids do not decode was read"
    assert [(kept.run, kept.artifact) for kept in got] == sorted(
        (decoded.as_int(run, "run"), decoded.as_int(ident, "id")) for run, ident in ours
    )


def passes(run: dict[str, object]) -> bool:
    """Say whether a run's figures may be read, by the rule's own words.

    Returns:
        True for a merge-group or push run of SHA that completed
        successfully.

    """
    return (
        run["head_sha"] == SHA
        and run["event"] in {"merge_group", "push"}
        and (run["status"], run["conclusion"]) == ("completed", "success")
    )


# J: read exactly when some run passes. Each artifact holds its own id as
# its figure, so what comes back says which one was read.
@given(
    st.dictionaries(ID, RUN, max_size=4).flatmap(
        lambda runs: st.tuples(
            st.just(runs),
            st.dictionaries(ID, st.sampled_from(sorted(runs)), max_size=5)
            if runs
            else st.just({}),
        )
    )
)
def test_a_read_when_some_run_passes(
    drawn: tuple[dict[int, dict[str, object]], dict[int, int]],
) -> None:
    """The lowest passing run's figures, or none where no run passes."""
    runs, kept = drawn
    entries = [
        artifact(SHA, str(runs[run]["head_sha"]), ident=ident, run=run)
        for ident, run in kept.items()
    ]
    api = "repos/o/r/actions"
    answers = {
        f"{api}/artifacts?name={figures.name(SHA)}&per_page=100": json.dumps(
            listing(*entries)
        ).encode(),
        **{
            f"{api}/runs/{run}": json.dumps(record).encode()
            for run, record in runs.items()
        },
        **{
            f"{api}/artifacts/{ident}/zip": zipped(f"python {ident}\n")
            for ident in kept
        },
    }
    with (
        pytest.MonkeyPatch.context() as patched,
        contextlib.redirect_stderr(io.StringIO()),
    ):
        patched.setenv("GITHUB_REPOSITORY", "o/r")
        patched.setenv("GH_TOKEN", "any")
        patched.setattr(pinned, "tool", str)
        patched.setattr(derive_coverage_floor, "forge", answers.__getitem__)
        got = derive_coverage_floor.read(SHA)
    passing = sorted((run, ident) for ident, run in kept.items() if passes(runs[run]))
    assert got == (f"python {passing[0][1]}\n" if passing else "")


# F: what comes back is leg lines, all of them.
@given(st.lists(LEG, min_size=1, max_size=5), st.lists(st.just(""), max_size=2))
def test_leg_lines_come_back(legs: list[str], blanks: list[str]) -> None:
    """Leg lines with blanks among them: the legs, in order."""
    text = "\n".join([*blanks, *legs, *blanks])
    assert "".join(f"{leg}\n" for leg in legs) == figures.figures(text)


# R: answered or refused by name on anything.
@given(JSON)
def test_any_listing_and_run(doc: object) -> None:
    """Any JSON as a listing and as a run: an answer or a refusal."""
    for decide in (figures.choose, figures.judge):
        got = outcome(functools.partial(decide, doc, SHA))
        if isinstance(got, findings.RefusedError):
            said = str(got)
        else:
            del got
            continue
        assert said, "a refusal says why"


@given(st.binary(max_size=64) | st.text(max_size=64).map(str.encode))
def test_any_bytes(data: bytes) -> None:
    """Any download and any answer: an answer or a refusal."""
    for decide in (
        lambda: figures.choose(figures.parse(data), SHA),
        lambda: figures.judge(figures.parse(data), SHA),
        lambda: figures.figures(figures.unpack(data)),
    ):
        got = outcome(decide)
        if isinstance(got, findings.RefusedError):
            why = str(got)
        else:
            continue
        assert why, "a refusal says why"


@given(st.text(max_size=80))
def test_any_figures_text(text: str) -> None:
    """Any text as the figures file: leg lines, or a refusal."""
    try:
        got = figures.figures(text)
    except findings.RefusedError:
        return
    for line in got.splitlines():
        assert re.search(figures.LEG, line)


PACKING = st.sampled_from([
    zipfile.ZIP_STORED,
    zipfile.ZIP_DEFLATED,
    zipfile.ZIP_BZIP2,
    zipfile.ZIP_LZMA,
    zipfile.ZIP_ZSTANDARD,
])


# Z: damage is refused, whatever the zip is packed with.
@given(
    PACKING,
    st.lists(LEG, min_size=1, max_size=4),
    st.lists(st.tuples(st.integers(0), st.integers(0, 255)), max_size=3),
)
def test_a_damaged_zip(
    packing: int, legs: list[str], damage: list[tuple[int, int]]
) -> None:
    """Undamaged it reads back; damaged it reads or is refused by name."""
    text = "\n".join(legs)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", packing) as archive:
        archive.writestr(figures.FILE, text)
    data = bytearray(buffer.getvalue())
    for place, value in damage:
        data[place % len(data)] = value
    got = outcome(lambda: figures.unpack(bytes(data)))
    if isinstance(got, findings.RefusedError):
        assert damage
        assert f"holds no readable {figures.FILE}" in str(got)
        return
    assert got == text
