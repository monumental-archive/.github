"""Table tests for the MSRV verification plan (#820).

One row per branch of each guard, both directions: the state that must
produce a check and the nearest one that must not. The two the issue names
explicitly are here twice over — a promise the pins do not cover, and a pin
moved away from the promise — because "the declared minimum and the pinned
toolchain agree" is a claim that looks identical whether it was tested or
assumed.

What a member is built with is read from what real cargo printed
(`tests/testdata/SOURCE.md`), by the belt's own reader of it.
"""

import json
import re
import tempfile
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import cargo_workspace, decoded, findings, gate_surface, msrv_plan
from belt.tree import MISE
from tests.support.answering import Answer, Call, answering

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    # What each member is built with, by its spec.
    type Tree = Callable[[str], Counter[tuple[str, str]]]

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:msrv"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def member(
    name: str, promise: str | None = None, version: str = "1.3.1"
) -> dict[str, object]:
    """Build one workspace member as cargo metadata reports it.

    Returns:
        The package object, with `rust_version` present only when declared
        — cargo omits nothing, it reports null, and both are exercised.

    """
    return {
        "id": f"path+file:///w/{name}#{version}",
        "name": name,
        "version": version,
        "rust_version": promise,
    }


def private(name: str, promise: str | None = None) -> dict[str, object]:
    """Build one member that does not publish.

    Returns:
        The package object, `publish = false` as cargo reports it: `[]`.

    """
    return member(name, promise) | {"publish": []}


def metadata(
    *packages: dict[str, object],
    extra: tuple[dict[str, object], ...] = (),
) -> dict[str, object]:
    """Build a cargo metadata document whose members are the packages given.

    Returns:
        The document, with the packages given as `extra` beside them:
        dependencies, which cargo also reports and are not members.

    """
    return {
        "workspace_members": [pkg["id"] for pkg in packages],
        "packages": [*packages, *extra],
    }


def listed(*packages: dict[str, object]) -> Counter[tuple[str, str]]:
    """List packages as cargo_workspace.tree does.

    Returns:
        Each package's name and version, and how many are of it.

    """
    return Counter((str(pkg["name"]), str(pkg["version"])) for pkg in packages)


def inputs_of(
    doc: dict[str, object],
    listing: bytes = b"[]",
    floor: Path = Path(),
    tree: Tree | None = None,
) -> msrv_plan.Inputs:
    """Hand a workspace to the plan.

    `tree` says what each member is built with: every package of the
    document where a row gives none.

    Returns:
        The plan's inputs, the workspace's manifest the root's.

    """

    def everything(_spec: str) -> Counter[tuple[str, str]]:
        packages = decoded.as_array(doc.get("packages"), "packages")
        return listed(*(decoded.as_object(pkg, "package") for pkg in packages))

    return msrv_plan.Inputs(doc, tree or everything, listing, floor, "w/Cargo.toml")


def dependency(
    name: str, promise: str | None, version: str = "1.0.0"
) -> dict[str, object]:
    """Build one non-member package as cargo metadata reports it.

    Returns:
        The package object, its id registry-shaped.

    """
    return {
        "id": f"registry+https://github.com/rust-lang/crates.io-index#{name}@{version}",
        "name": name,
        "version": version,
        "rust_version": promise,
    }


def floor_file(debian: str) -> Path:
    """Write a floor file holding one Debian rustc package version.

    Returns:
        Its path.

    """
    path = Path(tempfile.mkdtemp()) / "rust-floor.toml"
    path.write_text(
        f'# renovate: debian-stable-rustc\ndebian_stable_rustc = "{debian}"\n'
    )
    return path


# Debian 13's, the floor the canon records today (#1850).
TRIXIE = "1.85.1+dfsg1-1+deb13u1"
# A floor at the promise the pin rows below were written for, so they
# keep testing the pin and nothing else.
PIN_ROWS_FLOOR = "1.82.0+dfsg3-1"


def pin(
    version: str, *, active: bool = True, installed: bool = True
) -> dict[str, object]:
    """Build one entry of `mise ls rust --json`.

    Returns:
        The entry, in the shape measured on mise 2026.8.3: every installed
        version is listed, and only the ones this repo's config asks for
        carry `active`.

    """
    return {"version": version, "active": active, "installed": installed}


def typed(packages: list[dict[str, object]]) -> list[msrv_plan.Package]:
    """Decode packages the way the check decodes cargo metadata.

    Returns:
        The packages.

    """
    return [msrv_plan.package(p, decoded.as_str(p["name"], "name")) for p in packages]


def two_minimums() -> tuple[dict[str, object], Tree]:
    """Build a workspace whose two members derive two different minimums.

    Returns:
        `a` at the pin rows' floor, and `b` at 1.90 because a dependency
        it is built with declares 1.90; and what each is built with.

    """
    a, b = member("a", "1.82"), member("b", "1.90")
    needs = dependency("needs", "1.90")
    built = {"a@1.3.1": listed(a), "b@1.3.1": listed(b, needs)}
    return metadata(a, b, extra=(needs,)), built.__getitem__


# Reading a bare version. Mutation: accept any length of parts.
def test_a_two_part_version_is_zero_padded() -> None:
    """The form every org Cargo.toml actually uses."""
    assert msrv_plan.parse_version("1.82") == (1, 82, 0)


def test_a_three_part_version_is_taken_as_written() -> None:
    """The form mise pins."""
    assert msrv_plan.parse_version("1.82.1") == (1, 82, 1)


def test_the_two_forms_of_the_same_minimum_are_equal() -> None:
    """The whole reason the comparison is not textual."""
    assert msrv_plan.parse_version("1.82") == msrv_plan.parse_version("1.82.0")


