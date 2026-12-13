"""audit:biome-rules: every rule domain biome's stable rules carry is named.

A rule domain the table (mise/biome-domains.tsv) does not name is
fail-open (#695): it is never written into a generated config, so its
rules stay on for every repo whatever the repo is. The stable groups
are on through `preset: "all"`, so every domain a stable rule carries
is one the table must name. Nursery is biome's unstable group, and a
nursery rule is on only when mise/biome-org.json names it, as ruff's
preview is (#2746, #2813): a bump adds none, so an unnamed one is not
a finding, a domain only nursery rules carry switches nothing on, and
a named one's domain is held in the gate by `lint:biome-domains`. Only
the pinned version's published schema knows what biome ships, so this
reads it: network, an audit, never the gate.

  no biome, or `biome --version` fails or gives no `Version: X.Y.Z`:
  red, by name;
  the version's schema cannot be fetched: a skip, by name;
  the schema is not one this reads: red, by name;
  a stable rule biome cannot explain: red, each one listed;
  a table row of the wrong shape: red, by name;
  a domain a stable rule carries and the table does not name: red,
  each listed;
  otherwise the count of stable rules, every domain they carry named.

Past the version and the schema's groups, nothing stops at a refusal:
the unexplained rules and the table's findings are raised together,
one group (#2500, #2706). A table row of the wrong shape stops only
the check of domains against the table.

The table is the belt's own, read from belt/tree.py's MISE.

Usage:
  belt biome-rules

Exit 0 on a skip or all named, 1 on a finding, 2 on a usage error.
Stdlib only, and biome on PATH.

The version and the table are read by their owner's one reader each
(#2448): belt/biome_domains.py's `version` and `domains`.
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
DOMAINS_ADVICE = (
    "add each to mise/biome-domains.tsv as identity or org — an unnamed domain runs",
    "its rules in every repo regardless of what the repo is",
)
# A group's switches, not rules.
SWITCHES = frozenset({"recommended", "preset", "all"})
# Biome's unstable group, as `Rules` names it: a rule in it is on only
# when the org config names it (#2813).
NURSERY = "nursery"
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


def stable_rules(defs: dict[str, object]) -> list[str]:
    """List every rule of the stable groups: each group `Rules` names but nursery.

    `Rules` names each group, through a wrapper that also admits a plain
    severity; the group is the wrapped definition that has properties.

    Returns:
        Each rule's name, sorted.

    """
    rules = decoded.as_object(defs.get("Rules"), "Rules")
    groups = decoded.as_object(rules.get("properties"), "Rules.properties")
    stable = {group: spec for group, spec in groups.items() if group != NURSERY}
    found: set[str] = set()
    for group, spec in stable.items():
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

    A domain biome declares and none of these rules carries (`convex` at
    2.6.10, which only nursery rules carry) switches nothing on, so it
    is not one the table must name.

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
    """Hold the domains the schema's stable rules carry against the table.

    Raises:
        findings.RefusedError: the schema's groups are not ones this
            reads.

    """
    try:
        rules = stable_rules(definitions(schema))
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"biome {version}: {err}") from err
    domains_named(version, rules, MISE / "biome-domains.tsv")
    print(
        f"{findings.task_name()}: every domain the {len(rules)} stable rules"
        f" of {version} carry is named",
        flush=True,
    )


def main(argv: list[str]) -> int:
    """Hold the org's domain table against the schema's stable rules.

    No biome, or no version from it, is the version reader's refusal.

    Returns:
        0 on a skip or when all is named; argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt biome-rules",
        description=(
            "Hold the org's biome domain table against biome's published schema"
        ),
    )
    parser.parse_args(argv)
    version = biome_domains.version()
    schema = fetch(SCHEMAS.format(version=version))
    if schema is None:
        return skipped(f"schema for {version} unreachable")
    judge(version, schema)
    return 0
