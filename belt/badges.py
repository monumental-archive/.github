"""fix:badges and lint:badges: the README badge block (#316, #2191).

    belt badges fix|lint

`fix` renders the block from the repository's own tree facts and splices
it into README.md between `<!-- badges:begin -->` and
`<!-- badges:end -->`; `lint` derives the same block in this process
and compares it with the committed one, then reds a shield written by
hand outside the markers. One derivation, two halves, and neither runs
the other: a nested `mise run` inside a task raced the parallel lint
fan-out and failed to resolve its own lockfile (#82, #394).

Every shield is a fact about the tree. What each is, and the
`.badge-states` lines that hold the human steps, is written at
fix:badges in mise/config.toml. The facts are read where they are
stated once: the licence from belt/project_licence.py (#1589), the
concept DOI as belt/citation.py reads it, the workflows from
belt/selections.py (#2007), each one's triggers, calls and inputs through
belt/workflow_yaml.py (#3457), what a publish stub hands publish.yml
through belt/publish_stub.py (#3432), the org's shield endpoints from
belt/identity.py (#579), the continuous publisher's stub from
`slsa/policy.json` (#1303). The policy and the identity are
read in the tree the package sits in, belt/tree.py's ROOT, never from
the environment (#2638). A file counts when git tracks it (#2013).

Each refusal names its cause, never a mute exit 1 (#905): `lint`'s is
a finding, and `fix` says it and exits 0, on the fixer contract (#2496)
— both halves skip the same states, and what `fix` cannot render
`lint` reds. README.md's markers have one reader, `marked`: anything
but one begin line and, on a later line, one end line is its refusal
(#3068), so no half guesses where the block is. A derivation's
refusal is belt/project_licence.py's UnderivedError,
the licence reader's own included, raised once (#2500): every refusal
that leaves the others readable is collected, one says itself and
several are one refusal naming each. A REUSE.toml that does not parse,
an annotation that does not decode, or a workflow yq cannot parse is a
file the reader cannot read: the reader's refusal, and either half is
red. Exit 0 on a skip, a
render, a refusal `fix` said, or no drift; 1 with a finding; 2 on a
usage error.
"""

from __future__ import annotations

import argparse
import dataclasses
import difflib
import re
import sys
from pathlib import Path
from urllib.parse import urlencode

from belt import (
    citation,
    decoded,
    findings,
    identity,
    project_licence,
    selections,
    stele_findings,
    workflow_yaml,
)
from belt import tracked as git_tracked
from belt.project_licence import UnderivedError
from belt.publish_stub import inner, publish_calls
from belt.skipped import skipped
from belt.tree import ROOT

FIX = "fix:badges"
LINT = "lint:badges"
BEGIN = "<!-- badges:begin -->"
END = "<!-- badges:end -->"
README = "README.md"
REUSE = "REUSE.toml"
STATES = ".badge-states"
GITHUB = "https://github.com/"
PUBLISH_STUBS = (".github/workflows/publish.yml", ".github/workflows/self-publish.yml")
FULL_DOT = "%E2%97%8F"
EMPTY_DOT = "%E2%97%8B"

# The end of a reference to level.yml, any `@ref` aside: a consumer pins
# by SHA, the canon calls itself locally with no ref at all.
LEVEL = "workflows/level.yml"
# A shield by its host or path: what lint:badges finds outside the block.
STRAY = re.compile(
    r"!\[[^\]]*\]\(https?://[^)]*(img\.shields\.io|badge\.svg|/badge[)/?]|/badge$"
    r"|scorecard\.dev|codecov\.io|bestpractices\.dev|api\.reuse\.software)"
)
# shields.io's static-badge escaping: a literal hyphen or underscore is
# doubled, and what a URL or a markdown link would trip on is
# percent-encoded, `%` first so no encoding is encoded again.
ESCAPES = (
    ("%", "%25"),
    ("-", "--"),
    ("_", "__"),
    (" ", "%20"),
    ("/", "%2F"),
    ("<", "%3C"),
    (">", "%3E"),
    ("(", "%28"),
    (")", "%29"),
)