def test_a_channel_name_is_not_a_version() -> None:
    """The dated nightly every org Rust repo also pins."""
    assert msrv_plan.parse_version("nightly-2026-07-20") is None


def test_a_range_is_not_a_version() -> None:
    """A shape cargo does not accept must not be guessed at."""
    assert msrv_plan.parse_version(">=1.82") is None


def test_a_single_component_is_not_a_version() -> None:
    """`rust-version = "1"` names no toolchain to pin."""
    assert msrv_plan.parse_version("1") is None


def test_four_components_are_not_a_version() -> None:
    """Longer than cargo's grammar is unreadable, not truncatable."""
    assert msrv_plan.parse_version("1.82.0.1") is None


def test_a_suffixed_version_is_not_a_version() -> None:
    """`1.82.0-beta.1` is a channel, and cannot verify a promise."""
    assert msrv_plan.parse_version("1.82.0-beta.1") is None


def test_a_non_ascii_digit_is_not_a_version() -> None:
    """`1.2.²` passes str.isdigit, and int() refuses it (#1555)."""
    assert msrv_plan.parse_version("1.2.²") is None
    assert msrv_plan.parse_version("\u0661.82") is None


def test_more_digits_than_int_takes_are_not_a_version() -> None:
    """`int()` refuses a run past 4300 of them with a ValueError (#3666)."""
    assert msrv_plan.parse_version("1." + "9" * 4301) is None


# Which packages are the workspace's. Mutation: return all packages.
def test_a_dependency_is_not_a_member() -> None:
    """Every dependency has a rust-version; none is this repo's promise."""
    doc = metadata(
        member("edtf-core", "1.82"),
        extra=(dependency("serde", "1.31", "1.0.229"),),
    )
    assert [pkg.name for pkg in msrv_plan.members(doc)] == ["edtf-core"]


def test_an_empty_workspace_has_no_members() -> None:
    """A manifest cargo reports nothing for is not a silent pass."""
    assert msrv_plan.members({}) == []


# Grouping the members that publish.
def test_members_sharing_a_minimum_are_one_group() -> None:
    """The org shape: one rust-version in [workspace.package]."""
    groups, unreadable = msrv_plan.promises(
        typed([member("edtf-core", "1.82"), member("edtf-cli", "1.82")]),
    )
    assert unreadable == []
    assert groups == {(1, 82, 0): ["edtf-core@1.3.1", "edtf-cli@1.3.1"]}


def test_the_two_written_forms_land_in_one_group() -> None:
    """A member writing 1.82.0 promises what one writing 1.82 does."""
    groups, _unreadable = msrv_plan.promises(
        typed([member("a", "1.82"), member("b", "1.82.0")]),
    )
    assert list(groups) == [(1, 82, 0)]


def test_differing_minimums_are_separate_groups() -> None:
    """Each promise is verified at its own toolchain, never the other's."""
    groups, _unreadable = msrv_plan.promises(
        typed([member("a", "1.82"), member("b", "1.90")]),
    )
    assert sorted(groups) == [(1, 82, 0), (1, 90, 0)]


def test_a_member_declaring_nothing_is_not_checked() -> None:
    """No promise, nothing to keep — and no toolchain to demand."""
    groups, _unreadable = msrv_plan.promises(
        typed([member("a"), member("b", None)]),
    )
    assert groups == {}


def test_a_declaration_this_cannot_compare_is_refused() -> None:
    """Guessing would verify a promise the check never read."""
    _groups, unreadable = msrv_plan.promises(
        typed([member("a", "stable")]),
    )
    assert len(unreadable) == 1
    assert "stable" in unreadable[0]


def test_a_member_that_does_not_publish_is_in_no_group() -> None:
    """Whatever it declares, readable or not, no toolchain is owed for it."""
    groups, unreadable = msrv_plan.promises(
        typed([private("fuzz", "1.82"), private("odd", "stable"), member("a", "1.82")]),
    )
    assert (groups, unreadable) == ({(1, 82, 0): ["a@1.3.1"]}, [])


# Reading mise's pins. Mutation: count inactive entries as pinned.
def test_an_active_installed_pin_counts() -> None:
    """The ordinary state after `mise install`."""
    pinned, absent = msrv_plan.pins(msrv_plan.toolchains([pin("1.82.0")]))
    assert pinned == {(1, 82, 0): "1.82.0"}
    assert absent == []


def test_a_toolchain_installed_by_hand_is_not_a_pin() -> None:
    """It would pass on this laptop and be absent in CI."""
    pinned, absent = msrv_plan.pins(msrv_plan.toolchains([pin("1.82.0", active=False)]))
    assert pinned == {}
    assert absent == []


def test_a_declared_pin_that_is_not_installed_is_held_apart() -> None:
    """`cargo +1.82.0` would fail; the remedy is install, not edit."""
    pinned, absent = msrv_plan.pins(
        msrv_plan.toolchains([pin("1.82.0", installed=False)])
    )
    assert pinned == {}
    assert absent == ["1.82.0"]


def test_a_nightly_pin_is_not_an_msrv_candidate() -> None:
    """Every org Rust repo pins one; none of them verifies a minimum."""
    pinned, _absent = msrv_plan.pins(msrv_plan.toolchains([pin("nightly-2026-07-20")]))
    assert pinned == {}


def test_the_stable_pin_can_be_the_msrv_pin() -> None:
    """A repo whose minimum IS its build toolchain owes no second entry."""
    pinned, _absent = msrv_plan.pins(
        msrv_plan.toolchains([pin("1.97.1"), pin("nightly-2026-07-20")])
    )
    assert pinned == {(1, 97, 1): "1.97.1"}


