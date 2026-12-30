"""Hold a pull request's squash message to the commit canon.

The gate's "The squash message is the PR title and body" step calls this
as its one command (#1386); before that it was a 23-line `run:` block.
The behaviour is the block's, ported, and every message keeps its
wording.

WHY. The squash message exists only at merge, so `lint:commits`, which
walks the branch's commits, cannot see it. That is how an 84-character
subject reached main past a 72-column ceiling (v1.26.0's belt merge):
every branch commit was clean and the title was not. So the message the
merge will mint is composed here and held to the same tool and config
the branch commits answer to: `mise run commits:check`, reading it from
`ORG_COMMIT_MSG_FILE`.

A CUT ENTRY (#3277). A footer the changelog prints ends where the next
one begins, and the commit format reads any line that starts `word: ` or
`word #` under it as the next one. A wrap that puts such a word at a
line's start ships an entry cut mid-sentence. So once the message holds
the canon, stele is asked for each footer that cut one
(belt/stele_derive.py), and each is refused here, the last moment an
author can reword it. This is a guard: the shape that allows the cut is
the commit format's.

INPUTS. From the environment, as the step sets them: `PR_TITLE`,
`PR_BODY` and `PR_NUMBER` (values via env, never interpolated: the body
is attacker-controlled on a fork pull request). A number or a title the
step does not state is refused by name; no body is an empty one. The
message is handed to the canon in a temporary file, removed when the
check ends.

stdlib only.
"""

from __future__ import annotations

import argparse
import os
import pathlib
import string
import subprocess
import tempfile

from belt import findings, inputs, stele_derive, workflow_command


def header_line(body: str) -> None:
    """Refuse a body line GitHub's squash signer reads as a header.

    A body line that begins with `committer` makes the merge queue's
    squash commit unverifiable (#1529). GitHub signs the commit, then
    writes its `gpgsig` header after a line that begins with
    `committer` — and when the body holds one, it lands there, inside
    the message. The signature is good over the commit without the splice
    and bad over the commit as stored, so `required_signatures` reads
    it `invalid`, and the queue removes the green pull request with
    `branch_protection_failure` and no other word. Measured on #1512,
    whose body had `committer) and the row's own overrides.` at a line
    start: three queue commits, all three `invalid`.

    Raises:
        findings.RefusedError: A body line begins with `committer`.

    """
    for number, line in enumerate(body.split("\n"), start=1):
        if line.startswith("committer"):
            raise findings.RefusedError(
                f"PR body line {number} begins with 'committer': {line!r} — GitHub"
                " splices the queue squash commit's signature after that line, the"
                " commit is unverifiable and the queue drops the pull request"
                " (#1529) — reword the BODY so no line starts with 'committer'",
                annotate=True,
            )


def compose(title: str, body: str, number: str) -> str:
    """Compose the commit the squash merge will mint.

    The title is this composition's INPUT, so it must not already carry
    its OUTPUT: GitHub appends " (#N)" unconditionally, and a title
    ending in this pull request's own number mints the reference twice
    in the permanent subject. It happened on both pull requests where an
    author wrote the number in (#783 and #788), and the 72-column ceiling
    structurally cannot catch it: an appended "(#N)" is an unwrappable
    tail, and committed is wrap-aware by ruling (#800). This pull
    request's OWN number only: a title ending in the ISSUE's reference
    is the convention.

    The body is the other permanent half (#880). The API serves it
    CRLF-terminated, so the CR is stripped before measuring: an author
    must not fail on characters they cannot see. A body that is empty or
    only whitespace composes to the subject alone.

    Returns:
        The message, newline-terminated.

    Raises:
        findings.RefusedError: The title already ends in this pull request's number.

    """
    if title.endswith(f"(#{number})"):
        raise findings.RefusedError(
            "the PR title already ends in this pull request's own reference"
            f" (#{number}), and the merge appends it again — the permanent subject"
            " would carry it twice — fix the TITLE: it carries the ISSUE reference"
            " only, the squash appends the PR's",
            annotate=True,
        )
    message = f"{title} (#{number})\n"
    body = body.replace("\r", "")
    header_line(body)
    if body.strip(string.whitespace):
        message += f"\n{body}\n"
    return message


def check(path: pathlib.Path, number: str) -> None:
    """Run the commit canon over the composed message.

    Raises:
        findings.RefusedError: The message fails the commit canon.

    """
    done = subprocess.run(
        ["mise", "run", "commits:check"],
        env={**os.environ, "ORG_COMMIT_MSG_FILE": str(path)},
    )
    if done.returncode != 0:
        raise findings.RefusedError(
            "the PR title and body become the permanent squash subject (plus"
            f" ' (#{number})') and body, and they fail the commit canon — fix the"
            " TITLE or the BODY, not a commit",
            annotate=True,
        )


def uncut(path: pathlib.Path) -> None:
    """Refuse each body line that ends the changelog text above it.

    Raises:
        ExceptionGroup: stele names a cut; one `findings.RefusedError`
            for each, in the message's order.

    """
    cuts = [
        findings.RefusedError(
            f"a body line that starts with '{line.removeprefix('cut=')}' is read as a"
            " footer of its own, which ends the changelog text above it — reword so"
            " the line starts otherwise, or put a blank line before it if it is a"
            " footer of its own",
            annotate=True,
        )
        for line in stele_derive.commit(path)
        if line.startswith("cut=")
    ]
    if cuts:
        raise ExceptionGroup("the body cuts a changelog entry", cuts)


def main(argv: list[str]) -> int:
    """Compose the squash message and hold it to the commit canon.

    A message that does not hold the canon, or that cuts a changelog
    entry, is refused, annotated, where it is found. An input not set is
    the reader's refusal.

    Returns:
        0 when the message holds the canon.

    """
    argparse.ArgumentParser(
        prog="belt squash-message",
        description="Compose the squash message and hold it to the commit canon",
    ).parse_args(argv)
    number = inputs.required("PR_NUMBER")
    title = inputs.stated("PR_TITLE")
    message = compose(title, os.environ.get("PR_BODY", ""), number)
    with tempfile.NamedTemporaryFile() as handle:
        # Byte for byte, as the environment holds them.
        handle.write(os.fsencode(message))
        handle.flush()
        path = pathlib.Path(handle.name)
        check(path, number)
        uncut(path)
    workflow_command.say("squash-message: title and body mint a conforming commit")
    return 0
