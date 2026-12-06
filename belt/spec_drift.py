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

Canon-only: the task's guard skips a tree with no identity
declaration, so a missing input here is red by name, never a skip
(#738). Network, so an audit, never the gate.
"""

import argparse
import difflib
import urllib.error
from pathlib import Path

from belt import decoded, findings, tracked, typed_std

TAG = "audit:spec-drift"
PAGE = "https://slsa.dev/spec/v1.2/source-requirements"
FETCH_SECONDS = 60
MATRIX = "slsa/spec-source-matrix.txt"
REQUIREMENTS = "slsa/requirements.toml"
# A requirement row of the page's tables, and one level's tick in it.
ROW = "<tr "
ANCHOR = 'id="'
TICK = "<td>✓"


class FetchError(Exception):
    """The spec page could not be fetched."""


def fetch(url: str) -> str:
    """Fetch the spec page, following redirects.

    Returns:
        Its text.

    Raises:
        FetchError: it could not be fetched.

    """
    try:
        with typed_std.urlopen(typed_std.request(url), timeout=FETCH_SECONDS) as answer:
            return answer.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        # An HTTP refusal carries the answer's body; close it.
        err.close()
        raise FetchError from err
    except OSError as err:
        raise FetchError from err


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


def coverage(pin: list[str], names: list[str]) -> int:
    """Hold the mappings to the pin, both ways.

    Returns:
        0 when every pinned id is mapped or declined and every mapped id
        is pinned; 1 with findings otherwise. The pin equals the page by
        now, so each of its lines is `id tick-count`.

    """
    ids = [line.split()[0] for line in pin]
    uncovered = [i for i in ids if i not in names]
    stale = [i for i in names if i not in ids]
    if uncovered:
        findings.finding(
            "",
            "spec requirement(s) neither mapped nor declined:"
            + "".join(f" {i}" for i in uncovered),
            (
                "add spec_ids to the discharging [[source]] row, or a [[declined]]",
                "entry naming the decision — silence is the defect (#123 finding 3)",
            ),
        )
    if stale:
        findings.finding(
            "",
            "mapping names id(s) the spec does not have:"
            + "".join(f" {i}" for i in stale),
            ("an anchor was renamed or removed; re-map against the live page",),
        )
    return 1 if uncovered or stale else 0


def judge() -> int:
    """Compare the live page with the pin, then the mappings with the pin.

    Returns:
        The process exit status.

    """
    missing = [f for f in (MATRIX, REQUIREMENTS) if not tracked.has(f)]
    if missing:
        findings.finding(
            "",
            "on the canon, and input(s) this leg reads are missing:"
            + "".join(f" {f}" for f in missing),
            ("a canon-only audit reds on a missing input, never skips (#738).",),
        )
    if MATRIX in missing:
        # The comparison and the coverage both read the pin.
        return 1
    try:
        live = extract(fetch(PAGE))
    except FetchError:
        findings.finding("", "could not fetch the spec page — nothing was compared")
        return 1
    if not live:
        findings.finding(
            "",
            "extracted zero requirement rows — the page shape changed;",
            ("that is itself drift: re-derive the extraction and re-map (#349 S2)",),
        )
        return 1
    pin = pinned(Path(MATRIX).read_text(encoding="utf-8"))
    if sorted(pin) != sorted(live):
        findings.finding(
            "",
            "the spec's requirement matrix moved:",
            (
                *difflib.unified_diff(
                    sorted(pin), sorted(live), MATRIX, PAGE, n=0, lineterm=""
                ),
                "re-map slsa/requirements.toml against the spec, then re-pin",
                "slsa/spec-source-matrix.txt (#349 S2, the #203 lesson)",
            ),
        )
        return 1
    # The coverage reads the mappings, so it runs only when they are there.
    if missing or coverage(pin, mapped(Path(REQUIREMENTS).read_bytes())):
        return 1
    print(f"{TAG}: {len(pin)} requirement(s), matrix unchanged, all covered")
    return 0


def main(argv: list[str]) -> int:
    """Hold the pinned matrix to the live spec, and the mappings to the pin.

    Returns:
        0 when the matrix is unchanged and covered; 1 with findings when
        it moved, is not covered, or an input cannot be read.

    """
    argparse.ArgumentParser(
        prog="belt spec-drift", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    try:
        return judge()
    except decoded.UndecodableError as err:
        findings.finding("", str(err))
        return 1
