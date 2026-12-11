"""audit:spec-drift: the live SLSA source matrix still equals the pin (#349 S2).

    belt spec-drift

The upstream half of claims-as-data. slsa/requirements.toml maps what
the spec asks; slsa/spec-source-matrix.txt pins the spec page's
requirement tables, one `id tick-count` line per `<tr id>`. This
re-extracts that matrix from the live page and reds on any difference
from the pin: a new requirement id, a removed one, or a moved level
(the tick count). The extraction is the capstone audit's own method:
the tick columns of the requirement tables, read from the HTML. A
fetch that fails, or a page that yields no rows, is red by name, never
"unchanged".

Then COVERAGE, the half the comparison cannot see (#123 finding 3):
the union of every `[[source]]` row's `spec_ids` and every
`[[declined]]` row's `spec_id` must cover every id in the pin, and no
mapping may name an id the pin does not have (a renamed anchor left
behind).

Canon-only: a tree that tracks no identity declaration is not the
canon, and is skipped; on the canon a missing input is red by name,
never a skip (#738). Each red is a `findings.RefusedError`, those found
in one run raised together (#2706). Network, so an audit, never the
gate.
"""

import argparse
import difflib
import urllib.error
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings, tracked, typed_std
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Iterator

TAG = "audit:spec-drift"
# The canon's identity: the tree that tracks it is the canon (#738).
IDENTITY = "security/identity.toml"
PAGE = "https://slsa.dev/spec/v1.2/source-requirements"
FETCH_SECONDS = 60
MATRIX = "slsa/spec-source-matrix.txt"
REQUIREMENTS = "slsa/requirements.toml"
# A requirement row of the page's tables, and one level's tick in it.
ROW = "<tr "
ANCHOR = 'id="'
TICK = "<td>✓"


UNFETCHED = "could not fetch the spec page — nothing was compared"


def fetch(url: str) -> str:
    """Fetch the spec page, following redirects.

    Returns:
        Its text.

    Raises:
        findings.RefusedError: it could not be fetched.

    """
    try:
        with typed_std.urlopen(typed_std.request(url), timeout=FETCH_SECONDS) as answer:
            return answer.read().decode(errors="replace")
    except urllib.error.HTTPError as err:
        # An HTTP refusal carries the answer's body; close it.
        err.close()
        raise findings.RefusedError(UNFETCHED) from err
    except OSError as err:
        raise findings.RefusedError(UNFETCHED) from err


def extract(page: str) -> list[str]:
    """Read the tick matrix from the page's requirement tables.

    Each `<tr ` opens a piece, and a piece that starts with an anchor
    is a requirement row; its ticks are counted to the next `<tr `.

    Returns:
        `id tick-count` for each requirement row, in page order.

    """
    rows: list[str] = []
    for piece in page.split(ROW):
        if piece.startswith(ANCHOR):
            anchor = piece.removeprefix(ANCHOR).partition('"')[0]
            rows.append(f"{anchor} {piece.count(TICK)}")
    return rows


def pinned(text: str) -> list[str]:
    """Read the pinned matrix.

    Returns:
        Its lines that are not comments, in file order.

    """
    return [line for line in text.splitlines() if not line.startswith("#")]


def mapped(text: bytes) -> list[str]:
    """Read the ids the requirement mappings name.

    Returns:
        Every `[[source]]` row's `spec_ids` and every `[[declined]]`
        row's `spec_id`, unique, sorted.

    """
    table = decoded.load_toml(text)
    ids: set[str] = set()
    for i, raw in enumerate(decoded.as_array(table.get("source", []), "source")):
        row = decoded.as_object(raw, f"source[{i}]")
        listed = decoded.as_array(row.get("spec_ids", []), f"source[{i}].spec_ids")
        ids.update(
            decoded.as_str(each, f"source[{i}].spec_ids[{at}]")
            for at, each in enumerate(listed)
        )
    for i, raw in enumerate(decoded.as_array(table.get("declined", []), "declined")):
        row = decoded.as_object(raw, f"declined[{i}]")
        ids.add(decoded.as_str(row.get("spec_id"), f"declined[{i}].spec_id"))
    return sorted(ids)


