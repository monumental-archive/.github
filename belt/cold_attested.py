"""lint:cold-attested: every cache declaration carries its own marker.

A cache on an attested path is state injected into the build that no
provenance captures, so a cache must say why its path is unattested
with an `unattested-path:` marker. The task's comment in
mise/config.toml has the rule's history and its four marker rules
(#676, #732); this is its logic (#1911).

The workflows are read line by line, by indentation, as the canon's
two-space style writes every workflow; actionlint, earlier in the same
gate, holds the YAML well-formed. State runs across the files in the
order named: a file's first line closes the step the last one left
open, and an empty file has no first line.

- A comment block is a run of comment lines with no blank line in it.
  It is a marker when its FIRST line's first token is
  `unattested-path:`, and the marker authorises the step that ends the
  block at the marker's own indentation, that step alone. A marker
  ended by a blank line, or by any other line, introduces no step.
- A step is a `- <key>:` line at or left of the open step's indent.
- `uses: actions/cache…` declares a cache, and is red without a marker.
- `uses: jdx/mise-action@` and `uses: actions/setup-…` cache by
  default: the step must say `cache: false` or carry a marker.
- A marker on a step that declares no cache is red.

Usage:
  belt cold-attested

The workflows are the tracked ones (belt/selections.py's `workflows`),
in git's order; with none, the command says it skipped. Each is read as
UTF-8, strictly. Exit 0 with one summary line, 1 with every finding
named `<file>:<line>`, each its own refusal in the order found, 2 on a
usage or read error, the refusal naming the file. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, field
from pathlib import Path

from belt import decoded, findings, selections
from belt.skipped import skipped

EXIT_ERROR = 2
# awk's [[:space:]] within one line. load_text reads a CRLF or a lone CR
# as a newline, so a line holds no CR.
SPACE = r"[ \t\r\f\v]"
BLANK = re.compile(rf"{SPACE}*")
COMMENT = re.compile(rf"{SPACE}*#")
MARKER = re.compile(rf"{SPACE}*#{SPACE}*unattested-path:")
STEP = re.compile(rf"{SPACE}*-{SPACE}+[A-Za-z_][A-Za-z0-9_-]*:")
CACHE = re.compile(rf"[^#]*uses:{SPACE}*actions/cache")
MISE = re.compile(rf"[^#]*uses:{SPACE}*jdx/mise-action@")
SETUP = re.compile(rf"[^#]*uses:{SPACE}*actions/setup-")
CACHE_FALSE = re.compile(rf"[^#]*cache:{SPACE}*false")

NO_CACHE = "unattested-path marker on a step that declares no cache"
NO_STEP = "unattested-path marker introduces no step"
NO_MARKER = "actions/cache step carries no unattested-path marker"
DEFAULT = "{} step does not say `cache: false` and carries no unattested-path marker"
CLEAN = (
    "lint:cold-attested: every cache declaration carries its own unattested-path marker"
)


def indent(line: str) -> int:
    """Count a line's leading spaces, as awk's `match($0, /[^ ]/) - 1`.

    A line of spaces only is blank, and its indent is never read.

    Returns:
        The column of the first character that is not a space.

    """
    return len(line) - len(line.lstrip(" "))


@dataclass
class Step:
    """The open step: where it starts, its marker, and what it declares."""

    where: str
    indent: int
    auth: bool
    has_cache: bool = False
    # The action that caches by default, when the step uses one.
    dflt: str | None = None
    has_false: bool = False

    def note(self, text: str) -> None:
        """Note what one line of the step declares."""
        if CACHE.match(text):
            self.has_cache = True
        if MISE.match(text):
            self.dflt = "mise-action"
        if SETUP.match(text):
            self.dflt = "actions/setup-*"
        if CACHE_FALSE.match(text):
            self.has_false = True

    def verdict(self) -> list[str]:
        """Judge the step once it has ended.

        Returns:
            Its findings' messages.

        """
        default = None if self.has_false else self.dflt
        said = []
        if self.auth and not self.has_cache and default is None:
            said.append(NO_CACHE)
        if default is not None and not self.auth:
            said.append(DEFAULT.format(default))
        return said


@dataclass
class Block:
    """The open comment block: its first line, indent, and whether it marks."""

    start: int
    indent: int
    mark: bool


@dataclass
class Reader:
    """The awk program's state, carried across every file it reads."""

    out: list[tuple[str, str]] = field(default_factory=list)
    step: Step | None = None
    block: Block | None = None

    def say(self, where: str, message: str) -> None:
        """Record one finding."""
        self.out.append((where, message))

    def endstep(self) -> None:
        """Judge the open step, then forget it."""
        if self.step is not None:
            for message in self.step.verdict():
                self.say(self.step.where, message)
        self.step = None

    def start(self) -> None:
        """Begin a file: close the last file's step, forget its block."""
        self.endstep()
        self.block = None

    def endblock(self, name: str, *, introduces: bool) -> None:
        """Close the open comment block; a marker that introduces no step is red."""
        if self.block is not None and self.block.mark and not introduces:
            self.say(f"{name}:{self.block.start}", NO_STEP)
        self.block = None

    def line(self, name: str, number: int, text: str) -> None:
        """Read one line of the file `name`."""
        ind = indent(text)
        if BLANK.fullmatch(text):
            self.endblock(name, introduces=False)
            return
        if COMMENT.match(text):
            if self.block is None:
                self.block = Block(number, ind, MARKER.match(text) is not None)
            return
        isstep = STEP.match(text) is not None and (
            self.step is None or ind <= self.step.indent
        )
        block = self.block
        auth = block is not None and block.mark and isstep and ind == block.indent
        self.endblock(name, introduces=auth)
        if isstep:
            self.endstep()
            self.step = Step(f"{name}:{number}", ind, auth)
        elif self.step is not None and ind <= self.step.indent:
            self.endstep()
        if CACHE.match(text) and not (self.step is not None and self.step.auth):
            self.say(f"{name}:{number}", NO_MARKER)
        if self.step is not None:
            self.step.note(text)


def lines(path: Path) -> list[str]:
    """Read a workflow as UTF-8, its records split on newline, as awk's.

    A file that cannot be read raises OSError, and one that is not
    UTF-8 decoded's UndecodableError.

    Returns:
        Its lines; no final empty record.

    """
    records = decoded.load_text(path.read_bytes()).split("\n")
    if not records[-1]:
        records.pop()
    return records


def main(argv: list[str]) -> int:
    """Check every tracked workflow.

    Returns:
        0 when every cache declaration carries its own marker, or there
        is no workflow to check; argparse's 2 on a usage error.

    Raises:
        findings.RefusedError: a workflow that cannot be read (status
            EXIT_ERROR, naming it).
        ExceptionGroup: one `findings.RefusedError` per finding, named
            `<file>:<line>`, in the order found.

    """
    parser = argparse.ArgumentParser(
        prog="belt cold-attested", description="Check every tracked workflow"
    )
    parser.parse_args(argv)
    workflows = selections.selected("workflows")
    if not workflows:
        return skipped("no workflows")
    reader = Reader()
    for name in workflows:
        try:
            records = lines(Path(name))
        except (OSError, decoded.UndecodableError) as err:
            raise findings.RefusedError(
                str(err), subject=name, status=EXIT_ERROR
            ) from err
        for number, text in enumerate(records, start=1):
            if number == 1:
                reader.start()
            reader.line(name, number, text)
    reader.endstep()
    if reader.out:
        raise ExceptionGroup(
            "lint:cold-attested",
            [
                findings.RefusedError(message, subject=where)
                for where, message in reader.out
            ],
        )
    print(CLEAN)
    return 0
