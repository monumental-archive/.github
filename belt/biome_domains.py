"""lint:biome-domains: the org's biome domain tables still match biome (#695).

`mise/biome-domains.tsv` turns "the repo says react" into a full
`linter.domains` block, and `mise/biome-nursery-domains.tsv` says which
nursery rule belongs to which domain, so the generator can switch off
the ones whose framework a repository is not (#720). Every value in
both came out of `biome explain`. This re-derives them against the
pinned binary, so a renamed rule, a moved domain or a changed trigger
reddens instead of rotting into a domain that silently stops being
claimable.

  no tracked domain table (the table is the canon's own): a skip;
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
  a nursery row whose domain the domain table has no row for: red,
  each row and its domain named (#2813);
  otherwise both counts.

A nursery rule is on only when the org config names it (#2813), so a
named rule's domain is held here, in the gate, where the rule is
named: a domain with no row is no repository's to claim, and the
generator turns the rule off in every one.

Every check that can run does, and every refusal is raised together
after the last, one group (#2500, #2706): only no biome, or no version
from it, stops the run, and a table that does not read stops only its
own table's checks and the one check that reads both tables.

The trigger names are compared without their versions: a dependency
spec bumping its floor is biome tightening a rule, not the table going
wrong.

This module owns the readers of what the belt holds biome to, and
every belt module reads them here (#2448): `domains` and `nursery`
are the two tables' one reader each, typed rows that refuse a
malformed row by name, and `version` is the one reader of `biome
--version`, and `nursery_block` is the one reader of the org config's
nursery block. Each refusal is `findings.RefusedError`. belt/biome_config.py's
generator and belt/biome_rules.py's audit read them too.

Usage:
  belt biome-domains DOMAINS NURSERY CONFIG

Exit 0 when the tables agree, 1 on a finding, 2 on a usage error.
Stdlib only, and biome on PATH.
"""

from __future__ import annotations

import argparse
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from belt import decoded, findings, tool_run, tracked, workflow_command
from belt.skipped import skipped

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
UNTABLED_ADVICE = (
    "add each domain to mise/biome-domains.tsv — a domain with no row is no repo's",
    "to claim, so the generator turns the rule off in every repo",
)
# The heading that follows an explanation's `Domains` section.
DESCRIPTION = "Description"
# `Name:` is the second word of a domain's `- Name: <domain>` line.
NAME_AT = 2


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
        for number, raw in enumerate(decoded.lines(decoded.text_file(path)), start=1)
        if (line := raw.partition("#")[0].strip())
    ]


def _fields(path: Path, number: int, line: str) -> list[str]:
    """Split one row at its tabs, refusing an empty field.

    Returns:
        The fields.

    Raises:
        findings.RefusedError: a field is empty, `<path>:<line>: <what>:
            <the row>`.

    """
    fields = line.split("\t")
    if "" in fields:
        raise findings.RefusedError(f"{path}:{number}: a column is empty: {line}")
    return fields


def domains(path: Path) -> list[Domain]:
    """Read the domain table: an identity row has four columns, an org row three.

    Returns:
        Its rows, in file order.

    Raises:
        findings.RefusedError: a row of another shape or kind, the first
            named.

    """
    read: list[Domain] = []
    for number, line in _rows(path):
        match _fields(path, number, line):
            case [name, "identity", rule, triggers]:
                read.append(Domain(name, IDENTITY, rule, tuple(triggers.split(","))))
            case [name, "org", rule]:
                read.append(Domain(name, ORG, rule, ()))
            case [_, "identity", *_]:
                raise findings.RefusedError(
                    f"{path}:{number}: an identity row has four columns: {line}"
                )
            case [_, "org", *_]:
                raise findings.RefusedError(
                    f"{path}:{number}: an org row has three columns: {line}"
                )
            case _:
                raise findings.RefusedError(
                    f"{path}:{number}: the second column is identity or org: {line}"
                )
    return read


