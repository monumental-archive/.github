"""Generate the biome config a repository is checked against.

Org canon — the mechanism half of #695. The org's biome rules are one
file for every repo (`mise/biome-org.json`) and a repository never gets a
copy of it: `lint:biome` materialises the config for the length of one
run and a trap removes it, so there is no repo-side surface on which an
org rule can be switched off (#445).

That property is worth keeping and it costs the one thing a shared file
cannot carry: what the repository IS. biome sorts its framework and
library rules into DOMAINS, and under `preset: "all"` every domain is on
regardless — measured on monumental-archive, a React tree drew ten
`useQwikValidLexicalScope` findings, a Qwik rule judging a React
component against another framework's lexical-scope contract.

The fix is not to hand the config over. It is to let the repository state
one fact and keep the arithmetic here:

  the repo says   {"linter": {"domains": {"react": "all"}}}
  the belt writes react "all", every other identity domain "none", and
                  project/types/test "all" because they are org strictness

A repo can therefore only ever turn a domain ON for itself, and only for
a domain that is a statement about its dependencies. It cannot write
"none", cannot name `project`, `types` or `test`, and cannot put anything
else in the file — each refused by name below. Declaring nothing is not
an escape either: a repository whose own manifests carry a domain's
trigger package MUST claim it, because a react repo that stays silent
would otherwise get react's rules turned off by this very mechanism.

Over-claiming is deliberately legal. Naming a domain the repo has no
dependency for turns rules ON, and the hazard is one-directional.

One rule has no domain and is still a fact about the project rather than
the org: `correctness/noNodejsModules`, which forbids `node:fs` and is
right only for code that cannot reach Node (#2116). The repository
already states which projects run on Node, in each `tsconfig.json`'s
`compilerOptions.types`, so the belt reads it there: every tracked
tsconfig is resolved by belt/tsconfig.py (`tsc --showConfig`, refused
by name when tsc cannot parse it, #2133), and a project whose resolved
`types` names `node` is a Node project. Its files are the ones tsc
lists in the resolved document's `files`, not the tsconfig's directory:
directories nest and file lists do not (#2490). The rule goes off for
a file only when every project that lists it is Node, in one
`overrides` entry naming each such file literally; a file no project
lists keeps the rule, since nothing has said where it runs. No
tsconfig text is parsed here, and the repository writes nothing.

`write_config` is the one derivation site, for `lint:biome` and
`fix:biome` both (belt/biome.py): the fixer and the check see one
project and one identity, or the fixer writes edits the check then
judges against a different config (#758). Its two inputs are read from
the tracked tree: every package.json outside vendor/, from which a
domain the repository has and did not claim is refused (#695), and
every project belt/tsconfig.py selects.

The tables, and the org config's nursery block, are read by
belt/biome_domains.py's readers, which own them (#2448); a malformed
row ends the run as a finding naming it.
"""

import argparse
import copy
import json
import posixpath
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, NamedTuple

from belt import biome_domains, findings, tsconfig
from belt.decoded import (
    UndecodableError,
    as_array,
    as_object,
    is_object,
    is_strings,
    load_json,
)
from belt.tracked import tracked

if TYPE_CHECKING:
    from collections.abc import Mapping

NAME = "biome-config"

# The manifests a domain's trigger package is read from.
MANIFESTS = (":!vendor/**", "package.json", "*/package.json")

# The only value a repository may write. "none" is the belt's to write and
# "recommended" would be a repo lowering a domain it did claim.
CLAIM = "all"

# The value written for a nursery rule whose domain this repository did
# not claim. `preset: "all"` does not reach nursery, so the org names each
# rule "on" — and a named rule beats its own domain being "none" (#720),
# which is the whole reason this file has to intervene at all.
SILENCED = "off"

# Manifest sections a dependency can be declared in. `bundleDependencies`
# is deliberately absent: it is a list of names already required
# elsewhere, not a declaration of its own.
MANIFEST_SECTIONS = (
    "dependencies",
    "devDependencies",
    "peerDependencies",
    "optionalDependencies",
)


# The `types` entry that makes a TypeScript project a Node program.
NODE_TYPES = "node"

# The one rule a Node project has switched off, as biome's config names it.
NODE_RULE = ("correctness", "noNodejsModules")