def has(path: str) -> bool:
    """Say whether git tracks `path` in the working directory's tree.

    Returns:
        Whether it is tracked, on disk or not.

    """
    return git_tracked.has(path, root=Path.cwd())


def read(path: str) -> str:
    """Read a tracked file, which a working tree may have deleted.

    Returns:
        Its text, or "" when it is not on disk.

    """
    try:
        return decoded.text_file(Path(path))
    except FileNotFoundError:
        return ""


@dataclasses.dataclass(frozen=True)
class Call:
    """One job that calls a reusable workflow, and what it hands it."""

    reference: str
    inputs: dict[str, object]
    secrets: dict[str, object]


def text(inputs: dict[str, object], name: str) -> str:
    """Read an input of a call as the text the callee receives.

    Returns:
        It, or "" where the call gives the input no value.

    """
    value = inputs.get(name)
    return "" if value is None else str(value)


def calls(path: str) -> list[Call]:
    """Read the calls a tracked workflow's jobs make.

    Returns:
        One per calling job, in file order; none for a workflow the
        working tree deleted.

    """
    if not Path(path).exists():
        return []
    return [
        Call(used.reference, inner(used.holder, "with"), inner(used.holder, "secrets"))
        for used in workflow_yaml.uses(path)
        if "/steps/" not in used.path
    ]


def reusable(path: str) -> bool:
    """Say whether a tracked workflow is called by others (workflow_call).

    Returns:
        Whether its `on` names it; no for one the working tree deleted.

    """
    return Path(path).exists() and "workflow_call" in workflow_yaml.events(
        workflow_yaml.document(path)
    )


def shield_esc(text: str) -> str:
    """Escape a label or message for a shields.io static badge.

    Returns:
        The escaped text.

    """
    for raw, escaped in ESCAPES:
        text = text.replace(raw, escaped)
    return text


@dataclasses.dataclass(frozen=True)
class States:
    """What the tracked `.badge-states` states: each line's key and the rest."""

    lines: tuple[tuple[str, str], ...]

    @classmethod
    def load(cls, refused: list[UnderivedError]) -> States:
        """Read the file, when git tracks it.

        A blank line or a comment states nothing. A key with nothing
        after it is refused into `refused`, and the next line is read.

        Returns:
            Its lines; none when it is untracked.

        """
        text = read(STATES) if has(STATES) else ""
        lines: list[tuple[str, str]] = []
        for line in text.splitlines():
            words = line.split(None, 1)
            if not words or words[0].startswith("#"):
                continue
            key, *rest = words
            if rest:
                lines.append((key, rest[0]))
            else:
                refused.append(
                    UnderivedError(
                        f"{STATES}: the '{key}' line names nothing — give it its"
                        " value or remove it"
                    )
                )
        return cls(tuple(lines))

    def rest(self, key: str) -> list[str]:
        """Read what follows a key on each of its lines.

        Returns:
            The rest of each line, never empty.

        """
        return [rest for stated, rest in self.lines if stated == key]

    def all(self, key: str) -> list[str]:
        """Read every value a key is given.

        Returns:
            The word after the key on each of its lines.

        """
        return [rest.split()[0] for rest in self.rest(key)]

    def get(self, key: str) -> str:
        """Read the first value a key is given.

        Returns:
            It, or "" when no line names the key.

        """
        values = self.all(key)
        return values[0] if values else ""


