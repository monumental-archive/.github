"""Generate the biome config a repository is checked against.

Org canon — the mechanism half of #695. The org's biome rules are one
file for every repo (`mise/biome-org.json`) and a repository never gets a
copy of it to edit: each run of a biome task composes the config afresh and
keeps it in a file git ignores (belt/scratch.py), whatever that file held,
so there is no repo-side surface on which an org rule can be switched off
(#445).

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
                  every org domain "all", because it is org strictness

Which domain is which is its row's to say, `identity` or `org`, in
`mise/biome-domains.tsv`.

A repo can therefore only ever turn a domain ON for itself, and only for
a domain that is a statement about its dependencies. It cannot write
"none", cannot name an org domain or one the table has no row for, and
cannot put anything else in the file — each refused by name below.
Declaring nothing is not an escape either: a repository whose own
manifests carry a domain's trigger package MUST claim it, because a
react repo that stays silent would otherwise get react's rules turned
off by this very mechanism.

Over-claiming is deliberately legal. Naming a domain the repo has no
dependency for turns rules ON, and the hazard is one-directional.

One rule has no domain and is still a fact about the project rather than
the org: `correctness/noNodejsModules`, which forbids `node:fs` and is
right only for code that cannot reach Node (#2116). The repository
already states which projects run on Node, in each `tsconfig.json`'s
`compilerOptions.types`, so the belt reads it there: every tracked
tsconfig is resolved by belt/tsconfig.py (`tsc --showConfig`, refused
by name when tsc cannot parse it, #2133), and a project whose resolved
`types` names `node` is a Node project. Where there is one, tsc is asked
for every project's own files (#3674), the other projects' because a
file they list keeps the rule; where there is none, for no project's. A
project's files are the ones tsc lists, not the tsconfig's directory:
directories nest and file lists do not (#2490). The rule goes off for
a file only when every project that lists it is Node, in one
`overrides` entry naming each such file literally; a file no project
lists keeps the rule, unless the canon itself starts it with node, which
is the other statement of where a file runs: the smoke file of each
`wasm-npm` crate the publish stub names (#3976). It joins the Node
projects' files, so a project of another kind that lists it keeps the
rule on it, and tsc is asked for every project's files where there is
one. No tsconfig text is parsed here, and the repository writes nothing.

`text` is the one derivation site, for `lint:biome`, `lint:biome-types`
and `fix:biome` alike (belt/biome.py): the fixer and the checks see one
project and one identity, or the fixer writes edits a check then
judges against a different config (#758). Its three inputs are read from
the tracked tree: every package.json outside vendor/ and the
`.mise/locks/` trees `mise lock` writes for a tool (#3280), from which a
domain the repository has and did not claim is refused (#695); every
project belt/tsconfig.py selects; and the publish stub.

The tables, and the org config's nursery block, are read by
belt/biome_domains.py's readers, which own them (#2448); a malformed
row ends the run as a finding naming it.
"""

import copy
import json
import posixpath
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    biome_domains,
    findings,
    gate_surface,
    publish_stub,
    tracked,
    tsconfig,
    workflow_command,
)
from belt.decoded import (
    UndecodableError,
    as_array,
    as_object,
    is_object,
    is_strings,
    json_file,
    load_json,
)
from belt.release import wasm_smoke
from belt.selections import NOT_LOCK_TREES, VENDOR
from belt.tree import MISE

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

NAME = "biome-config"

# The manifests a domain's trigger package is read from.
MANIFESTS = (VENDOR, NOT_LOCK_TREES, "package.json", "*/package.json")

# The file a repository states its domains in.
DECLARATION = Path("biome.json")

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

# The one rule a Node file has switched off, as biome's config names it.
NODE_RULE = ("correctness", "noNodejsModules")

# biome reads `includes` as globs, so each character a glob gives meaning
# to is written with a backslash before it, and a path matches only
# itself (measured on 2.5.7: an unescaped `app/[id]/page.ts` is refused
# as a configuration error).
LITERAL = str.maketrans({c: f"\\{c}" for c in "\\*?[]{}!"})


class UnreadableProjectError(findings.RefusedError):
    """A document of tsc's is not the shape the belt reads."""

    def __init__(self, bad: UndecodableError) -> None:
        """Hold the tsconfig and the fault `bad` names, and the remedy."""
        super().__init__(
            "a resolved tsconfig.json is not the shape the belt reads",
            [str(bad), "it is tsc --showConfig's own output; re-run the task"],
        )


