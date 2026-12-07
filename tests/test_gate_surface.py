"""Table tests for the gate's crate surface (#813).

One row per branch of each guard, both directions: the state that must be
compiled and the nearest one that must not, the stub that constrains the
gate and the one that does not. The invariant is planted both ways —
a published crate held out of the gate, and the same crate with the
exclusion gone — because "the gate compiles what the publish path builds"
is a claim that looks identical whether it was checked or assumed, which
is precisely how edtf's v1.3.0 reached ten red publish jobs.
"""

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, gate_surface
from belt.testing.typed_pytest import fixture

if TYPE_CHECKING:
    from collections.abc import Callable

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:gate-surface"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


ROOT = "/w"

# What a row expects, named so each carries its element type.
NOTHING: list[object] = []
NONE_BUILT: set[str] = set()


def member(
    name: str,
    *,
    features: dict[str, list[str]] | None = None,
    pgrx: bool = False,
    directory: str | None = None,
) -> dict[str, object]:
    """Build one workspace member as cargo metadata reports it.

    Returns:
        The package object, with the `pgrx` dependency present only when
        asked for — the two halves of the pgrx test are set separately so
        each can be exercised without the other.

    """
    where = directory if directory is not None else f"crates/{name}"
    return {
        "id": f"path+file://{ROOT}/{where}#1.3.1",
        "name": name,
        "version": "1.3.1",
        "features": features or {},
        "dependencies": [{"name": "pgrx"}] if pgrx else [{"name": "serde"}],
        "manifest_path": f"{ROOT}/{where}/Cargo.toml",
    }


def metadata(
    *packages: dict[str, object], foreign: dict[str, object] | None = None
) -> dict[str, object]:
    """Build a cargo metadata document whose members are the packages given.

    Returns:
        The document, optionally carrying a package that is NOT a member.

    """
    every: list[object] = list(packages)
    if foreign is not None:
        every.append(foreign)
    return {
        "workspace_root": ROOT,
        "workspace_members": [pkg["id"] for pkg in packages],
        "packages": every,
    }


def stub(*lines: str) -> Path:
    """Write a publish stub into a temporary tree.

    Returns:
        Its path.

    """
    path = Path(tempfile.mkdtemp()) / "publish.yml"
    path.write_text("\n".join(lines) + "\n")
    return path


def majors_of(pkg: dict[str, object]) -> list[int]:
    """Decode a package and read its majors.

    Returns:
        What `majors` reads from the decoded package.

    """
    return gate_surface.majors(gate_surface.package(pkg))


def directory_of(pkg: dict[str, object], root: str) -> str:
    """Decode a package and locate it.

    Returns:
        What `directory` reads from the decoded package.

    """
    return gate_surface.directory(gate_surface.package(pkg), root)


def crate(name: str, majors: tuple[int, ...] = ()) -> gate_surface.Crate:
    """Build one crate of the shared three-crate workspace's surface.

    Returns:
        The crate `published` and `invariant` consume.

    """
    return gate_surface.Crate(
        name, f"{name}@1.3.1", majors, f"crates/{name}", excluded=False
    )


PG_FEATURES: dict[str, list[str]] = {
    "pg15": [],
    "pg16": [],
    "pg17": [],
    "pg18": [],
    "pg_test": [],
}


# Deriving a pgrx extension. Mutation: drop the dependency half.
def test_the_dependency_and_the_features_together() -> None:
    """The org shape: edtf-postgres exactly."""
    majors: list[int] = [15, 16, 17, 18]
    assert majors_of(member("ext", features=PG_FEATURES, pgrx=True)) == majors


def test_features_without_the_dependency_are_not_pgrx() -> None:
    """A crate may name a feature `pg17` and never touch pgrx."""
    assert majors_of(member("ext", features=PG_FEATURES, pgrx=False)) == NOTHING


def test_the_dependency_without_features_is_not_an_extension() -> None:
    """A crate that merely depends on pgrx declares no majors."""
    assert majors_of(member("ext", pgrx=True)) == NOTHING


def test_pg_test_is_not_a_major() -> None:
    """Pgrx's own harness switch would otherwise become a Postgres."""
    majors: list[int] = [17]
    assert (
        majors_of(
            member("ext", features={"pg17": [], "pg_test": []}, pgrx=True),
        )
        == majors
    )