# biome reads `includes` as globs, so each character a glob gives meaning
# to is written with a backslash before it, and a path matches only
# itself (measured on 2.5.7: an unescaped `app/[id]/page.ts` is refused
# as a configuration error).
LITERAL = str.maketrans({c: f"\\{c}" for c in "\\*?[]{}!"})


class Args(argparse.Namespace):
    """The parsed command line, typed."""

    org: Path
    domains: Path
    nursery: Path
    out: Path
    declaration: Path = Path("biome.json")


class NodeFiles(NamedTuple):
    """The files noNodejsModules is off for, and the projects naming them."""

    files: list[str]
    projects: int


class Domains(NamedTuple):
    """The domain table, split by who decides each domain."""

    identity: dict[str, list[str]]
    org: list[str]


def read_domains(path: Path) -> Domains:
    """Read the delivered domain table.

    Returns:
        Identity domains mapped to their trigger packages, and the
        org-fixed domains in file order. A row of the wrong shape
        raises biome_domains' TableError, naming it.

    """
    identity: dict[str, list[str]] = {}
    org: list[str] = []
    for row in biome_domains.domains(path):
        if row.kind == biome_domains.IDENTITY:
            identity[row.name] = list(row.triggers)
        else:
            org.append(row.name)
    return Domains(identity=identity, org=org)


def read_nursery(path: Path) -> dict[str, str]:
    """Read which nursery rule belongs to which domain.

    Returns:
        Rule name mapped to its domain, or to NO_DOMAIN when it has none.
        A row of the wrong shape raises biome_domains' TableError,
        naming it.

    """
    return {row.rule: row.domain for row in biome_domains.nursery(path)}


def declaration(
    document: object, identity: dict[str, list[str]]
) -> tuple[set[str], list[str]]:
    """Read a repository's `biome.json` against what a repo may say.

    Returns:
        The domains it claims, and one line per refusal, empty when the
        declaration is admissible.

    """
    if not is_object(document):
        return set(), ["the file must be a JSON object"]
    problems = [
        f'"{key}" — a repository states its domains and nothing else'
        for key in document
        if key not in {"$schema", "linter"}
    ]
    linter = document.get("linter", {})
    if not is_object(linter):
        return set(), [*problems, '"linter" must be an object']
    problems += [
        f'"linter.{key}" — the org owns every rule; the repo owns only domains'
        for key in linter
        if key != "domains"
    ]
    domains = linter.get("domains", {})
    if not is_object(domains):
        return set(), [*problems, '"linter.domains" must be an object']
    for domain, value in domains.items():
        if domain not in identity:
            problems.append(
                f'"{domain}" is not a domain a repository may claim — '
                "project, types and test are org strictness",
            )
        elif value != CLAIM:
            problems.append(
                f'"{domain}": "{value}" — the only value a repository may '
                f'write is "{CLAIM}"; the belt writes every "none"',
            )
    return set(domains), problems


def declared_packages(manifests: list[Path]) -> dict[str, list[str]]:
    """Collect every dependency the repository's own manifests name.

    Returns:
        Package name mapped to the manifests declaring it.

    """
    found: dict[str, list[str]] = {}
    for manifest in manifests:
        try:
            document = load_json(
                manifest.read_text(
                    encoding="utf-8",  # pragma: no mutate -- UTF-8 is 3.15's default
                )
            )
        except OSError, UndecodableError:
            continue
        if not is_object(document):
            continue
        for section in MANIFEST_SECTIONS:
            block = document.get(section)
            if is_object(block):
                for package in block:
                    found.setdefault(package, []).append(str(manifest))
    return found


def omissions(
    claimed: set[str],
    identity: dict[str, list[str]],
    packages: dict[str, list[str]],
) -> list[str]:
    """Find domains the repository has the dependency for but did not claim.

    Returns:
        One line per unclaimed domain, empty when the declaration is honest.

    """
    missing = []
    for domain, triggers in identity.items():
        if domain in claimed:
            continue
        evidence = [(t, packages[t][0]) for t in triggers if t in packages]
        if evidence:
            package, manifest = evidence[0]
            missing.append(f'"{domain}" — {manifest} declares {package}')
    return missing


