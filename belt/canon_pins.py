r"""lint:canon-pins: every canon reference is a version Renovate can bump.

Renovate is the bump mechanism (#133); a reference nothing can bump
silently rots, the v0.16.1 failure class. The task's file has the
history; this is its logic (#1911). The canon is
`identity.repository()` (#579), and each surface is the tracked files it
names, vendor/ aside (#2706). Five surfaces, each counted as a canon
reference:

  YAML, every `*.yml` and `*.yaml`: each `uses` of a job or a step that
  names `<canon>/…` stands on a line Renovate reads (RENOVATE_USES),
  its ref 40 hex and its line comment `vX.Y.Z`. A file that is no
  workflow, action or template has no `uses`;
  lefthook configs (`lefthook.yml`, `*/lefthook.yml`) naming
  `github.com/<canon>`: some line is `ref: v<digit>…`, a tag, never a
  branch;
  Renovate configs (`renovate.json`, `*/renovate.json`,
  `.github/renovate.json`) naming `github><canon>`: each reference
  carries `#v<digit>…`;
  every mise config read at the root (`mise.toml`, `mise.<env>.toml`,
  `.config/mise.toml` and the rest): each remote entry of its `include`
  and its task includes is a file or directory of the canon's, by the one
  address the scaffold writes, at the commit the gate stub pins (#3459),
  so a clone's belt is the gate's, and its line ends `# vX.Y.Z`, which
  Renovate moves the commit by;
  workflows (belt/selections.py's): no job or step checks the canon out
  (its `with.repository` is `<canon>`). Canon content reaches a job
  only through `uses: $/.github/actions/canon` (#165).

No reference on any surface: skipped, by name. Otherwise every
offender is named in one finding, surface by surface in the order
above, files in git's order; else one line with the count.

Usage:
  belt canon-pins

A YAML file is read through belt/workflow_yaml.py, which refuses one yq
cannot parse; a lefthook or a Renovate config is read as bytes, as grep
reads it. Exit 0 with one line, 1 with every offender named, 2 on a
usage error or a file that cannot be read or decoded. Stdlib, and yq on PATH.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from belt import (
    decoded,
    findings,
    gate_cache_key,
    identity,
    mise_config,
    selections,
    workflow_command,
    workflow_yaml,
)
from belt.skipped import skipped
from belt.tracked import tracked

EXIT_RED = 1
EXIT_ERROR = 2
# POSIX [[:space:]] within one line.
SPACE = r"[ \t\r\f\v]"
# What follows an include on its line: the version its commit is.
TAGGED = r",?[ \t]*# v[0-9]+\.[0-9]+\.[0-9]+[ \t]*$"
SHA = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
# How Renovate finds a `uses`: by its line, up to the reference. This is
# `usesLineRegex` of Renovate 45.47.1, the release the org runs, in
# lib/modules/manager/github-actions/parse.ts, and the quote its
# `parseQuote` takes off where the same one closes the reference. A
# canon reference on any other line is one it never bumps (#3456).
RENOVATE_USES = re.compile(r"""^\s+(?:-\s+)?uses\s*:\s*(?P<quote>["']?)""")
TAG_REF = re.compile(rf"^{SPACE}*ref:{SPACE}*v[0-9]", re.MULTILINE)
# The tracked files each of the first three surfaces reads.
YAML = ("*.yml", "*.yaml")
LEFTHOOK = ("lefthook.yml", "*/lefthook.yml")
RENOVATE = ("renovate.json", "*/renovate.json", ".github/renovate.json")
# The configs mise reads at a repository's root (#3459): an include in any
# of them is one mise takes.
MISE = tuple(p for p in gate_cache_key.MISE_CONFIGS if p.endswith(".toml"))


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


def uses(path: Path) -> list[workflow_yaml.Uses]:
    """Read every `uses` of a YAML file.

    Returns:
        One record per job or step that has one, in file order.

    Raises:
        findings.RefusedError: the file cannot be read, is not UTF-8 or
            does not parse, named as its subject, status EXIT_ERROR.

    """
    try:
        return workflow_yaml.uses(path)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            str(err), subject=err.subject, status=EXIT_ERROR
        ) from err


