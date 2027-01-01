"""Table tests for the generated biome config (#695).

Every branch of the declaration guard gets a row, both directions:
something a repository may say and the nearest thing it may not. The
generator's own arithmetic — claimed domains "all", unclaimed identity
domains "none", org domains always "all" — is asserted against the
DELIVERED table rather than a copy of it, so a row added to
`mise/biome-domains.tsv` is covered the moment it lands.

These tests are mutation-checked: each was run against a deliberately
broken helper and observed to fail. A test that passes both ways is not
a test, and the guards here are exactly the class #364 named — the least
exercised code in the org, where a check that admits what it should
refuse looks precisely like success.
"""

import json
import subprocess
import tempfile
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

import pytest

from belt import (
    biome_config,
    biome_domains,
    decoded,
    findings,
    gate_surface,
    launcher,
    tsconfig,
)
from belt.tree import MISE

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from tests.support import shared as support

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:biome"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


DOMAINS_FILE = MISE / "biome-domains.tsv"
NURSERY_FILE = MISE / "biome-nursery-domains.tsv"
ORG_FILE = MISE / "biome-org.json"
TSC_FLAGS_FILE = MISE / "tsc-flags.txt"


@pytest.fixture
def domains() -> biome_config.Domains:
    """Read the delivered domain table.

    Returns:
        Its identity and org domains.

    """
    return biome_config.read_domains(DOMAINS_FILE)


@pytest.fixture
def nursery() -> dict[str, str]:
    """Read the delivered nursery table.

    Returns:
        Each nursery rule to its domain.

    """
    return biome_config.read_nursery(NURSERY_FILE)


@pytest.fixture
def belt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Plant the belt's three biome files as the module's MISE.

    A row overwrites the one it is about.

    Returns:
        The planted directory.

    """
    planted = tmp_path / "mise"
    planted.mkdir()
    for source in (DOMAINS_FILE, NURSERY_FILE, ORG_FILE):
        (planted / source.name).write_bytes(source.read_bytes())
    monkeypatch.setattr(biome_config, "MISE", planted)
    return planted


CLAIMS: tuple[set[str], ...] = (set(), {"react"})
# The domains the org fixes, never a repository's to claim.
ORG_DOMAINS = ["biomePlugin", "github", "project", "test", "types"]


def org_config() -> dict[str, object]:
    """Read the delivered org config.

    Returns:
        biome-org.json, decoded.

    """
    return decoded.as_object(decoded.load_json(ORG_FILE.read_bytes()), ORG_FILE.name)


def table(document: object, *keys: str) -> dict[str, object]:
    """Walk nested objects key by key.

    Returns:
        The object at the end of `keys`.

    """
    node = decoded.as_object(document, "the document")
    for depth, key in enumerate(keys):
        node = decoded.as_object(node[key], ".".join(keys[: depth + 1]))
    return node


def table_or_empty(block: dict[str, object], key: str) -> dict[str, object]:
    """Read one member object, an absent one as empty.

    Returns:
        The member, or an empty object when `block` has no `key`.

    """
    return decoded.as_object(block[key], key) if key in block else {}


def declaration(body: object) -> str:
    """Render a repository declaration.

    Returns:
        The file's text.

    """
    return json.dumps(body)


# The delivered table parses into the split the belt relies on.
def test_identity_and_org_are_both_populated(domains: biome_config.Domains) -> None:
    """Neither half may be empty, or the mechanism is vacuous."""
    assert domains.identity
    assert domains.org


def test_org_domains_are_the_five_the_org_fixes(domains: biome_config.Domains) -> None:
    """biomePlugin, github, project, test and types are the org's, not identity."""
    assert sorted(domains.org) == ORG_DOMAINS


def test_every_identity_domain_names_at_least_one_trigger(
    domains: biome_config.Domains,
) -> None:
    """An identity domain with no trigger could never be checked for."""
    assert [d for d, triggers in domains.identity.items() if not triggers] == []


def test_react_carries_its_measured_trigger(domains: biome_config.Domains) -> None:
    """The fixture domain, spot-checked against `biome explain`."""
    assert domains.identity["react"] == ["react"]


def test_comments_and_blank_lines_are_not_rows(domains: biome_config.Domains) -> None:
    """The file is commented heavily; none of it may become a domain."""
    assert "#" not in "".join(domains.identity)


# What a repository may and may not put in its own biome.json.
def check(
    document: object, domains: biome_config.Domains, *, admissible: bool
) -> list[str]:
    """Judge one declaration.

    Returns:
        The refusals.

    """
    problems = biome_config.declaration(document, domains)[1]
    assert (not problems) == admissible, f"{document} -> {problems}"
    return problems


def test_admissible_declarations(domains: biome_config.Domains) -> None:
    """Everything a conforming repository is allowed to write."""
    documents: tuple[object, ...] = (
        {},
        {"linter": {}},
        {"linter": {"domains": {}}},
        {"linter": {"domains": {"react": "all"}}},
        {"linter": {"domains": {"react": "all", "next": "all"}}},
        # Over-claiming is legal on purpose: it turns rules ON.
        {"linter": {"domains": {"vue": "all"}}},
    )
    for document in documents:
        check(document, domains, admissible=True)


def test_a_repository_may_not_write_none(domains: biome_config.Domains) -> None:
    """The word "none" is the belt's — writing it here switches a domain off."""
    problems = check(
        {"linter": {"domains": {"react": "none"}}},
        domains,
        admissible=False,
    )
    assert "none" in problems[0]


def test_a_repository_may_not_lower_a_domain_it_claims(
    domains: biome_config.Domains,
) -> None:
    """A "recommended" value is below the org's level, so it is refused."""
    check(
        {"linter": {"domains": {"react": "recommended"}}},
        domains,
        admissible=False,
    )


@pytest.mark.parametrize(
    "written", ["true", "null", '"True"', '["all"]', "1", '"tous activés"']
)
def test_a_refused_value_is_quoted_as_the_file_holds_it(
    written: str, domains: biome_config.Domains
) -> None:
    """The refusal's words are found by a search of the file (#3872)."""
    claim = f'"react": {written}'
    document = decoded.load_json(f'{{"linter": {{"domains": {{{claim}}}}}}}'.encode())
    assert check(document, domains, admissible=False) == [
        (
            f'{claim} — the only value a repository may write is "all"; '
            'the belt writes every "none"'
        )
    ]


def test_org_domains_may_not_be_named_at_all(domains: biome_config.Domains) -> None:
    """Each org row of the delivered table is refused as the org's (#3850)."""
    claims = dict.fromkeys(domains.org, "all")
    problems = check({"linter": {"domains": claims}}, domains, admissible=False)
    assert problems == [
        f'"{domain}" is the org\'s to set — a repository claims a domain only '
        "for what it depends on"
        for domain in domains.org
    ]


def test_a_name_in_no_row_is_refused_as_unknown(domains: biome_config.Domains) -> None:
    """A typo is told the name is unknown, not about org strictness (#3850)."""
    problems = check(
        {"linter": {"domains": {"raect": "all"}}}, domains, admissible=False
    )
    assert problems == ['"raect" is no domain of the pinned biome\'s']


def test_rules_may_not_travel_with_the_declaration(
    domains: biome_config.Domains,
) -> None:
    """The whole point: no repo-side surface on which to lower a rule."""
    problems = check(
        {"linter": {"rules": {"correctness": {"noNodejsModules": "off"}}}},
        domains,
        admissible=False,
    )
    assert "linter.rules" in problems[0]


@pytest.mark.parametrize(
    "key", ["overrides", "formatter", "assist", "files", "extends"]
)
def test_other_biome_sections_are_refused(
    key: str, domains: biome_config.Domains
) -> None:
    """An overrides block is a per-path weakening surface; so is formatter."""
    check({key: {}}, domains, admissible=False)


def test_a_schema_url_is_refused(domains: biome_config.Domains) -> None:
    """A `$schema` names a biome version, and the belt's pin is the one.

    A copy in the repository is stale on the next bump, and biome
    reports the mismatch as a diagnostic, so it would redden the gate.
    """
    problems = check(
        {"$schema": "https://biomejs.dev/schemas/2.6.9/schema.json"},
        domains,
        admissible=False,
    )
    assert problems == ['"$schema" — a repository states its domains and nothing else']