@dataclasses.dataclass(frozen=True)
class Tree:
    """What the render reads about the repository, read once.

    `workflows` is the calls each tracked workflow makes, by its path, in
    git's order: a path that is not a key is not the repository's (#2013).
    `published` is the inputs of each call of publish.yml the publish
    stubs make, the canon's own beside a consumer's.
    """

    org_path: str
    states: States
    workflows: dict[str, list[Call]]
    published: list[dict[str, object]]

    @property
    def repo(self) -> str:
        """The repository's name, the download location's last segment."""
        return self.org_path.rpartition("/")[2]

    def calls(self) -> list[Call]:
        """Read every call the repository's workflows make.

        Returns:
            The calls, in the workflows' order.

        """
        return [call for made in self.workflows.values() for call in made]

    def publishes(self, name: str) -> bool:
        """Say whether a publish call's `classes` names an artifact class.

        Returns:
            Whether one does.

        """
        return any(name in text(inputs, "classes") for inputs in self.published)

    def bestpractices(self) -> str:
        """Read the Best Practices entry's id.

        Returns:
            It, or "" while the human step is pending.

        """
        entry = self.states.get("bestpractices")
        return "" if entry == "pending" else entry


def org_path(config: dict[str, object]) -> str:
    """Read the repository's `owner/name` from REUSE.toml.

    Returns:
        SPDX-PackageDownloadLocation without its GitHub prefix.

    Raises:
        UnderivedError: REUSE.toml states no download location.

    """
    url = citation.supplied(config, "SPDX-PackageDownloadLocation")
    if not url:
        raise UnderivedError("REUSE.toml carries no SPDX-PackageDownloadLocation")
    return url.removeprefix(GITHUB)


def gate(tree: Tree) -> list[str]:
    """Render the gate's status shield.

    A reusable workflow (workflow_call) has no runs of its own to badge:
    the canon's ci.yml is the gate every other repository badges, and
    its own status lives on gate.yml.

    Returns:
        The shield, or none when no gate workflow runs here.

    """
    for wf in ("ci.yml", "gate.yml"):
        path = f".github/workflows/{wf}"
        if path in tree.workflows and not reusable(path):
            actions = f"https://github.com/{tree.org_path}/actions/workflows/{wf}"
            return [f"[![ci]({actions}/badge.svg)]({actions})"]
    return []


def scorecard(tree: Tree) -> list[str]:
    """Render the Scorecard shield, where the Scorecard workflow runs.

    Returns:
        The shield, or none.

    """
    if ".github/workflows/scorecard.yml" not in tree.workflows:
        return []
    return [
        (
            "[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/"
            f"{tree.org_path}/badge)](https://scorecard.dev/viewer/?uri=github.com/"
            f"{tree.org_path})"
        )
    ]


def levels(tree: Tree) -> list[str]:
    """Render one SLSA shield per track the level stub declares (#540).

    Each is a shields.io endpoint reading the judgment `stele level`
    published on this repository's own `levels` branch (#554). Which
    tracks is the stub's to say, and nothing else's: the stub is the
    tracked workflow that calls the canon's level.yml, found by its
    `uses:`, never by its file name (the canon's own stub is
    self-level.yml, and level.yml is its callee). No stub is no SLSA
    shield; a declared track renders whatever it scores.

    Returns:
        The shields, in the stub's order.

    """
    for call in tree.calls():
        if call.reference.partition("@")[0].endswith(LEVEL):
            return [level(tree, track) for track in text(call.inputs, "tracks").split()]
    return []


def level(tree: Tree, track: str) -> str:
    """Render one track's shield from the judgment on the `levels` branch.

    Returns:
        The shield, linked to the track's report.

    """
    judged = (
        f"https://raw.githubusercontent.com/{tree.org_path}/levels/{tree.repo}/{track}"
    )
    endpoint = urlencode({"url": f"{judged}.shield.json"})
    return (
        f"[![SLSA {track}](https://img.shields.io/endpoint?{endpoint})]"
        f"({judged}.report.json)"
    )


def bestpractices(tree: Tree) -> list[str]:
    """Render the Best Practices and Baseline shields, or their human step.

    The Baseline series is a sibling of /badge on the same entry, and
    its image reports the highest level attained.

    Returns:
        The two shields, or the pending comment.

    """
    bp = tree.bestpractices()
    if not bp:
        return [
            (
                "<!-- pending (human step): OpenSSF Best Practices — answer the form"
                " from docs/best-practices.md, then set 'bestpractices <BP_ID>' in"
                " .badge-states and re-run fix:badges -->"
            )
        ]
    entry = f"https://www.bestpractices.dev/projects/{bp}"
    return [
        f"[![OpenSSF Best Practices]({entry}/badge)]({entry})",
        f"[![OpenSSF Baseline]({entry}/baseline)]({entry})",
    ]