def pins(path: Path, canon: str) -> list[workflow_yaml.Uses]:
    """Read a YAML file's canon pins.

    Returns:
        Each `uses` that names `<canon>/…`, in file order.

    """
    return [each for each in uses(path) if each.reference.startswith(f"{canon}/")]


def renovate_reads(pin: workflow_yaml.Uses) -> bool:
    """Say whether Renovate finds a pin on its own line.

    Returns:
        Whether the line opens as RENOVATE_USES does and the reference
        follows, bare or between two of one quote.

    """
    opened = RENOVATE_USES.match(pin.written)
    if opened is None:
        return False
    closed = f"{pin.reference}{opened['quote']}"
    return pin.written.startswith(closed, opened.end())


def checks_out(used: workflow_yaml.Uses, canon: str) -> bool:
    """Say whether a job or a step checks the canon out.

    Returns:
        Whether its `with.repository` is the canon.

    """
    inputs = used.holder.get("with")
    return decoded.is_object(inputs) and inputs.get("repository") == canon


class Lint:
    """The references counted and the offenders named, surface by surface."""

    def __init__(self, canon: str) -> None:
        """Start with nothing counted, for one canon's `owner/repo`."""
        self.canon = canon
        literal = re.escape(canon)
        self.untagged = re.compile(rf"github>{literal}(?!#v[0-9])")
        # The canon's shared gate, and the commits the tree's stubs pin.
        self.gate = re.compile(rf"{literal}/\.github/workflows/ci\.ya?ml@")
        self.gates: set[str] = set()
        self.found = 0
        self.bad: list[str] = []

    def yaml(self, name: str) -> None:
        """Count a file's canon pins; name each one Renovate cannot bump."""
        for pin in pins(Path(name), self.canon):
            self.found += 1
            if self.gate.match(pin.reference):
                self.gates.add(pin.pin)
            if not renovate_reads(pin):
                self.bad.append(
                    f"{name}(canon pin Renovate will never bump:"
                    " it reads 'uses: <pin>' on one line)"
                )
            elif not (SHA.fullmatch(pin.pin) and VERSION.match(pin.comment)):
                self.bad.append(f"{name}(canon pin without '@<full-sha> # vX.Y.Z')")

    def lefthook(self, name: str) -> None:
        """Count a lefthook config naming the canon; name it when no tag is ref'd."""
        text = read(Path(name))
        if f"github.com/{self.canon}" not in text:
            return
        self.found += 1
        if not TAG_REF.search(text):
            self.bad.append(
                f"{name}(lefthook canon remote must ref a v* tag, not a branch)"
            )

    def renovate(self, name: str) -> None:
        """Count a Renovate config naming the canon; name it when one is untagged."""
        text = read(Path(name))
        if f"github>{self.canon}" not in text:
            return
        self.found += 1
        if self.untagged.search(text):
            self.bad.append(f"{name}(preset reference must carry #vX.Y.Z)")

    def mise(self, name: str) -> None:
        """Count a mise config's canon entries; name what each remote one lacks.

        Raises:
            findings.RefusedError: the config does not decode, named as its
                subject, status EXIT_ERROR.

        """
        text = read(Path(name))
        try:
            entries = mise_config.remote_entries(Path(name), self.canon)
        except decoded.UndecodableError as err:
            raise findings.RefusedError(
                str(err), subject=err.subject, status=EXIT_ERROR
            ) from err
        for entry, path, ref in entries:
            if not path:
                self.bad.append(
                    f"{name}({entry} is a remote include, and not the canon's)"
                )
                continue
            self.found += 1
            if {ref} != self.gates:
                self.bad.append(
                    f"{name}({path} at {ref or 'no commit'}, not the gate stub's)"
                )
            written = re.escape(f'{path}?ref={ref}"')
            if not re.search(rf"^[^#\n]*{written}{TAGGED}", text, re.MULTILINE):
                self.bad.append(f"{name}({path} without '# vX.Y.Z')")

    def workflow(self, name: str) -> None:
        """Count a workflow's canon checkouts; name it when it has any."""
        checkouts = sum(checks_out(each, self.canon) for each in uses(Path(name)))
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
        workflow_command.say(
            f"lint:canon-pins: {self.found} canon references, all versioned"
        )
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
            check(name)
    return lint.report()
