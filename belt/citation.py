"""CITATION.cff: render it from REUSE.toml, and read it back (#316, #2191).

The enforcement half is lint:citation (belt/citation_check.py), which
calls `derive` in this process and compares its text to the committed
file byte for byte; `main` writes the same text in place. One
derivation, two callers, and neither runs the other: a nested `mise
run` inside a task raced the parallel lint fan-out and failed to
resolve its own lockfile (#82, #764).

A citation belongs where a release mints a DOI, and nowhere else
(#3886). `minting` is the one answer to that, and both callers ask it
first: where no tracked workflow hands `mint-doi: true` to publish.yml
the fixer writes nothing, whatever the tree tracks.

REUSE.toml is the source. What each field is, and why the two human
ones survive regeneration, is written in
fix:citation's file. In order:

  nothing mints: a named skip;
  no tracked REUSE.toml: nothing to derive from, said;
  the licence is the one the badge shield states, decided by the one
  reader both derivations call (#1589, belt/project_licence.py); none,
  or the stub's placeholder, is red;
  the author is SPDX-PackageSupplier's name, its last word the family
  name; absent, red;
  repository-code is SPDX-PackageDownloadLocation; absent, red;
  title (default: the repository URL's last segment), version
  (default 0.0.0), date-released (default: the last commit's date,
  else today) and the concept DOI are kept from a tracked
  CITATION.cff.

Each absent field is said by name, never a mute exit 1 (#911). A
refusal is `derive`'s `project_licence.UnderivedError`, and each caller
says it its own way (#2496): lint:citation lets the launcher write it
as a finding, red; `main`, the fixer, prints it, writes nothing and
exits 0. A REUSE.toml that does not parse is the reader's refusal, and
red, and so is a workflow that does not read or parse, at status 2.

The file's format is `render`'s, so what reads it is here beside it
(#3099): `read_citation` for the DOI mint (belt/release/mint_doi.py),
`concept_doi` for the DOI shield (belt/badges.py) and for `keep`.

Usage: belt citation, in the repository root. Exit 0 with one line,
or with a refusal said; 1 with a finding; 2 on a workflow that cannot be
read or parsed. yq on PATH.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import itertools
import re
from pathlib import Path

from belt import (
    decoded,
    findings,
    project_licence,
    publish_stub,
    selections,
    tracked,
    workflow_command,
)
from belt.project_licence import UnderivedError
from belt.skipped import skipped

CALLER = "fix:citation"
OUT = "CITATION.cff"
EXIT_ERROR = 2
PLACEHOLDER = "<SPDX expression>"
# The stamped date, quoted or not: `belt prepare-release` writes it
# bare, a hand edit may quote it.
RELEASED = re.compile(r'date-released: "?([0-9-]*)"?')
# An author, as `render` writes one: two lines, a name quoted or not.
FAMILY = re.compile(r'^\s*- family-names:\s*"?([^"]*?)"?\s*$')
GIVEN = re.compile(r'^\s*given-names:\s*"?([^"]*?)"?\s*$')
HEADER = """\
# Derived file (#316): fix:citation renders licence, authors and
# repository-code from REUSE.toml; the release pipeline stamps
# version and date-released; title and the concept-DOI identifier
# are the two human fields, preserved on regeneration.
# lint:citation reddens hand drift. Edit REUSE.toml, not this.
cff-version: 1.2.0
message: If you use this software, please cite it using these metadata.
"""


@dataclasses.dataclass(frozen=True)
class Render:
    """A derived citation: its text, and the two facts its line names."""

    text: str
    licence: str
    person: str


@dataclasses.dataclass
class Kept:
    """The fields a committed CITATION.cff carries over."""

    title: str
    version: str
    released: str
    concept: str | None = None


@dataclasses.dataclass(frozen=True)
class Citation:
    """What a deposit reads of CITATION.cff; no concept DOI before a first mint."""

    creators: list[str]
    licence: str
    concept_doi: str | None


def minting() -> list[str]:
    """Say where the working directory's tree has a DOI minted (#3886).

    A citation belongs in a tree that has such a workflow, and in no
    other. The workflows are the tracked ones, read through
    belt/publish_stub.py (#3486).

    Returns:
        Each workflow that hands `mint-doi: true` to publish.yml, in
        git's order.

    Raises:
        findings.RefusedError: the first workflow that does not read or
            parse, ending EXIT_ERROR.

    """
    found: list[str] = []
    for workflow in selections.selected("workflows", root=Path.cwd()):
        try:
            calls = publish_stub.publish_calls(Path(workflow))
        except decoded.UndecodableError as err:
            raise findings.RefusedError(
                str(err), subject=workflow, status=EXIT_ERROR
            ) from err
        if any(inputs.get("mint-doi") is True for inputs in calls):
            found.append(workflow)
    return found


def supplied(config: dict[str, object], key: str) -> str:
    """Read one top-level string of REUSE.toml.

    Returns:
        Its value, or "" when it is absent or not a string.

    """
    value = config.get(key)
    return value if isinstance(value, str) else ""


def location(config: dict[str, object]) -> str:
    """Read the repository's URL from REUSE.toml.

    Returns:
        SPDX-PackageDownloadLocation.

    Raises:
        UnderivedError: REUSE.toml states no download location.

    """
    url = supplied(config, "SPDX-PackageDownloadLocation")
    if not url:
        raise UnderivedError("REUSE.toml carries no SPDX-PackageDownloadLocation")
    return url


def name(config: dict[str, object]) -> str:
    """Read the repository's name from REUSE.toml, owner left off.

    A download location REUSE.toml does not state is `location`'s refusal.

    Returns:
        The last segment of the repository's URL.

    """
    return location(config).rpartition("/")[2]


def last_commit_date() -> str:
    """Date the tree's last commit, as the default date-released.

    Returns:
        The committer date, YYYY-MM-DD; today's, in UTC, on a branch
        with no commit yet.

    """
    if tracked.unborn():
        return dt.datetime.now(dt.UTC).date().isoformat()
    command = ["log", "-1", "--format=%cs"]
    return decoded.load_text(tracked.answer("date the last commit", command)).strip()


def first(lines: list[str], prefix: str) -> str:
    """Read the first line that starts with `prefix`.

    Returns:
        The rest of that line, or "" when none does.

    """
    for line in lines:
        if line.startswith(prefix):
            return line.removeprefix(prefix)
    return ""


def concept_doi(lines: list[str]) -> str | None:
    """Read the concept DOI: the first `value:` from `identifiers:` on.

    Returns:
        That line's last word, or None when there is none.

    """
    after = itertools.dropwhile(lambda line: not line.startswith("identifiers:"), lines)
    return next((line.split()[-1] for line in after if "value:" in line), None)


def keep(text: str, kept: Kept) -> Kept:
    """Carry the committed file's own fields over the defaults.

    Returns:
        The defaults, each replaced where the file states it.

    """
    lines = decoded.lines(text)
    released = next(
        (m.group(1) for line in lines if (m := RELEASED.fullmatch(line))), None
    )
    return Kept(
        title=first(lines, "title: ") or kept.title,
        version=first(lines, "version: ") or kept.version,
        released=released or kept.released,
        concept=concept_doi(lines),
    )


def names(person: str) -> tuple[str, str]:
    """Split a name into family and given names.

    Returns:
        The last word, and what precedes it; a name of one word is both.

    """
    given, space, family = person.rpartition(" ")
    return (family, given) if space else (person, person)


def render(licence: str, person: str, repo_url: str, kept: Kept) -> str:
    """Write the citation's text.

    Returns:
        The file's bytes, as text.

    """
    family, given = names(person)
    # date-released unquoted deliberately: `belt prepare-release` rewrites
    # the whole line unquoted at every release, and the
    # render must byte-match what the stamper writes or lint:citation
    # reddens every release PR (measured on canon v1.20.0's).
    text = (
        f"{HEADER}title: {kept.title}\n"
        "type: software\n"
        "authors:\n"
        f"  - family-names: {family}\n"
        f"    given-names: {given}\n"
        f"repository-code: {repo_url}\n"
        f"license: {licence}\n"
        f"version: {kept.version}\n"
        f"date-released: {kept.released}\n"
    )
    if kept.concept is not None:
        text += (
            "identifiers:\n"
            "  - type: doi\n"
            f"    value: {kept.concept}\n"
            "    description: The concept DOI of the software.\n"
        )
    return text


def read_citation(text: str) -> Citation:
    """Read the authors, the licence line and the concept DOI.

    The file is `render`'s, so these reads parse what it writes, and
    nothing more.

    - An author is a `- family-names:` line followed by a
      `given-names:` line; it is credited as "family, given".
    - The licence is the rest of the first `license: ` line, verbatim;
      "" when there is none.
    - The concept DOI is `concept_doi`'s.

    Returns:
        The three fields, unvalidated.

    """
    lines = decoded.lines(text)
    creators = []
    for here, after in itertools.pairwise(lines):
        family, given = FAMILY.match(here), GIVEN.match(after)
        if family and given:
            creators.append(f"{family.group(1)}, {given.group(1)}")
    return Citation(creators, first(lines, "license: "), concept_doi(lines))


def derive() -> Render:
    """Derive the citation from the working directory's sources.

    REUSE.toml must be tracked; the caller asks.

    Returns:
        The render.

    Raises:
        UnderivedError: a source refuses the render; the caller says it.

    """
    config = project_licence.reuse()
    licence = project_licence.licence(config)
    if licence in {"", PLACEHOLDER}:
        raise UnderivedError(
            "REUSE.toml declares no licence expression — fill it first (lint:licence)"
        )
    person = supplied(config, "SPDX-PackageSupplier").partition(" <")[0]
    if not person:
        raise UnderivedError(
            "REUSE.toml carries no SPDX-PackageSupplier — the citation needs an author"
        )
    repo_url = location(config)
    kept = Kept(
        title=name(config),
        version="0.0.0",
        released=last_commit_date(),
    )
    if tracked.has(OUT, root=Path.cwd()):
        kept = keep(decoded.text_file(Path(OUT)), kept)
    return Render(render(licence, person, repo_url, kept), licence, person)


def main(argv: list[str]) -> int:
    """Render CITATION.cff in place from REUSE.toml, where a DOI is minted.

    A REUSE.toml or a workflow that cannot be read is its reader's
    refusal, which the launcher writes, red.

    Returns:
        0 when it is rendered, refused and said, nothing mints, or there
        is no source.

    """
    argparse.ArgumentParser(
        prog="belt citation",
        description="Render CITATION.cff from REUSE.toml",
    ).parse_args(argv)
    if not minting():
        return skipped("no mint-doi request")
    # Asked of git, never the directory: an untracked file is not the
    # tree's (#2013).
    if not tracked.has("REUSE.toml", root=Path.cwd()):
        workflow_command.say(f"{CALLER}: no REUSE.toml, nothing to derive from")
        return 0
    try:
        done = derive()
    except UnderivedError as refusal:
        workflow_command.say_lines(refusal.said())
        return 0
    Path(OUT).write_text(done.text)
    workflow_command.say(
        f"{CALLER}: rendered {OUT} (licence {done.licence}, author {done.person})"
    )
    return 0