def reuse_shield(tree: Tree) -> list[str]:
    """Render the REUSE shield, or its human step.

    Returns:
        The shield, or the pending comment.

    """
    if tree.states.get("reuse") != "registered":
        return [
            (
                "<!-- pending (human step): REUSE — register at"
                " https://api.reuse.software/register (no account: name, email,"
                " project URL, confirmation link), then set 'reuse registered' in"
                " .badge-states and re-run fix:badges -->"
            )
        ]
    api = "https://api.reuse.software"
    return [
        (
            f"[![REUSE status]({api}/badge/github.com/{tree.org_path})]"
            f"({api}/info/github.com/{tree.org_path})"
        )
    ]


def licence(config: dict[str, object], refused: list[UnderivedError]) -> list[str]:
    """Render the licence shield (#1161), from the one reader (#1589).

    A REUSE.toml that names no expression, or whose expressions leave
    the choice undecided, is refused into `refused`.

    Returns:
        The shield, or none when refused.

    """
    try:
        chosen = project_licence.licence(config)
    except UnderivedError as refusal:
        refused.append(refusal)
        return []
    if not chosen:
        refused.append(
            UnderivedError(
                "REUSE.toml carries no SPDX-License-Identifier — the licence shield"
                " has nothing to state"
            )
        )
        return []
    badge = f"https://img.shields.io/badge/license-{shield_esc(chosen)}-blue"
    return [f"[![license]({badge})](LICENSES/)"]


def coverage(tree: Tree, refused: list[UnderivedError]) -> list[str]:
    """Render the coverage shield, where a floor is tracked (#347).

    Its one producer is the gate's coverage upload, which skips clean
    unless the gate stub passes `codecov-token`: a floor with no token
    is a shield that reads "unknown" for ever (#1161). A floor no
    workflow feeds is refused into `refused`.

    Returns:
        The shield, or none with no floor or when refused.

    """
    if not has(".coverage-floor"):
        return []
    if not any("codecov-token" in call.secrets for call in tree.calls()):
        refused.append(
            UnderivedError(
                ".coverage-floor is tracked and no workflow passes codecov-token —"
                " the coverage shield has no producer",
                [
                    "add under the gate stub's ci job:",
                    "  secrets:",
                    # The ci job's `secrets:` in workflow-templates/ci.yml,
                    # which tests/repo/test_badges.py decodes and compares (#1923).
                    "    codecov-token: ${{ secrets.CODECOV_TOKEN }}",
                ],
            )
        )
        return []
    codecov = f"https://codecov.io/gh/{tree.org_path}"
    return [f"[![coverage]({codecov}/branch/main/graph/badge.svg)]({codecov})"]


def doi(tree: Tree, *, cited: bool) -> list[str]:
    """Render the DOI shield from CITATION.cff's concept DOI.

    Before the first mint, a workflow that mints says so instead.

    Returns:
        The shield, the pending comment, or none.

    """
    concept = citation.concept_doi(read("CITATION.cff").splitlines()) if cited else None
    if concept:
        return [
            (
                f"[![DOI](https://zenodo.org/badge/DOI/{concept}.svg)]"
                f"(https://doi.org/{concept})"
            )
        ]
    if any(call.inputs.get("mint-doi") is True for call in tree.calls()):
        return [
            (
                "<!-- pending (first mint): DOI — the concept DOI lands in"
                " CITATION.cff after the first release mints it; re-run fix:badges -->"
            )
        ]
    return []


