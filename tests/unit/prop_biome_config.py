"""biome_config.py's identity merge, on declarations nobody wrote down.

The properties of `test_biome_config.py`'s fixed rows (#1548), over
generated repository declarations, manifests and nursery tables:

- Refusal (R): any JSON document as a repository's `biome.json` is
  judged with a list of problems, never a traceback; it is admissible
  exactly when it claims identity domains at "all" and says nothing
  else, in any key order. A name is refused by what the table says of it:
  an org row's as the org's, one in no row as unknown (.github#3850).
  A value is quoted as JSON writes it (.github#3872).
- Invariance (V): a domain is reported missing exactly when it is not
  claimed and one of its trigger packages is declared, in whichever
  manifest and section.
- Idempotence (I): generating over a generated config changes nothing,
  and the org's own rules are never mutated.
- Invariance (V): a package is declared by exactly the manifests that name
  it in a section of dependencies, in the order given; a manifest that is
  gone, is no JSON or holds another shape declares nothing (.github#3659).
- Refusal (R): each tsconfig's resolved document is its decoded value, and
  the first that is no JSON is refused by its tsconfig's name.
- Invariance (V): every project is asked for its files where any project is
  Node or there is a smoke file, and none is where neither is; a document of
  another shape read before one is found is refused by its tsconfig's name
  (.github#3785, .github#3976).
- Invariance (V): noNodejsModules is off for a file exactly when some
  project lists it or it is a smoke file (.github#3976), and every project
  that lists it is Node, in whichever tsconfig and whichever spelling tsc
  printed (#2490).

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import copy
import json
import posixpath
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import biome_config as bc
from belt import decoded, findings, tsconfig
from tests.support import prop_json, trees
from tests.support.outcome import outcome

DOMAINS = bc.Domains(
    identity={"react": ["react", "react-dom"], "vue": ["vue"], "qwik": []},
    org=["project", "types", "test"],
)
UNKNOWN = st.text().filter(lambda name: name not in {*DOMAINS.identity, *DOMAINS.org})
VALUE = st.one_of(st.just("all"), prop_json.JSON)
CLAIMED = st.sets(st.sampled_from(sorted(DOMAINS.identity)))
RULE = st.from_regex(r"use[A-Z][a-z]{1,6}", fullmatch=True)
NURSERY = st.dictionaries(RULE, st.sampled_from([*DOMAINS.identity, *DOMAINS.org, "-"]))


def table(document: dict[str, object], *path: str) -> dict[str, object]:
    """Walk a document down a path of keys, each an object.

    Returns:
        The object at the end of the path.

    """
    node = document
    for key in path:
        node = decoded.as_object(node[key], key)
    return node


def draw_admissible(draw: st.DrawFn) -> dict[str, object]:
    """Draw a declaration a repository may write, domains in any order.

    Returns:
        The document.

    """
    domains = dict.fromkeys(draw(st.permutations(sorted(draw(CLAIMED)))), "all")
    return {"linter": {"domains": domains}}


admissible = st.composite(draw_admissible)


# A repository states its domains and nothing else.
@given(admissible())
def test_admissible_has_no_problem(document: dict[str, object]) -> None:
    """Identity domains at "all", any order: nothing to say."""
    problems = bc.declaration(document, DOMAINS)[1]
    assert problems == []


@given(admissible(), st.sampled_from(sorted(DOMAINS.identity)), VALUE)
def test_an_identity_domain_is_refused_for_its_value_alone(
    document: dict[str, object], domain: str, value: object
) -> None:
    """At "all" there is nothing to say; at anything else, its JSON in one line."""
    table(document, "linter", "domains")[domain] = value
    written = json.dumps(value, ensure_ascii=False)
    said = (
        f'"{domain}": {written} — the only value a repository may write is '
        '"all"; the belt writes every "none"'
    )
    problems = bc.declaration(document, DOMAINS)[1]
    assert problems == ([] if value == "all" else [said])


@given(admissible(), st.sampled_from(DOMAINS.org), VALUE)
def test_an_org_domain_is_refused_as_the_orgs(
    document: dict[str, object], domain: str, value: object
) -> None:
    """One line, whatever its value, naming no other domain."""
    table(document, "linter", "domains")[domain] = value
    said = (
        f'"{domain}" is the org\'s to set — a repository claims a domain only '
        "for what it depends on"
    )
    assert bc.declaration(document, DOMAINS)[1] == [said]


@given(admissible(), UNKNOWN, VALUE)
def test_a_name_in_no_row_is_refused_as_unknown(
    document: dict[str, object], domain: str, value: object
) -> None:
    """One line, whatever its value, naming no other domain."""
    table(document, "linter", "domains")[domain] = value
    assert bc.declaration(document, DOMAINS)[1] == [
        f'"{domain}" is no domain of the pinned biome\'s'
    ]


# A linter that is a list, and domains that are a string.
@given(prop_json.JSON)
@example({"linter": []})
@example({"linter": {"domains": "x"}})
def test_any_json_is_judged(document: object) -> None:
    """A list of problems, never a traceback."""
    assert isinstance(bc.declaration(document, DOMAINS)[1], list)


# A domain the repository has must be claimed.
@given(
    CLAIMED,
    st.dictionaries(
        st.sampled_from(["react", "react-dom", "vue", "left-pad"]),
        st.lists(st.sampled_from(["a/package.json", "package.json"]), min_size=1),
    ),
)
def test_missing_exactly_when_declared_and_unclaimed(
    claimed: set[str], packages: dict[str, list[str]]
) -> None:
    """Each unclaimed domain with a declared trigger, once."""
    found = bc.omissions(claimed, DOMAINS.identity, packages)
    expected = {
        d
        for d, triggers in DOMAINS.identity.items()
        if d not in claimed and any(t in packages for t in triggers)
    }
    named = {line.split('"')[1] for line in found}
    assert named == expected


# Any package.json, whichever way it does not read.
SECTION = st.sampled_from([*bc.MANIFEST_SECTIONS, "bundleDependencies", "scripts"])
PACKAGES = st.sets(st.sampled_from(["react", "vue", "@a/b", "left-pad"]))
MANIFEST: st.SearchStrategy[dict[str, set[str]]] = st.dictionaries(SECTION, PACKAGES)
UNREAD = st.one_of(
    st.none(),
    st.binary().filter(lambda content: not content.strip().startswith(b"{")),
    st.dictionaries(SECTION, prop_json.SCALAR | st.lists(prop_json.SCALAR)).map(
        lambda document: json.dumps(document).encode()
    ),
)
PATH = st.sampled_from(["package.json", "a/package.json", "b/package.json"])


@given(st.dictionaries(PATH, MANIFEST | UNREAD))
@example({"package.json": None, "a/package.json": {"dependencies": {"vue"}}})
@example({"package.json": b"[]", "a/package.json": {"dependencies": {"vue"}}})
def test_a_package_is_declared_by_each_manifest_naming_it(
    manifests: dict[str, dict[str, set[str]] | bytes | None],
) -> None:
    """Once a section, and never by a section that declares no dependency."""
    read = {name: held for name, held in manifests.items() if isinstance(held, dict)}
    files = {
        name: json.dumps({key: dict.fromkeys(held, "1") for key, held in one.items()})
        for name, one in read.items()
    }
    unread = {name: c for name, c in manifests.items() if not isinstance(c, dict)}
    with trees.standing({**files, **unread}):
        found = bc.declared_packages([Path(name) for name in manifests])
    expected: dict[str, list[str]] = {}
    for name, held in read.items():
        for section in bc.MANIFEST_SECTIONS:
            for package in held.get(section, set()):
                expected.setdefault(package, []).append(name)
    assert found == expected


@given(
    st.dictionaries(
        st.text(max_size=6), prop_json.JSON.map(lambda v: (json.dumps(v), v))
    ),
    st.none() | st.tuples(st.text(max_size=6), st.sampled_from([b"", b"\xff", b"{"])),
)
def test_each_resolved_document_is_decoded_or_named(
    documents: dict[str, tuple[str, object]], broken: tuple[str, bytes] | None
) -> None:
    """Every document by its tsconfig, or the refusal of the one that is none."""
    shown = {name: text.encode() for name, (text, _) in documents.items()}
    if broken is not None:
        shown |= dict([broken])
    found = outcome(lambda: bc.read_resolved(shown))
    if isinstance(found, findings.RefusedError):
        assert broken is not None
        said = f"{broken[0]}: tsc --showConfig printed no JSON: "
        assert str(found).startswith(said)
    else:
        assert broken is None
        assert found == {name: value for name, (_, value) in documents.items()}


# What tsc resolves a project to: Node's, another's, a document of no shape the
# belt reads, or no JSON.
TYPES = st.lists(st.sampled_from(["jest", "bun"]), max_size=2)
SHAPELESS = prop_json.SCALAR | st.lists(prop_json.SCALAR, max_size=2)
RESOLVED = st.one_of(
    st.tuples(
        st.just("node"),
        TYPES.map(lambda types: {"compilerOptions": {"types": [*types, "node"]}}),
    ),
    st.tuples(
        st.just("other"),
        st.just({})
        | (TYPES | prop_json.SCALAR).map(
            lambda types: {"compilerOptions": {"types": types}}
        ),
    ),
    st.tuples(
        st.just("shapeless"),
        SHAPELESS | SHAPELESS.map(lambda options: {"compilerOptions": options}),
    ),
).map(lambda drawn: (drawn[0], json.dumps(drawn[1]).encode())) | st.tuples(
    st.just("unread"), st.sampled_from([b"", b"\xff", b"{"])
)
PROJECT = st.sampled_from(["tsconfig.json", "x/tsconfig.json", "x/y/tsconfig.json"])


@given(st.dictionaries(PROJECT, RESOLVED), st.sets(st.just("tests/smoke.mjs")))
@example(
    {"tsconfig.json": ("node", b'{"compilerOptions": {"types": ["node"]}}')}, set()
)
@example({"tsconfig.json": ("other", b"{}")}, {"tests/smoke.mjs"})
@example({"tsconfig.json": ("shapeless", b"[]")}, set())
def test_every_project_lists_its_files_where_one_is_node(
    projects: dict[str, tuple[str, bytes]], smokes: set[str]
) -> None:
    """Nothing is listed for a tree with no Node file, or for a refusal."""
    listed: list[str] = []

    def listing(cfg: str) -> bytes:
        listed.append(cfg)
        return f"{cfg}'s own".encode()

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(tsconfig, "resolve", lambda cfg: projects[cfg][1])
        patched.setattr(tsconfig, "listing", listing)
        found = outcome(lambda: bc.listings(list(projects), smokes))
    kinds = {name: kind for name, (kind, _) in projects.items()}
    # Every document is decoded first; the shapes are read up to a Node one.
    unread = [name for name, kind in kinds.items() if kind == "unread"]
    # A smoke file decides it, so no shape is read.
    shapes = {} if smokes else kinds
    decided = [name for name, kind in shapes.items() if kind in {"node", "shapeless"}]
    if isinstance(found, findings.RefusedError):
        assert isinstance(found, bc.UnreadableProjectError)
        [wrong, *_] = unread or decided
        assert kinds[wrong] != "node"
        assert found.detail[0].startswith(wrong)
        assert listed == []
        return
    assert unread == []
    assert not decided or kinds[decided[0]] == "node"
    assert listed == (list(projects) if decided or smokes else [])
    assert found == {name: f"{name}'s own".encode() for name in listed}


# The generated config is a fixed point, and the org's rules stay.
@given(CLAIMED, NURSERY)
def test_twice_is_once(claimed: set[str], nursery: dict[str, str]) -> None:
    """Generating over the output changes nothing; org untouched."""
    org: dict[str, object] = {
        "linter": {"rules": {"nursery": dict.fromkeys(nursery, "on")}}
    }
    before = copy.deepcopy(org)
    once, _ = bc.generate(org, claimed, DOMAINS, nursery)
    twice, _ = bc.generate(once, claimed, DOMAINS, nursery)
    assert org == before
    assert json.dumps(twice, sort_keys=True) == json.dumps(once, sort_keys=True)
    for rule, domain in nursery.items():
        off = domain in DOMAINS.identity and domain not in claimed
        assert table(once, "linter", "rules", "nursery")[rule] == (
            "off" if off else "on"
        )
    written = table(once, "linter", "domains")
    for domain in DOMAINS.identity:
        assert written[domain] == ("all" if domain in claimed else "none")
    for domain in DOMAINS.org:
        assert written[domain] == "all"


# A file is Node exactly when every project listing it is Node (#2490).
FILE = st.sampled_from(["a.ts", "x/b.ts", "x/y/c.ts", "q[1].ts"])
TSCONFIG = st.sampled_from(["tsconfig.json", "x/tsconfig.json", "x/y/tsconfig.json"])


def spelled(tsconfig: str, path: str) -> str:
    """Spell a root path as tsc does, relative to the tsconfig's directory.

    Returns:
        The entry `files` would hold: `../` first when the path leaves
        the directory, `./` first when it stays inside.

    """
    relative = posixpath.relpath(path, posixpath.dirname(tsconfig) or ".")
    return relative if relative.startswith("../") else f"./{relative}"


@given(
    st.dictionaries(TSCONFIG, st.tuples(st.booleans(), st.sets(FILE)), max_size=3),
    st.sets(FILE),
)
def test_off_exactly_where_every_lister_is_node(
    projects: dict[str, tuple[bool, set[str]]], smokes: set[str]
) -> None:
    """Each file's verdict follows from who names it, however it is spelled."""
    resolved: dict[str, object] = {
        name: {
            "compilerOptions": {"types": ["node"] if node else []},
            "files": [spelled(name, f) for f in files],
        }
        for name, (node, files) in projects.items()
    }
    found = bc.node_files(resolved, smokes)
    listers = {
        f: [node for node, files in projects.values() if f in files]
        for f in smokes.union(*(files for _, files in projects.values()))
    }
    assert found.files == sorted(f for f, nodes in listers.items() if all(nodes))
    assert found.projects == sum(node for node, _ in projects.values())