# The whole check. Mutation: emit the plan even when nothing matched.
class Planner(Protocol):
    """What the `plan` fixture hands a row."""

    def __call__(
        self,
        doc: dict[str, object],
        listing: object,
        *,
        extensions: Sequence[tuple[gate_surface.Crate, int]] = ...,
        floor: str = ...,
        tree: Tree | None = ...,
    ) -> msrv_plan.Plan:
        """Plan one workspace."""
        ...


@pytest.fixture
def plan() -> Planner:
    """Plan one workspace against one toolchain listing (#2444).

    Returns:
        A function that plans the workspace `doc` against `listing`, as
        `mise ls rust --json` prints it (None: not JSON), and returns the
        plan, or raises the planner's refusal.

    """

    def planned(
        doc: dict[str, object],
        listing: object,
        *,
        extensions: Sequence[tuple[gate_surface.Crate, int]] = (),
        floor: str = PIN_ROWS_FLOOR,
        tree: Tree | None = None,
    ) -> msrv_plan.Plan:
        text = json.dumps(listing).encode() if listing is not None else b"{"
        inputs = inputs_of(doc, text, floor_file(floor), tree)
        return msrv_plan.checks(inputs, extensions)

    return planned


def extension(name: str, major: int) -> tuple[gate_surface.Crate, int]:
    """Name one pgrx extension at the major it is built at.

    Returns:
        The crate and its major, as rust_task.pgrx_pairs hands them.

    """
    crate = gate_surface.Crate(name, f"{name}@1.3.1", (major,), name)
    return crate, major


def plain(toolchain: str, *specs: str) -> msrv_plan.Check:
    """Name one check compiled with the gate's own features.

    Returns:
        The check.

    """
    return msrv_plan.Check(toolchain, specs, None)


def test_a_pinned_minimum_plans_one_check(plan: Planner) -> None:
    """The org's own shape: 1.82 declared, 1.82.0 pinned beside the stable."""
    planned = plan(
        metadata(member("edtf-core", "1.82"), member("edtf-cli", "1.82")),
        [pin("1.97.1"), pin("1.82.0"), pin("nightly-2026-07-20")],
    )
    want = (plain("1.82.0", "edtf-core@1.3.1", "edtf-cli@1.3.1"),)
    assert planned == msrv_plan.Plan(want)