def test_wrong_shapes_are_refused_rather_than_crashing(
    domains: biome_config.Domains,
) -> None:
    """A malformed file must produce a refusal, never a traceback."""
    shapes: tuple[object, ...] = (
        [],
        "react",
        {"linter": []},
        {"linter": {"domains": []}},
    )
    for document in shapes:
        check(document, domains, admissible=False)


# Silence is the other way to lower a rule, so silence is checked.
def test_a_declared_dependency_must_be_claimed(domains: biome_config.Domains) -> None:
    """The #695 case: a react repo that says nothing gets react turned off."""
    missing = biome_config.omissions(
        set(),
        domains.identity,
        {"react": ["apps/web/package.json"]},
    )
    assert len(missing) == 1
    assert "react" in missing[0]
    assert "apps/web/package.json" in missing[0]


def test_claiming_it_satisfies_the_check(domains: biome_config.Domains) -> None:
    """The remedy the message names actually works."""
    assert (
        biome_config.omissions(
            {"react"},
            domains.identity,
            {"react": ["apps/web/package.json"]},
        )
        == []
    )


def test_an_unrelated_dependency_demands_nothing(domains: biome_config.Domains) -> None:
    """Only trigger packages carry the obligation."""
    assert biome_config.omissions(set(), domains.identity, {"hono": ["p.json"]}) == []


@pytest.mark.parametrize("package", ["@builder.io/qwik", "@qwik.dev/core"])
def test_either_trigger_of_a_two_package_domain_counts(
    package: str, domains: biome_config.Domains
) -> None:
    """Qwik ships under two names; both oblige."""
    missing = biome_config.omissions(
        set(),
        domains.identity,
        {package: ["package.json"]},
    )
    assert len(missing) == 1
    assert "qwik" in missing[0]


class DeclaredPackagesTest:
    """Where a dependency may be declared, and what is not a manifest."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def manifest(self, body: object) -> Path:
        """Write one manifest into a temporary tree.

        Returns:
            Its path.

        """
        directory = Path(tempfile.mkdtemp(dir=self.tmp))
        path = directory / "package.json"
        path.write_text(json.dumps(body))
        return path


@pytest.fixture
def declared_packages_test(tmp_path: Path) -> DeclaredPackagesTest:
    """Give each row its own DeclaredPackagesTest.

    Returns:
        The row's DeclaredPackagesTest.

    """
    return DeclaredPackagesTest(tmp_path)


@pytest.mark.parametrize("section", biome_config.MANIFEST_SECTIONS)
def test_every_dependency_section_is_read(
    declared_packages_test: DeclaredPackagesTest, section: str
) -> None:
    """A framework declared as a peer dependency is still a framework."""
    path = declared_packages_test.manifest({section: {"react": "19"}})
    assert "react" in biome_config.declared_packages([path])


def test_a_non_dependency_section_is_not_read(
    declared_packages_test: DeclaredPackagesTest,
) -> None:
    """Scripts named after a framework declare nothing."""
    path = declared_packages_test.manifest({"scripts": {"react": "echo"}})
    assert "react" not in biome_config.declared_packages([path])


@pytest.mark.usefixtures("declared_packages_test")
def test_unreadable_and_malformed_manifests_are_skipped() -> None:
    """A broken manifest is another task's finding, not a crash here."""
    broken = Path(tempfile.mkdtemp()) / "package.json"
    broken.write_text("{not json")
    assert (
        biome_config.declared_packages([broken, Path("/nonexistent/package.json")])
        == {}
    )


class GenerateTest:
    """The arithmetic the repository is not allowed to do for itself."""

    def __init__(self, domains: biome_config.Domains, nursery: dict[str, str]) -> None:
        """Generate against the real org config and the real tables."""
        self.org = org_config()
        self.config, self.silenced = biome_config.generate(
            self.org,
            {"react"},
            domains,
            nursery,
        )
        self.written = table(self.config, "linter", "domains")


@pytest.fixture
def generate_test(
    domains: biome_config.Domains, nursery: dict[str, str]
) -> GenerateTest:
    """Give each row its own GenerateTest.

    Returns:
        The row's GenerateTest.

    """
    return GenerateTest(domains, nursery)


def test_every_domain_is_written_explicitly(
    generate_test: GenerateTest, domains: biome_config.Domains
) -> None:
    """Nothing is left to biome's auto-detection or to preset: all."""
    written = sorted(generate_test.written)
    every = sorted([*domains.identity, *domains.org])
    assert written == every


def test_the_claimed_domain_is_all(generate_test: GenerateTest) -> None:
    """What the repository said it is."""
    assert generate_test.written["react"] == "all"


def test_every_unclaimed_identity_domain_is_none(
    generate_test: GenerateTest, domains: biome_config.Domains
) -> None:
    """The measured half: only "none" changes anything under preset all."""
    for domain in domains.identity:
        if domain != "react":
            assert generate_test.written[domain] == "none"


@pytest.mark.parametrize("domain", ORG_DOMAINS)
def test_org_domains_are_all_whatever_the_repository_said(
    generate_test: GenerateTest, domain: str
) -> None:
    """An org domain never moves."""
    assert generate_test.written[domain] == "all"


def test_the_org_rules_survive_untouched(generate_test: GenerateTest) -> None:
    """The merge adds identity and silences nursery; nothing else moves."""
    generated = table(generate_test.config, "linter", "rules")
    original = table(generate_test.org, "linter", "rules")
    assert generated["preset"] == original["preset"]
    kept = {k: v for k, v in generated.items() if k != "nursery"}
    before = {k: v for k, v in original.items() if k != "nursery"}
    assert kept == before
    assert generate_test.config["assist"] == generate_test.org["assist"]


def test_the_org_config_is_not_mutated_in_place(generate_test: GenerateTest) -> None:
    """Two runs in one process must not accumulate."""
    assert "domains" not in table_or_empty(generate_test.org, "linter")


def test_a_repository_claiming_nothing_gets_every_identity_off(
    generate_test: GenerateTest,
    domains: biome_config.Domains,
    nursery: dict[str, str],
) -> None:
    """The canon's own case: no framework, no framework rules."""
    config, _silenced = biome_config.generate(
        generate_test.org, set(), domains, nursery
    )
    written = table(config, "linter", "domains")
    claimed = {d for d, v in written.items() if v == "all"}
    org = set(domains.org)
    assert claimed == org


# Rules the org delivers that another org control forbids (#759).
#
# This is a CROSS-FILE invariant and it lives here because nothing else
# reads both files. `lint:biome` reads biome-org.json, `lint:types`
# reads tsc-flags.txt, and each is green in isolation while the pair is
# unsatisfiable on a real tree — which is exactly how it survived.
def tsc_dials() -> set[str]:
    """Read the dial names the org forces on the compiler.

    Returns:
        Every flag named in tsc-flags.txt, without its leading dashes.

    """
    dials: set[str] = set()
    for raw in TSC_FLAGS_FILE.read_text().splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.startswith("--"):
            dials.add(line.split()[0].removeprefix("--"))
    return dials


def rule_setting(group: str, rule: str) -> object:
    """Read one rule's setting out of the delivered config.

    Returns:
        The setting, or None when the group does not name the rule.

    """
    rules = table(org_config(), "linter", "rules")
    return table_or_empty(rules, group).get(rule)


def test_useliteralkeys_is_off_while_the_tsc_dial_is_forced() -> None:
    """The #759 pair, pinned so it cannot silently re-open.

    `useLiteralKeys` wants `row.id`; `noPropertyAccessFromIndexSignature`
    makes that TS4111 on an index-signature type. Measured on
    monumental-archive at 590 sites. If the dial is ever dropped from
    tsc-flags.txt the rule may come back — but not before.
    """
    if "noPropertyAccessFromIndexSignature" not in tsc_dials():
        pytest.skip("the org no longer forces the dial that contradicts it")
    assert rule_setting("complexity", "useLiteralKeys") == "off"