def nursery(path: Path) -> list[Nursery]:
    """Read the nursery table: a rule and its domain, NO_DOMAIN for none.

    Returns:
        Its rows, in file order.

    Raises:
        findings.RefusedError: a row not of two columns, the first named.

    """
    read: list[Nursery] = []
    for number, line in _rows(path):
        match _fields(path, number, line):
            case [rule, domain]:
                read.append(Nursery(rule, domain))
            case _:
                raise findings.RefusedError(
                    f"{path}:{number}: a nursery row has two columns: {line}"
                )
    return read


def _ask(*question: str) -> subprocess.CompletedProcess[bytes]:
    """Ask biome one question.

    A biome that cannot be started is `tool_run.unstarted`'s refusal.

    Returns:
        The finished run.

    """
    try:
        return subprocess.run(["biome", *question], capture_output=True)
    except OSError as err:
        tool_run.unstarted(err, "biome")


def _printed(question: str, output: bytes) -> str:
    """Read biome's answer to a question as text.

    Returns:
        The text.

    Raises:
        findings.RefusedError: it is not UTF-8, the question named.

    """
    try:
        return decoded.load_text(output)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"biome {question}: {err}") from err


def version() -> str:
    """Ask biome its version: `biome --version` prints `Version: X.Y.Z`.

    Returns:
        The version.

    Raises:
        findings.RefusedError: biome exits non-zero, or prints anything
            else.

    """
    ran = _ask("--version")
    if ran.returncode:
        raise findings.RefusedError(f"biome --version exited {ran.returncode}")
    printed = _printed("--version", ran.stdout).strip()
    match printed.split():
        case [_, said] if VERSION.fullmatch(said):
            return said
        case _:
            raise findings.RefusedError(
                f'biome --version printed "{printed}", not "Version: X.Y.Z"'
            )


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    domains: Path
    nursery_table: Path
    config: Path


def explain(rule: str) -> str | None:
    """Ask biome to explain one rule.

    Returns:
        What it printed, or None when it does not know the rule.

    """
    ran = _ask("explain", rule)
    return None if ran.returncode else _printed(f"explain {rule}", ran.stdout)


def domains_of(explained: str) -> list[str]:
    """Read every domain under an explanation's `Domains` heading.

    A rule may carry more than one: `useTailwindSortedClasses` is in
    `tailwind` and `project`.

    Returns:
        The domains in biome's order, an unnamed one as "", empty when
        the explanation names none.

    """
    lines = iter(decoded.lines(explained))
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


def domain_of(explained: str) -> str | None:
    """Read the first domain under an explanation's `Domains` heading.

    Returns:
        The domain, or None when it names none.

    """
    return next(iter(domains_of(explained)), None)


def triggers_of(explained: str) -> str:
    """Read the first trigger list's package names, versions dropped.

    Returns:
        The names, comma-separated, in biome's order.

    """
    lines = iter(decoded.lines(explained))
    for line in lines:
        if TRIGGERS_OPEN in line:
            break
    found: list[str] = []
    for line in lines:
        if not line.startswith(TRIGGER):
            break
        found.append(FLOOR.sub("", line.removeprefix(TRIGGER)))
    return ",".join(found)


def domain_problems(table: list[Domain]) -> list[str]:
    """Hold each domain row against biome.

    Returns:
        One line per row biome disagrees with.

    """
    problems: list[str] = []
    for row in table:
        explained = explain(row.rule)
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
    doc = decoded.as_object(decoded.json_file(config), str(config))
    named = Counter(list(nursery_block(doc)))
    recorded = Counter(row.rule for row in table)
    return [
        *(f"enforced but unmapped: {rule}" for rule in sorted(named - recorded)),
        *(
            f"mapped but not enforced: {rule}"
            for rule in sorted((recorded - named).elements())
        ),
    ]


def nursery_problems(table: list[Nursery]) -> list[str]:
    """Hold each nursery row against biome.

    Returns:
        One line per row biome disagrees with.

    """
    problems: list[str] = []
    for row in table:
        explained = explain(row.rule)
        if explained is None:
            problems.append(f"{row.rule}: biome does not know it")
            continue
        said = domain_of(explained) or NO_DOMAIN
        if said != row.domain:
            problems.append(
                f'{row.rule}: biome says domain "{said}", the table says "{row.domain}"'
            )
    return problems