def release(tree: Tree) -> list[str]:
    """Render the release shield of a versioned repository (#1161).

    `release pending` holds it back until the first release exists.

    Returns:
        The shield, the pending comment, or none.

    """
    if ".github/workflows/release.yml" not in tree.workflows:
        return []
    if tree.states.get("release") == "pending":
        return [
            (
                "<!-- pending (first release): release — remove 'release pending'"
                " from .badge-states once the first release is published, and"
                " re-run fix:badges -->"
            )
        ]
    return [
        (
            f"[![release](https://img.shields.io/github/v/release/{tree.org_path})]"
            f"(https://github.com/{tree.org_path}/releases/latest)"
        )
    ]


def continuous_image(tree: Tree) -> str:
    """Name the image a continuous publisher pushes (#1303).

    Its stub is the tracked file the canon's policy names
    (evidence.continuous.stubPath) when it calls the canon's
    continuous.yml: stubUses followed by that same path. The image is
    the repository's name, lowercased, continuous.yml's own rule. The
    canon matches nothing: its continuous.yml is the callee.

    Returns:
        The image, or "" when no stub calls continuous.yml.

    Raises:
        UnderivedError: the policy does not parse or does not declare both.

    """
    policy = ROOT / stele_findings.POLICY
    try:
        document = decoded.json_file(policy)
    except (OSError, decoded.UndecodableError) as error:
        raise UnderivedError(str(error), subject=str(policy)) from None
    found: object = document
    for key in ("evidence", "continuous"):
        found = found.get(key) if decoded.is_object(found) else None
    block = found if decoded.is_object(found) else {}
    path = citation.supplied(block, "stubPath")
    uses = citation.supplied(block, "stubUses")
    if not path or not uses:
        raise UnderivedError(
            f"{policy} declares no evidence.continuous stubPath and stubUses"
        )
    made = tree.workflows.get(path, [])
    called = any(call.reference.startswith(f"{uses}{path}@") for call in made)
    return tree.repo.lower() if called else ""


def crate_images(tree: Tree) -> list[str]:
    """Name the pgrx extensions' images (#1172).

    Each is the basename of the stub's extension-crate-dir, lowercased:
    build-pgrx-images.yml's own rule, from the input the build reads.

    Returns:
        One image per publish call that names a crate dir.

    """
    named = [text(inputs, "extension-crate-dir") for inputs in tree.published]
    return [crate.rpartition("/")[2].lower() for crate in named if crate]


@dataclasses.dataclass(frozen=True)
class Org:
    """The org's coordinates the registry shields spell (#579)."""

    owner: str
    ghcr: str

    @classmethod
    def load(cls) -> Org:
        """Read them from the canon's identity declaration.

        Returns:
            The owner and the ghcr shield's prefix.

        Raises:
            UnderivedError: the declaration cannot give one.

        """
        try:
            return cls(identity.field("owner"), identity.field("shield-ghcr"))
        except identity.IdentityError as error:
            raise UnderivedError(str(error), subject=error.subject) from None


def registries(tree: Tree, refused: list[UnderivedError]) -> list[str]:
    """Render the registry shields the publish classes imply.

    A class whose name the tree does not state is refused into
    `refused`, and the other classes still render. The canon's policy
    or identity failing to give what the shields spell is a refusal
    the classes after it read, so it is raised, from continuous_image
    and Org.load.

    Returns:
        crates.io and docs.rs, npm, and one per ghcr image.

    """
    shields = crates(tree, refused) if tree.publishes("rust-crate") else []
    continuous = continuous_image(tree)
    packaged = tree.publishes("wasm-npm")
    imaged = bool(continuous) or any(
        tree.publishes(name) for name in ("oci-image", "pgrx-extension")
    )
    if not packaged and not imaged:
        return shields
    org = Org.load()
    if packaged:
        shields += npm(tree, org, refused)
    if imaged:
        shields += images(tree, org, continuous, refused)
    return shields


