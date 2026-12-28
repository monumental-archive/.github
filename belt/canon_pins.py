r"""lint:canon-pins: every canon reference is a version Renovate can bump.

Renovate is the bump mechanism (#133); a reference nothing can bump
silently rots, the v0.16.1 failure class. The task's file has the
history; this is its logic (#1911). The canon is
`identity.repository()` (#579), and each surface is the tracked files it
names, vendor/ aside (#2706). Five surfaces, each counted as a canon
reference:

  YAML, every `*.yml` and `*.yaml`: each line that is not commented
  before its `uses:` and uses `<canon>/…` carries `@<40-hex> # vX.Y.Z`;
  lefthook configs (`lefthook.yml`, `*/lefthook.yml`) naming
  `github.com/<canon>`: some line is `ref: v<digit>…`, a tag, never a
  branch;
  Renovate configs (`renovate.json`, `*/renovate.json`,
  `.github/renovate.json`) naming `github><canon>`: the reference
  carries `#v<digit>…`;
  the root mise configs (`mise.toml`, `mise.<env>.toml`, `.mise.toml`):
  each `git::` entry naming the canon, a file of the belt's tools or its
  tasks, is at the commit the gate stub pins (#3459), so a clone's belt is
  the gate's, and its line ends `# vX.Y.Z`, which Renovate moves the
  commit by;
  workflows (belt/selections.py's): no line that is not commented
  before it checks the canon out (`repository: <canon>` ending the
  line). Canon content reaches a job only through
  `uses: $/.github/actions/canon` (#165).

No reference on any surface: skipped, by name. Otherwise every
offender is named in one finding, surface by surface in the order
above, files in git's order; else one line with the count.

Usage:
  belt canon-pins

Each file is read as bytes, as grep reads it; lines split on "\n"
alone, as grep's. Exit 0 with one line, 1 with every offender named, 2
on a usage error or a file that cannot be read. Stdlib only.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from belt import findings, identity, mise_config, selections
from belt.skipped import skipped
from belt.tracked import tracked

EXIT_RED = 1
EXIT_ERROR = 2
# POSIX [[:space:]] within one line.
SPACE = r"[ \t\r\f\v]"
VERSIONED = re.compile(r"@[0-9a-f]{40} # v[0-9]+\.[0-9]+\.[0-9]+")
# What follows an include on its line: the version its commit is.
TAGGED = r",?[ \t]*# v[0-9]+\.[0-9]+\.[0-9]+[ \t]*$"
TAG_REF = re.compile(rf"^{SPACE}*ref:{SPACE}*v[0-9]", re.MULTILINE)
# The tracked files each of the first three surfaces reads.
YAML = ("*.yml", "*.yaml")
LEFTHOOK = ("lefthook.yml", "*/lefthook.yml")
RENOVATE = ("renovate.json", "*/renovate.json", ".github/renovate.json")
# The configs a repository includes the belt from (#3459).
MISE = ("mise.toml", "mise.*.toml", ".mise.toml")


def read(path: Path) -> str:
    """Read a file's bytes as grep does, a byte that is not UTF-8 kept as is.

    No message carries a file's content, only its name, so a file that
    is not UTF-8 is judged on the bytes it has.

    Returns:
        Its text, each undecodable byte a lone surrogate.

    Raises:
        findings.RefusedError: the file cannot be read, named as its subject,
            status EXIT_ERROR.

    """
    try:
        return path.read_bytes().decode(errors="surrogateescape")
    except OSError as err:
        raise findings.RefusedError(
            f"cannot be read: {err}", subject=str(path), status=EXIT_ERROR
        ) from err


class Lint:
    """The references counted and the offenders named, surface by surface."""

    def __init__(self, canon: str) -> None:
        """Start with nothing counted, for one canon's `owner/repo`."""
        self.canon = canon
        literal = re.escape(canon)
        self.pin = re.compile(rf"[^#\n]*uses:{SPACE}*{literal}/")
        self.preset = re.compile(rf"github>{literal}#v[0-9]")
        self.checkout = re.compile(
            rf"^[^#\n]*repository:{SPACE}*{literal}{SPACE}*$", re.MULTILINE
        )
        self.gate = re.compile(
            rf"[^#\n]*uses:{SPACE}*{literal}/\.github/workflows/ci\.ya?ml@([0-9a-f]+)"
        )
        # The commits the tree's gate stubs pin.
        self.gates: set[str] = set()
        self.found = 0
        self.bad: list[str] = []

    def yaml(self, name: str, text: str) -> None:
        """Count a file's canon pins; name each one with no version."""
        for line in text.split("\n"):
            if not self.pin.match(line):
                continue
            self.found += 1
            if gate := self.gate.match(line):
                self.gates.add(gate[1])
            if not VERSIONED.search(line):
                self.bad.append(f"{name}(canon pin without '@<full-sha> # vX.Y.Z')")

    def lefthook(self, name: str, text: str) -> None:
        """Count a lefthook config naming the canon; name it when no tag is ref'd."""
        if f"github.com/{self.canon}" not in text:
            return
        self.found += 1
        if not TAG_REF.search(text):
            self.bad.append(
                f"{name}(lefthook canon remote must ref a v* tag, not a branch)"
            )

    def renovate(self, name: str, text: str) -> None:
        """Count a Renovate config naming the canon; name it when untagged."""
        if f"github>{self.canon}" not in text:
            return
        self.found += 1
        if not self.preset.search(text):
            self.bad.append(f"{name}(preset reference must carry #vX.Y.Z)")

    def mise(self, name: str, text: str) -> None:
        """Count a mise config's canon entries; name what each one lacks."""
        for path, ref in mise_config.canon_entries(Path(name), self.canon):
            self.found += 1
            if {ref} != self.gates:
                self.bad.append(
                    f"{name}({path} at {ref or 'no commit'}, not the gate stub's)"
                )
            written = re.escape(f'{path}?ref={ref}"')
            if not re.search(rf"^[^#\n]*{written}{TAGGED}", text, re.MULTILINE):
                self.bad.append(f"{name}({path} without '# vX.Y.Z')")

    def workflow(self, name: str, text: str) -> None:
        """Count a workflow's canon checkouts; name it when it has any."""
        checkouts = sum(1 for _ in self.checkout.finditer(text))
        if checkouts:
            self.bad.append(
                f"{name}({checkouts} canon checkout(s) — use $/.github/actions/canon)"
            )

    def report(self) -> int:
        """Print the verdict.

        Returns:
            0 when every reference is versioned or there is none,
            EXIT_RED otherwise.

        """
        if self.bad:
            listed = "".join(f" {each}" for each in self.bad)
            findings.finding(
                "",
                f"unversioned canon references:{listed}",
                [
                    "every canon reference pins a tag Renovate can bump (#133);",
                    "workflow pins: '@<sha> # vX.Y.Z', lefthook: 'ref: vX.Y.Z',",
                    f"preset: 'github>{self.canon}#vX.Y.Z', a mise config's",
                    "includes: '?ref=<sha>' and '# vX.Y.Z', the gate stub's; canon",
                    "content in a job comes only via $/.github/actions/canon (#165).",
                ],
            )
            return EXIT_RED
        if not self.found:
            return skipped("no canon references")
        print(f"lint:canon-pins: {self.found} canon references, all versioned")
        return 0


def main(argv: list[str]) -> int:
    """Check every canon reference on the five surfaces.

    Returns:
        0 when every reference is versioned or there is none, EXIT_RED
        with every offender named; argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt canon-pins",
        description="Check every canon reference on the five surfaces",
    ).parse_args(argv)
    lint = Lint(identity.repository())
    surfaces = (
        (lint.yaml, tracked(selections.VENDOR, *YAML)),
        (lint.lefthook, tracked(selections.VENDOR, *LEFTHOOK)),
        (lint.renovate, tracked(selections.VENDOR, *RENOVATE)),
        # After the YAML, which names the gate stub's commit.
        (lint.mise, tracked(*MISE)),
        (lint.workflow, selections.selected("workflows")),
    )
    for check, names in surfaces:
        for name in names:
            check(name, read(Path(name)))
    return lint.report()
