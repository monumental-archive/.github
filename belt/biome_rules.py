"""audit:biome-rules: every nursery rule and rule domain biome ships is named.

The org config's enable-list (mise/biome-org.json) is fail-open in one
direction: `preset: "all"` covers biome's stable groups and not
nursery, so a nursery rule biome adds is simply not enforced until the
config names it (#445). A rule domain the table (mise/biome-domains.tsv)
does not name is the same direction one level up (#695): it is never
written into a generated config, so its rules stay on for every repo
whatever the repo is. Only the pinned version's published schema knows
what biome ships, so this reads it: network, an audit, never the gate.

  no biome, or `biome --version` fails or gives no `Version: X.Y.Z`:
  red, by name;
  the version's schema cannot be fetched: a skip, by name;
  the schema is not one this reads: red, by name;
  a nursery rule the config does not name: red, each one listed;
  a table row of the wrong shape: red, by name;
  a domain the table does not name: red, each listed;
  otherwise the count of nursery rules, all named.

Past the version and the schema's definitions, nothing stops at a
refusal: the config's half and the table's half each run, and every
refusal is raised together, one group, after the last (#2500, #2706).
A table row of the wrong shape stops only the check of domains against
the table.

Both files are the belt's own, read from belt/tree.py's MISE.

Usage:
  belt biome-rules

Exit 0 on a skip or all named, 1 on a finding, 2 on a usage error.
Stdlib only, and biome on PATH.

The version, the table and the config's nursery block are read by
their owners' one reader each (#2448): belt/biome_domains.py's
`version`, `domains` and `nursery_block`.
"""

from __future__ import annotations

import argparse
import urllib.error
from typing import TYPE_CHECKING

from belt import biome_domains, decoded, findings, typed_std
from belt.skipped import skipped
from belt.tree import MISE

if TYPE_CHECKING:
    from pathlib import Path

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
        explained = biome_domains.explain(rule)
        if explained is None:
            unknown.append(rule)
            continue
        carried |= {name for name in biome_domains.domains_of(explained) if name}
    return sorted(carried), unknown


def named_rules(config: bytes) -> set[str]:
    """List the nursery rules the org config names.

    Returns:
        The names under `linter.rules.nursery`, none when it has none.

    """
    doc = decoded.as_object(decoded.load_json(config), "the config")
    return set(biome_domains.nursery_block(doc))


def nursery_named(version: str, defs: dict[str, object], config: Path) -> None:
    """Hold the schema's nursery rules against the org config.

    Raises:
        findings.RefusedError: the schema's nursery or the config is not
            one this reads, or a nursery rule is unnamed.

    """
    try:
        upstream = shipped_rules(defs)
        named = named_rules(config.read_bytes())
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"biome {version}: {err}") from err
    missing = [rule for rule in upstream if rule not in named]
    if missing:
        raise findings.RefusedError(
            f"biome {version} has nursery rules the org config does not name:",
            [*missing, *RULES_ADVICE],
        )


def domains_named(version: str, defs: dict[str, object], table: Path) -> None:
    """Hold the domains the schema's rules carry against the table.

    A rule biome cannot explain carries no domain, so it is refused
    before the table is read, and the table is still held against the
    rest.

    Raises:
        findings.RefusedError: the schema's groups are not ones this
            reads.
        ExceptionGroup: a rule unexplained, then a table that does not
            read or a domain unnamed, each a `findings.RefusedError`.

    """
    try:
        carried, unknown = carried_domains(shipped_rules_everywhere(defs))
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"biome {version}: {err}") from err
    refused: list[findings.RefusedError] = []
    if unknown:
        refused.append(
            findings.RefusedError(
                f"biome {version} cannot explain rules its own schema names:", unknown
            )
        )
    try:
        recorded = {row.name for row in biome_domains.domains(table)}
    except findings.RefusedError as refusal:
        refused.append(refusal)
    else:
        unnamed = [d for d in carried if d not in recorded]
        if unnamed:
            refused.append(
                findings.RefusedError(
                    f"biome {version} has rule domains the org table does not name:",
                    [*unnamed, *DOMAINS_ADVICE],
                )
            )
    if refused:
        raise ExceptionGroup(str(table), refused)


def judge(version: str, schema: bytes) -> None:
    """Hold the schema against the config and the table.

    The two halves need only the schema's definitions, so both run and
    every refusal is raised together after the last (#2500).

    Raises:
        findings.RefusedError: the schema's definitions are not ones this
            reads.
        ExceptionGroup: every refusal of both halves, in order.

    """
    task = findings.task_name()
    try:
        defs = definitions(schema)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"biome {version}: {err}") from err
    refused: list[findings.RefusedError | ExceptionGroup[findings.RefusedError]] = []
    try:
        nursery_named(version, defs, MISE / "biome-org.json")
    except findings.RefusedError as refusal:
        refused.append(refusal)
    try:
        domains_named(version, defs, MISE / "biome-domains.tsv")
    except* findings.RefusedError as group:
        refused.append(group)
    if refused:
        raise ExceptionGroup(task, refused)
    print(
        f"{task}: all {len(shipped_rules(defs))} nursery rules of {version} are named",
        flush=True,
    )


def main(argv: list[str]) -> int:
    """Hold the org's biome config and domain table against the schema.

    No biome, or no version from it, is the version reader's refusal.

    Returns:
        0 on a skip or when all is named; argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt biome-rules",
        description="Hold the org's biome config against biome's published schema",
    )
    parser.parse_args(argv)
    version = biome_domains.version()
    schema = fetch(SCHEMAS.format(version=version))
    if schema is None:
        return skipped(f"schema for {version} unreachable")
    judge(version, schema)
    return 0