def crates(tree: Tree, refused: list[UnderivedError]) -> list[str]:
    """Render the crates.io and docs.rs shields of the crate the tree names.

    Returns:
        The two shields, or none when the name is refused as not stated.

    """
    crate = tree.states.get("crates")
    if not crate:
        refused.append(
            UnderivedError(
                "classes include rust-crate but .badge-states names no crate"
                " ('crates <name>')"
            )
        )
        return []
    return [
        (
            f"[![crates.io](https://img.shields.io/crates/v/{crate}.svg)]"
            f"(https://crates.io/crates/{crate})"
        ),
        f"[![docs.rs](https://img.shields.io/docsrs/{crate})](https://docs.rs/{crate})",
    ]


def npm(tree: Tree, org: Org, refused: list[UnderivedError]) -> list[str]:
    """Render the npm shield of the package the tree names.

    Returns:
        The shield, or none when the name is refused as not stated.

    """
    pkg = tree.states.get("npm")
    if not pkg:
        refused.append(
            UnderivedError(
                "classes include wasm-npm but .badge-states names no package"
                " ('npm <name>')"
            )
        )
        return []
    return [
        (
            f"[![npm](https://img.shields.io/npm/v/%40{org.owner}%2F{pkg}.svg)]"
            f"(https://www.npmjs.com/package/@{org.owner}/{pkg})"
        )
    ]


def images(
    tree: Tree, org: Org, continuous: str, refused: list[UnderivedError]
) -> list[str]:
    """Render one ghcr shield per image, each once.

    Which images is read per class, since each names its image its own
    way (#1161): oci-image pushes the repository's name, pgrx-extension
    its crate dir's, a continuous publisher its repository's lowercased,
    and a `ghcr <name>` state line adds one no class implies. The shield
    links the image's own package page: an org-level link returns 200
    for any org and proves nothing (#316 addendum C). pgrx-extension
    with no stub naming its crate dir is refused into `refused`, and
    the other images still render.

    Returns:
        The shields.

    """
    names = [tree.repo] if tree.publishes("oci-image") else []
    if tree.publishes("pgrx-extension"):
        extensions = crate_images(tree)
        names += extensions
        if not extensions:
            refused.append(
                UnderivedError(
                    "classes include pgrx-extension but the publish stub names no"
                    " extension-crate-dir"
                )
            )
    if continuous:
        names.append(continuous)
    names += tree.states.all("ghcr")
    package = f"https://github.com/orgs/{org.owner}/packages/container/package"
    return [
        f"[![ghcr {img}]({org.ghcr}{img.replace('-', '--')}-blue)]({package}/{img})"
        for img in sorted(set(names), key=names.index)
    ]


def statics(tree: Tree, refused: list[UnderivedError]) -> list[str]:
    """Render the repository's own shields (#1161).

    Declared in `.badge-states` as `static <path> <label>=<message>`,
    and rendered like every other, so no README badge is written by
    hand. The price of the sentence is its enforcer: <path> is a tracked
    file, and the shield links it. A malformed line, or a path git does
    not track, is refused into `refused`, and the next line is read.

    Returns:
        One shield per well-formed static line, in the file's order.

    """
    shields: list[str] = []
    for line in tree.states.rest("static"):
        path, claim = [*line.split(None, 1), ""][:2]
        claim = claim.strip()
        label, _, message = claim.partition("=")
        if not label or not message:
            refused.append(
                UnderivedError(
                    "malformed static line — want 'static <path> <label>=<message>':"
                    f" static {path} {claim}"
                )
            )
            continue
        if not has(path):
            refused.append(
                UnderivedError(
                    f"static shield '{claim}' names {path}, which is not a tracked"
                    " file — a claim needs its enforcer"
                )
            )
            continue
        badge = f"https://img.shields.io/badge/{shield_esc(label)}-{shield_esc(message)}-blue"
        shields.append(f"[![{label}]({badge})]({path})")
    return shields


def fair(*, registry: bool, cited: bool, checklist: bool) -> str:
    """Render the fair-software shield, dot by dot (#316).

    Repository and licence are always filled; registry, citation and
    checklist only where this render's own truth fills them.

    Returns:
        The shield.

    """
    facts = (True, True, registry, cited, checklist)
    dots = [FULL_DOT if filled else EMPTY_DOT for filled in facts]
    colour = "green" if all(facts) else "orange"
    return (
        f"[![fair-software](https://img.shields.io/badge/fair--software.eu-"
        f"{'%20'.join(dots)}-{colour})](https://fair-software.eu)"
    )


