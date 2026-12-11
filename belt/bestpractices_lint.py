"""Hold each `.bestpractices.json` to what the badge app reads (#379, #1288).

    belt bestpractices-lint

The body of `lint:bestpractices` (#2191). It judges every tracked
`.bestpractices.json` (at the top, one directory down, and
`.project.d/bestpractices.json`, outside `vendor/`), and skips by
name where there is none. Each file is read as JSON and judged three
ways:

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

from belt import bestpractices_drift, findings, identity, tracked
from belt.skipped import skipped

TASK = "lint:bestpractices"
STUB = "scaffold/.bestpractices.json"
# bestpractices.dev's RepoJsonDetective::MAX_FILE_SIZE.
MAX_FILE_SIZE = 100_000
DISPLAY_ID = re.compile(r"OSPS-[A-Z]{2}-\d{2}\.\d{2}_[a-z]*")
# The files the badge app reads, where a repository keeps them.
FILES = (
    ":!vendor/**",
    ".bestpractices.json",
    "*/.bestpractices.json",
    ".project.d/bestpractices.json",
)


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


def judged(path: str, canon_url: str) -> list[findings.RefusedError]:
    """Judge one file, every rule, whatever an earlier rule found.

    Returns:
        A refusal per problem, in rule order; none when it is clean.

    """
    data = Path(path).read_bytes()
    refused: list[findings.RefusedError] = []
    document: dict[str, object] = {}
    answers: dict[str, str | None] = {}
    try:
        document = bestpractices_drift.load(data, path)
        answers = bestpractices_drift.answers(document, path)
    except findings.RefusedError as unread:
        refused.append(unread)
    bad = display_ids(document)
    if bad:
        refused.append(
            findings.RefusedError(
                "display-ID keys the badge app silently drops:",
                [*bad, "use the criteria YAML key form instead: osps_ac_01_01_status"],
                subject=path,
            )
        )
    if len(data) > MAX_FILE_SIZE:
        refused.append(
            findings.RefusedError(
                f"{len(data)} bytes exceeds MAX_FILE_SIZE ({MAX_FILE_SIZE});",
                [
                    (
                        "the app checks the size before downloading and skips the file"
                        " entirely"
                    )
                ],
                subject=path,
            )
        )
    missing = unsourced(answers, canon_url) if path == STUB else []
    if missing:
        refused.append(
            findings.RefusedError(
                f"pre-set answers that cite no URL under {canon_url}:",
                [
                    *missing,
                    (
                        "the stub answers only what an org-level control makes true of"
                        " every"
                    ),
                    'repository, and cites that control; answer the rest "?" (#1288)',
                ],
                subject=path,
            )
        )
    return refused


def main(argv: list[str]) -> int:
    """Judge every tracked file the badge app reads.

    Returns:
        0, after the skip line or the clean line.

    Raises:
        findings.RefusedError: the canon's identity cannot be read.
        ExceptionGroup: of a findings.RefusedError per problem.

    """
    argparse.ArgumentParser(
        prog="belt bestpractices-lint", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = tracked.tracked(*FILES, root=Path.cwd())
    if not files:
        return skipped("no .bestpractices.json")
    try:
        canon_url = (
            f"https://github.com/{identity.field('owner')}/{identity.field('repo')}/"
        )
    except identity.IdentityError as err:
        raise findings.RefusedError(str(err)) from err
    refused = [refusal for path in files for refusal in judged(path, canon_url)]
    if refused:
        raise ExceptionGroup("lint:bestpractices is red", refused)
    print(f"{TASK}: {len(files)} file(s) clean")
    return 0
