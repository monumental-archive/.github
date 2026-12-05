"""lint:biome-domains: the org's biome domain tables still match biome (#695).

`mise/biome-domains.tsv` turns "the repo says react" into a full
`linter.domains` block, and `mise/biome-nursery-domains.tsv` says which
nursery rule belongs to which domain, so the generator can switch off
the ones whose framework a repository is not (#720). Every value in
both came out of `biome explain`. This re-derives them against the
pinned binary, so a renamed rule, a moved domain or a changed trigger
reddens instead of rotting into a domain that silently stops being
claimable.

  no biome on PATH: red, by name;
  a domain row whose rule biome does not know, whose rule now reports
  another domain, or (identity rows) whose trigger packages changed:
  red, each row named;
  no tracked nursery table: the domain count, and a pass;
  the nursery table and the org config's nursery block naming
  different rules: red, each rule named, enforced ones first;
  a nursery row biome does not know, or whose domain biome reports
  differently: red, each row named;
  otherwise both counts.

The trigger names are compared without their versions: a dependency
spec bumping its floor is biome tightening a rule, not the table going
wrong. `rows` is the tables' one reader: belt/biome_config.py's
generator reads them with it too.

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

from belt import decoded, findings, tracked

EXIT_RED = 1
# The kind of domain row whose trigger packages are compared.
IDENTITY = "identity"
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
# `Name:` is the second word of a domain's `- Name: <domain>` line.
NAME_AT = 2


def rows(path: Path) -> list[list[str]]:
    """Read a delivered tab-separated table, comments and blanks dropped.

    Returns:
        Each row's fields, in file order.

    """
    return [
        line.split("\t")
        for raw in path.read_text(
            encoding="utf-8",  # pragma: no mutate -- UTF-8 is 3.15's default
        ).splitlines()
        if (line := raw.partition("#")[0].strip())
    ]


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    domains: Path
    nursery: Path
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


def domain_of(explained: str) -> str:
    """Read the first domain under an explanation's `Domains` heading.

    Returns:
        The domain, or "" when it names none.

    """
    lines = iter(explained.splitlines())
    for line in lines:
        if line.startswith("Domains"):
            break
    for line in lines:
        if line.startswith("- Name:"):
            words = line.split()
            return words[NAME_AT] if len(words) > NAME_AT else ""
    return ""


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


def domain_problems(biome: str, rows: list[list[str]]) -> list[str]:
    """Hold each domain row against biome.

    Returns:
        One line per row biome disagrees with.

    """
    problems: list[str] = []
    for row in rows:
        domain, kind, rule = [*row, "", ""][:3]
        explained = explain(biome, rule)
        if explained is None:
            problems.append(f"{domain}: biome does not know the rule {rule}")
            continue
        said = domain_of(explained)
        if said != domain:
            problems.append(f'{domain}: {rule} now reports domain "{said or NONE}"')
            continue
        if kind != IDENTITY:
            continue
        triggers = "\t".join(row[3:])
        found = triggers_of(explained)
        if found != triggers:
            problems.append(
                f'{domain}: triggers are now "{found}", the table says "{triggers}"'
            )
    return problems


def drift(config: Path, rows: list[list[str]]) -> list[str]:
    """Name the rules only one of the org config and the nursery table has.

    Returns:
        The config's rules the table lacks, then the table's rules the
        config lacks, each sorted; a rule the table lists twice is one
        it maps without enforcing.

    """
    doc = decoded.as_object(decoded.load_json(config.read_bytes()), str(config))
    linter = decoded.as_object(doc.get("linter", {}), "linter")
    rules = decoded.as_object(linter.get("rules", {}), "linter.rules")
    named = Counter(list(decoded.as_object(rules.get("nursery", {}), "nursery")))
    recorded = Counter(row[0] for row in rows)
    return [
        *(f"enforced but unmapped: {rule}" for rule in sorted(named - recorded)),
        *(
            f"mapped but not enforced: {rule}"
            for rule in sorted((recorded - named).elements())
        ),
    ]


def nursery_problems(biome: str, rows: list[list[str]]) -> list[str]:
    """Hold each nursery row against biome.

    Returns:
        One line per row biome disagrees with.

    """
    problems: list[str] = []
    for rule, *rest in rows:
        domain = "\t".join(rest)
        explained = explain(biome, rule)
        if explained is None:
            problems.append(f"{rule}: biome does not know it")
            continue
        said = domain_of(explained) or NO_DOMAIN
        if said != domain:
            problems.append(
                f'{rule}: biome says domain "{said}", the table says "{domain}"'
            )
    return problems


def version_of(biome: str) -> str:
    """Ask biome its version: the second word `biome --version` prints.

    Returns:
        The version, or "" when it printed fewer words.

    """
    ran = subprocess.run(
        [biome, "--version"],
        capture_output=True,
        text=True,
        check=False,  # pragma: no mutate -- None and no check are False too
    )
    words = ran.stdout.split()
    return words[1] if len(words) > 1 else ""


def judge_nursery(biome: str, args: Args, domains: int) -> int:
    """Hold the nursery table against the org config and biome.

    The domain table has agreed, with `domains` rows.

    Returns:
        0 when it agrees or is not tracked, EXIT_RED on a finding.

    """
    task = findings.task_name()
    version = version_of(biome)
    if not tracked.has(str(args.nursery)):
        print(
            f"{task}: {domains} domains agree with biome {version}; no nursery table",
            flush=True,
        )
        return 0
    nursery = rows(args.nursery)
    try:
        differ = drift(args.config, nursery)
    except decoded.UndecodableError as err:
        findings.finding(str(args.config), str(err))
        return EXIT_RED
    if differ:
        findings.finding(
            "",
            "the nursery table and the org config name different rules",
            [*differ, DRIFT_ADVICE],
        )
        return EXIT_RED
    problems = nursery_problems(biome, nursery)
    if problems:
        findings.finding(
            "",
            "the nursery table no longer matches the pinned biome",
            [*problems, NURSERY_ADVICE],
        )
        return EXIT_RED
    print(
        f"{task}: {domains} domains and {len(nursery)} nursery rules"
        f" agree with biome {version}",
        flush=True,
    )
    return 0


def main(argv: list[str]) -> int:
    """Hold the org's biome domain tables against the pinned biome.

    Returns:
        0 when they agree, EXIT_RED on a finding; argparse's 2 on a
        usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt biome-domains",
        description="Hold the org's biome domain tables against the pinned biome",
    )
    parser.add_argument("domains", type=Path, metavar="DOMAINS")
    parser.add_argument("nursery", type=Path, metavar="NURSERY")
    parser.add_argument("config", type=Path, metavar="CONFIG")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- Args() only types the namespace
    )
    biome = shutil.which("biome")
    if biome is None:
        findings.finding("", "biome missing from the belt")
        return EXIT_RED
    domains = rows(args.domains)
    problems = domain_problems(biome, domains)
    if problems:
        findings.finding(
            "",
            "the table no longer matches the pinned biome",
            [*problems, DOMAINS_ADVICE],
        )
        return EXIT_RED
    return judge_nursery(biome, args, len(domains))