def test_naming_that_rule_does_not_disable_its_whole_group() -> None:
    """Only the one rule is named; the preset still carries the rest."""
    rules = table(org_config(), "linter", "rules")
    assert rules["preset"] == "all"
    assert set(table(rules, "complexity")) == {"useLiteralKeys"}


def test_the_secret_scan_is_gitleaks_alone() -> None:
    """`lint:gitleaks` is the org's one secret scanner (#2456)."""
    assert rule_setting("security", "noSecrets") == "off"


@pytest.mark.parametrize(
    "rule",
    [
        "noNull",
        "useValidTestTitle",
        "noExcessiveStatementsPerFunction",
        "noMapSpread",
        "useEarlyContinue",
        "noMisleadingReturnType",
    ],
)
def test_a_nursery_rule_whose_only_fix_is_worse_code_is_off(rule: str) -> None:
    """Six nursery rules the org's one JS/TS tree cannot meet well.

    `noNull` denies the `null` that SQL and JSON carry;
    `useValidTestTitle` refuses the title `useDescribeFunctionTitle`
    demands; `noExcessiveStatementsPerFunction` counts highest a flat
    list of named steps; `noMapSpread`'s remedy mutates the input
    (#2562). `useEarlyContinue`'s remedy is the `continue` that the
    preset's `style/noContinue` reports (#2564).
    `noMisleadingReturnType` reports `string | null`, the annotation
    TypeScript itself infers (#2570).
    """
    assert rule_setting("nursery", rule) == "off"


def test_function_style_is_declaration() -> None:
    """One style, the one an overload can be written in (#2562).

    The default, "expression", has to exempt overloads; arrow functions
    stay refused, so there is no second style.
    """
    setting = decoded.as_object(
        rule_setting("nursery", "useConsistentFunctionStyle"),
        "useConsistentFunctionStyle",
    )
    assert setting["level"] == "on"
    options = decoded.as_object(setting["options"], "options")
    assert options == {"style": "declaration"}


# The closed list, measured across every JS/TS file in the org
# (monumental-archive is the whole population; the other repos have
# none). Repeated here as literals ON PURPOSE — this is the mutation
# check, and reading the list out of the file under test would make
# the assertion vacuous.
GLOBS: list[str] = ["**/*.test.ts", "**/test/**", "**/tests/**"]
SILENCED: set[tuple[str, str]] = {
    ("complexity", "noExcessiveLinesPerFunction"),
    ("performance", "noAwaitInLoops"),
    ("performance", "useTopLevelRegex"),
    ("style", "noMagicNumbers"),
}


class FileOverrideTest:
    """The one `overrides` entry the org delivers (#783, #804, #2117).

    In a test the literal — a number or a regex — IS the specification,
    so `style/noMagicNumbers` and `performance/useTopLevelRegex` are off
    for test files and nowhere else. A `describe` callback's span is the
    SUM of its tests, so `complexity/noExcessiveLinesPerFunction` is off
    there too (#804): the rule has no per-construct selector
    (`maxLines`, `skipBlankLines`, `skipIifes` only), so the override is
    per-file and a long helper in a test file is the accepted cost. A
    test's steps run in order on purpose, so `performance/noAwaitInLoops`
    is off there as well (#2117).
    Everything here is asserted against the literals biome understands
    rather than against a constant in this module: a test that compares
    a value to the thing that produced it passes whatever that thing
    says.
    """

    def __init__(self) -> None:
        """Read the delivered config, not a copy of it."""
        self.org = org_config()

    def entry(self) -> dict[str, object]:
        """Return the single override entry.

        Returns:
            The delivered override pattern.

        """
        overrides = decoded.as_array(self.org["overrides"], "overrides")
        assert len(overrides) == 1, "the delivered file carries one entry"
        return decoded.as_object(overrides[0], "overrides[0]")


@pytest.fixture
def file_override_test() -> FileOverrideTest:
    """Give each row its own FileOverrideTest.

    Returns:
        The row's FileOverrideTest.

    """
    return FileOverrideTest()


def test_the_glob_list_is_exactly_the_closed_list(
    file_override_test: FileOverrideTest,
) -> None:
    """Widening the list is an edit to this test as well as the config."""
    assert file_override_test.entry()["includes"] == GLOBS


@pytest.mark.parametrize("absent", ["spec", "__tests__", "tsx", ".js"])
def test_the_shapes_the_org_does_not_have_are_absent(
    file_override_test: FileOverrideTest, absent: str
) -> None:
    """`*.spec.*` and `__tests__/**` exist in no org repo, so are unnamed."""
    includes = decoded.as_array(file_override_test.entry()["includes"], "includes")
    joined = " ".join(decoded.as_str(glob, "a glob") for glob in includes)
    assert absent not in joined


def test_every_named_rule_is_off_against_the_literal(
    file_override_test: FileOverrideTest,
) -> None:
    """Asserted against "off" itself; a mutant value must not survive."""
    rules = table(file_override_test.entry(), "linter", "rules")
    for group, rule in sorted(SILENCED):
        assert table(rules, group)[rule] == "off"


def test_the_override_silences_those_four_rules_and_no_others(
    file_override_test: FileOverrideTest,
) -> None:
    """A fifth rule arriving here is a decision, not a drive-by."""
    rules = table(file_override_test.entry(), "linter", "rules")
    assert {(g, r) for g in rules for r in table(rules, g)} == SILENCED


def test_the_override_carries_nothing_but_those_rules(
    file_override_test: FileOverrideTest,
) -> None:
    """No `linter.enabled: false`, no formatter, no files — rules only."""
    assert set(file_override_test.entry()) == {"includes", "linter"}
    assert set(table(file_override_test.entry(), "linter")) == {"rules"}


def test_no_named_rule_is_switched_off_at_the_top_level(
    file_override_test: FileOverrideTest,
) -> None:
    """The other direction: a magic number in production still reds.

    All four are on by `preset: "all"` not naming them, so the proof
    that production is untouched is that none is "off" in the top-level
    rule block.
    """
    top = table(file_override_test.org, "linter", "rules")
    assert top["preset"] == "all"
    for group, rule in sorted(SILENCED):
        assert table_or_empty(top, group).get(rule, "on") == "on"


def test_the_other_two_structural_rules_stay_on_in_tests(
    file_override_test: FileOverrideTest,
) -> None:
    """#804 turns off the line-count rule only.

    A 1,400-line test file genuinely splits along concerns and a test
    body's branching is real, so `noExcessiveLinesPerFile` and
    `noExcessiveCognitiveComplexity` are judged in tests as anywhere.
    """
    complexity = table(file_override_test.entry(), "linter", "rules", "complexity")
    assert set(complexity) == {"noExcessiveLinesPerFunction"}


def test_nomisplacedassertion_is_not_in_the_override(
    file_override_test: FileOverrideTest,
) -> None:
    """#783's ruling: its 8 false positives are not a file-type question.

    Six are the assertion-helper pattern and two are the rule not
    knowing `test.prop` (biomejs/biome#11454). A test-glob override
    would remove the class it guards — an `expect` stranded outside
    `it`/`test`, which reports nothing and passes green.
    """
    rules = table(file_override_test.entry(), "linter", "rules")
    assert "noMisplacedAssertion" not in table_or_empty(rules, "suspicious")
    top = table(file_override_test.org, "linter", "rules")
    assert "noMisplacedAssertion" not in table_or_empty(top, "suspicious")


@pytest.mark.parametrize("claimed", CLAIMS)
def test_the_override_survives_generation_untouched(
    file_override_test: FileOverrideTest,
    claimed: set[str],
    domains: biome_config.Domains,
    nursery: dict[str, str],
) -> None:
    """A repository's identity moves domains and nursery, never this."""
    config, _silenced = biome_config.generate(
        file_override_test.org,
        claimed,
        domains,
        nursery,
    )
    assert config["overrides"] == file_override_test.org["overrides"]


@pytest.mark.usefixtures("file_override_test")
def test_a_repository_may_not_declare_an_override_of_its_own(
    domains: biome_config.Domains,
) -> None:
    """The widening a repo would reach for is refused by name (#695)."""
    problems = biome_config.declaration(
        {"overrides": [{"includes": ["src/**"], "linter": {"rules": {}}}]},
        domains,
    )[1]
    assert problems
    assert "overrides" in problems[0]