def test_only_the_majors_declared_are_returned() -> None:
    """A repo that drops a major must not have the gate keep it."""
    majors: list[int] = [17, 18]
    assert (
        majors_of(
            member("ext", features={"pg17": [], "pg18": []}, pgrx=True),
        )
        == majors
    )


def test_the_majors_come_back_ascending() -> None:
    """Declaration order in a manifest is not a promise."""
    majors: list[int] = [15, 16, 18]
    assert (
        majors_of(
            member("ext", features={"pg18": [], "pg15": [], "pg16": []}, pgrx=True),
        )
        == majors
    )


# Which packages are the workspace's. Mutation: return all packages.
def test_a_dependency_is_not_a_member() -> None:
    """Pgrx itself is in `packages`, and is not this repo's crate."""
    doc = metadata(
        member("edtf-core"),
        foreign={
            "id": "registry+pgrx#0.19.2",
            "name": "pgrx",
            "version": "0.19.2",
            "features": PG_FEATURES,
            "dependencies": [{"name": "pgrx"}],
            "manifest_path": "/elsewhere/Cargo.toml",
        },
    )
    names = [pkg.name for pkg in gate_surface.members(gate_surface.metadata(doc))]
    only: list[str] = ["edtf-core"]
    assert names == only


# Locating a member. Mutation: return the absolute manifest path.
def test_a_member_resolves_relative_to_the_workspace() -> None:
    """The form the publish stub writes."""
    assert directory_of(member("ext"), ROOT) == "crates/ext"


def test_a_member_outside_the_root_resolves_to_nothing() -> None:
    """A path dependency elsewhere on disk is not a stub's crate-dir."""
    odd = member("ext")
    odd["manifest_path"] = "/somewhere/else/Cargo.toml"
    assert not directory_of(odd, ROOT)


def test_no_workspace_root_locates_nothing() -> None:
    """A manifest path is read against the root, never alone."""
    odd = member("ext")
    odd["manifest_path"] = "crates/ext/Cargo.toml"
    assert not directory_of(odd, "")


# Reading the stub. Mutation: accept an empty value as a scalar.
def test_the_keys_this_check_reads() -> None:
    """The canonical shape, edtf's own, among the keys it does not read."""
    found, unreadable = gate_surface.stub_inputs(
        "jobs:\n"
        "  publish:\n"
        "    uses: x\n"
        "    with:\n"
        "      version: 1.3.1\n"
        "      classes: rust-crate,pgrx-extension\n"
        "\n"
        "      # the extension is built by its own class\n"
        "      exclude: edtf-postgres\n"
        "\textension-crate-dir: crates/edtf-postgres\n"
        "      pg-majors: 15,16\n"
        "    secrets: inherit\n",
    )
    assert unreadable == NOTHING
    want: dict[str, str] = {
        "classes": "rust-crate,pgrx-extension",
        "exclude": "edtf-postgres",
        "extension-crate-dir": "crates/edtf-postgres",
        "pg-majors": "15,16",
    }
    assert found == want


def test_a_key_before_any_with_is_not_an_input() -> None:
    """Only what follows a `with:` line is read."""
    found, _unreadable = gate_surface.stub_inputs(
        "  exclude: x\n    with:\n      classes: rust-crate\n",
    )
    want: dict[str, str] = {"classes": "rust-crate"}
    assert found == want


def test_a_comment_is_not_a_value() -> None:
    """The stubs are more comment than code."""
    found, _unreadable = gate_surface.stub_inputs(
        "    with:\n"
        "      # classes: this-is-prose\n"
        "      classes: rust-crate  # and a trailing reason # with a second mark\n",
    )
    assert found["classes"] == "rust-crate"


def test_keys_after_the_block_are_not_inputs() -> None:
    """`permissions:` sits at the same level and says nothing here."""
    found, _unreadable = gate_surface.stub_inputs(
        "    with:\n      classes: rust-crate\npermissions:\n  exclude: not-an-input\n",
    )
    assert found.get("exclude") is None


