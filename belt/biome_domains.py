"""lint:biome-domains: the org's biome domain tables still match biome (#695).

`mise/biome-domains.tsv` turns "the repo says react" into a full
`linter.domains` block, and `mise/biome-nursery-domains.tsv` says which
nursery rule belongs to which domain, so the generator can switch off
the ones whose framework a repository is not (#720). Every value in
both came out of `biome explain`. This re-derives them against the
pinned binary, so a renamed rule, a moved domain or a changed trigger
reddens instead of rotting into a domain that silently stops being
claimable.

  no biome on PATH, or a `biome --version` that is not `Version: X.Y.Z`:
  red, by name;
  a table row of the wrong shape: red, its file, line and text named;
  a domain row whose rule biome does not know, whose rule now reports
  another domain, or (identity rows) whose trigger packages changed:
  red, each row named;
  no tracked nursery table: the domain count, and a pass;
  the nursery table and the org config's nursery block naming
  different rules: red, each rule named, enforced ones first;
  a nursery row biome does not know, or whose domain biome reports
  differently: red, each row named;
  otherwise both counts.

Every check that can run does, and the run is red once after the last
(#2500): only no biome, or no version from it, stops the run, and a
table that does not read stops only its own table's checks.

The trigger names are compared without their versions: a dependency
spec bumping its floor is biome tightening a rule, not the table going
wrong.

This module owns the readers of what the belt holds biome to, and
every belt module reads them here (#2448): `domains` and `nursery`
are the two tables' one reader each, typed rows that refuse a
malformed row by name (`TableError`), and `version` is the one reader
of `biome --version` (`VersionError`), and `nursery_block` is the
one reader of the org config's nursery block. belt/biome_config.py's
generator and belt/biome_rules.py's audit read them too.

Usage:
  belt biome-domains DOMAINS NURSERY CONFIG

Exit 0 when the tables agree, 1 on a finding, 2 on a usage error.
Stdlib only, and biome on PATH.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from belt import decoded, findings, tracked

EXIT_RED = 1
# The kind of domain row whose trigger packages are compared.
IDENTITY = "identity"
# The kind of domain row the org fixes for every repository.
ORG = "org"
# What `biome --version` prints its version as.
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
# A trigger's version floor, as `biome explain` prints it.
FLOOR = re.compile(r"@>=.*$")
# The line that opens a rule's trigger list, and each entry's indent.
TRIGGERS_OPEN = "dependencies are detected"
TRIGGER = "  - "
# Where biome reports no domain, as the domain finding writes it.
NONE = "none"
# What `mise/biome-nursery-domains.tsv` writes where biome reports no
# domain for a rule. An explicit marker rather than an empty column: "no
# domain" is a statement the file makes.
NO_DOMAIN = "-"
DOMAINS_ADVICE = (
    "re-derive it from `biome explain` — a repo claims domains through this file"
)
DRIFT_ADVICE = (
    "an unmapped rule escapes its domain and runs in every repo whatever the repo is"
)
NURSERY_ADVICE = (
    "re-derive it from `biome explain` — a wrong row is a rule in the wrong repo"
)
# The heading that follows an explanation's `Domains` section.
DESCRIPTION = "Description"
# `Name:` is the second word of a domain's `- Name: <domain>` line.
NAME_AT = 2


class TableError(ValueError):
    """A table row of the wrong shape: `<path>:<line>: <what>: <the row>`."""

    def __init__(self, path: Path, line: int, what: str, row: str) -> None:
        """Name the row, where it stands and what is wrong with it."""
        super().__init__(f"{path}:{line}: {what}: {row}")


class VersionError(ValueError):
    """`biome --version` did not say which biome this is."""


class Domain(NamedTuple):
    """One row of the domain table."""

    name: str
    kind: str
    rule: str
    triggers: tuple[str, ...]


class Nursery(NamedTuple):
    """One row of the nursery table."""

    rule: str
    domain: str


def _rows(path: Path) -> list[tuple[int, str]]:
    """Read a delivered tab-separated table, comments and blanks dropped.

    Returns:
        Each row's line number and text, in file order.

    """
    return [
        (number, line)
        for number, raw in enumerate(
            path.read_text().splitlines(),
            start=1,
        )
        if (line := raw.partition("#")[0].strip())
    ]


def _fields(path: Path, number: int, line: str) -> list[str]:
    """Split one row at its tabs, refusing an empty field.

    Returns:
        The fields.

    Raises:
        TableError: a field is empty.

    """
    fields = line.split("\t")
    if "" in fields:
        raise TableError(path, number, "a column is empty", line)
    return fields


def domains(path: Path) -> list[Domain]:
    """Read the domain table: an identity row has four columns, an org row three.

    Returns:
        Its rows, in file order.

    Raises:
        TableError: a row of another shape or kind, the first named.

    """
    read: list[Domain] = []
    for number, line in _rows(path):
        match _fields(path, number, line):
            case [name, "identity", rule, triggers]:
                read.append(Domain(name, IDENTITY, rule, tuple(triggers.split(","))))
            case [name, "org", rule]:
                read.append(Domain(name, ORG, rule, ()))
            case [_, "identity", *_]:
                raise TableError(path, number, "an identity row has four columns", line)
            case [_, "org", *_]:
                raise TableError(path, number, "an org row has three columns", line)
            case _:
                raise TableError(
                    path, number, "the second column is identity or org", line
                )
    return read


def nursery(path: Path) -> list[Nursery]:
    """Read the nursery table: a rule and its domain, NO_DOMAIN for none.

    Returns:
        Its rows, in file order.

    Raises:
        TableError: a row not of two columns, the first named.

    """
    read: list[Nursery] = []
    for number, line in _rows(path):
        match _fields(path, number, line):
            case [rule, domain]:
                read.append(Nursery(rule, domain))
            case _:
                raise TableError(path, number, "a nursery row has two columns", line)
    return read


def version(biome: str) -> str:
    """Ask biome its version: `biome --version` prints `Version: X.Y.Z`.

    Returns:
        The version.

    Raises:
        VersionError: biome cannot be started, exits non-zero, or
        prints anything else.

    """
    try:
        ran = subprocess.run(
            [biome, "--version"],
            capture_output=True,
            text=True,
        )
    except OSError as err:
        msg = f"biome --version cannot start: {err.strerror}"
        raise VersionError(msg) from err
    if ran.returncode:
        msg = f"biome --version exited {ran.returncode}"
        raise VersionError(msg)
    match ran.stdout.split():
        case [_, said] if VERSION.fullmatch(said):
            return said
        case _:
            msg = (
                f'biome --version printed "{ran.stdout.strip()}", not "Version: X.Y.Z"'
            )
            raise VersionError(msg)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    domains: Path
    nursery_table: Path
    config: Path


def explain(biome: str, rule: str) -> str | None:
    """Ask biome to explain one rule.

    Returns:
        What it printed, or None when it does not know the rule.

    """
    ran = subprocess.run(
        [biome, "explain", rule],
        capture_output=True,
        text=True,
        check=False,  # pragma: no mutate -- None and no check are False too
    )
    return None if ran.returncode else ran.stdout


def domains_of(explained: str) -> list[str]:
    """Read every domain under an explanation's `Domains` heading.

    A rule may carry more than one: `useTailwindSortedClasses` is in
    `tailwind` and `project`.

    Returns:
        The domains in biome's order, an unnamed one as "", empty when
        the explanation names none.

    """
    lines = iter(explained.splitlines())
    for line in lines:
        if line.startswith("Domains"):
            break
    found: list[str] = []
    for line in lines:
        if line.startswith(DESCRIPTION):
            break
        if line.startswith("- Name:"):
            words = line.split()
            found.append(words[NAME_AT] if len(words) > NAME_AT else "")
    return found


def domain_of(explained: str) -> str:
    """Read the first domain under an explanation's `Domains` heading.

    Returns:
        The domain, or "" when it names none.

    """
    return next(iter(domains_of(explained)), "")


def triggers_of(explained: str) -> str:
    """Read the first trigger list's package names, versions dropped.

    Returns:
        The names, comma-separated, in biome's order.

    """
    lines = iter(explained.splitlines())
    for line in lines:
        if TRIGGERS_OPEN in line:
            break
    found: list[str] = []
    for line in lines:
        if not line.startswith(TRIGGER):
            break
        found.append(FLOOR.sub("", line.removeprefix(TRIGGER)))
    return ",".join(found)


def domain_problems(biome: str, table: list[Domain]) -> list[str]:
    """Hold each domain row against biome.

    Returns:
        One line per row biome disagrees with.

    """
    problems: list[str] = []
    for row in table:
        explained = explain(biome, row.rule)
        if explained is None:
            problems.append(f"{row.name}: biome does not know the rule {row.rule}")
            continue
        said = domain_of(explained)
        if said != row.name:
            problems.append(
                f'{row.name}: {row.rule} now reports domain "{said or NONE}"'
            )
            continue
        if row.kind != IDENTITY:
            continue
        triggers = ",".join(row.triggers)
        found = triggers_of(explained)
        if found != triggers:
            problems.append(
                f'{row.name}: triggers are now "{found}", the table says "{triggers}"'
            )
    return problems


def nursery_block(config: dict[str, object]) -> dict[str, object]:
    """Read a biome config's nursery block, `linter.rules.nursery`.

    Returns:
        The block itself, so a caller may switch it in place; empty when
        the config has none at any depth. A level that is not an object
        is refused by `decoded`, naming which.

    """
    linter = decoded.as_object(config.get("linter", {}), "linter")
    rules = decoded.as_object(linter.get("rules", {}), "linter.rules")
    return decoded.as_object(rules.get("nursery", {}), "linter.rules.nursery")


def drift(config: Path, table: list[Nursery]) -> list[str]:
    """Name the rules only one of the org config and the nursery table has.

    Returns:
        The config's rules the table lacks, then the table's rules the
        config lacks, each sorted; a rule the table lists twice is one
        it maps without enforcing.

    """
    doc = decoded.as_object(decoded.load_json(config.read_bytes()), str(config))
    named = Counter(list(nursery_block(doc)))
    recorded = Counter(row.rule for row in table)
    return [
        *(f"enforced but unmapped: {rule}" for rule in sorted(named - recorded)),
        *(
            f"mapped but not enforced: {rule}"
            for rule in sorted((recorded - named).elements())
        ),
    ]


def nursery_problems(biome: str, table: list[Nursery]) -> list[str]:
    """Hold each nursery row against biome.

    Returns:
        One line per row biome disagrees with.

    """
    problems: list[str] = []
    for row in table:
        explained = explain(biome, row.rule)
        if explained is None:
            problems.append(f"{row.rule}: biome does not know it")
            continue
        said = domain_of(explained) or NO_DOMAIN
        if said != row.domain:
            problems.append(
                f'{row.rule}: biome says domain "{said}", the table says "{row.domain}"'
            )
    return problems


def judge_domains(biome: str, path: Path) -> int | None:
    """Hold the domain table against biome.

    Returns:
        How many rows it has when it agrees, None when a finding was
        recorded: a row of the wrong shape, or rows biome disagrees with.

    """
    try:
        table = domains(path)
    except TableError as err:
        findings.finding("", str(err))
        return None
    problems = domain_problems(biome, table)
    if problems:
        findings.finding(
            "",
            "the table no longer matches the pinned biome",
            [*problems, DOMAINS_ADVICE],
        )
        return None
    return len(table)


def judge_drift(config: Path, table: list[Nursery]) -> bool:
    """Hold the nursery table's rules against the org config's.

    Returns:
        True when both name the same rules, False when a finding was
        recorded: a config that does not decode, or rules only one names.

    """
    try:
        differ = drift(config, table)
    except decoded.UndecodableError as err:
        findings.finding(str(config), str(err))
        return False
    if differ:
        findings.finding(
            "",
            "the nursery table and the org config name different rules",
            [*differ, DRIFT_ADVICE],
        )
        return False
    return True


def judge_nursery(biome: str, path: Path, config: Path) -> int | None:
    """Hold the nursery table against the org config and against biome.

    Each is judged whatever the other finds: neither reads the other's
    result.

    Returns:
        How many rows it has when it agrees, None when a finding was
        recorded: a row of the wrong shape, drift from the config, or
        rows biome disagrees with.

    """
    try:
        table = nursery(path)
    except TableError as err:
        findings.finding("", str(err))
        return None
    agrees = judge_drift(config, table)
    problems = nursery_problems(biome, table)
    if problems:
        findings.finding(
            "",
            "the nursery table no longer matches the pinned biome",
            [*problems, NURSERY_ADVICE],
        )
        return None
    return len(table) if agrees else None


def main(argv: list[str]) -> int:
    """Hold the org's biome domain tables against the pinned biome.

    Both tables are judged whatever the other finds; only a biome that
    is missing or will not say its version stops the run.

    Returns:
        0 when they agree, EXIT_RED on a finding; argparse's 2 on a
        usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt biome-domains",
        description="Hold the org's biome domain tables against the pinned biome",
    )
    parser.add_argument("domains", type=Path, metavar="DOMAINS")
    parser.add_argument("nursery_table", type=Path, metavar="NURSERY")
    parser.add_argument("config", type=Path, metavar="CONFIG")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- Args() only types the namespace
    )
    biome = shutil.which("biome")
    if biome is None:
        findings.finding("", "biome missing from the belt")
        return EXIT_RED
    try:
        said = version(biome)
    except VersionError as err:
        findings.finding("", str(err))
        return EXIT_RED
    task = findings.task_name()
    counted = judge_domains(biome, args.domains)
    if not tracked.has(str(args.nursery_table)):
        if counted is None:
            return EXIT_RED
        print(
            f"{task}: {counted} domains agree with biome {said}; no nursery table",
            flush=True,
        )
        return 0
    rules = judge_nursery(biome, args.nursery_table, args.config)
    if counted is None or rules is None:
        return EXIT_RED
    print(
        f"{task}: {counted} domains and {rules} nursery rules agree with biome {said}",
        flush=True,
    )
    return 0