class NodeFiles(NamedTuple):
    """The files noNodejsModules is off for, and how many projects are Node."""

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
        raises findings.RefusedError, naming it.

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
        A row of the wrong shape raises findings.RefusedError,
        naming it.

    """
    return {row.rule: row.domain for row in biome_domains.nursery(path)}


def declaration(document: object, domains: Domains) -> tuple[set[str], list[str]]:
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
        if key != "linter"
    ]
    linter = document.get("linter", {})
    if not is_object(linter):
        return set(), [*problems, '"linter" must be an object']
    problems += [
        f'"linter.{key}" — the org owns every rule; the repo owns only domains'
        for key in linter
        if key != "domains"
    ]
    claims = linter.get("domains", {})
    if not is_object(claims):
        return set(), [*problems, '"linter.domains" must be an object']
    for domain, value in claims.items():
        if domain in domains.org:
            problems.append(
                f'"{domain}" is the org\'s to set — a repository claims a '
                "domain only for what it depends on",
            )
        elif domain not in domains.identity:
            problems.append(f'"{domain}" is no domain of the pinned biome\'s')
        elif value != CLAIM:
            written = json.dumps(
                value,
                ensure_ascii=False,  # pragma: no mutate -- None is as false
            )
            problems.append(
                f'"{domain}": {written} — the only value a repository may '
                f'write is "{CLAIM}"; the belt writes every "none"',
            )
    return set(claims), problems


def declared_packages(manifests: list[Path]) -> dict[str, list[str]]:
    """Collect every dependency the repository's own manifests name.

    Returns:
        Package name mapped to the manifests declaring it.

    """
    found: dict[str, list[str]] = {}
    for manifest in manifests:
        try:
            document = json_file(manifest)
        except UndecodableError:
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

    A domain at "none" stops the rules of the seven stable groups and does
    NOT stop a nursery rule the org named "on" — a nursery rule is on
    only when the org names it (#2813), and a named rule wins. This
    closes that in the one place the org can: the generated config,
    where the repository's identity is already known. `config` is the
    generated config, its nursery block switched in place.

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


def is_node_project(document: Mapping[str, object], name: str) -> bool:
    """Say whether one resolved tsconfig declares Node's types.

    `document` is `tsc --showConfig`'s output, so `extends` is already
    followed and the text already parsed by TypeScript.

    Returns:
        True when its `compilerOptions.types` holds "node".

    """
    options = as_object(document.get("compilerOptions", {}), f"{name} compilerOptions")
    types = options.get("types")
    return is_strings(types) and NODE_TYPES in types


def listed_files(document: Mapping[str, object], name: str) -> set[str]:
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
    files = document.get("files", [])
    if not is_strings(files):
        raise UndecodableError(f"{name} files is not a list of strings")
    directory = str(PurePosixPath(name).parent)
    return {posixpath.normpath(posixpath.join(directory, f)) for f in files}


def smoke_files() -> set[str]:
    """Find the files a release of the publish stub starts with node.

    An input `gate_surface.stated` refuses names no crate here: it is
    `lint:gate-surface`'s finding.

    Returns:
        The tracked smoke file of each `wasm-npm` crate; none where the
        repository has no publish stub.

    """
    if not tracked.has(gate_surface.STUB):
        return set()
    calls = publish_stub.publish_calls(Path(gate_surface.STUB))
    crates = {
        gate_surface.crate_dir(gate_surface.stated(call)[0], "wasm-npm")
        for call in calls
    }
    smokes = {str(wasm_smoke.smoke_file(crate)) for crate in crates if crate}
    return {smoke for smoke in smokes if tracked.has(smoke)}


def node_files(resolved: Mapping[str, object], smokes: Collection[str]) -> NodeFiles:
    """Find the files that run in Node and nowhere else.

    `resolved` maps each tracked tsconfig's path to its own document,
    as `listings` gives it, and `smokes` is `smoke_files`' answer. A file is
    Node where a Node project lists it or it is a smoke file, and keeps the
    rule where a browser project lists it too.

    Returns:
        The files, sorted, and how many projects are Node.

    """
    node = set(smokes)
    other: set[str] = set()
    projects = 0
    for name, raw in resolved.items():
        document = as_object(raw, name)
        if is_node_project(document, name):
            node |= listed_files(document, name)
            projects += 1
        else:
            other |= listed_files(document, name)
    return NodeFiles(files=sorted(node - other), projects=projects)


def node_overrides(files: Sequence[str]) -> list[dict[str, object]]:
    """Write the override switching the rule off for the Node files.

    Each path is written literally, so no directory pattern is written
    anywhere.

    Returns:
        One entry naming every Node file, or none when there is none.

    """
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
    node: Sequence[str] = (),
) -> tuple[dict[str, object], int]:
    """Merge the org's rules with the repository's identity.

    `node` names the files that run in Node alone, which get one
    override, appended to the org's. biome applies every override a file
    matches (measured on 2.5.7), so the org's test-file entry and the
    Node entry compose.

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
    entries = node_overrides(node)
    if entries:
        overrides = as_array(config.get("overrides", []), "overrides")
        config["overrides"] = [*overrides, *entries]
    return config, silenced


