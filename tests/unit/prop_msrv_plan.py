"""msrv_plan.py's versions and promises, on inputs nobody wrote down.

The properties of `test_msrv_plan.py`'s fixed rows (#1548), over
generated versions, workspaces and toolchain listings:

- Round trip (T): a version written out by `show` reads back as
  itself, and a two-part version reads as its zero-padded three.
- Refusal (R): `parse_version` reads any string and answers with a
  version or None, never a traceback (#1555: a non-ASCII digit such
  as `²` passed `isdigit` and `int()` raised; and `int()` takes no
  more than 4300 digits, #3666).
- Invariance (V): the order of the members never changes which
  members are grouped under which promise; only active, installed
  toolchains are pins.
- Invariance (V): the floor is the two leading numbers of a Debian
  package version; any other text is refused by name.
- Invariance (V): a workspace has a plan exactly when every member that
  publishes declares the number the rule derives, every other member
  none, and each number is pinned; the plan then compiles each promise
  once, at its toolchain, an extension alone at its major and the
  harnesses apart (#3666).
- Refusal (R): whatever cargo's account and mise's listing hold, a
  workspace is planned or refused by name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from hypothesis import example, given
from hypothesis import strategies as st

from belt import cargo_workspace, decoded, findings, gate_surface, pgrx_env
from belt import msrv_plan as mp
from tests.support import prop_mise_listing
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.support.prop_cargo_metadata import WORKSPACES, Package, Workspace
from tests.support.prop_damaged import broken
from tests.support.prop_mise_listing import Entry, listings

if TYPE_CHECKING:
    from collections import Counter

# A version's parts: major, minor and patch.
VERSION_PARTS = 3
PART = st.integers(0, 999)
VERSION = st.tuples(PART, PART, PART)
NAME = st.from_regex(r"[a-z][a-z0-9_-]{0,8}", fullmatch=True)
SHOWN: st.SearchStrategy[str] = VERSION.map(mp.show)
Member = dict[str, str | None]


# A bare version, written and read.
@given(VERSION)
def test_show_then_parse(version: tuple[int, int, int]) -> None:
    """Three parts back as written; two parts padded."""
    assert mp.parse_version(mp.show(version)) == version
    assert mp.parse_version(f"{version[0]}.{version[1]}") == (
        version[0],
        version[1],
        0,
    )


# Any string: a version, or None.
@given(st.text(max_size=20))
@example("1.2.²")
@example("nightly-2026-07-20")
@example("1." + "9" * 5000)
def test_any_string_is_read_or_refused(raw: str) -> None:
    """A version or None."""
    got = mp.parse_version(raw)
    assert got is None or len(got) == VERSION_PARTS


def draw_workspace(draw: st.DrawFn) -> list[Member]:
    """Draw members, each with or without a rust-version promise.

    Returns:
        The members as cargo reports them.

    """
    names = draw(st.lists(NAME, unique=True, max_size=6))
    out: list[Member] = []
    for name in names:
        promise = draw(st.one_of(st.none(), VERSION.map(mp.show)))
        out.append({
            "id": name,
            "name": name,
            "version": "0.1.0",
            "rust_version": promise,
        })
    return out


workspace = st.composite(draw_workspace)


def typed(members: list[Member]) -> list[mp.Package]:
    """Decode drawn members the way the check decodes cargo metadata.

    Returns:
        The packages.

    """
    return [mp.package(m, str(m["name"])) for m in members]


# Grouping does not depend on order.
@given(st.data(), workspace())
def test_member_order_does_not_matter(
    data: st.DataObject, members: list[Member]
) -> None:
    """The same members per promise, in any order."""
    shuffled = data.draw(st.permutations(members))
    one, _ = mp.promises(typed(members))
    two, _ = mp.promises(typed(shuffled))
    groups_one = {k: sorted(v) for k, v in one.items()}
    groups_two = {k: sorted(v) for k, v in two.items()}
    assert groups_one == groups_two
    grouped = {s.split("@")[0] for specs in one.values() for s in specs}
    promised = {m["name"] for m in members if m["rust_version"]}
    assert grouped == promised


@given(listings(SHOWN | st.sampled_from(["nightly-2026-07-20", "", "1"])))
def test_only_active_installed_toolchains_pin(listing: list[Entry]) -> None:
    """Pins are the active and installed; absent the active, uninstalled.

    A channel's name is neither.
    """
    pinned, absent = mp.pins(mp.toolchains(listing))
    listing = [e for e in listing if e["version"].count(".") == VERSION_PARTS - 1]
    served = {mp.parse_version(e["version"]) for e in prop_mise_listing.pinned(listing)}
    assert set(pinned) == served
    waiting = prop_mise_listing.pinned(listing, installed=False)
    assert sorted(absent) == sorted(e["version"] for e in waiting)


# Debian's version of the package: an epoch, the upstream's, the revision.
@given(
    st.sampled_from(["", "1:"]),
    VERSION,
    st.sampled_from(["", "+dfsg1-1+deb13u1", "~rc1", "-2"]),
)
def test_the_floor_is_the_packages_major_and_minor(
    epoch: str, version: tuple[int, int, int], revision: str
) -> None:
    """Its patch, epoch and revision say nothing of which compiler it is."""
    debian = f"{epoch}{mp.show(version)}{revision}"
    floor = mp.read_floor({mp.FLOOR_KEY: debian})
    assert floor == mp.Floor((version[0], version[1], 0), debian)


@given(st.fixed_dictionaries({}, optional={mp.FLOOR_KEY: st.text() | st.integers()}))
@example({mp.FLOOR_KEY: "1." + "9" * 5000 + ".0"})
@example({mp.FLOOR_KEY: "1.85"})
def test_another_floor_is_refused_by_name(table: dict[str, object]) -> None:
    """A version, or the refusal naming the key."""
    floor = outcome(lambda: mp.read_floor(table))
    if isinstance(floor, mp.Floor):
        assert floor.debian == table[mp.FLOOR_KEY]
    else:
        assert mp.FLOOR_KEY in str(floor)


FLOOR = (1, 85, 0)


def parts(version: str) -> tuple[int, int, int]:
    """Read a drawn `rust-version`, two numbers or three.

    Returns:
        The three, a missing patch as 0.

    """
    major, minor, *patch = map(int, version.split("."))
    return major, minor, patch[0] if patch else 0


def derived(workspace: Workspace, member: Package) -> tuple[int, int, int]:
    """Derive what a member must declare, from what it is built with.

    Returns:
        The highest of the floor and what each registry package it is
        built with declares.

    """
    built = workspace.built([member], "normal,build", "all")
    declared = [
        parts(package.rust_version)
        for package in workspace.packages
        if package.id in built and not package.member and package.rust_version
    ]
    return max([FLOOR, *declared])


def draw_planned(draw: st.DrawFn) -> tuple[Workspace, list[Entry]]:
    """Draw a workspace, most of whose members keep the rule, and its pins.

    Returns:
        The workspace, and mise's listing.

    """
    workspace = draw(WORKSPACES)
    packages: list[Package] = []
    for package in workspace.packages:
        kept = mp.show(derived(workspace, package)) if package.publish != () else None
        keeps = package.member and draw(st.sampled_from([True, True, True, False]))
        packages.append(replace(package, rust_version=kept) if keeps else package)
    listing = draw(listings(SHOWN, max_size=2))
    for version in dict.fromkeys(p.rust_version for p in packages if p.member):
        if version is not None and draw(st.sampled_from([True, True, True, False])):
            listing.append(
                Entry(
                    version=mp.show(parts(version)),
                    active=True,
                    installed=True,
                    install_path="",
                )
            )
    return replace(workspace, packages=tuple(packages)), listing


def floor_file(scratch: str) -> Path:
    """Write the canon's floor file.

    Returns:
        Its path.

    """
    path = Path(scratch, "rust-floor.toml")
    path.write_text(f'{mp.FLOOR_KEY} = "1.85.1+dfsg1-1"\n')
    return path


def planned(
    workspace: Workspace, document: dict[str, object], listing: bytes
) -> mp.Plan:
    """Plan a workspace, its extensions at the majors the belt derives.

    `document` is what `cargo metadata` prints for it; `cargo tree` answers
    for the workspace itself.

    Returns:
        The plan.

    """

    def cargo(call: Call) -> Answer:
        asked = [p for p in workspace.packages if p.spec == call.after("-p")]
        edges, target = call.after("-e"), call.after("--target")
        return Answer(out=workspace.tree(asked, edges, target).encode())

    def tree(spec: str) -> Counter[tuple[str, str]]:
        with answering(cargo):
            return cargo_workspace.tree([spec], "normal,build", "all")

    pairs = pgrx_env.highest(gate_surface.surface(document))
    with tempfile.TemporaryDirectory() as scratch:
        floor = floor_file(scratch)
        inputs = mp.Inputs(document, tree, listing, floor, "Cargo.toml")
        return mp.checks(inputs, pairs)


@given(st.composite(draw_planned)())
def test_a_plan_is_every_promise_the_rule_derives(
    drawn: tuple[Workspace, list[Entry]],
) -> None:
    """Each once, at its pin, or the refusal that says what is wrong."""
    workspace, listing = drawn
    ours = [p for p in workspace.members if p.publish != ()]
    broken_rule = [
        p.spec
        for p in workspace.members
        if (p.rust_version and parts(p.rust_version))
        != (derived(workspace, p) if p in ours else None)
    ]
    pins = {parts(e["version"]) for e in prop_mise_listing.pinned(listing)}
    lacking = {p.spec for p in ours if derived(workspace, p) not in pins}
    listed = json.dumps(listing).encode()
    plan = outcome(lambda: planned(workspace, workspace.document(), listed))
    if isinstance(plan, findings.RefusedError):
        said = "\n".join(plan.detail)
        assert plan.subject == "Cargo.toml"
        assert broken_rule or lacking
        assert all(spec in said for spec in broken_rule or lacking)
        return
    assert not broken_rule
    assert not lacking
    compiled = {
        spec: (check.toolchain, check.major, check.harness, len(check.specs))
        for check in plan.checks
        for spec in check.specs
    }
    assert sum(len(check.specs) for check in plan.checks) == len(compiled)
    assert set(compiled) == {p.spec for p in ours}
    for package in ours:
        toolchain, major, harness, beside = compiled[package.spec]
        assert parts(toolchain) == derived(workspace, package)
        assert major == (package.majors[-1] if package.majors else None)
        assert harness is (package.harness and not package.majors)
        assert beside == 1 or not package.majors


@given(
    st.composite(draw_planned)().flatmap(
        lambda drawn: st.tuples(
            st.just(drawn[0]), broken(drawn[0].document()), st.just(drawn[1])
        )
    ),
    st.none() | st.binary(max_size=8),
    st.data(),
)
def test_any_account_is_planned_or_refused(
    drawn: tuple[Workspace, object, list[Entry]],
    noise: bytes | None,
    data: st.DataObject,
) -> None:
    """By name, whatever either document holds in the place of one value."""
    workspace, document, listing = drawn
    if not decoded.is_object(document):
        document = {"packages": document}
    other = data.draw(st.just(listing) | broken(listing))
    printed = json.dumps(other).encode() if noise is None else noise
    account = document
    plan = outcome(lambda: planned(workspace, account, printed))
    if isinstance(plan, mp.Plan):
        assert all(check.specs for check in plan.checks)
    else:
        assert str(plan)