def test_an_empty_value_is_refused() -> None:
    """A block value is a publish surface this cannot read; the rest is read."""
    found, unreadable = gate_surface.stub_inputs(
        "    with:\n      classes:\n        - rust-crate\n      exclude: b\n",
    )
    assert unreadable == [
        (
            "classes: is empty or not a scalar — this check reads the stub's"
            " inputs as written, and cannot read a block value"
        )
    ]
    want: dict[str, str] = {"exclude": "b"}
    assert found == want


@pytest.mark.parametrize(
    ("written", "value"),
    [('"rust-crate"', "rust-crate"), ("'crates/libX'", "crates/libX")],
)
def test_quotes_are_not_part_of_the_value(written: str, value: str) -> None:
    """YAML permits them; the comparison must not see them."""
    found, _unreadable = gate_surface.stub_inputs(
        f"    with:\n      crate-dir: {written}\n",
    )
    assert found["crate-dir"] == value


# Which crates get built. Mutation: ignore the stub's `exclude`.
def surface() -> list[gate_surface.Crate]:
    """Build the three-crate workspace these rows share.

    Returns:
        The surface `published` consumes.

    """
    return [crate("core"), crate("wasm"), crate("ext", (17,))]


def test_the_workspace_classes_take_every_member() -> None:
    """rust-crate publishes the workspace, not a named list."""
    built: set[str] = {"core", "wasm", "ext"}
    assert gate_surface.published({"classes": "rust-crate"}, surface()) == built


def test_the_stub_exclusion_removes_a_crate() -> None:
    """Edtf's own: the extension is not a crate-class artifact."""
    built: set[str] = {"core", "wasm"}
    assert (
        gate_surface.published(
            {"classes": "rust-crate", "exclude": "ext"},
            surface(),
        )
        == built
    )


def test_the_extension_class_puts_it_back() -> None:
    """Excluded from the crate jobs, built by the extension jobs."""
    built: set[str] = {"core", "wasm", "ext"}
    assert (
        gate_surface.published(
            {
                "classes": "rust-crate,pgrx-extension",
                "exclude": "ext",
                "extension-crate-dir": "crates/ext",
            },
            surface(),
        )
        == built
    )


def test_the_wasm_class_names_its_crate_by_directory() -> None:
    """crate-dir, not a package name."""
    built: set[str] = {"wasm"}
    assert (
        gate_surface.published(
            {"classes": "wasm-npm", "crate-dir": "crates/wasm"},
            surface(),
        )
        == built
    )


def test_a_directory_written_with_a_slash_names_its_crate() -> None:
    """`crates/wasm/` is the directory cargo reports as `crates/wasm`."""
    built: set[str] = {"wasm"}
    assert (
        gate_surface.published(
            {"classes": "wasm-npm", "crate-dir": "crates/wasm/"},
            surface(),
        )
        == built
    )


def test_only_the_slashes_are_stripped_from_a_directory() -> None:
    """`XML/` names the crate in `XML`: its letters stay as written."""
    crates = [
        *surface(),
        gate_surface.Crate("xml", "xml@1.3.1", (), "XML", excluded=False),
    ]
    built: set[str] = {"xml"}
    assert (
        gate_surface.published({"classes": "wasm-npm", "crate-dir": "XML/"}, crates)
        == built
    )


def test_an_absent_crate_dir_is_publish_ymls_default() -> None:
    """`crate-dir` defaults to `.`: the crate at the workspace root."""
    crates = [
        *surface(),
        gate_surface.Crate("root", "root@1.3.1", (), ".", excluded=False),
        gate_surface.Crate("lost", "lost@1.3.1", (), "", excluded=False),
    ]
    built: set[str] = {"root"}
    assert gate_surface.published({"classes": "wasm-npm"}, crates) == built


def test_an_absent_extension_crate_dir_builds_nothing() -> None:
    """An empty `extension-crate-dir` is refused by its build, not guessed."""
    crates = [
        *surface(),
        gate_surface.Crate("lost", "lost@1.3.1", (17,), "", excluded=False),
    ]
    assert gate_surface.published({"classes": "pgrx-extension"}, crates) == NONE_BUILT


def test_classes_that_build_no_crate_constrain_nothing() -> None:
    """A repo publishing only an image or an archive."""
    assert (
        gate_surface.published(
            {"classes": "oci-image,source-archive"},
            surface(),
        )
        == NONE_BUILT
    )