def test_a_promise_no_pin_covers_is_red(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """Direction one: the state edtf is in today, before the pin lands."""
    with pytest.raises(findings.RefusedError) as refused:
        plan(
            metadata(member("edtf-core", "1.82")),
            [pin("1.97.1"), pin("nightly-2026-07-20")],
        )
    refused.value.write()
    out, err = capfd.readouterr()
    assert not out
    assert "Cargo.toml" in err
    assert "mise.rust.toml" in err
    assert "1.82.0" in err


def test_a_pin_moved_off_the_promise_is_red(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """Direction two: the pin bumped alone, which a green check would hide."""
    with pytest.raises(findings.RefusedError) as refused:
        plan(metadata(member("edtf-core", "1.82")), [pin("1.97.1"), pin("1.85.0")])
    refused.value.write()
    out, err = capfd.readouterr()
    assert not out
    assert "1.85.0" in err
    assert "the same toolchain" in err


def test_a_patch_apart_is_not_the_same_promise(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """1.82 promises 1.82.0; a green run at 1.82.1 answers nothing."""
    with pytest.raises(findings.RefusedError) as refused:
        plan(metadata(member("edtf-core", "1.82")), [pin("1.82.1")])
    refused.value.write()
    assert "1.82.0" in capfd.readouterr().err


def test_a_pin_that_is_not_installed_is_red_and_says_so(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """Otherwise the remedy printed would be an edit that changes nothing."""
    with pytest.raises(findings.RefusedError) as refused:
        plan(metadata(member("edtf-core", "1.82")), [pin("1.82.0", installed=False)])
    refused.value.write()
    assert "not installed" in capfd.readouterr().err


def test_a_harness_compiles_apart_from_its_group(plan: Planner) -> None:
    """One minimum, one marked member: its own check, the rest unmarked (#2930)."""
    harness = member("fuzz", "1.82") | {"metadata": {"cargo-fuzz": True}}
    planned = plan(
        metadata(member("a", "1.82"), harness, member("b", "1.82")), [pin("1.82.0")]
    )
    want = (
        plain("1.82.0", "a@1.3.1", "b@1.3.1"),
        msrv_plan.Check("1.82.0", ("fuzz@1.3.1",), None, harness=True),
    )
    assert planned == msrv_plan.Plan(want)


def test_a_harness_alone_at_its_minimum_plans_one_check(plan: Planner) -> None:
    """No other member shares its minimum: no empty check is planned."""
    harness = member("fuzz", "1.82") | {"metadata": {"cargo-fuzz": True}}
    planned = plan(metadata(harness), [pin("1.82.0")])
    want = (msrv_plan.Check("1.82.0", ("fuzz@1.3.1",), None, harness=True),)
    assert planned == msrv_plan.Plan(want)


def test_two_minimums_plan_two_checks(plan: Planner) -> None:
    """Each at its own pin; neither verified by the other's toolchain."""
    doc, tree = two_minimums()
    planned = plan(doc, [pin("1.82.0"), pin("1.90.0")], tree=tree)
    want = (plain("1.82.0", "a@1.3.1"), plain("1.90.0", "b@1.3.1"))
    assert planned == msrv_plan.Plan(want)


def test_one_uncovered_minimum_reds_the_whole_plan(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """A partial plan would compile half a promise and report success."""
    doc, tree = two_minimums()
    with pytest.raises(findings.RefusedError) as refused:
        plan(doc, [pin("1.82.0")], tree=tree)
    refused.value.write()
    assert not capfd.readouterr().out


def test_a_pgrx_member_is_checked_at_its_own_major(plan: Planner) -> None:
    """#813: --all-features cannot compile a crate whose features fight."""
    planned = plan(
        metadata(member("edtf-core", "1.82"), member("edtf-postgres", "1.82")),
        [pin("1.82.0")],
        extensions=[extension("edtf-postgres", 18)],
    )
    want = (
        plain("1.82.0", "edtf-core@1.3.1"),
        msrv_plan.Check("1.82.0", ("edtf-postgres@1.3.1",), 18),
    )
    assert planned == msrv_plan.Plan(want)


def test_a_workspace_of_nothing_but_an_extension_still_plans(plan: Planner) -> None:
    """No plain check is planned empty."""
    planned = plan(
        metadata(member("ext", "1.82")),
        [pin("1.82.0")],
        extensions=[extension("ext", 17)],
    )
    want = (msrv_plan.Check("1.82.0", ("ext@1.3.1",), 17),)
    assert planned == msrv_plan.Plan(want)


def test_a_declaration_this_cannot_compare_is_red(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """Refuse rather than verify a promise the check never read."""
    with pytest.raises(findings.RefusedError) as refused:
        plan(metadata(member("a", "stable")), [pin("1.97.1")])
    refused.value.write()
    said = (
        f"{TASK}: w/Cargo.toml: a declared minimum this check cannot compare\n"
        '  a@1.3.1 declares rust-version = "stable", which is not a bare version'
        " this check can pin a toolchain to\n"
    )
    assert capfd.readouterr() == ("", said)


def test_a_root_is_the_subject_of_each_finding_about_its_members(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """#2011: the rule, the pins, the unreadable and the failed name it."""
    root = "w/Cargo.toml"
    rows = {
        "a minimum is undeclared": (metadata(member("a")), [pin("1.82.0")]),
        "the declared minimum and the pinned toolchain disagree": (
            metadata(member("a", "1.82")),
            [pin("1.97.1")],
        ),
        "a declared minimum this check cannot compare": (
            metadata(member("a", "stable")),
            [pin("1.97.1")],
        ),
    }
    floor = floor_file(PIN_ROWS_FLOOR)
    for said, (doc, listing) in rows.items():
        inputs = inputs_of(doc, json.dumps(listing).encode(), floor)
        with pytest.raises(findings.RefusedError) as refused:
            msrv_plan.checks(inputs, ())
        refused.value.write()
        err = capfd.readouterr().err
        assert err.startswith(f"{TASK}: {root}: {said}"), err
    msrv_plan.compile_failed(root, "1.85.0", ["a@1", "b@2"])
    remedy = (
        f"{TASK}: {root}: a@1 b@2 failed to compile at 1.85.0,\n"
        "  the rust-version the rule derives\n"
        "  the crate may not raise it: the number is the higher of Debian\n"
        "  stable's rustc and the highest rust-version its normal and build\n"
        "  dependencies declare, and its own code never moves it\n"
        "  a dependency that fails to compile here declares less than it\n"
        "  needs, and is held back: keep the version it replaced, or choose\n"
        "  another, until it declares what it needs or the floor passes it\n"
    )
    assert capfd.readouterr() == ("", remedy)


def test_a_document_of_the_wrong_shape_is_red_by_where(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """A wrong-shaped account or listing is named, never a crash."""
    good = metadata(member("a", "1.82"))
    cases: tuple[tuple[dict[str, object], object, str], ...] = (
        (
            {"workspace_members": [1]},
            [pin("1.82.0")],
            "cargo metadata: workspace_members is not a list of strings",
        ),
        (
            {"workspace_members": ["x"], "packages": [1]},
            [pin("1.82.0")],
            "cargo metadata: packages[0] is not an object",
        ),
        (
            metadata(member("a", "1.82") | {"rust_version": 1.82}),
            [pin("1.82.0")],
            "cargo metadata: packages[0].rust_version is not a string",
        ),
        (
            metadata(member("a", "1.82") | {"publish": False}),
            [pin("1.82.0")],
            "cargo metadata: packages[0].publish is not a list",
        ),
        (good, {}, "`mise ls rust`: the listing is not a list"),
        (good, ["1.82.0"], "`mise ls rust`: listing[0] is not an object"),
    )
    for doc, listing, said in cases:
        with pytest.raises(findings.RefusedError) as refused:
            plan(doc, listing)
        refused.value.write()
        assert capfd.readouterr() == ("", f"{TASK}: {said}\n")


def test_a_toolchain_listing_that_is_not_json_is_red(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """No listing is not the same as no pins."""
    with pytest.raises(findings.RefusedError) as refused:
        plan(metadata(member("a", "1.82")), None)
    refused.value.write()
    said = (
        f"{TASK}: `mise ls rust` did not give JSON\n"
        "  Expecting property name enclosed in double quotes:"
        " line 1 column 2 (char 1)\n"
    )
    assert capfd.readouterr() == ("", said)


# A floor below what every recorded crate declares, so the derived number
# is always a dependency's and says which the member is built with.
LOW = msrv_plan.Floor((1, 60, 0), "1.60.0+dfsg1-1")
THE_FLOOR = "1.60: the floor: Debian stable's rustc is 1.60.0+dfsg1-1"
# What real cargo printed (testdata/SOURCE.md).
RECORDED = Path(__file__).parents[1] / "testdata"
EDGES = "cargo-1.100.1-edges"
WEAK = "cargo-1.100.1-weak-feature"


def derived(inputs: msrv_plan.Inputs, name: str, floor: msrv_plan.Floor = LOW) -> str:
    """Derive one member of a workspace, none of which declares its number.

    Returns:
        The number the rule derives for the member named, and why, as its
        finding says them.

    """
    workspace = msrv_plan.members(inputs.metadata)
    found = msrv_plan.derivations(inputs, workspace, floor)
    (line,) = (line for line in found if line.startswith(f"{name}@"))
    return line.partition("; the rule derives ")[2]


def recorded(directory: str) -> msrv_plan.Inputs:
    """Read a workspace from what real cargo printed for it.

    Returns:
        The plan's inputs, each member's listing read by the belt's own
        reader of `cargo tree`.

    """
    at = RECORDED / directory

    def cargo(call: Call) -> Answer:
        name = call.after("-p").removesuffix("@0.1.0")
        return Answer(out=(at / f"{name}.txt").read_bytes())

    def tree(spec: str) -> Counter[tuple[str, str]]:
        with answering(cargo):
            return cargo_workspace.tree([spec], "normal,build", "all")

    document = decoded.load_json((at / "metadata.json").read_bytes())
    return inputs_of(decoded.as_object(document, "cargo metadata"), tree=tree)


def test_a_crate_no_build_of_the_member_compiles_raises_no_number() -> None:
    """`dep` declares 1.99, and counts only where a feature turns it on (#4000).

    cargo 1.100.1: `cargo metadata --format-version 1 --locked
    --manifest-path Cargo.toml --features f`, and `cargo tree --locked -e
    normal,build --target all --prefix none --format {p} -p app@0.1.0
    --manifest-path Cargo.toml --features f`; then both
    under `--features use`. The feature `f` is `dep?/x`, and `use` is
    `dep:dep`. The locked graph has the edge from `app` to `dep` in both.
    """
    assert derived(recorded(f"{WEAK}/f"), "app") == THE_FLOOR
    assert derived(recorded(f"{WEAK}/use"), "app") == "1.99: `dep 0.1.0` requires it"


@pytest.mark.parametrize(
    ("name", "want"),
    [
        pytest.param("app", "1.90: `winonly 0.3.0` requires it", id="every kind"),
        pytest.param("windows", "1.90: `winonly 0.3.0` requires it", id="a platform's"),
        pytest.param("tool", THE_FLOOR, id="dev only"),
        pytest.param("renames", "1.80: `renamed 2.1.0` requires it", id="renamed"),
        pytest.param(
            "opts", "1.88: `optional 0.5.0` requires it", id="optional and on"
        ),
        pytest.param("builds", "1.86: `builder 0.9.0` requires it", id="build"),
        pytest.param("transits", "1.87: `deep 0.1.0` requires it", id="transitive"),
        pytest.param("both", "1.99: `devonly 4.0.0` requires it", id="normal and dev"),
        pytest.param("lacks", THE_FLOOR, id="one that declares nothing"),
        pytest.param("reaches", THE_FLOOR, id="a member, whose own is 1.85"),
        pytest.param("relays", "1.95: `via 1.0.0` requires it", id="a member's own"),
    ],
)
def test_each_kind_of_dependency_counts_where_a_build_compiles_it(
    name: str, want: str
) -> None:
    """Each crate of the recorded workspace declares a number of its own.

    So the derived one says which the member is built with. A renamed
    dependency is the package it is, a platform's is part of the promise
    to its users, a build script is compiled by the consumer's toolchain
    too, and a dev dependency, with what it needs, is no promise. A member
    reached through another lends its dependencies and never its number.
    """
    assert derived(recorded(EDGES), name) == want


APP = member("app", "1.85", "0.1.0")


def test_a_tie_names_the_same_dependency_every_run() -> None:
    """Two at the highest number: the lower name, whatever the order."""
    one, two = dependency("zeta", "1.90"), dependency("alpha", "1.90")
    for order in ((one, two), (two, one)):
        got = derived(inputs_of(metadata(APP, extra=order)), "app")
        assert got == "1.90: `alpha 1.0.0` requires it"


def test_the_floor_wins_a_tie_with_a_dependency() -> None:
    """The floor holds the number whatever the dependency says."""
    doc = metadata(APP, extra=(dependency("plain", "1.70"),))
    floor = msrv_plan.Floor((1, 70, 0), "1.70.0+dfsg1-1")
    want = "1.70: the floor: Debian stable's rustc is 1.70.0+dfsg1-1"
    assert derived(inputs_of(doc), "app", floor) == want


def test_a_reached_declaration_that_is_not_a_version_is_refused() -> None:
    """Cargo would not have accepted it; guessing would move the number."""
    doc = metadata(APP, extra=(dependency("odd", "1.x"),))
    with pytest.raises(decoded.UndecodableError) as refused:
        derived(inputs_of(doc), "app")
    assert str(refused.value) == (
        'odd 1.0.0 declares rust-version "1.x", which is not a bare version'
    )


def test_a_member_that_does_not_publish_is_never_asked_about() -> None:
    """Nothing is derived for it, so cargo is asked of the publisher alone."""
    asked: list[str] = []

    def tree(spec: str) -> Counter[tuple[str, str]]:
        asked.append(spec)
        return Counter()

    inputs = inputs_of(metadata(private("fuzz"), member("a")), tree=tree)
    msrv_plan.derivations(inputs, msrv_plan.members(inputs.metadata), LOW)
    assert asked == ["a@1.3.1"]


# Reading the floor file.
#
# Mutation: take the whole upstream version as the floor, patch and all
# (two rows red, two more in RuleTest).
def test_debian_stables_rustc_is_its_major_minor() -> None:
    """Debian 13's package: the revision and repack say nothing."""
    got = msrv_plan.read_floor(decoded.toml_file(floor_file(TRIXIE)))
    assert got == msrv_plan.Floor((1, 85, 0), TRIXIE)


@pytest.mark.parametrize(
    ("debian", "want"),
    [
        ("1:1.85.1+dfsg1-1", (1, 85, 0)),
        ("1.90.0~beta.1-1", (1, 90, 0)),
        ("1.85.1", (1, 85, 0)),
    ],
)
def test_the_forms_debian_writes_are_read(
    debian: str, want: tuple[int, int, int]
) -> None:
    """An epoch, a tilde, a bare upstream: all name one compiler."""
    text = f'debian_stable_rustc = "{debian}"'
    assert msrv_plan.read_floor(decoded.load_toml(text.encode())).version == want


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ('debian_stable_rustc = "1.85"', "not a Debian rustc"),
        ('debian_stable_rustc = "rustc-1.85.1"', "not a Debian rustc"),
        ('debian_stable_rustc = "1.85.1 trixie"', "not a Debian rustc"),
        ("rustc = 1", "debian_stable_rustc is not a string"),
        pytest.param(
            f'debian_stable_rustc = "1.{"9" * 4301}.0"',
            "not a Debian rustc",
            id="more digits than int() takes",
        ),
    ],
)
def test_what_is_not_a_rustc_package_version_is_refused(text: str, said: str) -> None:
    """A floor this cannot read must not become a floor of zero."""
    with pytest.raises(decoded.UndecodableError, match=said):
        msrv_plan.read_floor(decoded.load_toml(text.encode()))


def test_the_canon_floor_file_reads() -> None:
    """The tracked file itself, so a Renovate bump cannot break it."""
    table = decoded.toml_file(MISE / "rust-floor.toml")
    assert msrv_plan.read_floor(table).version >= (1, 85, 0)


def converted(promise: str, *deps: dict[str, object]) -> dict[str, object]:
    """Build one member and the dependencies it is built with.

    Returns:
        The metadata document.

    """
    return metadata(member("edtf-core", promise, "1.3.5"), extra=deps)


SERDE = dependency("serde_derive", "1.71", "1.0.228")
WASM_BINDGEN = dependency("wasm-bindgen", "1.81", "0.2.130")
PGRX = dependency("pgrx", "1.96", "0.19.3")


# The promise is exactly the derived number (#1850).


def test_promise_below_the_floor_is_a_finding(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """Before #1883 edtf promised 1.82, which no distribution ships."""
    with pytest.raises(findings.RefusedError) as refused:
        plan(converted("1.82", SERDE), [pin("1.82.0")], floor=TRIXIE)
    refused.value.write()
    out, err = capfd.readouterr()
    assert not out
    assert (
        "edtf-core@1.3.5 declares rust-version 1.82; the rule derives 1.85: "
        f"the floor: Debian stable's rustc is {TRIXIE}"
    ) in err
    assert "never chosen" in err
    assert "missing_const_for_fn" in err


def test_promise_above_the_floor_with_no_dependency_reason_is_a_finding(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """release-lab before #1883: 1.97 for a crate needing 1.81."""
    with pytest.raises(findings.RefusedError) as refused:
        plan(converted("1.97", WASM_BINDGEN), [pin("1.97.0")], floor=TRIXIE)
    refused.value.write()
    out, err = capfd.readouterr()
    assert not out
    assert "declares rust-version 1.97; the rule derives 1.85: the floor" in err


def test_promise_raised_by_a_dependency_passes_and_names_it(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """lab-pg: 1.96 because pgrx 0.19.3 declares it, and says so."""
    planned = plan(converted("1.96", SERDE, PGRX), [pin("1.96.0")], floor=TRIXIE)
    assert planned == msrv_plan.Plan((plain("1.96.0", "edtf-core@1.3.5"),))
    with pytest.raises(findings.RefusedError) as refused:
        plan(converted("1.85", SERDE, PGRX), [pin("1.85.0")], floor=TRIXIE)
    refused.value.write()
    err = capfd.readouterr().err
    assert "the rule derives 1.96: `pgrx 0.19.3` requires it" in err


def test_promise_at_the_floor_passes(plan: Planner) -> None:
    """The edtf crates after #1883: 1.85, every dependency declaring less."""
    planned = plan(
        converted("1.85", SERDE, WASM_BINDGEN), [pin("1.85.0")], floor=TRIXIE
    )
    assert planned == msrv_plan.Plan((plain("1.85.0", "edtf-core@1.3.5"),))


def test_compile_failure_at_the_derived_number_names_the_rule(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Item 4: the red is the rule working, and the remedy says so."""
    msrv_plan.compile_failed("", "1.85.0", ["edtf-core@1.3.5"])
    said = capfd.readouterr().err
    assert "edtf-core@1.3.5 failed to compile at 1.85.0," in said
    assert "the rust-version the rule derives" in said
    assert "the crate may not raise it" in said
    assert "declares less than it\n  needs, and is held back" in said


def test_a_member_declaring_another_number_is_red_before_any_compile(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """#1909: the rule holds the number before the plan compiles anything."""
    with pytest.raises(findings.RefusedError) as refused:
        plan(converted("1.82"), [pin("1.85.0")], floor=TRIXIE)
    refused.value.write()
    out, err = capfd.readouterr()
    assert not out
    assert (
        "edtf-core@1.3.5 declares rust-version 1.82; the rule derives 1.85: "
        f"the floor: Debian stable's rustc is {TRIXIE}"
    ) in err


def test_a_member_declaring_nothing_is_red_at_the_floor(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """#1909: leaving the field out is not a way to make no promise."""
    doc = metadata(member("edtf-core", "1.85", "1.3.5"), member("app"), extra=(SERDE,))
    with pytest.raises(findings.RefusedError) as refused:
        plan(doc, [pin("1.85.0")], floor=TRIXIE)
    refused.value.write()
    out, err = capfd.readouterr()
    assert not out
    assert (
        "app@1.3.1 declares no rust-version; the rule derives 1.85: the floor: "
        f"Debian stable's rustc is {TRIXIE}"
    ) in err
    assert "edtf-core" not in err
    assert "a crate declaring none included" in err


def test_a_member_declaring_nothing_is_red_at_its_dependency(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """#1909: the number named is the derived one, dependency and all."""
    with pytest.raises(findings.RefusedError) as refused:
        plan(converted("", SERDE, PGRX), [pin("1.96.0")], floor=TRIXIE)
    refused.value.write()
    out, err = capfd.readouterr()
    assert not out
    assert (
        "edtf-core@1.3.5 declares no rust-version; the rule derives 1.96: "
        "`pgrx 0.19.3` requires it"
    ) in err


def test_a_workspace_declaring_nothing_is_red_per_member(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """#1909: once the skip "no crate declares rust-version"."""
    with pytest.raises(findings.RefusedError) as refused:
        plan(
            metadata(member("stele-core"), member("stele-cli")),
            [pin("1.97.1")],
            floor=TRIXIE,
        )
    refused.value.write()
    out, err = capfd.readouterr()
    assert not out
    said = [line for line in err.splitlines() if "declares no" in line]
    assert said == [
        f"  {name}@1.3.1 declares no rust-version; the rule derives 1.85: "
        f"the floor: Debian stable's rustc is {TRIXIE}"
        for name in ("stele-core", "stele-cli")
    ]


# Who is held (#2953): a member that publishes declares the derived
# number, and one that does not declares none.
def test_a_member_that_does_not_publish_and_declares_none_is_no_finding(
    plan: Planner,
) -> None:
    """Nobody outside the repository compiles it: it owes no number."""
    planned = plan(
        metadata(private("fuzz"), member("edtf-core", "1.85")),
        [pin("1.85.0")],
        floor=TRIXIE,
    )
    assert planned == msrv_plan.Plan((plain("1.85.0", "edtf-core@1.3.1"),))


def test_a_member_that_does_not_publish_and_declares_a_minimum_is_a_finding(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """Even the number the rule would derive for a crate that publishes."""
    with pytest.raises(findings.RefusedError) as refused:
        plan(metadata(private("fuzz", "1.85")), [pin("1.85.0")], floor=TRIXIE)
    refused.value.write()
    out, err = capfd.readouterr()
    assert not out
    assert err.splitlines()[:2] == [
        (
            f"{TASK}: w/Cargo.toml: a minimum is undeclared or differs from the one"
            " the rule derives"
        ),
        (
            "  fuzz@1.3.1 declares rust-version 1.85 and does not publish: it promises"
            " a minimum to nobody; remove the line"
        ),
    ]


def test_a_workspace_that_publishes_nothing_plans_no_check(plan: Planner) -> None:
    """iiif-server's shape: the stable pin alone is enough."""
    doc = metadata(private("iiif-core"), private("iiif-server"))
    assert plan(doc, [pin("1.100.1")], floor=TRIXIE) == msrv_plan.Plan(())


def test_a_publishing_member_is_held_beside_one_that_is_not(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """The one finding is the publisher's, a named registry's included."""
    core = member("edtf-core", "1.82") | {"publish": ["mine"]}
    with pytest.raises(findings.RefusedError) as refused:
        plan(metadata(private("fuzz"), core), [pin("1.82.0")], floor=TRIXIE)
    refused.value.write()
    out, err = capfd.readouterr()
    assert not out
    assert [line for line in err.splitlines() if "@" in line] == [
        (
            "  edtf-core@1.3.1 declares rust-version 1.82; the rule derives 1.85: "
            f"the floor: Debian stable's rustc is {TRIXIE}"
        )
    ]


def test_a_member_reached_through_another_lends_no_number(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """lab-cli reaches lab-core; only lab-core's dependencies count.

    Here the reached member promises 1.99 and nothing it reaches
    declares more than the floor, so it is the one finding: were its
    own number counted, app would derive 1.99 and be a second.
    """
    doc = metadata(member("app", "1.85"), member("ext", "1.99"))
    with pytest.raises(findings.RefusedError) as refused:
        plan(doc, [pin("1.85.0")], floor=TRIXIE)
    refused.value.write()
    out, err = capfd.readouterr()
    assert not out
    assert "ext@1.3.1 declares rust-version 1.99; the rule derives" in err
    assert "app@" not in err


def test_an_unreadable_floor_file_is_red_and_named(
    capfd: pytest.CaptureFixture[str], plan: Planner
) -> None:
    """No floor is not a floor of zero."""
    with pytest.raises(findings.RefusedError) as refused:
        plan(converted("1.85"), [pin("1.85.0")], floor="1.85")
    refused.value.write()
    err = capfd.readouterr().err
    assert re.search(r": /\S+: debian_stable_rustc = .* is not a Debian", err), err


ODD = dependency("odd", "1.70")


@pytest.mark.parametrize(
    ("doc", "said"),
    [
        ([], "cargo metadata is not an object"),
        ({"packages": 1}, "packages is not a list"),
        ({"packages": [{}, 1]}, "packages[0].name is not a string"),
        ({"packages": [ODD, 1]}, "packages[1] is not an object"),
        ({"packages": [ODD | {"version": 1}]}, "packages[0].version is not a string"),
        ({"packages": [ODD | {"id": None}]}, "packages[0].id is not a string"),
    ],
)
def test_members_of_the_wrong_shape_are_refused_by_where(
    doc: object, said: str
) -> None:
    """Every field read of a package is named where it is not cargo's shape."""
    with pytest.raises(decoded.UndecodableError) as refused:
        msrv_plan.members(doc)
    assert str(refused.value) == said


def test_an_entry_with_no_version_reads_as_none() -> None:
    """Each field is read by truth or as text, a missing one as nothing."""
    assert msrv_plan.toolchains([{}]) == [
        msrv_plan.Toolchain("", active=False, installed=False)
    ]


def test_every_pin_after_one_that_is_not_is_read() -> None:
    """An entry that is not an active bare version does not end the reading."""
    listing = msrv_plan.toolchains([
        pin("1.80.0", active=False),
        pin("nightly-2026-07-20"),
        pin("1.82.0"),
        pin("1.83.0", installed=False),
    ])
    pinned, absent = msrv_plan.pins(listing)
    assert (pinned, absent) == ({(1, 82, 0): "1.82.0"}, ["1.83.0"])


def test_promises_read_every_member_after_one_they_skip() -> None:
    """Each member is judged on its own, in order, named exactly."""
    groups, unreadable = msrv_plan.promises(
        typed([
            member("none"),
            member("odd", "stable"),
            member("odder", "1.x"),
            member("a", "1.82"),
        ]),
    )
    assert groups == {(1, 82, 0): ["a@1.3.1"]}
    assert unreadable == [
        (
            f'{name}@1.3.1 declares rust-version = "{said}", which is not a bare'
            " version this check can pin a toolchain to"
        )
        for name, said in (("odd", "stable"), ("odder", "1.x"))
    ]


@pytest.mark.parametrize(
    ("pinned", "have"),
    [([], "no bare version at all"), (["1.97.1", "1.85.0"], "1.85.0, 1.97.1")],
)
def test_the_remedy_names_both_files(pinned: list[str], have: str) -> None:
    """The promise and every pin, sorted, then the two ways to mend it."""
    assert msrv_plan.remedy((1, 82, 0), ["a@1", "b@2"], pinned) == [
        "Cargo.toml promises rust-version 1.82.0: a@1, b@2",
        f"mise.rust.toml pins rust: {have}",
        "  add the MSRV toolchain beside the stable pin:",
        '    { version = "1.82.0", profile = "minimal" }',
        "  or change Cargo.toml's rust-version to the version this repo pins —",
        "  whichever is edited, the two must name the same toolchain",
    ]


def test_every_uncovered_minimum_is_named_with_every_absent_pin(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One finding for the whole plan: each group's remedy, then the absent."""
    listing = [pin("1.85.0", installed=False), pin("1.86.0", installed=False)]
    with pytest.raises(findings.RefusedError) as refused:
        msrv_plan.plan(
            {(1, 82, 0): ["a@1"], (1, 90, 0): ["b@1"]},
            msrv_plan.toolchains(listing),
            msrv_plan.Apart({}, ()),
            "w/Cargo.toml",
        )
    refused.value.write()
    lines = [
        *msrv_plan.remedy((1, 82, 0), ["a@1"], ["1.85.0", "1.86.0"]),
        *msrv_plan.remedy((1, 90, 0), ["b@1"], ["1.85.0", "1.86.0"]),
        "(1.85.0, 1.86.0 is pinned but not installed)",
    ]
    assert capfd.readouterr() == (
        "",
        f"{TASK}: w/Cargo.toml: the declared minimum and the pinned toolchain"
        " disagree\n" + "".join(f"  {line}\n" for line in lines),
    )


def test_the_rule_finding_says_how_the_number_is_derived(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each member that differs, then the remedy, under the manifest."""
    doc = converted("1.82", SERDE)
    with pytest.raises(findings.RefusedError) as refused:
        msrv_plan.rule(inputs_of(doc, floor=floor_file(TRIXIE)), msrv_plan.members(doc))
    refused.value.write()
    said = (
        f"{TASK}: w/Cargo.toml: a minimum is undeclared or differs from the one"
        " the rule derives\n"
        "  edtf-core@1.3.5 declares rust-version 1.82; the rule derives 1.85:"
        f" the floor: Debian stable's rustc is {TRIXIE}\n"
        "  declare each rust-version in Cargo.toml as exactly the number\n"
        "  derived, a crate declaring none included, and the MSRV pin in\n"
        "  mise.rust.toml to match it\n"
        "  declare none for a crate that does not publish (publish = false)\n"
        "  the number is derived, never chosen: the higher of Debian stable's\n"
        "  rustc (mise/rust-floor.toml in the canon) and the highest\n"
        "  rust-version the crate's normal and build dependencies declare;\n"
        "  a crate's own code never raises it\n"
        "  raising it past 1.83 turns on clippy's MSRV-gated lints\n"
        "  (missing_const_for_fn): fix what they find in code, never suppress\n"
    )
    assert capfd.readouterr() == ("", said)


def test_the_rule_names_what_it_could_not_read(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The floor file by its path and why; a declaration as cargo metadata."""
    doc = converted("1.85", dependency("odd", "1.x"))
    floor = floor_file("1.85")
    with pytest.raises(findings.RefusedError) as refused:
        msrv_plan.rule(inputs_of(doc, floor=floor), msrv_plan.members(doc))
    refused.value.write()
    said = (
        f'{TASK}: {floor}: debian_stable_rustc = "1.85" is not'
        " a Debian rustc package version\n"
    )
    assert capfd.readouterr() == ("", said)
    with pytest.raises(findings.RefusedError) as refused:
        msrv_plan.rule(inputs_of(doc, floor=floor_file(TRIXIE)), msrv_plan.members(doc))
    refused.value.write()
    said = (
        f'{TASK}: cargo metadata: odd 1.0.0 declares rust-version "1.x", which is'
        " not a bare version\n"
    )
    assert capfd.readouterr() == ("", said)
