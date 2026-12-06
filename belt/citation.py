"""fix:citation: render CITATION.cff from REUSE.toml (#316, #2191).

The enforcement half is lint:citation (belt/citation_check.py), which
calls `derive` in this process and compares its text to the committed
file byte for byte; `main` writes the same text in place. One
derivation, two callers, and neither runs the other: a nested `mise
run` inside a task raced the parallel lint fan-out and failed to
resolve its own lockfile (#82, #764).

REUSE.toml is the source. What each field is, and why the two human
ones survive regeneration, is written at fix:citation in
mise/config.toml. In order:

  no tracked REUSE.toml: a named skip;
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
refusal is `derive`'s `RefusedError`, and each caller says it its own
way (#2496): lint:citation writes it as a finding and is red; `main`,
the fixer, prints it, writes nothing and exits 0. A REUSE.toml that
does not parse is the reader's finding, and red.

Usage: belt citation, in the repository root. Exit 0 with one line,
or with a refusal said; 1 with a finding.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import itertools
import re
import subprocess
from pathlib import Path

from belt import project_licence, tracked
from belt.project_licence import RefusedError

EXIT_RED = 1
CALLER = "fix:citation"
OUT = "CITATION.cff"
PLACEHOLDER = "<SPDX expression>"
# The stamped date, quoted or not: `belt prepare-release` writes it
# bare, a hand edit may quote it.
RELEASED = re.compile(r'date-released: "?([0-9-]*)"?')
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
    concept: str = ""


def supplied(config: dict[str, object], key: str) -> str:
    """Read one top-level string of REUSE.toml.

    Returns:
        Its value, or "" when it is absent or not a string.

    """
    value = config.get(key)
    return value if isinstance(value, str) else ""


def last_commit_date() -> str:
    """Date the tree's last commit, as the default date-released.

    Returns:
        The committer date, YYYY-MM-DD; today's, in UTC, where git has
        no commit to read.

    """
    done = subprocess.run(
        ["git", "log", "-1", "--format=%cs"], capture_output=True, text=True
    )
    if done.returncode == 0:
        return done.stdout.strip()
    return dt.datetime.now(dt.UTC).date().isoformat()


def first(lines: list[str], prefix: str) -> str:
    """Read the first line that starts with `prefix`.

    Returns:
        The rest of that line, or "" when none does.

    """
    for line in lines:
        if line.startswith(prefix):
            return line.removeprefix(prefix)
    return ""


def concept_doi(lines: list[str]) -> str:
    """Read the concept DOI: the first `value:` from `identifiers:` on.

    Returns:
        That line's last word, or "" when there is none.

    """
    after = itertools.dropwhile(lambda line: not line.startswith("identifiers:"), lines)
    return next((line.split()[-1] for line in after if "value:" in line), "")


def keep(text: str, kept: Kept) -> Kept:
    """Carry the committed file's own fields over the defaults.

    Returns:
        The defaults, each replaced where the file states it.

    """
    lines = text.split("\n")
    released = next(
        (m.group(1) for line in lines if (m := RELEASED.fullmatch(line))),
        "",  # pragma: no mutate -- None and "" both fall to the default through `or`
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
    if kept.concept:
        text += (
            "identifiers:\n"
            "  - type: doi\n"
            f"    value: {kept.concept}\n"
            "    description: The concept DOI of the software.\n"
        )
    return text


def derive() -> Render | None:
    """Derive the citation from the working directory's sources.

    REUSE.toml must be tracked; the caller asks.

    Returns:
        The render, or None when REUSE.toml cannot be read, which its
        reader writes as a finding.

    Raises:
        RefusedError: a source refuses the render; the caller says it.

    """
    config = project_licence.reuse()
    licence = None if config is None else project_licence.licence(CALLER, config)
    if config is None or licence is None:
        return None
    if licence in {"", PLACEHOLDER}:
        msg = "REUSE.toml declares no licence expression — fill it first (lint:licence)"
        raise RefusedError(msg)
    person = supplied(config, "SPDX-PackageSupplier").partition(" <")[0]
    if not person:
        msg = (
            "REUSE.toml carries no SPDX-PackageSupplier — the citation needs an author"
        )
        raise RefusedError(msg)
    repo_url = supplied(config, "SPDX-PackageDownloadLocation")
    if not repo_url:
        msg = "REUSE.toml carries no SPDX-PackageDownloadLocation"
        raise RefusedError(msg)
    kept = Kept(
        title=repo_url.rpartition("/")[2],
        version="0.0.0",
        released=last_commit_date(),
    )
    if tracked.has(OUT, root=Path.cwd()):
        kept = keep(Path(OUT).read_text(), kept)
    return Render(render(licence, person, repo_url, kept), licence, person)


def main(argv: list[str]) -> int:
    """Render CITATION.cff in place from REUSE.toml.

    Returns:
        0 when it is rendered, refused and said, or there is no source;
        EXIT_RED when REUSE.toml cannot be read.

    """
    argparse.ArgumentParser(
        prog="belt citation",
        description="Render CITATION.cff from REUSE.toml",
    ).parse_args(argv)
    # Asked of git, never the directory: an untracked file is not the
    # tree's (#2013).
    if not tracked.has("REUSE.toml", root=Path.cwd()):
        print(f"{CALLER}: no REUSE.toml, nothing to derive from")
        return 0
    try:
        done = derive()
    except RefusedError as refusal:
        print(refusal.said(CALLER), end="", flush=True)
        return 0
    if done is None:
        return EXIT_RED
    Path(OUT).write_text(done.text)
    print(f"{CALLER}: rendered {OUT} (licence {done.licence}, author {done.person})")
    return 0