def derive() -> list[str]:
    """Derive the block from the working directory's tree.

    Every refusal that leaves the others readable is collected, and
    the derivation refuses once (#2500): one refusal as it is, several
    as one naming each. The identity is read first, since every shield
    after it spells it. REUSE.toml must be tracked; the caller asks. An
    UnderivedError is the caller's to say, in its half's way; a
    REUSE.toml, an annotation or a workflow the reader cannot read is
    its findings.RefusedError, red in either half (#2690).

    Returns:
        Its lines, in render order.

    Raises:
        UnderivedError: a fact the render needs is absent or contradicted.

    """
    config = project_licence.reuse()
    workflows = selections.selected("workflows", root=Path.cwd())
    made = {path: calls(path) for path in workflows}
    refused: list[UnderivedError] = []
    tree = Tree(
        org_path(config),
        States.load(refused),
        made,
        [
            inputs
            for stub in PUBLISH_STUBS
            if made.get(stub)
            for inputs in publish_calls(Path(stub))
        ],
    )
    lines = gate(tree) + scorecard(tree) + levels(tree)
    lines += bestpractices(tree) + reuse_shield(tree) + licence(config, refused)
    lines += coverage(tree, refused)
    cited = has("CITATION.cff")
    lines += doi(tree, cited=cited) + release(tree)
    published: list[str] = []
    try:
        published = registries(tree, refused)
    except UnderivedError as refusal:
        refused.append(refusal)
    lines += published + statics(tree, refused)
    if len(refused) == 1:
        raise refused[0]
    if refused:
        raise UnderivedError(
            f"the badge block cannot be derived — {len(refused)} refusals:",
            [
                line
                for each in refused
                for line in (str(each), *(f"  {d}" for d in each.detail))
            ],
        )
    lines.append(
        fair(
            registry=bool(published), cited=cited, checklist=bool(tree.bestpractices())
        )
    )
    return lines


def unadopted(text: str) -> str:
    """Say why the badge machinery is not adopted here.

    Both halves skip the same states (#2496): a fixer skips what its
    lint skips.

    Returns:
        The skip's reason, given README.md's text; "" where adopted.

    """
    if not (has(README) and has(REUSE)):
        return "no README or REUSE.toml"
    if BEGIN not in text:
        return "no badges:begin marker, machinery not adopted here yet"
    return ""


@dataclasses.dataclass(frozen=True)
class Marked:
    """README.md's lines, parted at the badge block's two marker lines."""

    before: list[str]
    begin: str
    block: list[str]
    end: str
    after: list[str]


def marked(text: str) -> Marked:
    """Part README.md at the markers: the one reader of their layout (#3068).

    Returns:
        Its lines before the block, in it and after it, and the two
        marker lines.

    Raises:
        findings.RefusedError: the markers are not one line holding
            badges:begin and, on a later line, one holding badges:end.

    """
    lines = text.splitlines()
    begins = [number for number, line in enumerate(lines, start=1) if BEGIN in line]
    ends = [number for number, line in enumerate(lines, start=1) if END in line]
    match begins, ends:
        case [begin], [end] if begin < end:
            return Marked(
                before=lines[: begin - 1],
                begin=lines[begin - 1],
                block=lines[begin : end - 1],
                end=lines[end - 1],
                after=lines[end:],
            )
    raise findings.RefusedError(
        "the badge block needs one line holding badges:begin and, on a later"
        " line, one holding badges:end",
        [
            f"{marker} is on line(s): {', '.join(map(str, numbers)) or 'none'}"
            for marker, numbers in (("badges:begin", begins), ("badges:end", ends))
        ],
        subject=README,
    )