class InvariantTest:
    """The check itself. Mutation: report a finding only when built is empty."""

    def __init__(self) -> None:
        """Build the stub every row here shares."""
        self.surface = surface()
        self.stub = stub(
            "    with:",
            "      classes: rust-crate,pgrx-extension",
            "      exclude: ext",
            "      extension-crate-dir: crates/ext",
            "      pg-majors: 17",
        )


@fixture
def invariant_test() -> InvariantTest:
    """Give each row its own InvariantTest.

    Returns:
        The row's InvariantTest.

    """
    return InvariantTest()


def test_a_published_crate_held_out_of_the_gate_is_a_finding(
    invariant_test: InvariantTest,
) -> None:
    """Edtf as it stands: the defect this issue exists for."""
    findings = gate_surface.invariant(
        invariant_test.stub, invariant_test.surface, {"ext"}
    )
    assert len(findings) == 1
    assert "ext@1.3.1" in findings[0]
    assert "CLIPPY_EXCLUDE" in findings[0]


def test_the_same_tree_with_the_exclusion_gone_is_clean(
    invariant_test: InvariantTest,
) -> None:
    """The other direction, which is what this PR leaves behind."""
    assert (
        gate_surface.invariant(invariant_test.stub, invariant_test.surface, set())
        == NOTHING
    )


def test_an_unpublished_crate_may_be_held_out(invariant_test: InvariantTest) -> None:
    """CLIPPY_EXCLUDE stays legal for a crate the release does not build.

    Note what this row had to do to be true: a `rust-crate` stub
    publishes EVERY workspace member, so the only crate the gate may
    hold out is one the stub excludes too. That is the invariant
    biting, not a quirk of the fixture.
    """
    surface = [*invariant_test.surface, crate("bench")]
    both = stub(
        "    with:",
        "      classes: rust-crate,pgrx-extension",
        "      exclude: ext,bench",
        "      extension-crate-dir: crates/ext",
        "      pg-majors: 17",
    )
    assert gate_surface.invariant(both, surface, {"bench"}) == NOTHING


def test_a_stub_claiming_fewer_majors_than_the_crate_is_a_finding(
    invariant_test: InvariantTest,
) -> None:
    """The features are what cargo compiles; the stub is the copy."""
    thin = stub(
        "    with:",
        "      classes: pgrx-extension",
        "      extension-crate-dir: crates/ext",
        "      pg-majors: 15,17",
    )
    findings = gate_surface.invariant(thin, invariant_test.surface, set())
    assert findings == [
        (
            "ext@1.3.1 declares features for 17 and the stub publishes pg-majors:"
            " 15,17 — the features are what cargo compiles, so the stub is the one"
            " that is wrong"
        )
    ]


@pytest.mark.usefixtures("invariant_test")
def test_spaces_in_the_stub_major_list_are_not_a_disagreement() -> None:
    """`15, 17` and `15,17` are the same claim."""
    spaced = stub(
        "    with:",
        "      classes: pgrx-extension",
        "      extension-crate-dir: crates/ext",
        "      pg-majors: 15, 17",
    )
    assert gate_surface.invariant(spaced, [crate("ext", (15, 17))], set()) == NOTHING


@pytest.mark.usefixtures("invariant_test")
def test_a_stub_with_no_classes_builds_nothing() -> None:
    """No class requested: no crate is built, so none can be held out."""
    bare = stub("    with:", "      exclude: ext")
    assert gate_surface.invariant(bare, surface(), {"ext"}) == NOTHING


@pytest.mark.usefixtures("invariant_test")
def test_stated_majors_the_mapping_pins_are_clean() -> None:
    """Features equal to the stub, every major served by the canon."""
    surface = [crate("ext", (15, 16, 17, 18))]
    full = stub(
        "    with:",
        "      classes: pgrx-extension",
        "      extension-crate-dir: crates/ext",
        "      pg-majors: 15,16,17,18",
    )
    assert gate_surface.invariant(full, surface, set()) == NOTHING


