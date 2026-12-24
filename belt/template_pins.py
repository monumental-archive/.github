"""lint:template-pins: workflow templates pin one released canon SHA (#1887).

Found by the #28 pre-close audit: all five templates sat a day behind
the canon, predating three shipped fixes, with nothing anywhere going
red — a repository standing up from the templates would have inherited
known bugs. The deterministic properties:

  every canon pin is a full 40-hex SHA, an ancestor of HEAD (never
  unmerged or foreign history);
  every pinned template agrees on ONE SHA (stub pins move together);
  that SHA names a released tag `v*` (#233): a copier depends on a
  commit that was cut, signed and published, not on any ancestor. A
  clone with no tags says it skipped this, by name, never silently;
  scorecard.yml calls no reusable workflow: it is self-contained by
  design, since Scorecard's publish validation rejects reusables. Its
  canon pins are the two canon actions its `report` job needs: `canon`
  (.github/actions/canon), for the belt's Python (#1887, owner's ruling
  2026-11-21), and `standing-issue` (.github/actions/standing-issue),
  which runs belt/standing_issue.py, so the copy holds pins and no
  belt command line (#2224). Both are held to the one released SHA
  every other pin is.

Deliberately NOT required: pin == HEAD, which would couple every canon
commit to a template touch. Staleness is audit:org-pins' judgement, on
its schedule, not the gate's.

Usage:
  belt template-pins

The templates are belt/selections.py's, tracked; none is a skip, said
so (#2706). The canon is `identity.repository()` (#579). Each template
is read as UTF-8, strictly; one that cannot be is the one refusal, the
file its subject. Exit 0 with one summary line, 1 with every
violation, 2 on a usage or read error. Stdlib only, and git on PATH,
run in the repository whose templates these are.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from belt import decoded, findings, identity, selections, tracked, typed_std
from belt.skipped import skipped

EXIT_RED = 1
EXIT_ERROR = 2
# The canon actions scorecard.yml may pin (#1887, #2224).
ACTIONS = ("/.github/actions/canon@", "/.github/actions/standing-issue@")
SHA = re.compile(r"@([0-9a-f]{40})")


def canon_lines(text: str, canon: str) -> list[str]:
    """Name the lines of a template that pin the canon.

    Returns:
        Each `uses:` line naming `<canon>/`, in order.

    """
    pin = re.compile(rf"uses:\s*{re.escape(canon)}/")
    return [line for line in text.splitlines() if pin.search(line)]


def template_pins(path: Path, text: str, canon: str) -> tuple[list[str], list[str]]:
    """Read one template's canon pins.

    Returns:
        The SHAs it pins, in order, and one violation per bad pin.

    """
    lines = canon_lines(text, canon)
    bad: list[str] = []
    if path.name.startswith("scorecard."):
        actions = [f"{canon}{action}" for action in ACTIONS]
        allowed = [line for line in lines if any(a in line for a in actions)]
        if len(allowed) != len(lines):
            bad.append(f"{path}(pins a reusable workflow: self-contained by design)")
        lines = allowed
    shas: list[str] = []
    for line in lines:
        match = SHA.search(line)
        if match is None:
            bad.append(f"{path}(pin is not a full 40-hex SHA)")
            continue
        sha = typed_std.required(match, 1)
        shas.append(sha)
        if not merged(sha):
            bad.append(f"{path}({sha[:8]} not an ancestor of HEAD)")
    return shas, bad


def merged(sha: str) -> bool:
    """Say whether HEAD's history holds a commit.

    Returns:
        False for a SHA this clone does not hold, which is no ancestor
        either, and for a commit off HEAD's history.

    """
    if tracked.commit(sha) is None:
        return False
    question = ["merge-base", "--is-ancestor", sha, "HEAD"]
    return tracked.asked(f"{sha} is an ancestor of HEAD", question) is not None


def first_tag(*args: str) -> str | None:
    """Name the first release tag git lists for a query.

    Returns:
        The tag, or None when there is none.

    """
    command = ["tag", *args, "--list", "v[0-9]*"]
    listed = tracked.answer("list the release tags", command).decode().splitlines()
    return listed[0] if listed else None


def released(shas: list[str]) -> tuple[list[str], list[str]]:
    """Name the release each SHA is, or that it is none.

    Returns:
        What the summary names as released: each SHA's tag, or that the
        check was skipped. And one violation per SHA that names no
        release.

    """
    if first_tag() is None:
        return ["(no tags in this clone, released-tag check skipped)"], []
    names: list[str] = []
    bad: list[str] = []
    for sha in shas:
        tag = first_tag("--points-at", sha)
        if tag is not None:
            names.append(tag)
        else:
            bad.append(
                f"({sha[:8]} names no released tag — pins must name a release,"
                " not any ancestor)"
            )
    return names, bad


def read(path: Path) -> str:
    """Read a template as UTF-8, strictly.

    Returns:
        Its text.

    Raises:
        findings.RefusedError: the file cannot be read or is not UTF-8,
            named as its subject, status EXIT_ERROR.

    """
    try:
        return decoded.text_file(path)
    except (OSError, decoded.UndecodableError) as err:
        raise findings.RefusedError(
            f"cannot be read as UTF-8: {err}", subject=str(path), status=EXIT_ERROR
        ) from err


def main(argv: list[str]) -> int:
    """Check every tracked template's canon pins.

    Returns:
        0 when they hold, or there is no template; EXIT_RED on a
        violation; argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt template-pins", description="Check every template's canon pins"
    ).parse_args(argv)
    templates = selections.selected("templates")
    if not templates:
        return skipped("no workflow-templates/")
    canon = identity.repository()
    shas: list[str] = []
    bad: list[str] = []
    for path in map(Path, templates):
        pinned, found = template_pins(path, read(path), canon)
        shas += pinned
        bad += found
    # One template may pin one SHA twice (scorecard's two actions).
    distinct: list[str] = []
    for sha in shas:
        if sha not in distinct:
            distinct.append(sha)
    if len(distinct) > 1:
        listed = " ".join(distinct)
        bad.append(f"(templates disagree, {len(distinct)} distinct SHAs: {listed})")
    names, unreleased = released(distinct)
    bad += unreleased
    if bad:
        findings.finding(
            "",
            f"template pin violations: {' '.join(bad)}",
            [
                "templates pin one merged, RELEASED canon SHA and move together",
                (
                    "(#111, #233); scorecard.yml pins the canon actions,"
                    " never a reusable (#1887, #2224)."
                ),
            ],
        )
        return EXIT_RED
    print(
        f"lint:template-pins: {len(shas)} pins at one ancestor SHA, scorecard calls"
        " no reusable, released as",
        *names,
    )
    return 0