def silence_nursery(
    config: dict[str, object],
    claimed: set[str],
    domains: Domains,
    nursery: dict[str, str],
) -> int:
    """Switch off nursery rules belonging to a framework this repo is not.

    A domain at "none" stops the rules of the eight stable groups and does
    NOT stop a nursery rule the org named "on" — biome offers no bulk
    switch for nursery, so every one of the 87 is named, and a named rule
    wins. This closes that in the one place the org can: the generated
    config, where the repository's identity is already known. `config`
    is the generated config, its nursery block switched in place.

    Returns:
        How many rules were switched off. A `linter`, `rules` or
        `nursery` that is not an object is refused by `decoded`, naming
        which.

    """
    block = biome_domains.nursery_block(config)
    silenced = 0
    for rule in block:
        domain = nursery.get(rule, biome_domains.NO_DOMAIN)
        # No domain, or a domain the org fixes for every repo, means the
        # rule is not a statement about what this repository is.
        if domain in {biome_domains.NO_DOMAIN, *domains.org} or domain in claimed:
            continue
        block[rule] = SILENCED
        silenced += 1
    return silenced


def is_node_project(resolved: object, name: str) -> bool:
    """Say whether one resolved tsconfig declares Node's types.

    `resolved` is `tsc -p <config> --showConfig`'s output, so `extends`
    is already followed and the text already parsed by TypeScript.

    Returns:
        True when its `compilerOptions.types` holds "node".

    """
    document = as_object(resolved, name)
    options = as_object(document.get("compilerOptions", {}), f"{name} compilerOptions")
    types = options.get("types")
    return is_strings(types) and NODE_TYPES in types


def listed_files(resolved: object, name: str) -> set[str]:
    """Read the files one resolved tsconfig lists, as paths from the root.

    tsc prints each entry of `files` relative to the tsconfig's own
    directory (`./a.ts`, `../shared/x.ts`); each is joined to that
    directory and normalised, so `../shared/x.ts` under `apps/a` is
    `apps/shared/x.ts`.

    Returns:
        The paths; none when the document has no `files`.

    Raises:
        UndecodableError: `files` is not a list of strings, naming the
            tsconfig.

    """
    files = as_object(resolved, name).get("files", [])
    if not is_strings(files):
        msg = f"{name} files is not a list of strings"
        raise UndecodableError(msg)
    directory = str(PurePosixPath(name).parent)
    return {posixpath.normpath(posixpath.join(directory, f)) for f in files}


def node_files(resolved: Mapping[str, object]) -> NodeFiles:
    """Find the files every project that lists them calls Node.

    `resolved` maps each tracked tsconfig's path to its resolved
    document. A file a Node project and a browser project both list
    keeps the rule, and so does a file no project lists.

    Returns:
        The files, sorted, and how many projects are Node.

    """
    node: set[str] = set()
    other: set[str] = set()
    projects = 0
    for name, document in resolved.items():
        if is_node_project(document, name):
            node |= listed_files(document, name)
            projects += 1
        else:
            other |= listed_files(document, name)
    return NodeFiles(files=sorted(node - other), projects=projects)


def node_overrides(resolved: Mapping[str, object]) -> list[dict[str, object]]:
    """Write the override switching the rule off for the Node files.

    `resolved` is as `node_files` reads it. Each path is written
    literally, so no directory pattern is written anywhere.

    Returns:
        One entry naming every Node file, or none when there is none.

    """
    files = node_files(resolved).files
    if not files:
        return []
    group, rule = NODE_RULE
    return [
        {
            "includes": [f.translate(LITERAL) for f in files],
            "linter": {"rules": {group: {rule: SILENCED}}},
        }
    ]


def generate(
    org: dict[str, object],
    claimed: set[str],
    domains: Domains,
    nursery: dict[str, str],
    resolved: Mapping[str, object] | None = None,
) -> tuple[dict[str, object], int]:
    """Merge the org's rules with the repository's identity.

    `resolved` maps each tracked tsconfig to its `tsc --showConfig`
    document; the files only Node projects list get one override,
    appended to the org's. biome applies every override a file matches
    (measured on 2.5.7), so the org's test-file entry and the Node
    entry compose.

    Returns:
        The config biome is actually run against, and how many nursery
        rules its identity switched off.

    """
    config = copy.deepcopy(org)
    written = {d: CLAIM if d in claimed else "none" for d in domains.identity}
    written.update(dict.fromkeys(domains.org, CLAIM))
    linter = as_object(config.get("linter", {}), "linter")
    linter["domains"] = written
    config["linter"] = linter
    silenced = silence_nursery(config, claimed, domains, nursery)
    entries = node_overrides(resolved or {})
    if entries:
        overrides = as_array(config.get("overrides", []), "overrides")
        config["overrides"] = [*overrides, *entries]
    return config, silenced


