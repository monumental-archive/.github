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
belt/selections.py (#2007), the org's shield endpoints from
belt/identity.py (#579), the continuous publisher's stub from
`slsa/assert-policy.json` (#1303). The policy and the identity are
read in the tree the package sits in, belt/tree.py's ROOT, never from
the environment (#2638). A file counts when git tracks it (#2013).

Each refusal names its cause, never a mute exit 1 (#905): `lint`'s is
a finding, and `fix` says it and exits 0, on the fixer contract (#2496)
— both halves skip the same states, and what `fix` cannot render
`lint` reds. The refusal is belt/project_licence.py's RefusedError,
the licence reader's own included, raised once (#2500): every refusal
that leaves the others readable is collected, one says itself and
several are one refusal naming each. A REUSE.toml that does not parse,
or an annotation that does not decode, is a file the reader cannot
read: its finding, and either half is red. Exit 0 on a skip, a render, a
refusal `fix` said, or no drift; 1 with a finding; 2 on a usage error.
"""

from __future__ import annotations

import argparse
import dataclasses
import difflib
import re
import sys
from pathlib import Path

from belt import citation, decoded, findings, identity, project_licence, selections
from belt import tracked as git_tracked
from belt.project_licence import RefusedError
from belt.tree import ROOT

EXIT_RED = 1
FIX = "fix:badges"
LINT = "lint:badges"
BEGIN = "<!-- badges:begin -->"
END = "<!-- badges:end -->"
README = "README.md"
REUSE = "REUSE.toml"
STATES = ".badge-states"
GITHUB = "https://github.com/"
PUBLISH_STUBS = (".github/workflows/publish.yml", ".github/workflows/self-publish.yml")
POLICY = Path("slsa") / "assert-policy.json"
FULL_DOT = "%E2%97%8F"
EMPTY_DOT = "%E2%97%8B"

REUSABLE = re.compile(r"^[ \t]+workflow_call:", re.MULTILINE)
# Anchored on `uses:` so prose in a comment is no call, and stopped
# before any `@ref`: a consumer pins by SHA, the canon calls itself
# locally with no ref at all.
LEVEL_CALL = re.compile(r"^[ \t]*uses:.*workflows/level\.yml", re.MULTILINE)
TRACKS = re.compile(r"^[ \t]*tracks:[ \t]*(.*)$", re.MULTILINE)
CODECOV = re.compile(r"^[^#\n]*codecov-token:", re.MULTILINE)
MINTING = re.compile(r"^[^#\n]*mint-doi:[ \t]*true", re.MULTILINE)
CLASSES = re.compile(r"^[^#\n]*classes:[ \t]*(.*)$", re.MULTILINE)
CRATE_DIR = re.compile(r"^[^#\n]*extension-crate-dir:[ \t]*(.*)$", re.MULTILINE)
USES = re.compile(r"^[^#\n]*uses:.*$", re.MULTILINE)
# What fix:badges' count calls a shield line.
COUNTED = ("img.shields.io", "scorecard.dev", "codecov.io", "zenodo.org", "badge.svg")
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
        return decoded.load_text(Path(path).read_bytes())
    except FileNotFoundError:
        return ""


def first(pattern: re.Pattern[str], text: str) -> str:
    """Read the first match's group.

    Returns:
        The group, or "" when nothing matches.

    """
    found = pattern.search(text)
    return found.group(1) if found else ""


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
    """The tracked `.badge-states` lines, as written."""

    lines: tuple[str, ...]

    @classmethod
    def load(cls) -> States:
        """Read the file, when git tracks it.

        Returns:
            Its lines; none when it is untracked.

        """
        text = read(STATES) if has(STATES) else ""
        return cls(tuple(text.splitlines()))

    def all(self, key: str) -> list[str]:
        """Read every value a key is given.

        Returns:
            The second word of each line whose first is `key`.

        """
        split = [line.split() for line in self.lines]
        return [f[1] if len(f) > 1 else "" for f in split if f and f[0] == key]

    def get(self, key: str) -> str:
        """Read the first value a key is given.

        Returns:
            It, or "" when no line names the key.

        """
        values = self.all(key)
        return values[0] if values else ""


@dataclasses.dataclass
class Tree:
    """What the render reads about the repository, read once."""

    org_path: str
    states: States
    workflows: list[str]
    texts: dict[str, str] = dataclasses.field(default_factory=dict)

    @property
    def repo(self) -> str:
        """The repository's name, the download location's last segment."""
        return self.org_path.rpartition("/")[2]

    def workflow_text(self, path: str) -> str:
        """Read one tracked workflow, once.

        Returns:
            Its text ("" when not on disk).

        """
        if path not in self.texts:
            self.texts[path] = read(path)
        return self.texts[path]

    def any_workflow(self, pattern: re.Pattern[str]) -> bool:
        """Say whether a tracked workflow carries a matching line.

        Returns:
            Whether one does.

        """
        return any(pattern.search(self.workflow_text(w)) for w in self.workflows)


def org_path(config: dict[str, object]) -> str:
    """Read the repository's `owner/name` from REUSE.toml.

    Returns:
        SPDX-PackageDownloadLocation without its GitHub prefix.

    Raises:
        RefusedError: REUSE.toml states no download location.

    """
    url = citation.supplied(config, "SPDX-PackageDownloadLocation")
    if not url:
        msg = "REUSE.toml carries no SPDX-PackageDownloadLocation"
        raise RefusedError(msg)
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
        if has(path) and not REUSABLE.search(read(path)):
            actions = f"https://github.com/{tree.org_path}/actions/workflows/{wf}"
            return [f"[![ci]({actions}/badge.svg)]({actions})"]
    return []


def scorecard(tree: Tree) -> list[str]:
    """Render the Scorecard shield, where the Scorecard workflow runs.

    Returns:
        The shield, or none.

    """
    if not has(".github/workflows/scorecard.yml"):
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
    stub = next(
        (w for w in tree.workflows if LEVEL_CALL.search(tree.workflow_text(w))), None
    )
    if stub is None:
        return []
    raw = f"https://raw.githubusercontent.com/{tree.org_path}/levels"
    name = tree.org_path.partition("/")[2]
    shields: list[str] = []
    for track in first(TRACKS, tree.workflow_text(stub)).split():
        # shields.io wants the url parameter percent-encoded.
        url = f"{raw}/{name}/{track}.shield.json"
        enc = url.replace(":", "%3A").replace("/", "%2F")
        shields.append(
            f"[![SLSA {track}](https://img.shields.io/endpoint?url={enc})]"
            f"({raw}/{name}/{track}.report.json)"
        )
    return shields


def bestpractices(tree: Tree) -> list[str]:
    """Render the Best Practices and Baseline shields, or their human step.

    The Baseline series is a sibling of /badge on the same entry, and
    its image reports the highest level attained.

    Returns:
        The two shields, or the pending comment.

    """
    bp = tree.states.get("bestpractices")
    if not bp or bp == "pending":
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


def licence(config: dict[str, object], refused: list[RefusedError]) -> list[str]:
    """Render the licence shield (#1161), from the one reader (#1589).

    A REUSE.toml that names no expression, or whose expressions leave
    the choice undecided, is refused into `refused`.

    Returns:
        The shield, or none when refused.

    """
    try:
        chosen = project_licence.licence(config)
    except RefusedError as refusal:
        refused.append(refusal)
        return []
    if not chosen:
        msg = (
            "REUSE.toml carries no SPDX-License-Identifier — the licence shield"
            " has nothing to state"
        )
        refused.append(RefusedError(msg))
        return []
    badge = f"https://img.shields.io/badge/license-{shield_esc(chosen)}-blue"
    return [f"[![license]({badge})](LICENSES/)"]


def coverage(tree: Tree, refused: list[RefusedError]) -> list[str]:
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
    if not tree.any_workflow(CODECOV):
        msg = (
            ".coverage-floor is tracked and no workflow passes codecov-token —"
            " the coverage shield has no producer"
        )
        refused.append(
            RefusedError(
                msg,
                "add under the gate stub's ci job:",
                "  secrets:",
                # The ci job's `secrets:` in workflow-templates/ci.yml, which
                # test_badges.py decodes and compares (#1923).
                "    codecov-token: ${{ secrets.CODECOV_TOKEN }}",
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
    concept = citation.concept_doi(read("CITATION.cff").split("\n")) if cited else ""
    if concept:
        return [
            (
                f"[![DOI](https://zenodo.org/badge/DOI/{concept}.svg)]"
                f"(https://doi.org/{concept})"
            )
        ]
    if tree.any_workflow(MINTING):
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
    if not has(".github/workflows/release.yml"):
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


def classes() -> str:
    """Read the publish stubs' `classes:` lines.

    Returns:
        Each tracked stub's first value, quotes removed, space-joined.

    """
    found = [
        first(CLASSES, read(stub)).replace('"', "").replace("'", "")
        for stub in PUBLISH_STUBS
        if has(stub)
    ]
    return "".join(f" {each}" for each in found)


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
        RefusedError: the policy does not parse or does not declare both.

    """
    policy = ROOT / POLICY
    try:
        document = decoded.load_json(policy.read_bytes())
    except (OSError, decoded.UndecodableError) as error:
        msg = f"{policy} does not parse: {error}"
        raise RefusedError(msg) from None
    found: object = document
    for key in ("evidence", "continuous"):
        found = found.get(key) if decoded.is_object(found) else None
    block = found if decoded.is_object(found) else {}
    path, uses = block.get("stubPath"), block.get("stubUses")
    if not (isinstance(path, str) and path and isinstance(uses, str) and uses):
        msg = f"{policy} declares no evidence.continuous stubPath and stubUses"
        raise RefusedError(msg)
    if not has(path):
        return ""
    call = f"{uses}{path}@"
    calls = any(call in line.group(0) for line in USES.finditer(read(path)))
    return tree.repo.lower() if calls else ""


def crate_images() -> list[str]:
    """Name the pgrx extensions' images (#1172).

    Each is the basename of the stub's extension-crate-dir, lowercased:
    build-pgrx-images.yml's own rule, from the input the build reads.

    Returns:
        One image per tracked publish stub that names a crate dir.

    """
    images: list[str] = []
    for stub in PUBLISH_STUBS:
        if not has(stub):
            continue
        value = first(CRATE_DIR, read(stub))
        value = re.sub(r"[ \t]*#.*", "", value).replace('"', "").replace("'", "")
        if value:
            images.append(value.rpartition("/")[2].lower())
    return images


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
            RefusedError: the declaration cannot give one.

        """
        try:
            return cls(
                identity.field("owner", ROOT), identity.field("shield-ghcr", ROOT)
            )
        except identity.IdentityError as error:
            raise RefusedError(str(error)) from None


def registries(tree: Tree, refused: list[RefusedError]) -> list[str]:
    """Render the registry shields the publish classes imply.

    A class whose name the tree does not state is refused into
    `refused`, and the other classes still render. The canon's policy
    or identity failing to give what the shields spell is a refusal
    the classes after it read, so it is raised, from continuous_image
    and Org.load.

    Returns:
        crates.io and docs.rs, npm, and one per ghcr image.

    """
    published = classes()
    shields: list[str] = []
    if "rust-crate" in published:
        crate = tree.states.get("crates")
        if not crate:
            msg = (
                "classes include rust-crate but .badge-states names no crate"
                " ('crates <name>')"
            )
            refused.append(RefusedError(msg))
        else:
            shields = [
                (
                    f"[![crates.io](https://img.shields.io/crates/v/{crate}.svg)]"
                    f"(https://crates.io/crates/{crate})"
                ),
                (
                    f"[![docs.rs](https://img.shields.io/docsrs/{crate})]"
                    f"(https://docs.rs/{crate})"
                ),
            ]
    cont_img = continuous_image(tree)
    imaged = any(c in published for c in ("oci-image", "pgrx-extension")) or cont_img
    if "wasm-npm" not in published and not imaged:
        return shields
    org = Org.load()
    if "wasm-npm" in published:
        pkg = tree.states.get("npm")
        if not pkg:
            msg = (
                "classes include wasm-npm but .badge-states names no package"
                " ('npm <name>')"
            )
            refused.append(RefusedError(msg))
        else:
            shields.append(
                f"[![npm](https://img.shields.io/npm/v/%40{org.owner}%2F{pkg}.svg)]"
                f"(https://www.npmjs.com/package/@{org.owner}/{pkg})"
            )
    if imaged:
        shields += images(tree, org, published, cont_img, refused)
    return shields


def images(
    tree: Tree, org: Org, published: str, cont_img: str, refused: list[RefusedError]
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
    names = [tree.repo] if "oci-image" in published else []
    if "pgrx-extension" in published:
        names += crate_images()
        # Before the continuous image is added, so it cannot stand in
        # for the extension-crate-dir this asks for.
        if not names:
            msg = (
                "classes include pgrx-extension but the publish stub names no"
                " extension-crate-dir"
            )
            refused.append(RefusedError(msg))
    if cont_img:
        names.append(cont_img)
    names += tree.states.all("ghcr")
    package = f"https://github.com/orgs/{org.owner}/packages/container/package"
    return [
        f"[![ghcr {img}]({org.ghcr}{img.replace('-', '--')}-blue)]({package}/{img})"
        for img in sorted(set(names), key=names.index)
    ]


def statics(tree: Tree, refused: list[RefusedError]) -> list[str]:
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
    for line in tree.states.lines:
        key, path, rest = [*line.split(None, 2), "", ""][:3]
        if key != "static":
            continue
        rest = rest.strip()
        label, _, message = rest.partition("=")
        if not label or not message:
            msg = (
                "malformed static line — want 'static <path> <label>=<message>':"
                f" static {path} {rest}"
            )
            refused.append(RefusedError(msg))
            continue
        if not has(path):
            msg = (
                f"static shield '{rest}' names {path}, which is not a tracked file"
                " — a claim needs its enforcer"
            )
            refused.append(RefusedError(msg))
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
    dots = [FULL_DOT, FULL_DOT] + [
        FULL_DOT if filled else EMPTY_DOT for filled in (registry, cited, checklist)
    ]
    colour = "green" if all((registry, cited, checklist)) else "orange"
    return (
        f"[![fair-software](https://img.shields.io/badge/fair--software.eu-"
        f"{'%20'.join(dots)}-{colour})](https://fair-software.eu)"
    )


def block(config: dict[str, object]) -> list[str]:
    """Derive the block from the working directory's tree.

    Every refusal that leaves the others readable is collected, and
    the derivation refuses once (#2500): one refusal as it is, several
    as one naming each. The identity is read first, since every shield
    after it spells it.

    Returns:
        Its lines, in render order.

    Raises:
        RefusedError: a fact the render needs is absent or contradicted.

    """
    tree = Tree(
        org_path(config),
        States.load(),
        selections.selected("workflows", root=Path.cwd()),
    )
    refused: list[RefusedError] = []
    lines = gate(tree) + scorecard(tree) + levels(tree)
    lines += bestpractices(tree) + reuse_shield(tree) + licence(config, refused)
    lines += coverage(tree, refused)
    cited = has("CITATION.cff")
    lines += doi(tree, cited=cited) + release(tree)
    published: list[str] = []
    try:
        published = registries(tree, refused)
    except RefusedError as refusal:
        refused.append(refusal)
    lines += published + statics(tree, refused)
    if len(refused) == 1:
        raise refused[0]
    if refused:
        msg = f"the badge block cannot be derived — {len(refused)} refusals:"
        raise RefusedError(
            msg,
            *[
                line
                for each in refused
                for line in (each.message, *(f"  {d}" for d in each.detail))
            ],
        )
    live = tree.states.get("bestpractices") not in {"", "pending"}
    lines.append(fair(registry=bool(published), cited=cited, checklist=live))
    return lines


def derive() -> list[str] | None:
    """Derive the block.

    REUSE.toml must be tracked; the caller asks. A RefusedError from the
    derivation is the caller's to say, in its half's way; an annotation
    that does not decode is the reader's findings.RefusedError (#2690).

    Returns:
        The block's lines, or None when REUSE.toml cannot be read,
        which its reader writes as a finding.

    """
    config = project_licence.reuse()
    if config is None:
        return None
    return block(config)


def adopted(half: str) -> str | None:
    """Read README.md where the badge machinery is adopted, else skip.

    Both halves skip the same states (#2496): a fixer skips what its
    lint skips.

    Returns:
        README.md's text, or None on a skip, said under the half's name.

    """
    if not (has(README) and has(REUSE)):
        print(f"{half}: no README or REUSE.toml, skipped", flush=True)
        return None
    text = read(README)
    if BEGIN not in text:
        print(
            f"{half}: no badges:begin marker, machinery not adopted here yet, skipped",
            flush=True,
        )
        return None
    return text


def spliced(text: str, lines: list[str]) -> str:
    """Put the block between the markers.

    Returns:
        The README with everything between the markers replaced.

    """
    out: list[str] = []
    inside = False  # pragma: no mutate -- a flag only ever tested for truth: None reads as False does
    for line in text.splitlines():
        if BEGIN in line:
            out += [line, *lines]
            inside = True
            continue
        if END in line:
            inside = False  # pragma: no mutate -- a flag only ever tested for truth: None reads as False does
        if not inside:
            out.append(line)
    return "".join(f"{line}\n" for line in out)


def fix() -> int:
    """Render the block into README.md.

    On the fixer contract (#2496): what lint skips is skipped, and what
    lint reds and no render can mend is said and left, at 0. A
    REUSE.toml its reader cannot read is that reader's finding, which
    the launcher reds (#2280); an annotation that does not decode is
    the reader's refusal, which the launcher writes (#2690).

    Returns:
        0 on a skip, a render or a refusal said; EXIT_RED when
        REUSE.toml cannot be read.

    """
    text = adopted(FIX)
    if text is None:
        return 0
    if END not in text:
        print(
            f"{FIX}: README.md carries badges:begin and no badges:end — add it"
            " where the block ends; nothing written",
            flush=True,
        )
        return 0
    try:
        lines = derive()
    except RefusedError as refusal:
        print(refusal.said(FIX), end="", flush=True)
        return 0
    if lines is None:
        return EXIT_RED
    Path(README).write_text(spliced(text, lines))
    count = sum(any(host in line for host in COUNTED) for line in lines)
    print(f"{FIX}: rendered {count} line(s) into README.md", flush=True)
    return 0


def regions(text: str) -> tuple[list[str], list[tuple[int, str]]]:
    """Split README.md at the markers.

    Returns:
        The lines between the markers, and every line outside them with
        its line number in README.md (the marker lines in neither).

    """
    inside: list[str] = []
    outside: list[tuple[int, str]] = []
    within = False  # pragma: no mutate -- a flag only ever tested for truth: None reads as False does
    for number, line in enumerate(text.splitlines(), start=1):
        if BEGIN in line:
            within = True
        elif END in line:
            within = False  # pragma: no mutate -- a flag only ever tested for truth: None reads as False does
        elif within:
            inside.append(line)
        else:
            outside.append((number, line))
    return inside, outside


def lint() -> int:
    """Compare README.md's block with the derivation, and find stray shields.

    The stray shields are read from README.md alone, so they are found
    whatever the derivation says; only the drift compare needs the
    derived block.

    Returns:
        0 on a skip or agreement, EXIT_RED on a refusal or a finding.

    """
    text = adopted(LINT)
    if text is None:
        return 0
    try:
        lines = derive()
    except RefusedError as refusal:
        findings.finding("", refusal.message, refusal.detail)
        lines = None
    except findings.RefusedError as refused:
        # An annotation that does not decode: written here, and the
        # stray shields are still read (#2690).
        refused.write()
        lines = None
    red = lines is None
    current, outside = regions(text)
    if lines is not None and current != lines:
        sys.stdout.writelines(
            difflib.unified_diff(
                [f"{line}\n" for line in current],
                [f"{line}\n" for line in lines],
                fromfile=README,
                tofile=f"{README} (rendered)",
            )
        )
        sys.stdout.flush()
        findings.finding(
            "",
            "the badge block drifted from the tree's facts — run fix:badges and"
            " commit the render",
        )
        red = True
    # The block is the whole badge surface (#1161): a shield written by
    # hand outside it is one the derivation never saw.
    stray = [
        f"{README}:{number}: {line}" for number, line in outside if STRAY.search(line)
    ]
    if stray:
        findings.finding(
            "",
            "shield(s) outside the rendered block:",
            [
                *stray,
                (
                    "every badge is rendered by fix:badges — declare a claim of the"
                    " repository's own in .badge-states"
                ),
                (
                    "as 'static <path> <label>=<message>', where <path> is the tracked"
                    " file that enforces it"
                ),
            ],
        )
        red = True
    if red:
        return EXIT_RED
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
