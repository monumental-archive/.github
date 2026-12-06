"""audit:biome-rules: every nursery rule and rule domain biome ships is named.

The org config's enable-list (mise/biome-org.json) is fail-open in one
direction: `preset: "all"` covers biome's stable groups and not
nursery, so a nursery rule biome adds is simply not enforced until the
config names it (#445). A rule domain the table (mise/biome-domains.tsv)
does not name is the same direction one level up (#695): it is never
written into a generated config, so its rules stay on for every repo
whatever the repo is. Only the pinned version's published schema knows
what biome ships, so this reads it: network, an audit, never the gate.

  no config at CONFIG: not a tree the belt's biome serves, a skip;
  no biome, or `biome --version` fails or gives no `Version: X.Y.Z`:
  red, by name;
  the version's schema cannot be fetched: a skip, by name;
  the schema is not one this reads: red, by name;
  a nursery rule the config does not name: red, each one listed;
  with a table at TABLE, a row of the wrong shape: red, by name;
  with a table at TABLE, a domain it does not name: red, each listed;
  otherwise the count of nursery rules, all named.

Past the version and the schema's definitions, nothing stops at a
finding: the config's half and the table's half each run, and every
finding is said before the one red (#2500). A table row of the wrong
shape stops only the check of domains against the table.

Usage:
  belt biome-rules CONFIG TABLE

Exit 0 on a skip or all named, 1 on a finding, 2 on a usage error.
Stdlib only, and biome on PATH.

The version, the table and the config's nursery block are read by
their owners' one reader each (#2448): belt/biome_domains.py's
`version`, `domains` and `nursery_block`.
"""

from __future__ import annotations

import argparse
import functools
import shutil
import urllib.error
from pathlib import Path
from typing import TYPE_CHECKING

from belt import biome_domains, decoded, findings, typed_std

if TYPE_CHECKING:
    from collections.abc import Callable

EXIT_RED = 1
# The belt's biome, as PATH answers it.
BIOME = shutil.which("biome") or "biome"
# Where biome publishes each version's configuration schema.
SCHEMAS = "https://biomejs.dev/schemas/{version}/schema.json"
FETCH_SECONDS = 60
RULES_ADVICE = (
    "add them to mise/biome-org.json — an unnamed nursery rule is simply not enforced",
)
DOMAINS_ADVICE = (
    "add each to mise/biome-domains.tsv as identity or org — an unnamed domain runs",
    "its rules in every repo regardless of what the repo is",
)
# A group's switches, not rules.
SWITCHES = frozenset({"recommended", "preset", "all"})
# How the schema writes a reference to one of its definitions.
DEFS = "#/$defs/"


def fetch(url: str) -> bytes | None:
    """Fetch one document, following redirects.

    Returns:
        Its bytes, or None when it cannot be fetched.

    """
    try:
        with typed_std.urlopen(typed_std.request(url), timeout=FETCH_SECONDS) as answer:
            return answer.read()
    except urllib.error.HTTPError as err:
        # An HTTP refusal carries the answer's body; close it.
        err.close()
        return None
    except OSError:
        return None


def definitions(schema: bytes) -> dict[str, object]:
    """Read the schema's definitions, `$defs`.

    Returns:
        The definitions.

    """
    doc = decoded.as_object(decoded.load_json(schema), "the schema")
    return decoded.as_object(doc.get("$defs"), "$defs")


def shipped_rules(defs: dict[str, object]) -> list[str]:
    """List the nursery rules the schema names.

    Returns:
        Each rule's name, sorted.

    """
    nursery = decoded.as_object(defs.get("Nursery"), "Nursery")
    rules = decoded.as_object(nursery.get("properties"), "Nursery.properties")
    return sorted(name for name in rules if name not in SWITCHES)


def referenced(spec: object, where: str) -> list[str]:
    """Name the definitions a property's `anyOf` refers to.

    Returns:
        Each `#/$defs/<name>` as its name, in schema order; none when
        the property has no `anyOf`.

    """
    if not decoded.is_object(spec) or "anyOf" not in spec:
        return []
    choices = decoded.as_array(spec["anyOf"], f"{where}.anyOf")
    return [
        decoded.as_str(choice["$ref"], f"{where}.anyOf.$ref").removeprefix(DEFS)
        for choice in choices
        if decoded.is_object(choice) and "$ref" in choice
    ]


def shipped_rules_everywhere(defs: dict[str, object]) -> list[str]:
    """List every rule the schema names, in every group, nursery included.

    `Rules` names each group, through a wrapper that also admits a plain
    severity; the group is the wrapped definition that has properties.

    Returns:
        Each rule's name, sorted.

    """
    rules = decoded.as_object(defs.get("Rules"), "Rules")
    groups = decoded.as_object(rules.get("properties"), "Rules.properties")
    found: set[str] = set()
    for group, spec in groups.items():
        for wrapper in referenced(spec, f"Rules.{group}"):
            for name in referenced(defs.get(wrapper), wrapper):
                body = decoded.as_object(defs.get(name), name)
                if "properties" in body:
                    found |= set(
                        decoded.as_object(body["properties"], f"{name}.properties")
                    )
    return sorted(found - SWITCHES)