def complain(headline: str, lines: list[str], remedy: str) -> int:
    """Print a refusal in the belt's shape.

    Returns:
        A process exit status.

    """
    findings.finding("", headline, [*lines, remedy])
    return 1


def read_resolved(shown: Mapping[str, str]) -> dict[str, object]:
    """Decode each tsconfig's resolved document, keyed by the tsconfig's path.

    Returns:
        The tracked tsconfig path mapped to its decoded document.

    Raises:
        UndecodableError: a document is not JSON, naming its tsconfig.

    """
    resolved: dict[str, object] = {}
    for name, text in shown.items():
        try:
            resolved[name] = load_json(text)
        except UndecodableError as bad:
            msg = f"{name}: tsc --showConfig printed no JSON: {bad}"
            raise UndecodableError(msg) from bad
    return resolved


def read_claims(path: Path, identity: dict[str, list[str]]) -> set[str] | None:
    """Read the domains a repository's declaration at `path` claims.

    Returns:
        The claimed domains, none when there is no declaration; None
        after a finding, when it is not JSON or says more than it may.

    """
    if not path.is_file():
        return set()
    try:
        document = load_json(path.read_bytes())
    except UndecodableError as bad:
        complain(
            f"{path} is not valid JSON",
            [str(bad)],
            "it declares only this repository's biome domains",
        )
        return None
    claimed, problems = declaration(document, identity)
    if problems:
        complain(
            f"{path} says more than a repository may say",
            problems,
            "the org's rules are delivered; this file carries linter.domains only",
        )
        return None
    return claimed


def run(
    args: Args, manifests: list[Path], shown: Mapping[str, str] | None = None
) -> int:
    """Validate the declaration and write the generated config.

    `shown` maps each tracked tsconfig to its `tsc --showConfig` text.

    Returns:
        A process exit status.

    """
    try:
        domains = read_domains(args.domains)
        nursery = read_nursery(args.nursery)
    except biome_domains.TableError as bad:
        findings.finding("", str(bad))
        return 1
    claimed = read_claims(args.declaration, domains.identity)
    if claimed is None:
        return 1

    unclaimed = omissions(claimed, domains.identity, declared_packages(manifests))
    if unclaimed:
        return complain(
            "a domain this repository HAS is not declared, so the belt would "
            "turn its rules off",
            unclaimed,
            f'add it to {args.declaration} as "<domain>": "{CLAIM}" — '
            "silence here lowers an org rule",
        )

    try:
        resolved = read_resolved(shown or {})
        node = node_files(resolved)
    except UndecodableError as bad:
        return complain(
            "a resolved tsconfig.json is not the shape the belt reads",
            [str(bad)],
            "it is tsc --showConfig's own output; re-run the task",
        )
    try:
        org = as_object(
            load_json(
                args.org.read_text(
                    encoding="utf-8",  # pragma: no mutate -- UTF-8 is 3.15's default
                )
            ),
            "the document",
        )
        config, silenced = generate(org, claimed, domains, nursery, resolved)
    except UndecodableError as bad:
        return complain(
            f"{args.org} cannot be read",
            [str(bad)],
            "it is the belt's delivered config; restore it from the canon",
        )
    args.out.write_text(
        json.dumps(config, indent=2) + "\n",
        encoding="utf-8",  # pragma: no mutate -- UTF-8 is 3.15's default
    )
    named = ", ".join(sorted(claimed)) if claimed else "none"
    print(
        f"{NAME}: domains claimed: {named}; {silenced} nursery rule(s) off; "
        f"noNodejsModules off for {len(node.files)} file(s) "
        f"in {node.projects} Node project(s)",
        flush=True,
    )
    return 0


def write_config(args: Args) -> int:
    """Generate the config from what the tracked tree states.

    Returns:
        A process exit status: 0 with `args.out` written; 1 after a
        finding, tsc missing or a tsconfig it refuses included.

    """
    manifests = [Path(path) for path in tracked(*MANIFESTS)]
    shown: dict[str, str] = {}
    projects = tsconfig.projects()
    if projects:
        tsc = tsconfig.compiler()
        if tsc is None:
            return 1
        for cfg in projects:
            text = tsconfig.resolve(tsc, cfg)
            if text is None:
                return 1
            shown[cfg] = text
    return run(args, manifests, shown)
