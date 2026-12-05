"""Hold each `.bestpractices.json` to what the badge app reads (#379, #1288).

    belt bestpractices-lint FILE...

The body of `lint:bestpractices` (#2191). Each file is read as JSON
and judged three ways:

- No key is in the display-ID form. The badge app builds its input
  whitelist from the criteria YAML keys (`osps_ac_01_01_status`) while
  `projects/<id>.json` renders the display ID (`OSPS-AC-01.01_status`).
  A file built by editing that download keys every Baseline criterion
  the wrong way, and the app skips each with no error.
- It is at most MAX_FILE_SIZE bytes. The app checks the size before
  downloading and skips a larger file entirely.
- The stub a new repository copies, scaffold/.bestpractices.json,
  cites for every answer that is not `?` a URL under the canon
  repository: the org-level control that makes it true of every
  repository (#1288). The canon's coordinates come from the identity
  declaration (belt/identity.py).

A file that is not a JSON object, or an answer that is not a string or
null, is refused by name: the app cannot read it either. Exit 1 when
any file is red; the clean line counts the files.
"""

import argparse
import re
from pathlib import Path

from belt import bestpractices_drift, findings, identity

TASK = "lint:bestpractices"
STUB = "scaffold/.bestpractices.json"
# bestpractices.dev's RepoJsonDetective::MAX_FILE_SIZE.
MAX_FILE_SIZE = 100_000
DISPLAY_ID = re.compile(r"OSPS-[A-Z]{2}-\d{2}\.\d{2}_[a-z]*")


def display_ids(document: dict[str, object]) -> list[str]:
    """List the keys in the display-ID form the app silently drops.

    Returns:
        Each such key, quoted as JSON writes it, sorted.

    """
    return sorted(f'"{key}"' for key in document if DISPLAY_ID.fullmatch(key))


def unsourced(answers: dict[str, str | None], canon_url: str) -> list[str]:
    """List the stub's pre-set answers that cite nothing under the canon.

    An answer is pre-set when its status is neither `?` nor null; its
    justification must carry a URL under `canon_url`.

    Returns:
        Each such criterion, in the file's order.

    """
    found: list[str] = []
    for key, status in answers.items():
        criterion = key.removesuffix("_status")
        if criterion == key or status in {None, "?"}:
            continue
        if canon_url not in (answers.get(f"{criterion}_justification") or ""):
            found.append(criterion)
    return found


def judged(path: str, canon_url: str) -> bool:
    """Judge one file, printing a finding for each problem.

    Returns:
        True when the file is clean.

    """
    data = Path(path).read_bytes()
    clean = True
    try:
        document = bestpractices_drift.load(data, path)
        answers = bestpractices_drift.answers(document, path)
    except (ValueError, TypeError) as err:
        findings.finding("", str(err))
        document, answers, clean = {}, {}, False
    bad = display_ids(document)
    if bad:
        findings.finding(
            path,
            "display-ID keys the badge app silently drops:",
            [*bad, "use the criteria YAML key form instead: osps_ac_01_01_status"],
        )
        clean = False
    if len(data) > MAX_FILE_SIZE:
        findings.finding(
            path,
            f"{len(data)} bytes exceeds MAX_FILE_SIZE ({MAX_FILE_SIZE});",
            ["the app checks the size before downloading and skips the file entirely"],
        )
        clean = False
    missing = unsourced(answers, canon_url) if path == STUB else []
    if missing:
        findings.finding(
            path,
            f"pre-set answers that cite no URL under {canon_url}:",
            [
                *missing,
                "the stub answers only what an org-level control makes true of every",
                'repository, and cites that control; answer the rest "?" (#1288)',
            ],
        )
        clean = False
    return clean


class Args(argparse.Namespace):
    """The arguments, typed as the parser declares them."""

    files: list[str]


def main(argv: list[str]) -> int:
    """Judge every file named.

    Returns:
        0 when every file is clean, else 1.

    """
    parser = argparse.ArgumentParser(
        prog="belt bestpractices-lint", description=__doc__.splitlines()[0]
    )
    parser.add_argument("files", nargs="+", metavar="FILE", help="a tracked file")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    )
    try:
        canon_url = (
            f"https://github.com/{identity.field('owner')}/{identity.field('repo')}/"
        )
    except identity.IdentityError as err:
        findings.finding("", str(err))
        return 1
    results = [judged(path, canon_url) for path in args.files]
    if not all(results):
        return 1
    print(f"{TASK}: {len(results)} file(s) clean")
    return 0
