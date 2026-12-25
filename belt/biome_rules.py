"""audit:biome-rules: every nursery rule and rule domain biome ships is named.

Nursery is biome's unstable group, and it has no switch that takes
exceptions, so a nursery rule is on only when mise/biome-org.json names
it. One a bump adds is therefore off with nothing said, and this is
what says it: every nursery rule is a key of the org config's nursery
block, on or "off" (#3228). The red is how a new rule is read, and the
answer is the change that names it.

A rule domain the table (mise/biome-domains.tsv) does not name is
fail-open too (#695): it is never written into a generated config, so
its rules stay on for every repo whatever the repo is. The stable
groups are on through `preset: "all"`, so every domain a stable rule
carries is one the table must name. A nursery rule's domain is held in
the gate, by `lint:biome-domains`, once the rule is named. Only the
pinned version's published schema knows what biome ships, so this
reads it: network, an audit, never the gate.

  no biome, or `biome --version` fails or gives no `Version: X.Y.Z`:
  red, by name;
  the version's schema cannot be fetched: a skip, by name;
  the schema is not one this reads, or has no nursery: red, by name;
  the org config is not one this reads: red, the file named;
  a nursery rule the config does not name: red, each listed;
  a stable rule biome cannot explain: red, each one listed;
  a table row of the wrong shape: red, by name;
  a domain a stable rule carries and the table does not name: red,
  each listed;
  otherwise the counts of nursery and stable rules, all named.

Past the version and the schema's groups, nothing stops at a refusal:
the config's findings and the table's are raised together, one group
(#2500, #2706). A table row of the wrong shape stops only the check of
domains against the table.

The config and the table are the belt's own, read from belt/tree.py's
MISE.

Usage:
  belt biome-rules

Exit 0 on a skip or all named, 1 on a finding, 2 on a usage error.
Stdlib only, and biome on PATH.

The version, the table and the config's nursery block are read by
their owner's one reader each (#2448): belt/biome_domains.py's
`version`, `domains` and `nursery_block`.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from typing import TYPE_CHECKING, NamedTuple

from belt import biome_domains, decoded, findings, typed_std
from belt.skipped import skipped
from belt.tree import MISE

if TYPE_CHECKING:
    from pathlib import Path

# Where biome publishes each version's configuration schema.
SCHEMAS = "https://biomejs.dev/schemas/{version}/schema.json"
FETCH_SECONDS = 60
RULES_ADVICE = (
    'name each "on" in mise/biome-org.json, with its row in',
    "mise/biome-nursery-domains.tsv — an unnamed nursery rule is off, and unread",
)
DOMAINS_ADVICE = (
    "add each to mise/biome-domains.tsv as identity or org — an unnamed domain runs",
    "its rules in every repo regardless of what the repo is",
)
# A group's switches, not rules.
SWITCHES = frozenset({"recommended", "preset"})
# Biome's unstable group, as `Rules` names it.
NURSERY = "nursery"
# How the schema writes a reference to one of its definitions.
DEFS = "#/$defs/"


class Shipped(NamedTuple):
    """The rules a schema names, each half sorted."""

    nursery: list[str]
    stable: list[str]


def fetch(url: str) -> bytes | None:
    """Fetch one document, following redirects.

    Returns:
        Its bytes, or None when it cannot be fetched.

    """
    try:
        answer = typed_std.answered(typed_std.request(url), timeout=FETCH_SECONDS)
    except typed_std.NoAnswerError:
        return None
    return answer.body if answer.ok else None


def definitions(schema: bytes) -> dict[str, object]:
    """Read the schema's definitions, `$defs`.

    Returns:
        The definitions.

    """
    doc = decoded.as_object(decoded.load_json(schema), "the schema")
    return decoded.as_object(doc.get("$defs"), "$defs")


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


def shipped(defs: dict[str, object]) -> Shipped:
    """List every rule the schema names, nursery's apart from the stable groups'.

    `Rules` names each group, through a wrapper that also admits a plain
    severity; the group is the wrapped definition that has properties.

    Returns:
        The rules of nursery, and of every other group.

    Raises:
        decoded.UndecodableError: `Rules` is not of that shape, or names
            no nursery group, which would otherwise read as a nursery
            with every rule named.

    """
    rules = decoded.as_object(defs.get("Rules"), "Rules")
    groups = decoded.as_object(rules.get("properties"), "Rules.properties")
    found: defaultdict[str, set[str]] = defaultdict(set)
    for group, spec in groups.items():
        for wrapper in referenced(spec, f"Rules.{group}"):
            for name in referenced(defs.get(wrapper), wrapper):
                body = decoded.as_object(defs.get(name), name)
                if "properties" in body:
                    named = decoded.as_object(body["properties"], f"{name}.properties")
                    found[group] |= named.keys() - SWITCHES
    if NURSERY not in found:
        raise decoded.UndecodableError("Rules.nursery is not a group of rules")
    nursery = found.pop(NURSERY)
    return Shipped(sorted(nursery), sorted(set().union(*found.values())))


def carried_domains(rules: list[str]) -> tuple[list[str], list[str]]:
    """Ask biome which domains these rules belong to.

    A domain biome declares and none of these rules carries switches
    nothing on, so it is not one the table must name.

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