def coverage(pin: list[str], names: list[str]) -> Iterator[findings.RefusedError]:
    """Hold the mappings to the pin, both ways.

    The pin equals the page by now, so each of its lines is
    `id tick-count`.

    Yields:
        A refusal naming the pinned ids nothing maps or declines, then
        one naming the mapped ids the pin lacks; none when both hold.

    """
    ids = [line.split()[0] for line in pin]
    uncovered = [i for i in ids if i not in names]
    stale = [i for i in names if i not in ids]
    if uncovered:
        yield findings.RefusedError(
            "spec requirement(s) neither mapped nor declined:"
            + "".join(f" {i}" for i in uncovered),
            (
                "add spec_ids to the discharging [[source]] row, or a [[declined]]",
                "entry naming the decision — silence is the defect (#123 finding 3)",
            ),
        )
    if stale:
        yield findings.RefusedError(
            "mapping names id(s) the spec does not have:"
            + "".join(f" {i}" for i in stale),
            ("an anchor was renamed or removed; re-map against the live page",),
        )


def compared() -> list[str]:
    """Compare the live page with the pin.

    Returns:
        The pin, equal to the page.

    Raises:
        findings.RefusedError: the page could not be fetched, yields no
            requirement rows, or differs from the pin.

    """
    live = extract(fetch(PAGE))
    if not live:
        raise findings.RefusedError(
            "extracted zero requirement rows — the page shape changed;",
            ("that is itself drift: re-derive the extraction and re-map (#349 S2)",),
        )
    pin = pinned(Path(MATRIX).read_text())
    if sorted(pin) != sorted(live):
        raise findings.RefusedError(
            "the spec's requirement matrix moved:",
            (
                *difflib.unified_diff(
                    sorted(pin), sorted(live), MATRIX, PAGE, n=0, lineterm=""
                ),
                "re-map slsa/requirements.toml against the spec, then re-pin",
                "slsa/spec-source-matrix.txt (#349 S2, the #203 lesson)",
            ),
        )
    return pin


def judge() -> int:
    """Compare the live page with the pin, then the mappings with the pin.

    A missing input is said, and the page is still compared when the
    pin is there; the mappings are held to the pin only when they are
    there and the page equals it.

    Returns:
        0 when the matrix is unchanged and covered.

    Raises:
        ExceptionGroup: a `findings.RefusedError` per red, in the order
            found.

    """
    missing = [f for f in (MATRIX, REQUIREMENTS) if not tracked.has(f)]
    refused: list[findings.RefusedError] = []
    if missing:
        refused.append(
            findings.RefusedError(
                "on the canon, and input(s) this leg reads are missing:"
                + "".join(f" {f}" for f in missing),
                ("a canon-only audit reds on a missing input, never skips (#738).",),
            )
        )
    # The comparison and the coverage both read the pin.
    if MATRIX not in missing:
        try:
            pin = compared()
        except findings.RefusedError as drifted:
            refused.append(drifted)
        else:
            if not missing:
                refused.extend(coverage(pin, mapped(Path(REQUIREMENTS).read_bytes())))
            if not refused:
                print(
                    f"{TAG}: {len(pin)} requirement(s), matrix unchanged, all covered"
                )
                return 0
    raise ExceptionGroup("the matrix or its mappings disagree", refused)


def main(argv: list[str]) -> int:
    """Hold the pinned matrix to the live spec, and the mappings to the pin.

    Returns:
        0 when the matrix is unchanged and covered, or off the canon.

    """
    argparse.ArgumentParser(
        prog="belt spec-drift", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    if not tracked.has(IDENTITY):
        return skipped(f"no tracked {IDENTITY}, not the canon")
    return judge()