# Steps awaited one after another: the shape an integration test drives
# on purpose, and the shape `noAwaitInLoops` judges in production.
AWAIT_IN_LOOP = """\
export async function run(steps: readonly (() => Promise<void>)[]): Promise<void> {
  for (const step of steps) {
    await step();
  }
}
"""


# `noAwaitInLoops` under the real pinned biome, both directions (#2117).
#
# The same code is planted as `x.test.ts` and as `x.ts` and linted
# against the generated config, the one `lint:biome` runs. The test
# file is clean of the rule and the source file still reports it, so
# the override reaches tests and nothing else. Run with `biome lint`
# and never `--only`, which bypasses `overrides` entirely.
RULE = "lint/performance/noAwaitInLoops"


def reported(
    domains: biome_config.Domains, nursery: dict[str, str], *, env: support.Env
) -> list[str]:
    """Lint the two planted files and name each that reports the rule.

    Returns:
        The paths the rule fired on, sorted.

    """
    config, _silenced = biome_config.generate(
        org_config(),
        set(),
        domains,
        nursery,
    )
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        generated = root / "biome-org.generated.json"
        generated.write_text(json.dumps(config))
        for name in ("x.ts", "x.test.ts"):
            (root / name).write_text(AWAIT_IN_LOOP)
        done = subprocess.run(
            [
                "biome",
                "lint",
                "--config-path",
                str(generated),
                "--reporter=json",
                "x.ts",
                "x.test.ts",
            ],
            cwd=root,
            env=env(),
            capture_output=True,
        )
    report = decoded.as_object(decoded.load_json(done.stdout), "biome's report")
    diagnostics = decoded.as_array(report["diagnostics"], "diagnostics")
    fired: list[str] = []
    for raw in diagnostics:
        diagnostic = decoded.as_object(raw, "a diagnostic")
        if diagnostic["category"] != RULE:
            continue
        location = decoded.as_object(diagnostic["location"], "location")
        fired.append(decoded.as_str(location["path"], "location.path"))
    return sorted(fired)


def test_a_test_file_is_clean_and_the_same_source_still_reports(
    env: support.Env,
    domains: biome_config.Domains,
    nursery: dict[str, str],
) -> None:
    """The override silences `x.test.ts` only; `x.ts` keeps the finding."""
    assert reported(domains, nursery, env=env) == ["x.ts"]


CONDITIONAL_EXPECT_TEST_RULE = "noConditionalExpect"


class ConditionalExpectTest:
    """The one test-domain rule the org switches off by name (#788).

    Stable in `suspicious` since biome 2.6. Every finding it made on the
    first real tree was false, and on 2.6.9 it still reports a branch in
    which every path asserts, so no test is silent. Off until biome
    stops reporting that class.
    """

    def __init__(self) -> None:
        """Read the delivered config, not a copy of it."""
        self.org = org_config()
        self.suspicious = table(self.org, "linter", "rules", "suspicious")


@pytest.fixture
def conditional_expect_test() -> ConditionalExpectTest:
    """Give each row its own ConditionalExpectTest.

    Returns:
        The row's ConditionalExpectTest.

    """
    return ConditionalExpectTest()


def test_the_rule_is_off_against_the_literal(
    conditional_expect_test: ConditionalExpectTest,
) -> None:
    """Asserted against "off" itself, never against a constant."""
    assert conditional_expect_test.suspicious[CONDITIONAL_EXPECT_TEST_RULE] == "off"


def test_no_repository_identity_turns_it_back_on(
    conditional_expect_test: ConditionalExpectTest,
    domains: biome_config.Domains,
    nursery: dict[str, str],
) -> None:
    """The generator only ever writes "off"; assert it never writes "on"."""
    for claimed in (*CLAIMS, set(domains.identity)):
        config, _silenced = biome_config.generate(
            conditional_expect_test.org,
            claimed,
            domains,
            nursery,
        )
        rules = table(config, "linter", "rules", "suspicious")
        assert rules[CONDITIONAL_EXPECT_TEST_RULE] == "off"


def test_it_is_not_in_the_test_file_override(
    conditional_expect_test: ConditionalExpectTest,
) -> None:
    """Off org-wide, never by file: the class it reports is not file-shaped.

    The `test` domain is org-fixed and reaches every file in a project
    with a test runner, so a test-glob override would leave it on in
    the rest, where it read a local `assert` verb as a test assertion
    on 2.5.7.
    """
    for item in decoded.as_array(conditional_expect_test.org["overrides"], "overrides"):
        entry = decoded.as_object(item, "an override")
        rules = table_or_empty(table_or_empty(entry, "linter"), "rules")
        assert CONDITIONAL_EXPECT_TEST_RULE not in table_or_empty(rules, "suspicious")


# The delivered rule-to-domain table, and what the generator does with it.
def test_every_enforced_nursery_rule_is_mapped(nursery: dict[str, str]) -> None:
    """An unmapped rule escapes its domain — the whole #720 defect."""
    enforced = set(table(org_config(), "linter", "rules", "nursery"))
    assert enforced - set(nursery) == set()


def test_the_table_maps_nothing_the_org_does_not_enforce(
    nursery: dict[str, str],
) -> None:
    """A mapped rule nobody enables is a row that means nothing."""
    enforced = set(table(org_config(), "linter", "rules", "nursery"))
    assert set(nursery) - enforced == set()


def test_no_domain_is_stated_rather_than_left_blank(nursery: dict[str, str]) -> None:
    """`-` is a statement; an empty column is a field someone forgot."""
    assert biome_domains.NO_DOMAIN == "-"
    assert "" not in nursery.values()
    assert "-" in nursery.values()


def test_every_stated_domain_is_a_domain_the_org_knows(
    domains: biome_config.Domains, nursery: dict[str, str]
) -> None:
    """A row naming a domain outside the table could never be claimed."""
    known = {*domains.identity, *domains.org, biome_domains.NO_DOMAIN}
    assert {rule: d for rule, d in nursery.items() if d not in known} == {}


def test_a_reactnative_rule_is_mapped_to_reactnative(nursery: dict[str, str]) -> None:
    """The domain that proved the defect, spot-checked on its nursery rule.

    The rule that proved it, `noReactNativeRawText`, is stable since
    biome 2.6, where a domain at "none" stops it.
    """
    assert nursery["useReactNativeValidPlatformColors"] == "reactNative"


def test_comments_are_not_rows(nursery: dict[str, str]) -> None:
    """The file is commented heavily; none of it may become a rule."""
    assert "#" not in "".join(nursery)


# Which nursery rules a repository's identity switches off.
def build(
    claimed: set[str], domains: biome_config.Domains, table_: dict[str, str]
) -> tuple[dict[str, object], int]:
    """Silence one small nursery block.

    Returns:
        The resulting block and the count reported.

    """
    config: dict[str, object] = {
        "linter": {"rules": {"nursery": dict.fromkeys(table_, "on")}}
    }
    silenced = biome_config.silence_nursery(config, claimed, domains, table_)
    return table(config, "linter", "rules", "nursery"), silenced


def test_an_unclaimed_framework_rule_is_switched_off(
    domains: biome_config.Domains,
) -> None:
    """The #720 case, in miniature."""
    block, silenced = build(set(), domains, {"noReactNativeRawText": "reactNative"})
    assert block["noReactNativeRawText"] == "off"
    assert silenced == 1


def test_a_claimed_framework_rule_stays_on(domains: biome_config.Domains) -> None:
    """A React repo keeps react's nursery rules."""
    block, silenced = build({"react"}, domains, {"noJsxLeakedDollar": "react"})
    assert block["noJsxLeakedDollar"] == "on"
    assert silenced == 0


def test_a_rule_with_no_domain_stays_on_everywhere(
    domains: biome_config.Domains,
) -> None:
    """155 of the 358 are not statements about what a repo is."""
    block, silenced = build(set(), domains, {"useExplicitType": "-"})
    assert block["useExplicitType"] == "on"
    assert silenced == 0


@pytest.mark.parametrize("domain", ORG_DOMAINS)
def test_org_fixed_domains_are_never_silenced(
    domain: str, domains: biome_config.Domains
) -> None:
    """An org domain is the org's level, not identity."""
    block, silenced = build(set(), domains, {"aRule": domain})
    assert block["aRule"] == "on"
    assert silenced == 0