def nursery_named(version: str, rules: list[str], config: Path) -> None:
    """Hold the nursery rules biome ships against the org config's nursery block.

    A rule at "off" is named: it was read.

    Raises:
        findings.RefusedError: a config that is not one this reads, or
            rules it does not name.

    """
    try:
        doc = decoded.as_object(decoded.json_file(config), "the config")
        named = biome_domains.nursery_block(doc)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(str(err), subject=str(config)) from err
    unnamed = [rule for rule in rules if rule not in named]
    if unnamed:
        raise findings.RefusedError(
            f"biome {version} has nursery rules the org config does not name:",
            [*unnamed, *RULES_ADVICE],
        )


def domains_named(version: str, rules: list[str], table: Path) -> None:
    """Hold the domains the stable rules carry against the table.

    A rule biome cannot explain carries no domain, so it is refused
    before the table is read, and the table is still held against the
    rest.

    Raises:
        ExceptionGroup: a rule unexplained, then a table that does not
            read or a domain unnamed, each a `findings.RefusedError`.

    """
    carried, unknown = carried_domains(rules)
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
    """Hold what the schema names against the org config and the domain table.

    Each is judged whatever the other finds.

    Raises:
        findings.RefusedError: the schema's groups are not ones this
            reads.
        ExceptionGroup: the config's refusal, then the table's.

    """
    task = findings.task_name()
    try:
        rules = shipped(definitions(schema))
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"biome {version}: {err}") from err
    refused: list[findings.RefusedError | ExceptionGroup[findings.RefusedError]] = []
    try:
        nursery_named(version, rules.nursery, MISE / "biome-org.json")
    except findings.RefusedError as refusal:
        refused.append(refusal)
    try:
        domains_named(version, rules.stable, MISE / "biome-domains.tsv")
    except* findings.RefusedError as group:
        refused.append(group)
    if refused:
        raise ExceptionGroup(task, refused)
    print(
        f"{task}: biome {version}: all {len(rules.nursery)} nursery rules are named,"
        f" and every domain the {len(rules.stable)} stable rules carry",
        flush=True,
    )


def main(argv: list[str]) -> int:
    """Hold the org's biome config and domain table against biome's schema.

    No biome, or no version from it, is the version reader's refusal.

    Returns:
        0 on a skip or when all is named; argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt biome-rules",
        description=(
            "Hold the org's biome config and domain table against biome's"
            " published schema"
        ),
    )
    parser.parse_args(argv)
    version = biome_domains.version()
    schema = fetch(SCHEMAS.format(version=version))
    if schema is None:
        return skipped(f"schema for {version} unreachable")
    judge(version, schema)
    return 0