def carried_domains(rules: list[str]) -> tuple[list[str], list[str]]:
    """Ask biome which domains these rules belong to.

    A domain biome declares with no rule in it yet (`convex` at 2.6.9)
    switches nothing on or off, so it is not one the table must name.

    Returns:
        The domains the rules carry, sorted, and the rules biome cannot
        explain, sorted.

    """
    carried: set[str] = set()
    unknown: list[str] = []
    for rule in rules:
        explained = biome_domains.explain(BIOME, rule)
        if explained is None:
            unknown.append(rule)
            continue
        carried |= {name for name in biome_domains.domains_of(explained) if name}
    return sorted(carried), unknown


def named_rules(config: str) -> set[str]:
    """List the nursery rules the org config names.

    Returns:
        The names under `linter.rules.nursery`, none when it has none.

    """
    doc = decoded.as_object(decoded.load_json(config), "the config")
    return set(biome_domains.nursery_block(doc))


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    config: Path
    table: Path


def nursery_named(version: str, defs: dict[str, object], config: Path) -> bool:
    """Hold the schema's nursery rules against the org config.

    Returns:
        True when a nursery rule is unnamed, its finding written.

    """
    upstream = shipped_rules(defs)
    named = named_rules(
        config.read_text(
            encoding="utf-8",  # pragma: no mutate -- UTF-8 is 3.15's default
        )
    )
    missing = [rule for rule in upstream if rule not in named]
    if missing:
        findings.finding(
            "",
            f"biome {version} has nursery rules the org config does not name:",
            [*missing, *RULES_ADVICE],
        )
    return bool(missing)


def domains_named(version: str, defs: dict[str, object], table: Path) -> bool:
    """Hold the domains the schema's rules carry against the table.

    A rule biome cannot explain carries no domain, so the table is still
    held against the rest.

    Returns:
        True when a rule is unexplained or a domain unnamed, each
        finding written.

    """
    carried, unknown = carried_domains(shipped_rules_everywhere(defs))
    if unknown:
        findings.finding(
            "",
            f"biome {version} cannot explain rules its own schema names:",
            unknown,
        )
    recorded = {row.name for row in biome_domains.domains(table)}
    unnamed = [d for d in carried if d not in recorded]
    if unnamed:
        findings.finding(
            "",
            f"biome {version} has rule domains the org table does not name:",
            [*unnamed, *DOMAINS_ADVICE],
        )
    return bool(unknown or unnamed)


def held(version: str, half: Callable[[], bool]) -> bool:
    """Run one half of the judgement, its refusal written as a finding.

    A schema or config this does not read is decoded's UndecodableError,
    and a malformed table row biome_domains' TableError.

    Returns:
        True when the half wrote a finding or was refused.

    """
    try:
        return half()
    except decoded.UndecodableError as err:
        findings.finding("", f"biome {version}: {err}")
    except biome_domains.TableError as err:
        findings.finding("", str(err))
    return True


def judge(version: str, schema: bytes, args: Args) -> int:
    """Hold the schema against the config and, when there is one, the table.

    The two halves need only the schema's definitions, so both run and
    every finding is said before the one red (#2500).

    Returns:
        0 when every rule and domain is named, EXIT_RED otherwise.

    """
    task = findings.task_name()
    try:
        defs = definitions(schema)
    except decoded.UndecodableError as err:
        findings.finding("", f"biome {version}: {err}")
        return EXIT_RED
    halves = [functools.partial(nursery_named, version, defs, args.config)]
    if args.table.is_file():
        halves.append(functools.partial(domains_named, version, defs, args.table))
    # Every half runs, whatever an earlier one found.
    red = [held(version, half) for half in halves]
    if any(red):
        return EXIT_RED
    print(
        f"{task}: all {len(shipped_rules(defs))} nursery rules of {version} are named",
        flush=True,
    )
    return 0


def main(argv: list[str]) -> int:
    """Hold the org's biome config and domain table against the schema.

    Returns:
        0 on a skip or when all is named, EXIT_RED on a finding;
        argparse's 2 on a usage error.

    """
    task = findings.task_name()
    parser = argparse.ArgumentParser(
        prog="belt biome-rules",
        description="Hold the org's biome config against biome's published schema",
    )
    parser.add_argument("config", type=Path, metavar="CONFIG")
    parser.add_argument("table", type=Path, metavar="TABLE")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- Args() only types the namespace
    )
    if not args.config.is_file():
        print(f"{task}: no belt biome config, skipped", flush=True)
        return 0
    try:
        version = biome_domains.version(BIOME)
    except biome_domains.VersionError as err:
        findings.finding("", str(err))
        return EXIT_RED
    schema = fetch(SCHEMAS.format(version=version))
    if schema is None:
        print(f"{task}: schema for {version} unreachable, skipped", flush=True)
        return 0
    return judge(version, schema, args)