def spliced(readme: Marked, lines: list[str]) -> str:
    """Put the block between the markers.

    Returns:
        The README with everything between the markers replaced.

    """
    out = [*readme.before, readme.begin, *lines, readme.end, *readme.after]
    return "".join(f"{line}\n" for line in out)


def fix() -> int:
    """Render the block into README.md.

    On the fixer contract (#2496): what lint skips is skipped, and what
    lint reds and no render can mend is said and left, at 0: a marker
    layout `marked` refuses, a fact the derivation lacks. A
    REUSE.toml or a workflow its reader cannot read is that reader's
    finding, which the launcher reds (#2280); an annotation that does not decode is
    the reader's refusal, which the launcher writes (#2690).

    Returns:
        0 on a skip, a render or a refusal said.

    """
    text = read(README)
    why = unadopted(text)
    if why:
        return skipped(why)
    try:
        readme = marked(text)
    except findings.RefusedError as refusal:
        print(refusal.said(), flush=True)
        return 0
    try:
        lines = derive()
    except UnderivedError as refusal:
        print(refusal.said(), flush=True)
        return 0
    Path(README).write_text(spliced(readme, lines))
    print(f"{FIX}: rendered {len(lines)} line(s) into README.md", flush=True)
    return 0


def regions(readme: Marked) -> tuple[list[str], list[tuple[int, str]]]:
    """Tell the block from the lines around it.

    Returns:
        The lines between the markers, and every line outside them with
        its line number in README.md (the marker lines in neither).

    """
    resumes = len([*readme.before, readme.begin, *readme.block, readme.end]) + 1
    return readme.block, [
        *enumerate(readme.before, start=1),
        *enumerate(readme.after, start=resumes),
    ]


def lint() -> int:
    """Compare README.md's block with the derivation, and find stray shields.

    The stray shields are read from README.md alone, so they are found
    whatever the derivation says; only the drift compare needs the
    derived block. Every refusal is raised at once, in that order
    (#2706): the derivation's, the drift, the stray shields. A marker
    layout `marked` refuses leaves no block to compare and no outside
    to scan, so its refusal is the run's one finding.

    Returns:
        0 on a skip or agreement.

    Raises:
        ExceptionGroup: of each findings.RefusedError found.

    """
    text = read(README)
    why = unadopted(text)
    if why:
        return skipped(why)
    refused: list[findings.RefusedError] = []
    current, outside = regions(marked(text))
    try:
        lines = derive()
    except findings.RefusedError as refusal:
        refused.append(refusal)
    else:
        if current != lines:
            sys.stdout.writelines(
                difflib.unified_diff(
                    [f"{line}\n" for line in current],
                    [f"{line}\n" for line in lines],
                    fromfile=README,
                    tofile=f"{README} (rendered)",
                )
            )
            sys.stdout.flush()
            refused.append(
                findings.RefusedError(
                    "the badge block drifted from the tree's facts — run fix:badges"
                    " and commit the render"
                )
            )
    # The block is the whole badge surface (#1161): a shield written by
    # hand outside it is one the derivation never saw.
    stray = [
        f"{README}:{number}: {line}" for number, line in outside if STRAY.search(line)
    ]
    if stray:
        refused.append(
            findings.RefusedError(
                "shield(s) outside the rendered block:",
                [
                    *stray,
                    (
                        "every badge is rendered by fix:badges — declare a claim of the"
                        " repository's own in .badge-states"
                    ),
                    (
                        "as 'static <path> <label>=<message>', where <path> is the"
                        " tracked file that enforces it"
                    ),
                ],
            )
        )
    if refused:
        raise ExceptionGroup("lint:badges is red", refused)
    print(f"{LINT}: badge block agrees with the derivation", flush=True)
    return 0


class Args(argparse.Namespace):
    """The command's argument, typed as parsed."""

    half: str


def main(argv: list[str]) -> int:
    """Render the badge block, or check the rendered one.

    Returns:
        The half's status; argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt badges", description="Render or check the README badge block"
    )
    parser.add_argument("half", choices=("fix", "lint"))
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    return fix() if args.half == "fix" else lint()