def untabled(table: list[Nursery], tabled: frozenset[str]) -> list[str]:
    """Name the nursery rows whose domain the domain table has no row for.

    Returns:
        One line per row, in table order; a row of no domain is none.

    """
    return [
        f'{row.rule}: domain "{row.domain}"'
        for row in table
        if row.domain not in {NO_DOMAIN, *tabled}
    ]


def judge_domains(table: list[Domain]) -> int:
    """Hold the domain table against biome.

    Returns:
        How many rows it has, when it agrees.

    Raises:
        findings.RefusedError: rows biome disagrees with.

    """
    problems = domain_problems(table)
    if problems:
        raise findings.RefusedError(
            "the table no longer matches the pinned biome",
            [*problems, DOMAINS_ADVICE],
        )
    return len(table)


def judge_drift(config: Path, table: list[Nursery]) -> None:
    """Hold the nursery table's rules against the org config's.

    Raises:
        findings.RefusedError: a config that does not decode, the config
            named; or rules only one of the two names.

    """
    try:
        differ = drift(config, table)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(str(err), subject=str(config)) from err
    if differ:
        raise findings.RefusedError(
            "the nursery table and the org config name different rules",
            [*differ, DRIFT_ADVICE],
        )


def judge_nursery(path: Path, config: Path, tabled: frozenset[str] | None) -> int:
    """Hold the nursery table against the org config, biome and the domains.

    Each is judged whatever the others find: none reads another's
    result. `tabled` is the domain table's domains, None when that table
    does not read, so that no row is held against it.

    Returns:
        How many rows it has, when it agrees.

    A row of the wrong shape is the table reader's refusal.

    Raises:
        ExceptionGroup: drift from the config, then rows biome disagrees
            with, then rows whose domain has no row, each a
            `findings.RefusedError`.

    """
    table = nursery(path)
    refused: list[findings.RefusedError] = []
    try:
        judge_drift(config, table)
    except findings.RefusedError as refusal:
        refused.append(refusal)
    problems = nursery_problems(table)
    if problems:
        refused.append(
            findings.RefusedError(
                "the nursery table no longer matches the pinned biome",
                [*problems, NURSERY_ADVICE],
            )
        )
    missing = [] if tabled is None else untabled(table, tabled)
    if missing:
        refused.append(
            findings.RefusedError(
                "the nursery table names domains the domain table has no row for",
                [*missing, *UNTABLED_ADVICE],
            )
        )
    if refused:
        raise ExceptionGroup(str(path), refused)
    return len(table)


def main(argv: list[str]) -> int:
    """Hold the org's biome domain tables against the pinned biome.

    Both tables are judged whatever the other finds; only a biome that
    is missing or will not say its version stops the run. A domain table
    that does not read holds no nursery row's domain.

    Returns:
        0 when they agree, or when the domain table is not tracked here;
        argparse's 2 on a usage error.

    No biome, or no version from it, is `version`'s refusal.

    Raises:
        ExceptionGroup: every refusal of both tables, in order.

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
    if not tracked.has(str(args.domains)):
        return skipped("the domain table is delivered, not tracked here")
    said = version()
    task = findings.task_name()
    refused: list[findings.RefusedError | ExceptionGroup[findings.RefusedError]] = []
    agree: list[str] = []
    tabled: frozenset[str] | None = None
    try:
        rows = domains(args.domains)
        tabled = frozenset(row.name for row in rows)
        agree.append(f"{judge_domains(rows)} domains")
    except findings.RefusedError as refusal:
        refused.append(refusal)
    table = tracked.has(str(args.nursery_table))
    if table:
        try:
            judged = judge_nursery(args.nursery_table, args.config, tabled)
            agree.append(f"{judged} nursery rules")
        except* findings.RefusedError as group:
            refused.append(group)
    if refused:
        raise ExceptionGroup(task, refused)
    workflow_command.say(
        f"{task}: {' and '.join(agree)} agree with biome {said}"
        f"{'' if table else '; no nursery table'}"
    )
    return 0