def read_resolved(shown: Mapping[str, bytes]) -> dict[str, object]:
    """Decode each tsconfig's resolved document, keyed by the tsconfig's path.

    Returns:
        The tracked tsconfig path mapped to its decoded document.

    Raises:
        UndecodableError: a document is not JSON, naming its tsconfig.

    """
    resolved: dict[str, object] = {}
    for name, document in shown.items():
        try:
            resolved[name] = load_json(document)
        except UndecodableError as bad:
            raise UndecodableError(
                f"{name}: tsc --showConfig printed no JSON: {bad}"
            ) from bad
    return resolved


def listings(projects: list[str], smokes: Collection[str]) -> dict[str, bytes]:
    """Ask tsc which files each project holds, where any file may be Node.

    A Node project's file, or a smoke file, keeps the rule when another
    project lists it too, so either needs every project's list, and a tree
    with neither needs none. A project tsc refuses is tsconfig's refusal.

    Returns:
        Each tsconfig mapped to its own `tsc --showConfig` output; empty
        when no project is Node and `smokes` is empty.

    Raises:
        UnreadableProjectError: a resolved tsconfig is not the shape the
            belt reads.

    """
    try:
        resolved = read_resolved({cfg: tsconfig.resolve(cfg) for cfg in projects})
        node = bool(smokes) or any(
            is_node_project(as_object(document, cfg), cfg)
            for cfg, document in resolved.items()
        )
    except UndecodableError as bad:
        raise UnreadableProjectError(bad) from bad
    return {cfg: tsconfig.listing(cfg) for cfg in projects} if node else {}


def read_claims(path: Path, domains: Domains) -> set[str]:
    """Read the domains a repository's declaration at `path` claims.

    Returns:
        The claimed domains, none when there is no declaration.

    Raises:
        findings.RefusedError: it is not JSON, or says more than it may.

    """
    if not path.is_file():
        return set()
    try:
        document = json_file(path)
    except UndecodableError as bad:
        raise findings.RefusedError(
            str(bad),
            ["it declares only this repository's biome domains"],
            subject=bad.subject,
        ) from bad
    claimed, problems = declaration(document, domains)
    if problems:
        raise findings.RefusedError(
            f"{path} says more than a repository may say",
            [
                *problems,
                "the org's rules are delivered; this file carries linter.domains only",
            ],
        )
    return claimed


def compose(
    declared: Path,
    manifests: list[Path],
    shown: Mapping[str, bytes],
    smokes: Collection[str],
) -> str:
    """Validate the declaration at `declared` and compose the config.

    `shown` is `listings`' answer: each tracked tsconfig's own
    `tsc --showConfig` output, or nothing where no file may be Node;
    `smokes` is `smoke_files`' answer. A malformed table or declaration is
    its reader's refusal.

    Returns:
        The generated config's text.

    Raises:
        findings.RefusedError: a domain the repository has is not
            claimed, or the org's config is not the shape the belt
            reads.
        UnreadableProjectError: a project's document is not either.

    """
    domains = read_domains(MISE / "biome-domains.tsv")
    nursery = read_nursery(MISE / "biome-nursery-domains.tsv")
    claimed = read_claims(declared, domains)
    unclaimed = omissions(claimed, domains.identity, declared_packages(manifests))
    if unclaimed:
        raise findings.RefusedError(
            "a domain this repository HAS is not declared, so the belt would "
            "turn its rules off",
            [
                *unclaimed,
                (
                    f'add it to {declared} as "<domain>": "{CLAIM}" — '
                    "silence here lowers an org rule"
                ),
            ],
        )

    try:
        node = node_files(read_resolved(shown), smokes)
    except UndecodableError as bad:
        raise UnreadableProjectError(bad) from bad
    delivered = MISE / "biome-org.json"
    try:
        org = as_object(
            json_file(delivered),
            "the document",
        )
        config, silenced = generate(org, claimed, domains, nursery, node.files)
    except UndecodableError as bad:
        raise findings.RefusedError(
            str(bad),
            ["it is the belt's delivered config; restore it from the canon"],
            subject=str(delivered),
        ) from bad
    named = ", ".join(sorted(claimed)) if claimed else "none"
    workflow_command.say(
        f"{NAME}: domains claimed: {named}; {silenced} nursery rule(s) off; "
        f"noNodejsModules off for {len(node.files)} file(s), from "
        f"{node.projects} Node project(s) and {len(smokes)} smoke file(s)"
    )
    return json.dumps(config, indent=2) + "\n"


def text(declared: Path = DECLARATION) -> str:
    """Compose the config from what the tracked tree and `declared` state.

    What it cannot read is its reader's refusal, tsc missing or a
    tsconfig it refuses included.

    Returns:
        The generated config's text, the same for one tree every time.

    """
    manifests = [Path(path) for path in tracked.files(*MANIFESTS)]
    projects = tsconfig.projects()
    if projects:
        tsconfig.require()
    smokes = smoke_files()
    return compose(declared, manifests, listings(projects, smokes), smokes)