def test_stub_without_pg_majors_is_a_finding(invariant_test: InvariantTest) -> None:
    """No default matrix: an unstated request is not built at a guess."""
    bare = stub(
        "    with:",
        "      classes: pgrx-extension",
        "      extension-crate-dir: crates/ext",
    )
    findings = gate_surface.invariant(bare, invariant_test.surface, set())
    assert findings == [
        (
            f"{bare} requests pgrx-extension and states no pg-majors — the input"
            " has no default; state the majors the crate's pgNN features declare"
        )
    ]


@pytest.mark.usefixtures("invariant_test")
def test_the_extension_among_other_classes_states_its_majors() -> None:
    """`pgrx-extension` is one class of a list, read item by item."""
    listed = stub(
        "    with:",
        "      classes: rust-crate, pgrx-extension",
        "      exclude: ext",
        "      extension-crate-dir: crates/ext",
    )
    findings = gate_surface.invariant(listed, surface(), set())
    assert findings == [
        (
            f"{listed} requests pgrx-extension and states no pg-majors — the input"
            " has no default; state the majors the crate's pgNN features declare"
        )
    ]


@pytest.mark.usefixtures("invariant_test")
def test_declared_major_without_base_image_is_a_finding() -> None:
    """A major the canon does not serve is the gate's red, not the tag's."""
    surface = [crate("ext", (13, 17))]
    retired = stub(
        "    with:",
        "      classes: pgrx-extension",
        "      extension-crate-dir: crates/ext",
        "      pg-majors: 13,17",
    )
    findings = gate_surface.invariant(retired, surface, set())
    assert findings == [
        (
            "ext@1.3.1 declares features for 13,17, and the release would refuse"
            " it: pg13 has no digest-pinned base image in"
            " docker/pgrx-base-images.toml — drop the feature, or pin the canon at"
            " a release that still serves that major"
        )
    ]


def test_a_missing_stub_is_a_finding(invariant_test: InvariantTest) -> None:
    """Silence about a publish surface is not a clean publish surface."""
    findings = gate_surface.invariant(
        Path("/nope/publish.yml"),
        invariant_test.surface,
        set(),
    )
    assert findings == [
        (
            "/nope/publish.yml does not exist — a versioned repository's publish"
            " surface cannot be checked against a stub that is not there"
        )
    ]


# The one derivation, read in process by every Rust task (#2455).
def test_a_plain_workspace_is_all_plain_crates() -> None:
    """Every repo in the org that is not edtf or release-lab."""
    crates = gate_surface.surface(metadata(member("a"), member("b")), set())
    assert crates == [
        gate_surface.Crate("a", "a@1.3.1", (), "crates/a", excluded=False),
        gate_surface.Crate("b", "b@1.3.1", (), "crates/b", excluded=False),
    ]
    assert [c.kind for c in crates] == ["plain", "plain"]


def test_an_extension_carries_its_majors() -> None:
    """What test:pgrx iterates and lint:pg-clippy picks from."""
    doc = metadata(member("ext", features=PG_FEATURES, pgrx=True))
    (ext,) = gate_surface.surface(doc, set())
    assert ext.majors == (15, 16, 17, 18)
    assert ext.kind == "pgrx"
    assert ext.dir == "crates/ext"


def test_an_excluded_member_is_reported_as_excluded() -> None:
    """Held out, and never silently absent from the population."""
    crates = gate_surface.surface(metadata(member("a"), member("b")), {"b"})
    assert [(c.name, c.excluded) for c in crates] == [("a", False), ("b", True)]


def test_fields_of_the_wrong_type_read_as_absent() -> None:
    """A package, member id or field of the wrong type is no crate (#1555)."""
    good = metadata(member("a"))
    packages = decoded.as_array(good["packages"], "packages")
    ids = decoded.as_array(good["workspace_members"], "workspace_members")
    doc: dict[str, object] = {
        **good,
        "packages": [1, *packages, {"id": [], "name": 2}],
        "workspace_members": [[], *ids],
        "workspace_root": 5,
    }
    crates = gate_surface.surface(doc, set())
    assert [c.name for c in crates] == ["a"]
    assert not crates[0].dir
    wrong: dict[str, object] = {
        "id": 1,
        "name": [],
        "version": {},
        "features": [],
        "dependencies": {},
        "manifest_path": 2,
    }
    assert gate_surface.package(wrong) == gate_surface.Package("", "", "", (), (), "")
