"""lint:signer-pin: a tree states the trusted signer exactly once.

The sign.yml@<sha> `uses:` lines are the one statement of the signer
identity; everything that needs it derives from them at run time. The
task's comment in mise/config.toml has the history (#296, #314, #316);
this is its logic (#1911). Each of these found is said, and the run is
red once:

  a hand-written `--signer-digest <40-hex>` literal on any line (#314
  finding 1): nothing bumps it, so it drifts from the pin;
  security/signer.pin exists: the deleted second copy (#316 finding 2);
  a workflow reads security/signer.pin on a non-comment line;
  the signer is pinned at more than one digest: a partial bump.

With none of these, no signer reference at all is a skip, said by
name.

Usage:
  belt signer-pin

The workflows are belt/selections.py's, tracked in the working
directory's tree, asked of git there as the pin file is (#2013); none
is a skip, said so (#2706). The canon is `identity.repository()` and
the signer's workflow path the identity's `signer-workflow` (#579).
Each workflow is read as UTF-8, strictly; every one that cannot be is
a refusal, the file its subject, all of them raised together. Exit 0
with one line, 1 with the findings, 2 on a usage error or with every
workflow that cannot be read named. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from belt import decoded, findings, identity, selections, tracked
from belt.skipped import skipped

EXIT_RED = 1
EXIT_ERROR = 2
PIN_FILE = "security/signer.pin"
# The canon, the signer, and at least one workflow.
# grep's [[:space:]] within one line: lines split on "\n" alone, as grep's.
SPACE = r"[ \t\r\f\v]"
LITERAL = re.compile(rf"--signer-digest{SPACE}+[0-9a-f]{{40}}")
READER = re.compile(r"^[^#]*security/signer\.pin")


def lines_of(text: str) -> list[str]:
    """Split a file into grep's lines: on newline, no empty last line.

    Returns:
        The lines, in order.

    """
    lines = text.split("\n")
    if not lines[-1]:
        lines.pop()
    return lines


def literals(texts: dict[str, list[str]]) -> list[str]:
    """Find every hand-written --signer-digest literal, as grep -n names it.

    The file is named only when more than one is searched, as grep does.

    Returns:
        One `[file:]line:text` entry per matching line, in order.

    """
    named = len(texts) > 1
    found: list[str] = []
    for name, lines in texts.items():
        for number, line in enumerate(lines, 1):
            if LITERAL.search(line):
                where = f"{name}:" if named else ""
                found.append(f"{where}{number}:{line}")
    return found


def readers(texts: dict[str, list[str]]) -> list[str]:
    """Name every workflow that reads the pin file on a non-comment line.

    Returns:
        The names, in order.

    """
    return [
        name
        for name, lines in texts.items()
        if any(READER.search(line) for line in lines)
    ]


def refs(texts: dict[str, list[str]], signer: str) -> list[str]:
    """Collect every distinct signer reference, sorted.

    Returns:
        Each `<signer>@<sha>` once.

    """
    pattern = re.compile(rf"{re.escape(signer)}@[0-9a-f]{{40}}")
    return sorted({
        match.group(0)
        for lines in texts.values()
        for line in lines
        for match in pattern.finditer(line)
    })


def judge(canon: str, signer: str, texts: dict[str, list[str]]) -> int:
    """Judge the workflows' signer references.

    Returns:
        0 when they agree or there are none, EXIT_RED otherwise.

    """
    red = False  # pragma: no mutate -- None is falsy as False is; every read is a truth test
    found = literals(texts)
    if found:
        findings.finding(
            "",
            "hand-written --signer-digest literal — nothing bumps it, so it"
            " drifts from the uses: pin the certificate will carry (#314):",
            [
                *found,
                f"derive it instead: uses: {canon}/.github/actions/verify-signed",
                "($/.github/actions/verify-signed from a canon-owned workflow)",
            ],
        )
        red = True
    # Asked of git, never the directory: an untracked copy is no
    # second statement (#2013).
    if tracked.has(PIN_FILE, root=Path.cwd()):
        findings.finding(
            "",
            f"{PIN_FILE} exists — the second copy of the signer identity was"
            " deleted (#316 finding 2)",
            [
                (
                    "the uses: lines are the single statement of the trusted signer;"
                    " verifiers derive from them"
                ),
                (
                    "(a standalone pin file has no Renovate manager the first-party"
                    " group can match, so it"
                ),
                (
                    "bumps on a separate branch that can never pass this lint — the"
                    " two-branch split)"
                ),
            ],
        )
        red = True
    reading = readers(texts)
    if reading:
        findings.finding(
            "",
            f"workflows read {PIN_FILE} (on a non-comment line) but the file is"
            " deleted (#316 finding 2) — derive from the sign.yml uses: pin"
            " instead:",
            reading,
        )
        red = True
    pinned = refs(texts, signer)
    if len(pinned) > 1:
        findings.finding(
            "",
            "sign.yml pinned at more than one digest — a tree states the trusted"
            " signer once:",
            [
                *pinned,
                (
                    "a partial bump left the tree disagreeing with itself; move every"
                    " uses: line together"
                ),
            ],
        )
        red = True
    if red:
        return EXIT_RED
    if not pinned:
        print("lint:signer-pin: no signer references, skipped")
        return 0
    _, digest = pinned[0].split("@")
    print(f"lint:signer-pin: all signer references agree on {digest}")
    return 0


def main(argv: list[str]) -> int:
    """Check the signer references in every tracked workflow.

    Returns:
        0 when they hold, or there is no workflow; EXIT_RED on a
        violation; argparse's 2 on a usage error.

    Raises:
        ExceptionGroup: every workflow that cannot be read, each a
            `findings.RefusedError` naming it, status EXIT_ERROR. The
            digests agree across every workflow, so one unread leaves
            nothing whole to judge.

    """
    argparse.ArgumentParser(
        prog="belt signer-pin",
        description="Check the signer references in every tracked workflow",
    ).parse_args(argv)
    workflows = selections.selected("workflows", root=Path.cwd())
    if not workflows:
        return skipped("no workflows")
    canon = identity.repository()
    signer = identity.field("signer-workflow")
    texts: dict[str, list[str]] = {}
    unread: list[findings.RefusedError] = []
    for name in workflows:
        try:
            texts[name] = lines_of(decoded.load_text(Path(name).read_bytes()))
        except (OSError, decoded.UndecodableError) as err:
            unread.append(
                findings.RefusedError(str(err), subject=name, status=EXIT_ERROR)
            )
    if unread:
        raise ExceptionGroup("workflows that cannot be read", unread)
    return judge(canon, signer, texts)
