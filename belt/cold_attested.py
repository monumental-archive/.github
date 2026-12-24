"""lint:cold-attested: a workflow's caches each carry a marker, an action has none.

A cache on an attested path is state injected into the build that no
provenance captures, so a cache must say why its path is unattested
with an `unattested-path:` marker. The task's comment in
mise/config.toml has the rule's history and its four marker rules
(#676, #732); this is its logic (#1911).

The files are read line by line, by indentation, as the canon's
two-space style writes them; earlier in the same gate actionlint holds
a workflow's YAML well-formed, and yamllint an action's. A step and a
comment block end with their file.

In a workflow:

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

In an action definition no marker is accepted (#3124). Its steps join
whichever job calls it, in any repository, so it has no path of its own
to call unattested:

- a comment line whose first token is `unattested-path:` is red, on any
  line of its block, and authorises nothing;
- a step that declares a cache is red;
- a step that caches by default must say `cache: false`.

Usage:
  belt cold-attested

The files are the tracked workflows and action definitions
(belt/selections.py's `actions`), in git's order; with none, the command
says it skipped. A file of that selection that is not in `workflows` is
an action definition. Each is read as UTF-8, strictly. Exit 0 with one
summary line, 1 with every finding named `<file>:<line>`, each its own
refusal in the order found, 2 on a usage or read error, the refusal
naming the file. Stdlib only.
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
MARKER_IN_ACTION = (
    "unattested-path marker in an action: an action has no path of its own,"
    " and a cache belongs to the workflow that runs it"
)
CACHE_IN_ACTION = (
    "actions/cache step in an action: a cache belongs to the workflow that runs it"
)
DEFAULT_IN_ACTION = "{} step in an action does not say `cache: false`"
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
    """The open step: its first line, its marker, and what it declares."""

    start: int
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

    def verdict(self, unsaid: str) -> list[str]:
        """Judge the step once it has ended.

        `unsaid` is the finding on a step left to cache by default, with
        a place for the action's name.

        Returns:
            Its findings' messages.

        """
        default = None if self.has_false else self.dflt
        said = []
        if self.auth and not self.has_cache and default is None:
            said.append(NO_CACHE)
        if default is not None and not self.auth:
            said.append(unsaid.format(default))
        return said


@dataclass
class Block:
    """The open comment block: its first line, indent, and whether it marks."""

    start: int
    indent: int
    mark: bool


@dataclass
class Reader:
    """One file, what is open in it, and every finding so far."""

    name: str
    # An action definition, where no marker is accepted; else a workflow.
    action: bool
    out: list[findings.RefusedError] = field(default_factory=list)
    step: Step | None = None
    block: Block | None = None

    def say(self, number: int, message: str) -> None:
        """Record one finding, at a line of the file."""
        where = f"{self.name}:{number}"
        self.out.append(findings.RefusedError(message, subject=where))

    def endstep(self) -> None:
        """Judge the open step, then forget it."""
        if self.step is not None:
            unsaid = DEFAULT_IN_ACTION if self.action else DEFAULT
            for message in self.step.verdict(unsaid):
                self.say(self.step.start, message)
        self.step = None

    def endblock(self) -> None:
        """Close the open comment block, which introduced no step: red if a marker."""
        if self.block is not None and self.block.mark:
            self.say(self.block.start, NO_STEP)
        self.block = None

    def comment(self, number: int, text: str) -> None:
        """Read one comment line: an action's opens no block, so marks no step."""
        mark = MARKER.match(text) is not None
        if self.action:
            if mark:
                self.say(number, MARKER_IN_ACTION)
        elif self.block is None:
            self.block = Block(number, indent(text), mark)

    def line(self, number: int, text: str) -> None:
        """Read one line."""
        if BLANK.fullmatch(text):
            self.endblock()
            return
        if COMMENT.match(text):
            self.comment(number, text)
            return
        ind = indent(text)
        isstep = STEP.match(text) is not None and (
            self.step is None or ind <= self.step.indent
        )
        block = self.block
        auth = block is not None and block.mark and isstep and ind == block.indent
        if auth:
            self.block = None
        else:
            self.endblock()
        if isstep:
            self.endstep()
            self.step = Step(number, ind, auth)
        elif self.step is not None and ind <= self.step.indent:
            self.endstep()
        if CACHE.match(text) and not (self.step is not None and self.step.auth):
            self.say(number, CACHE_IN_ACTION if self.action else NO_MARKER)
        if self.step is not None:
            self.step.note(text)


def lines(path: Path) -> list[str]:
    """Read a file as UTF-8, its records split on newline, as awk's.

    A file that cannot be read raises OSError, and one that is not
    UTF-8 decoded's UndecodableError.

    Returns:
        Its lines; no final empty record.

    """
    records = decoded.load_text(path.read_bytes()).split("\n")
    if not records[-1]:
        records.pop()
    return records


def judged(name: str, *, action: bool) -> list[findings.RefusedError]:
    """Judge one workflow, or one action definition.

    Returns:
        A refusal per finding, named `<file>:<line>`, in the order found.

    Raises:
        findings.RefusedError: it cannot be read (status EXIT_ERROR,
            naming it).

    """
    try:
        records = lines(Path(name))
    except (OSError, decoded.UndecodableError) as err:
        raise findings.RefusedError(str(err), subject=name, status=EXIT_ERROR) from err
    reader = Reader(name, action)
    for number, text in enumerate(records, start=1):
        reader.line(number, text)
    reader.endstep()
    return reader.out


def main(argv: list[str]) -> int:
    """Check every tracked workflow and action.

    Returns:
        0 when every cache a workflow declares carries its own marker and
        no action declares one, or there is no file to check; argparse's
        2 on a usage error.

    Raises:
        ExceptionGroup: one `findings.RefusedError` per finding, named
            `<file>:<line>`, in the order found.

    """
    parser = argparse.ArgumentParser(
        prog="belt cold-attested", description="Check every tracked workflow and action"
    )
    parser.parse_args(argv)
    files = selections.selected("actions")
    if not files:
        return skipped("no workflows or actions")
    workflows = selections.selected("workflows")
    found = [f for name in files for f in judged(name, action=name not in workflows)]
    if found:
        raise ExceptionGroup("lint:cold-attested", found)
    print(CLEAN)
    return 0