def test_a_rule_missing_from_the_table_stays_on(domains: biome_config.Domains) -> None:
    """Fail OPEN here: the gate's own guard is what catches an omission."""
    block, silenced = build(set(), domains, {})
    assert block == {}
    assert silenced == 0


def test_the_delivered_tables_silence_the_measured_counts(
    domains: biome_config.Domains, nursery: dict[str, str]
) -> None:
    """178 for a repo claiming nothing, 172 for one claiming react."""
    org = org_config()
    _config, none = biome_config.generate(org, set(), domains, nursery)
    _config, react = biome_config.generate(org, {"react"}, domains, nursery)
    assert none == 178
    assert react == 172
    # The difference is exactly react's own nursery rules, which is
    # what claiming a domain buys back.
    react_rules = sum(1 for d in nursery.values() if d == "react")
    assert none - react == react_rules


# End to end, through the generator `text` hands its inputs to.


def declared(body: object, manifests: dict[str, object]) -> tuple[Path, list[Path]]:
    """Lay out a temporary tree: a declaration and the manifests.

    Returns:
        The tree and its manifests' paths, for the generator's stdin.

    """
    tree = Path(tempfile.mkdtemp())
    if body is not None:
        (tree / "biome.json").write_text(declaration(body))
    paths: list[Path] = []
    for name, content in manifests.items():
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content))
        paths.append(path)
    return tree, paths


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("{", "Expecting property name enclosed in double quotes"),
        ("[]", "the document is not an object"),
        ('{"linter": []}', "linter is not an object"),
        ('{"linter": {"rules": {"nursery": 1}}}', "linter.rules.nursery is not"),
    ],
)
def test_an_org_config_it_cannot_read_is_refused_by_name(
    text: str, said: str, belt: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Not JSON, or a linter / rules / nursery not an object: named."""
    tree = Path(tempfile.mkdtemp())
    org = belt / "biome-org.json"
    org.write_text(text)
    lines = refusal(tree / "biome.json", capfd)
    assert lines[0].startswith(f"{TASK}: {org}: {said}"), lines[0]
    assert lines[1] == "  it is the belt's delivered config; restore it from the canon"


def test_a_conforming_react_repository_generates(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The MA shape: one claim, one matching dependency."""
    tree, manifests = declared(
        {"linter": {"domains": {"react": "all"}}},
        {"apps/web/package.json": {"dependencies": {"react": "19.2.8"}}},
    )
    text = biome_config.compose(tree / "biome.json", manifests, {}, set())
    assert "react" in capfd.readouterr().out
    generated = decoded.load_json(text.encode())
    written = table(generated, "linter", "domains")
    assert written["react"] == "all"
    assert written["qwik"] == "none"


def test_a_repository_with_no_declaration_and_no_framework_generates() -> None:
    """The canon itself must keep working with no biome.json at all."""
    tree, manifests = declared(None, {})
    text = biome_config.compose(tree / "biome.json", manifests, {}, set())
    written = table(decoded.load_json(text.encode()), "linter", "domains")
    assert written["react"] == "none"


# A Node import, the one line noNodejsModules judges (#2116).
NODE_IMPORT = (
    'import { readFileSync } from "node:fs";\n\nexport const read = readFileSync;\n'
)

# The override a Node project gets, as biome's config spells it.
NODE_OFF = {"rules": {"correctness": {"noNodejsModules": "off"}}}


def node_tsconfig(types: list[str], include: str = "src") -> str:
    """Render a tsconfig.json declaring `types` over `include`.

    Returns:
        The file's text.

    """
    return json.dumps({"compilerOptions": {"types": types}, "include": [include]})


def node_rule(entry: object) -> object:
    """Read the rule an override sets for noNodejsModules.

    Returns:
        The setting, or None when the entry does not name the rule.

    """
    rules = table(entry, "linter", "rules")
    return table_or_empty(rules, "correctness").get("noNodejsModules")


A_RESOLVED_DOCUMENT_THAT_IS_NOT_AN_OBJECT_IS_REFUSED_ROWS: tuple[
    tuple[object, str], ...
] = (
    ([], "apps/a/tsconfig.json is not an object"),
    ({"compilerOptions": []}, "apps/a/tsconfig.json compilerOptions is not"),
)


# noNodejsModules is off for the files only Node projects list (#2116, #2490).
def resolved(types: object, *files: str) -> dict[str, object]:
    """Build a resolved document as `tsc --showConfig` prints one.

    Returns:
        The document, with `types` under `compilerOptions` and `files`,
        relative to the tsconfig's directory, when any are given.

    """
    document: dict[str, object] = {"compilerOptions": {"strict": True, "types": types}}
    if files:
        document["files"] = list(files)
    return document


def includes(entries: list[dict[str, object]]) -> list[object]:
    """Read each override's `includes`.

    Returns:
        One list of patterns per entry.

    """
    return [decoded.as_object(e, "an entry")["includes"] for e in entries]


def overrides(projects: Mapping[str, object]) -> list[dict[str, object]]:
    """Write the override of a tree of these projects and no smoke file.

    Returns:
        The entries.

    """
    return biome_config.node_overrides(biome_config.node_files(projects, ()).files)


def test_only_the_node_project_gets_an_override() -> None:
    """apps/a declares node, apps/b does not: one entry, for apps/a's file."""
    entries = overrides({
        "apps/a/tsconfig.json": resolved(["node"], "./src/a.ts"),
        "apps/b/tsconfig.json": resolved(["vite/client", "geojson"], "./src/b.ts"),
    })
    assert entries == [{"includes": ["apps/a/src/a.ts"], "linter": NODE_OFF}]


def test_a_root_node_project_covers_only_the_files_it_lists() -> None:
    """The root's directory is the tree; its two files are the entry."""
    root = {
        "tsconfig.json": resolved(["node"], "./vitest.config.ts", "./eslint.config.mjs")
    }
    entries = overrides(root)
    assert includes(entries) == [["eslint.config.mjs", "vitest.config.ts"]]


def test_a_file_a_browser_project_also_lists_keeps_the_rule() -> None:
    """Off only where every project listing a file is Node."""
    entries = overrides({
        "tsconfig.json": resolved(["node"], "./vite.config.ts", "./web/src/x.ts"),
        "web/tsconfig.json": resolved(["vite/client"], "./src/x.ts"),
    })
    assert includes(entries) == [["vite.config.ts"]]


def test_a_file_outside_its_tsconfigs_directory_is_named_from_the_root() -> None:
    """`../shared/x.ts` under apps/a is apps/shared/x.ts."""
    entries = overrides({
        "apps/a/tsconfig.json": resolved(["node"], "../shared/x.ts"),
    })
    assert includes(entries) == [["apps/shared/x.ts"]]


def test_a_path_with_glob_characters_is_escaped() -> None:
    """Each of a glob's characters is written with a backslash before it."""
    entries = overrides({
        "app/tsconfig.json": resolved(
            ["node"], "./[id]/page.ts", "./a{b}.ts", "./q*?.ts", "./!n.ts", "./s\\t.ts"
        ),
    })
    assert includes(entries) == [
        [
            "app/\\!n.ts",
            "app/\\[id\\]/page.ts",
            "app/a\\{b\\}.ts",
            "app/q\\*\\?.ts",
            "app/s\\\\t.ts",
        ]
    ]


def test_node_projects_with_no_files_write_no_entry() -> None:
    """No `files`, or an empty one, names nothing: no entry is written."""
    entries = overrides({
        "a/tsconfig.json": {"compilerOptions": {"types": ["node"]}},
        "b/tsconfig.json": {"compilerOptions": {"types": ["node"]}, "files": []},
    })
    assert entries == []
    found = biome_config.node_files({"a/tsconfig.json": resolved(["node"])}, ())
    assert found == biome_config.NodeFiles(files=[], projects=1)


@pytest.mark.parametrize("files", ["./a.ts", [1], ["./a.ts", None], {"a": "b"}])
@pytest.mark.parametrize("types", [["node"], []])
def test_a_files_value_that_is_not_strings_is_refused(
    files: object, types: list[str]
) -> None:
    """The tsconfig is named, whichever project the shape is in."""
    document = {"compilerOptions": {"types": types}, "files": files}
    with pytest.raises(decoded.UndecodableError) as raised:
        biome_config.node_files({"apps/a/tsconfig.json": document}, ())
    expected = "apps/a/tsconfig.json files is not a list of strings"
    assert str(raised.value) == expected


def test_the_projects_are_counted_beside_the_files() -> None:
    """Every Node project counts, even one whose file a browser one lists."""
    found = biome_config.node_files(
        {
            "tsconfig.json": resolved(["node"], "./a.ts"),
            "b/tsconfig.json": resolved(["node"], "./x.ts"),
            "c/tsconfig.json": resolved([], "../b/x.ts"),
        },
        (),
    )
    assert found == biome_config.NodeFiles(files=["a.ts"], projects=2)


def test_every_browser_project_keeps_the_rule_on_its_files() -> None:
    """A browser project's file keeps the rule, whichever comes after it."""
    found = biome_config.node_files(
        {
            "a/tsconfig.json": resolved([], "./x.ts"),
            "tsconfig.json": resolved(["node"], "./a/x.ts"),
            "b/tsconfig.json": resolved([], "./y.ts"),
        },
        (),
    )
    assert found == biome_config.NodeFiles(files=[], projects=1)


def test_no_tsconfig_yields_no_override() -> None:
    """A repository with no TypeScript project keeps the rule everywhere."""
    assert overrides({}) == []


def test_a_document_with_no_types_yields_no_override() -> None:
    """Absent `types` is not Node, whatever the compiler would load."""
    documents: tuple[object, ...] = ({"compilerOptions": {"strict": True}}, {})
    for document in documents:
        project = {"apps/a/tsconfig.json": document}
        entries = overrides(project)
        assert entries == []


def test_a_types_entry_that_only_resembles_node_is_not_node() -> None:
    """The entry is "node" exactly; `@types/node`-ish names are not it."""
    shapes: tuple[object, ...] = (["node-fetch"], ["nodes"], [], "node")
    for types in shapes:
        project = {"a/tsconfig.json": resolved(types)}
        entries = overrides(project)
        assert entries == []


@pytest.mark.parametrize(
    ("document", "said"), A_RESOLVED_DOCUMENT_THAT_IS_NOT_AN_OBJECT_IS_REFUSED_ROWS
)
def test_a_resolved_document_that_is_not_an_object_is_refused(
    document: object, said: str
) -> None:
    """A shape the belt does not read is named, never read as "not Node"."""
    with pytest.raises(decoded.UndecodableError) as raised:
        overrides({"apps/a/tsconfig.json": document})
    assert str(raised.value).startswith(said), raised.value


def test_the_entries_follow_the_org_overrides_in_the_generated_config(
    domains: biome_config.Domains, nursery: dict[str, str]
) -> None:
    """Appended, so the org's test-file entry is kept and stays first."""
    org = org_config()
    config, _silenced = biome_config.generate(
        org,
        set(),
        domains,
        nursery,
        ["apps/a/a.ts"],
    )
    overrides = decoded.as_array(config["overrides"], "overrides")
    delivered = decoded.as_array(org["overrides"], "overrides")
    assert overrides[: len(delivered)] == delivered
    assert len(overrides) == len(delivered) + 1
    assert node_rule(overrides[-1]) == "off"


def test_the_rule_stays_on_at_the_top_level(
    domains: biome_config.Domains, nursery: dict[str, str]
) -> None:
    """Only the override switches it off; the preset still carries it."""
    config, _silenced = biome_config.generate(
        org_config(),
        set(),
        domains,
        nursery,
        ["a.ts"],
    )
    top = table(config, "linter", "rules")
    assert top["preset"] == "all"
    assert "noNodejsModules" not in table_or_empty(top, "correctness")


def test_a_repository_stating_the_rule_is_still_refused() -> None:
    """The repository writes nothing: its own override is refused as before."""
    stated = (
        {"linter": NODE_OFF},
        {"overrides": [{"includes": ["apps/a/**"], "linter": NODE_OFF}]},
    )
    for document in stated:
        tree = Path(tempfile.mkdtemp())
        text = declaration(document)
        (tree / "biome.json").write_text(text)
        shown = {"apps/a/tsconfig.json": json.dumps(resolved(["node"])).encode()}
        with pytest.raises(
            findings.RefusedError, match="says more than a repository may say"
        ) as refused:
            biome_config.compose(tree / "biome.json", [], shown, set())
        assert refused.value.status == 1


# The same `node:fs` import in four files, under real tsc and biome
# (#2116, #2490): a root config file the root Node project lists, a Node
# project's file, a browser project's, and one beside the Node project
# that it does not list.
#
# Both tools are the belt's own: `text` selects and resolves each
# tracked tsconfig with tsc and composes the config, and biome judges the
# files. Measured without `--only`, which turns a rule on whatever the
# config says.
def test_the_node_project_is_clean_and_the_other_is_a_finding(
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only files a Node project lists pass; the others are reported."""
    with tempfile.TemporaryDirectory() as tmp:
        # Resolved: biome anchors `includes` at the config's real
        # directory, and macOS's /var is a link to /private/var.
        tree = Path(tmp).resolve()
        for project, types in (("a", ["node"]), ("b", [])):
            (tree / "apps" / project / "src").mkdir(parents=True)
            (tree / "apps" / project / "tsconfig.json").write_text(node_tsconfig(types))
            (tree / "apps" / project / "src" / "probe.ts").write_text(NODE_IMPORT)
        (tree / "tsconfig.json").write_text(node_tsconfig(["node"], "vitest.config.ts"))
        for beside in ("vitest.config.ts", "apps/a/outside.ts"):
            (tree / beside).write_text(NODE_IMPORT)
        environ = env()
        track(tree)
        monkeypatch.chdir(tree)
        generated = tree / "biome-org.generated.json"
        generated.write_text(biome_config.text())
        said = "noNodejsModules off for 2 file(s), from 2 Node project(s) and 0 smoke"
        assert said in capfd.readouterr().out
        report = tree / "report.json"
        subprocess.run(
            [
                *("biome", "lint", "--config-path", str(generated)),
                *("--reporter=json", f"--reporter-file={report}"),
                *("vitest.config.ts", "apps/a/src/probe.ts"),
                *("apps/a/outside.ts", "apps/b/src/probe.ts"),
            ],
            cwd=tree,
            env=environ,
            capture_output=True,
            text=True,
        )
        document = decoded.load_json(report.read_bytes())
    found = [
        decoded.as_str(table(d, "location")["path"], "path")
        for d in decoded.as_array(table(document)["diagnostics"], "diagnostics")
        if table(d)["category"] == "lint/correctness/noNodejsModules"
    ]
    assert sorted(Path(f).as_posix() for f in found) == [
        "apps/a/outside.ts",
        "apps/b/src/probe.ts",
    ]


def test_the_text_reads_the_roots_declaration_or_the_one_it_is_given(
    planted: Callable[[dict[str, str]], None],
) -> None:
    """`biome.json` where the caller names none."""

    def claimed(text: str) -> list[str]:
        written = table(decoded.load_json(text.encode()), "linter", "domains")
        return [domain for domain in ("react", "vue") if written[domain] == "all"]

    planted({
        "biome.json": declaration({"linter": {"domains": {"react": "all"}}}),
        "other.json": declaration({"linter": {"domains": {"vue": "all"}}}),
    })
    assert claimed(biome_config.text()) == ["react"]
    assert claimed(biome_config.text(Path("other.json"))) == ["vue"]


# Which projects tsc is asked for the files of, under real tsc (#3674).
@pytest.fixture
def listed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Note each project whose file list tsc is asked for.

    Returns:
        The tsconfigs asked, in order, filled as the row runs.

    """
    asked: list[str] = []
    listing = tsconfig.listing

    def noted(cfg: str) -> bytes:
        asked.append(cfg)
        return listing(cfg)

    monkeypatch.setattr(tsconfig, "listing", noted)
    return asked


@pytest.fixture
def planted(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> Callable[[dict[str, str]], None]:
    """Stand each row in a tracked tree of its files.

    Returns:
        A function that plants and tracks `files`, and steps in.

    """

    def plant(files: dict[str, str]) -> None:
        for name, text in files.items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(text)
        track(tmp_path)
        monkeypatch.chdir(tmp_path)

    return plant


def test_no_node_project_asks_for_no_file_list(
    planted: Callable[[dict[str, str]], None],
    listed: list[str],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A project with no source is not refused, since its files are not asked."""
    planted({
        "a/tsconfig.json": node_tsconfig([]),
        "b/tsconfig.json": node_tsconfig(["vite/client"]),
    })
    biome_config.text()
    assert listed == []
    out, err = capfd.readouterr()
    assert err == ""
    assert "off for 0 file(s), from 0 Node project(s) and 0 smoke file(s)" in out


def test_a_file_two_kinds_of_project_list_keeps_the_rule(
    planted: Callable[[dict[str, str]], None], listed: list[str]
) -> None:
    """Every project is asked, so the browser one's file is known (#2490)."""
    planted({
        "tsconfig.json": json.dumps({
            "compilerOptions": {"types": ["node"]},
            "include": ["vite.config.ts", "web/src"],
        }),
        "vite.config.ts": NODE_IMPORT,
        "web/tsconfig.json": node_tsconfig([]),
        "web/src/x.ts": NODE_IMPORT,
    })
    text = biome_config.text()
    assert sorted(listed) == ["tsconfig.json", "web/tsconfig.json"]
    config = decoded.load_json(text.encode())
    overrides = decoded.as_array(table(config)["overrides"], "overrides")
    assert overrides[-1] == {"includes": ["vite.config.ts"], "linter": NODE_OFF}


# The smoke file a wasm-npm release starts with node (#3976).
SMOKE = "crates/wasm/tests/smoke.mjs"
WASM = {"classes": "rust-crate,wasm-npm", "crate-dir": "crates/wasm"}


def publish_stub(calls: Sequence[Mapping[str, str]]) -> str:
    """Render a publish stub of one job for each map of inputs.

    Returns:
        The workflow's text; YAML reads JSON.

    """
    uses = "monumental-archive/.github/.github/workflows/publish.yml@0"
    jobs = {f"job-{at}": {"uses": uses, "with": c} for at, c in enumerate(calls)}
    return json.dumps({"on": "push", "jobs": jobs})


def node_entries() -> list[object]:
    """Compose the tree's config and read what follows the org's overrides.

    Returns:
        The entries the generator appended.

    """
    config = table(decoded.load_json(biome_config.text().encode()))
    delivered = decoded.as_array(org_config()["overrides"], "overrides")
    return decoded.as_array(config["overrides"], "overrides")[len(delivered) :]


@pytest.mark.parametrize(
    ("calls", "smokes", "named"),
    [
        pytest.param([WASM], [SMOKE], [SMOKE], id="a wasm-npm job's crate"),
        pytest.param(
            [{"classes": "wasm-npm"}],
            ["tests/smoke.mjs"],
            ["tests/smoke.mjs"],
            id="the root's crate, which crate-dir defaults to",
        ),
        pytest.param(
            [WASM, {**WASM, "crate-dir": "crates/[b]/"}],
            [SMOKE, "crates/[b]/tests/smoke.mjs"],
            ["crates/\\[b\\]/tests/smoke.mjs", SMOKE],
            id="each job's crate, its path literal",
        ),
    ],
)
def test_a_smoke_file_is_a_node_file(
    calls: list[dict[str, str]],
    smokes: list[str],
    named: list[str],
    planted: Callable[[dict[str, str]], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The release starts it with node, so one override names it."""
    planted({
        gate_surface.STUB: publish_stub(calls),
        **dict.fromkeys(smokes, NODE_IMPORT),
    })
    assert node_entries() == [{"includes": named, "linter": NODE_OFF}]
    said = f"from 0 Node project(s) and {len(named)} smoke file(s)\n"
    assert capfd.readouterr().out.endswith(said)


@pytest.mark.parametrize(
    ("call", "beside"),
    [
        pytest.param(WASM, "crates/wasm/tests/other.mjs", id="it is not tracked"),
        pytest.param({**WASM, "classes": "rust-crate"}, SMOKE, id="no wasm-npm job"),
        pytest.param({**WASM, "crate-dir": ""}, "tests/smoke.mjs", id="no directory"),
    ],
)
def test_a_file_no_release_starts_keeps_the_rule(
    call: dict[str, str], beside: str, planted: Callable[[dict[str, str]], None]
) -> None:
    """No entry is written."""
    planted({gate_surface.STUB: publish_stub([call]), beside: NODE_IMPORT})
    assert node_entries() == []


def test_a_smoke_file_with_no_publish_stub_keeps_the_rule(
    planted: Callable[[dict[str, str]], None],
) -> None:
    """Nothing is published, so nothing starts it."""
    planted({SMOKE: NODE_IMPORT})
    assert node_entries() == []


def test_a_smoke_file_a_browser_project_lists_keeps_the_rule(
    planted: Callable[[dict[str, str]], None], listed: list[str]
) -> None:
    """The project is asked for its files though none is Node (#3976)."""
    browser = {"compilerOptions": {"types": [], "allowJs": True}, "include": ["tests"]}
    planted({
        gate_surface.STUB: publish_stub([WASM]),
        SMOKE: NODE_IMPORT,
        "crates/wasm/tsconfig.json": json.dumps(browser),
    })
    assert node_entries() == []
    assert listed == ["crates/wasm/tsconfig.json"]


def test_a_project_with_no_source_beside_a_node_one_is_refused(
    planted: Callable[[dict[str, str]], None],
) -> None:
    """In tsc's words, and no config is composed."""
    planted({
        "a/tsconfig.json": node_tsconfig(["node"]),
        "a/src/a.ts": NODE_IMPORT,
        "b/tsconfig.json": node_tsconfig([]),
    })
    with pytest.raises(
        findings.RefusedError, match=r"^b/tsconfig\.json does not resolve$"
    ) as refused:
        biome_config.text()
    assert refused.value.detail[0].startswith("error TS18003:"), refused.value.detail


@pytest.mark.parametrize(
    ("document", "said"),
    [
        pytest.param(b"[]", "a/tsconfig.json is not an object", id="the document"),
        pytest.param(
            b'{"compilerOptions": []}',
            "a/tsconfig.json compilerOptions is not an object",
            id="its options",
        ),
    ],
)
def test_a_resolved_document_the_belt_cannot_read_is_refused(
    document: bytes,
    said: str,
    planted: Callable[[dict[str, str]], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The first asking names the tsconfig as the second does."""
    planted({"a/tsconfig.json": node_tsconfig([])})
    monkeypatch.setattr(tsconfig, "resolve", lambda _cfg: document)
    with pytest.raises(findings.RefusedError) as refused:
        biome_config.text()
    assert str(refused.value) == (
        "a resolved tsconfig.json is not the shape the belt reads"
    )
    assert refused.value.detail == (
        said,
        "it is tsc --showConfig's own output; re-run the task",
    )


# Each refusal, word for word, and each step past the first (#1872).
def test_an_identity_row_reads_every_trigger(tmp_path: Path) -> None:
    """Comma-separated triggers split apart; an org row is the org's."""
    path = tmp_path / "domains.tsv"
    path.write_text("vue\tidentity\tuseVue\tvue,nuxt\ntypes\torg\tuseT\n")
    expected = biome_config.Domains(identity={"vue": ["vue", "nuxt"]}, org=["types"])
    assert biome_config.read_domains(path) == expected


def test_a_malformed_nursery_row_is_refused_by_name(
    tmp_path: Path, belt: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A nursery row of one column: status 1, its file, line and text (#2448)."""
    nursery = belt / "biome-nursery-domains.tsv"
    nursery.write_text("# rule, domain\nnoA\treact\nnoB\n")
    said = f"{TASK}: {nursery}:3: a nursery row has two columns: noB"
    assert refusal(tmp_path / "biome.json", capfd) == [said]


@pytest.mark.parametrize(
    ("document", "said"),
    [
        pytest.param([], ["the file must be a JSON object"], id="not an object"),
        pytest.param({"linter": []}, ['"linter" must be an object'], id="linter"),
        pytest.param(
            {"linter": {"domains": []}},
            ['"linter.domains" must be an object'],
            id="domains",
        ),
        pytest.param(
            {"linter": {"domains": {"types": "all"}}},
            [
                (
                    '"types" is the org\'s to set — a repository claims a domain '
                    "only for what it depends on"
                )
            ],
            id="org domain",
        ),
        pytest.param(
            {"linter": {"domains": {"angular": "all"}}},
            ['"angular" is no domain of the pinned biome\'s'],
            id="unknown domain",
        ),
    ],
)
def test_each_refusal_is_worded_as_written(
    document: object, said: list[str], domains: biome_config.Domains
) -> None:
    """The line a repository reads is the line the guard wrote."""
    assert biome_config.declaration(document, domains)[1] == said


def test_a_manifest_after_an_unreadable_one_is_still_read(
    declared_packages_test: DeclaredPackagesTest,
) -> None:
    """A missing and a non-object manifest are skipped; the next one counts."""
    missing = Path("/nonexistent/package.json")
    listed = declared_packages_test.manifest([])
    read = declared_packages_test.manifest({"dependencies": {"react": "19"}})
    found = biome_config.declared_packages([missing, listed, read])
    assert found == {"react": [str(read)]}


def test_a_claimed_domain_does_not_end_the_search() -> None:
    """The first domain is claimed; the second, unclaimed, is still named."""
    missing = biome_config.omissions(
        {"vue"},
        {"vue": ["vue"], "solid": ["solid-js"]},
        {"vue": ["a/package.json"], "solid-js": ["b/package.json"]},
    )
    assert missing == ['"solid" — b/package.json declares solid-js']


@pytest.mark.parametrize(
    "config",
    [
        pytest.param({}, id="no linter"),
        pytest.param({"linter": {}}, id="no rules"),
        pytest.param({"linter": {"rules": {}}}, id="no nursery"),
    ],
)
def test_a_config_without_a_nursery_block_silences_nothing(
    config: dict[str, object],
    domains: biome_config.Domains,
) -> None:
    """Absent at any depth is empty, not a refusal."""
    assert biome_config.silence_nursery(config, set(), domains, {}) == 0


def test_an_enforced_rule_the_table_does_not_map_stays_on(
    domains: biome_config.Domains,
) -> None:
    """A rule in the block but not in the table has no domain to silence."""
    config: dict[str, object] = {"linter": {"rules": {"nursery": {"aRule": "on"}}}}
    silenced = biome_config.silence_nursery(config, set(), domains, {})
    assert silenced == 0
    assert table(config, "linter", "rules", "nursery") == {"aRule": "on"}


def test_a_node_project_after_another_still_gets_its_override() -> None:
    """apps/a is not Node and comes first; apps/b's file is still named."""
    entries = overrides({
        "apps/a/tsconfig.json": resolved([], "./a.ts"),
        "apps/b/tsconfig.json": resolved(["node"], "./b.ts"),
    })
    assert entries == [{"includes": ["apps/b/b.ts"], "linter": NODE_OFF}]


def test_an_org_config_with_no_linter_or_overrides_generates() -> None:
    """Absent sections are empty: the domains and the Node entry are written."""
    domains = biome_config.Domains(identity={"vue": ["vue"]}, org=["project"])
    config, silenced = biome_config.generate({}, set(), domains, {}, ["a.ts"])
    assert config == {
        "linter": {"domains": {"vue": "none", "project": "all"}},
        "overrides": [{"includes": ["a.ts"], "linter": NODE_OFF}],
    }
    assert silenced == 0


def test_org_overrides_that_are_not_a_list_are_refused_by_name(
    domains: biome_config.Domains,
) -> None:
    """The org's overrides are named when a Node entry has to join them."""
    with pytest.raises(decoded.UndecodableError) as raised:
        biome_config.generate(
            {"overrides": {}},
            set(),
            domains,
            {},
            ["a.ts"],
        )
    assert str(raised.value) == "overrides is not a list"


def refusal(
    declared: Path,
    capfd: pytest.CaptureFixture[str],
    manifests: Sequence[Path] = (),
    shown: Mapping[str, bytes] = MappingProxyType({}),
) -> list[str]:
    """Run the generator as a command, expecting a refusal.

    Returns:
        The lines it printed to stderr.

    """

    def command() -> None:
        biome_config.compose(declared, list(manifests), shown, set())

    status = launcher.ended(command)
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    return err.splitlines()


def test_a_declaration_that_is_not_json_names_the_fault_and_the_remedy(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The decoder's own words, then what the file is for."""
    declared = tmp_path / "biome.json"
    declared.write_text("{")
    assert refusal(declared, capfd) == [
        (
            f"{TASK}: {declared}: Expecting property name enclosed in"
            " double quotes: line 1 column 2 (char 1)"
        ),
        "  it declares only this repository's biome domains",
    ]


def test_a_declaration_saying_too_much_names_the_remedy(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every refusal, then the one thing the file may carry."""
    declared = tmp_path / "biome.json"
    declared.write_text('{"files": {}}')
    assert refusal(declared, capfd) == [
        f"{TASK}: {declared} says more than a repository may say",
        '  "files" — a repository states its domains and nothing else',
        "  the org's rules are delivered; this file carries linter.domains only",
    ]


def test_an_unclaimed_domain_names_the_remedy(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The evidence, then how to claim it and why silence is refused."""
    manifest = tmp_path / "package.json"
    manifest.write_text('{"dependencies": {"react": "19"}}')
    declared = tmp_path / "biome.json"
    assert refusal(declared, capfd, [manifest]) == [
        (
            f"{TASK}: a domain this repository HAS is not declared, so the belt"
            " would turn its rules off"
        ),
        f'  "react" — {manifest} declares react',
        (
            f'  add it to {declared} as "<domain>": "all" — silence here'
            " lowers an org rule"
        ),
    ]


def test_an_unreadable_resolved_tsconfig_names_the_remedy(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The tsconfig and the fault, then where the document came from."""
    shown = {"apps/a/tsconfig.json": b"{"}
    assert refusal(tmp_path / "biome.json", capfd, shown=shown) == [
        f"{TASK}: a resolved tsconfig.json is not the shape the belt reads",
        (
            "  apps/a/tsconfig.json: tsc --showConfig printed no JSON: Expecting"
            " property name enclosed in double quotes: line 1 column 2 (char 1)"
        ),
        "  it is tsc --showConfig's own output; re-run the task",
    ]


def test_the_config_is_composed_indented_and_the_claims_listed(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two-space JSON ending in a newline; the claimed domains, sorted."""
    body = {"linter": {"domains": {"vue": "all", "react": "all"}}}
    declared = tmp_path / "biome.json"
    declared.write_text(declaration(body))
    text = biome_config.compose(declared, [], {}, set())
    out, err = capfd.readouterr()
    assert err == ""
    assert "domains claimed: react, vue;" in out
    assert text.startswith('{\n  "')
    assert text.endswith("\n}\n")


def test_the_closing_line_counts_node_files_and_projects(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The Node files, then how many projects and smoke files name them."""
    shown = {
        "tsconfig.json": json.dumps(resolved(["node"], "./a.ts", "./b.ts")).encode(),
        "web/tsconfig.json": json.dumps(resolved([], "./x.ts")).encode(),
    }
    biome_config.compose(tmp_path / "biome.json", [], shown, {"js/smoke.mjs"})
    out, err = capfd.readouterr()
    assert err == ""
    assert out == (
        "biome-config: domains claimed: none; 178 nursery"
        " rule(s) off; noNodejsModules off for 3 file(s), from 1 Node project(s)"
        " and 1 smoke file(s)\n"
    )


def test_the_summary_is_flushed_as_it_is_printed(
    tmp_path: Path, flushed: Callable[[], support.Flushed]
) -> None:
    """The one line a generation prints is out before the task goes on."""
    out = flushed()
    biome_config.compose(tmp_path / "biome.json", [], {}, set())
    assert out.at[-1] == out.getvalue()
    assert out.getvalue().startswith("biome-config: domains claimed: none;")
