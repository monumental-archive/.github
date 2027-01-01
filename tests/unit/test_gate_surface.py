"""Table tests for the gate's crate surface (#813).

One row per branch of each guard, both directions: the state that must be
compiled and the nearest one that must not, the stub that constrains the
gate and the one that does not. Every member is on the surface: the
switch that held one out is how edtf's v1.3.0 reached ten red publish
jobs, and #2676 deleted it.
"""

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, gate_surface, publish_stub

if TYPE_CHECKING:
    from collections.abc import Callable

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:gate-surface"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


ROOT = "/w"
PUBLISH = "monumental-archive/.github/.github/workflows/publish.yml@0 # v1"
EXCLUDE_LEFT = (
    "`exclude` left the release (#2966): the release derives what it leaves"
    " out; delete the line"
)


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


def workflow(*jobs: str) -> Path:
    """Write a workflow of these jobs into a temporary tree.

    Returns:
        Its path.

    """
    path = Path(tempfile.mkdtemp()) / "publish.yml"
    path.write_text("jobs:\n" + "".join(jobs))
    return path


def calling(name: str, *inputs: str) -> str:
    """Write a job that calls publish.yml with these lines as its `with:`.

    Returns:
        The job, as a workflow holds it.

    """
    head = [f"  {name}:", f"    uses: {PUBLISH}", "    with:"]
    return "\n".join([*head, *inputs]) + "\n"


def stub(*inputs: str) -> Path:
    """Write a publish stub: one job that calls publish.yml.

    Returns:
        Its path.

    """
    return workflow(calling("publish", *inputs))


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


def found(stub: Path, crates: list[gate_surface.Crate]) -> list[str]:
    """Judge a stub as `lint:gate-surface` does, from its file.

    Returns:
        The findings.

    """
    return gate_surface.invariant(stub, publish_stub.publish_calls(stub), crates)


def crate(name: str, majors: tuple[int, ...] = ()) -> gate_surface.Crate:
    """Build one crate of the shared three-crate workspace's surface.

    Returns:
        The crate `published` and `invariant` consume.

    """
    return gate_surface.Crate(name, f"{name}@1.3.1", majors, f"crates/{name}")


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
    assert majors_of(member("ext", features=PG_FEATURES, pgrx=True)) == [15, 16, 17, 18]


def test_features_without_the_dependency_are_not_pgrx() -> None:
    """A crate may name a feature `pg17` and never touch pgrx."""
    assert majors_of(member("ext", features=PG_FEATURES, pgrx=False)) == []


def test_the_dependency_without_features_is_not_an_extension() -> None:
    """A crate that merely depends on pgrx declares no majors."""
    assert majors_of(member("ext", pgrx=True)) == []


def test_pg_test_is_not_a_major() -> None:
    """Pgrx's own harness switch would otherwise become a Postgres."""
    assert majors_of(
        member("ext", features={"pg17": [], "pg_test": []}, pgrx=True),
    ) == [17]


def test_only_the_majors_declared_are_returned() -> None:
    """A repo that drops a major must not have the gate keep it."""
    assert majors_of(
        member("ext", features={"pg17": [], "pg18": []}, pgrx=True),
    ) == [17, 18]


def test_a_number_no_major_can_be_is_refused() -> None:
    """More digits than int() takes: named, never a ValueError (#3666)."""
    feature = "pg" + "9" * 4301
    with pytest.raises(decoded.UndecodableError) as refused:
        majors_of(member("ext", features={feature: []}, pgrx=True))
    assert str(refused.value) == f"{feature!r} names no Postgres major"


def test_the_majors_come_back_ascending() -> None:
    """Declaration order in a manifest is not a promise."""
    assert majors_of(
        member("ext", features={"pg18": [], "pg15": [], "pg16": []}, pgrx=True),
    ) == [15, 16, 18]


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
    assert names == ["edtf-core"]


# Locating a member. Mutation: return the absolute manifest path.
def test_a_member_resolves_relative_to_the_workspace() -> None:
    """The form the publish stub writes."""
    assert directory_of(member("ext"), ROOT) == "crates/ext"


def test_a_member_outside_the_root_resolves_to_nothing() -> None:
    """A path dependency elsewhere on disk is not a stub's crate-dir."""
    odd = member("ext")
    odd["manifest_path"] = "/somewhere/else/Cargo.toml"
    assert not directory_of(odd, ROOT)


def test_a_manifest_path_that_is_no_path_is_refused() -> None:
    """A NUL in it: refused by name, never read as no path reported."""
    odd = member("ext")
    odd["manifest_path"] = f"{ROOT}/crates/e\0xt/Cargo.toml"
    with pytest.raises(decoded.UndecodableError) as caught:
        directory_of(odd, ROOT)
    assert str(caught.value) == "a package's manifest_path is not a path"


def test_no_workspace_root_locates_nothing() -> None:
    """A manifest path is read against the root, never alone."""
    odd = member("ext")
    odd["manifest_path"] = "crates/ext/Cargo.toml"
    assert not directory_of(odd, "")


# Reading the stub. Mutation: take a value of any type as text.
def not_a_line(stub: Path, key: str) -> str:
    """Word the finding on an input that is not one line of text.

    Returns:
        The finding.

    """
    return (
        f"{stub}: {key}: is empty or not one line of text — write its value as"
        " one string, plain, quoted or folded"
    )


def thin(majors: str) -> list[str]:
    """Word the finding on a stub whose majors are not the crate's 17.

    Returns:
        The findings of a stub that publishes these.

    """
    return [
        (
            "ext@1.3.1 declares features for 17 and the stub publishes pg-majors:"
            f" {majors} — the features are what cargo compiles, so the stub is the"
            " one that is wrong"
        )
    ]


@pytest.mark.parametrize(
    "classes",
    [
        pytest.param(
            ["      classes: >-", "        rust-crate,pgrx-extension"],
            id="a folded classes that names pgrx-extension is held to the"
            " crate's majors",
        ),
        pytest.param(
            ["      classes: >", "        rust-crate,pgrx-extension"],
            id="a value with one line break at its end is read",
        ),
        pytest.param(
            ['      classes: "rust-crate,pgrx-extension"'], id="a quoted value is read"
        ),
        pytest.param(
            ["      classes:", "        rust-crate,pgrx-extension"],
            id="a value on the line below its key is read",
        ),
        pytest.param(
            ["      classes: rust-crate,pgrx-extension # why"],
            id="a comment is not part of the value",
        ),
    ],
)
def test_every_string_form_is_one_value(classes: list[str]) -> None:
    """The stub's majors are not the crate's, however `classes` is written."""
    planted = stub(
        *classes, "      extension-crate-dir: crates/ext", "      pg-majors: 15,17"
    )
    assert found(planted, surface()) == thin("15,17")


def test_a_whole_number_is_read_as_its_text() -> None:
    """`18` is a number to YAML, and the text "18" to publish.yml."""
    planted = stub(
        "      classes: pgrx-extension",
        "      extension-crate-dir: crates/ext",
        "      pg-majors: 18",
    )
    assert found(planted, surface()) == thin("18")


@pytest.mark.parametrize(
    "key", ["classes", "pg-majors", "extension-crate-dir", "crate-dir"]
)
@pytest.mark.parametrize(
    "value",
    [
        pytest.param(
            "\n        - a",
            id="a value that is a YAML sequence is a finding by its key",
        ),
        pytest.param("\n        a: b", id="a mapping is a finding by its key"),
        pytest.param("", id="an empty value is a finding by its key"),
        pytest.param(' ""', id="an empty string is a finding by its key"),
        pytest.param(" true", id="true is a finding by its key"),
        pytest.param(" 17.5", id="a decimal is a finding by its key"),
        pytest.param(
            " |\n        a,\n        b",
            id="a value over two lines is a finding by its key",
        ),
        pytest.param(
            " |+\n        a\n", id="a blank line after a value is a finding by its key"
        ),
    ],
)
def test_a_value_that_is_not_one_line_is_a_finding(key: str, value: str) -> None:
    """Named by its key alone: nothing else is judged on a stub half read."""
    planted = stub(f"      {key}:{value}")
    assert found(planted, surface()) == [not_a_line(planted, key)]


def test_an_input_this_check_does_not_take_is_not_judged() -> None:
    """The stub carries inputs that say nothing about its crates."""
    planted = stub("      classes: rust-crate", "      dry-run: true")
    assert found(planted, surface()) == []


@pytest.mark.parametrize("value", ["ext", "", "# why"])
def test_exclude_in_a_calling_job_is_the_finding(value: str) -> None:
    """Named whatever it states (#2966)."""
    planted = stub(f"      exclude: {value}", "      classes: rust-crate")
    assert found(planted, surface()) == [f"{planted}: {EXCLUDE_LEFT}"]


def test_two_calling_jobs_are_each_judged() -> None:
    """One job's inputs are not another's, and its findings hide no other's."""
    planted = workflow(
        calling("bad", "      crate-dir:"),
        calling(
            "thin",
            "      classes: pgrx-extension",
            "      extension-crate-dir: crates/ext",
            "      pg-majors: 15",
        ),
        calling("image", "      classes: oci-image", "      pg-majors: 16"),
    )
    assert found(planted, surface()) == [
        not_a_line(planted, "crate-dir"),
        *thin("15"),
    ]


def test_a_stub_that_calls_publish_yml_nowhere_compares_nothing() -> None:
    """Another workflow's inputs of the same names are its own."""
    job = calling(
        "publish",
        "      classes: pgrx-extension",
        "      extension-crate-dir: crates/ext",
        "      pg-majors: 15",
    )
    planted = workflow(job.replace("publish.yml", "other.yml"))
    assert found(planted, surface()) == []


@pytest.mark.parametrize(
    ("inputs", "items"),
    [
        pytest.param({}, set(), id="a key the stub does not state has none"),
        pytest.param({"classes": "a, b,"}, {"a", "b"}, id="split as the build does"),
    ],
)
def test_the_items_of_an_input(inputs: dict[str, str], items: set[str]) -> None:
    """An absent list names nothing, not one item of no name."""
    assert gate_surface.items(inputs, "classes") == items


@pytest.mark.parametrize(
    ("inputs", "klass", "where"),
    [
        pytest.param(
            {"classes": "rust-crate, wasm-npm", "crate-dir": "crates/wasm/"},
            "wasm-npm",
            "crates/wasm",
            id="named, its slash left out",
        ),
        pytest.param({"classes": "wasm-npm"}, "wasm-npm", ".", id="by default"),
        pytest.param(
            {"classes": "pgrx-extension", "crate-dir": "crates/wasm"},
            "pgrx-extension",
            "",
            id="the extension has no default, and a key of its own",
        ),
        pytest.param(
            {"classes": "rust-crate", "crate-dir": "crates/wasm"},
            "wasm-npm",
            "",
            id="a class the stub does not request",
        ),
    ],
)
def test_the_crate_directory_of_a_class(
    inputs: dict[str, str], klass: str, where: str
) -> None:
    """One class's crate, or nothing."""
    assert gate_surface.crate_dir(inputs, klass) == where


# Which crates get built. Mutation: take every member.
def surface() -> list[gate_surface.Crate]:
    """Build the three-crate workspace these rows share.

    Returns:
        The surface `published` consumes.

    """
    return [crate("core"), crate("wasm"), crate("ext", (17,))]


def test_the_extension_class_names_its_crate_by_directory() -> None:
    """The extension alone: `rust-crate` beside it names no crate."""
    assert gate_surface.published(
        {
            "classes": "rust-crate,pgrx-extension",
            "extension-crate-dir": "crates/ext",
        },
        surface(),
    ) == {"ext"}


def test_the_wasm_class_names_its_crate_by_directory() -> None:
    """crate-dir, not a package name."""
    assert gate_surface.published(
        {"classes": "wasm-npm", "crate-dir": "crates/wasm"},
        surface(),
    ) == {"wasm"}


def test_a_directory_written_with_a_slash_names_its_crate() -> None:
    """`crates/wasm/` is the directory cargo reports as `crates/wasm`."""
    assert gate_surface.published(
        {"classes": "wasm-npm", "crate-dir": "crates/wasm/"},
        surface(),
    ) == {"wasm"}


def test_only_the_slashes_are_stripped_from_a_directory() -> None:
    """`XML/` names the crate in `XML`: its letters stay as written."""
    crates = [
        *surface(),
        gate_surface.Crate("xml", "xml@1.3.1", (), "XML"),
    ]
    assert gate_surface.published(
        {"classes": "wasm-npm", "crate-dir": "XML/"}, crates
    ) == {"xml"}


def test_an_absent_crate_dir_is_publish_ymls_default() -> None:
    """`crate-dir` defaults to `.`: the crate at the workspace root."""
    crates = [
        *surface(),
        gate_surface.Crate("root", "root@1.3.1", (), "."),
        gate_surface.Crate("lost", "lost@1.3.1", (), ""),
    ]
    assert gate_surface.published({"classes": "wasm-npm"}, crates) == {"root"}


def test_an_absent_extension_crate_dir_builds_nothing() -> None:
    """An empty `extension-crate-dir` is refused by its build, not guessed."""
    crates = [
        *surface(),
        gate_surface.Crate("lost", "lost@1.3.1", (17,), ""),
    ]
    assert gate_surface.published({"classes": "pgrx-extension"}, crates) == set()


def test_classes_that_build_no_crate_constrain_nothing() -> None:
    """A repo publishing only an image or an archive."""
    assert (
        gate_surface.published(
            {"classes": "oci-image,source-archive"},
            surface(),
        )
        == set()
    )


class InvariantTest:
    """The check itself. Mutation: report a finding only when built is empty."""

    def __init__(self) -> None:
        """Build the stub every row here shares."""
        self.surface = surface()
        self.stub = stub(
            "      classes: rust-crate,pgrx-extension",
            "      extension-crate-dir: crates/ext",
            "      pg-majors: 17",
        )


@pytest.fixture
def invariant_test() -> InvariantTest:
    """Give each row its own InvariantTest.

    Returns:
        The row's InvariantTest.

    """
    return InvariantTest()


def test_a_stub_that_matches_its_crates_is_clean(
    invariant_test: InvariantTest,
) -> None:
    """The stub states the majors the extension declares: nothing to say."""
    assert found(invariant_test.stub, invariant_test.surface) == []


def test_a_stub_claiming_fewer_majors_than_the_crate_is_a_finding(
    invariant_test: InvariantTest,
) -> None:
    """The features are what cargo compiles; the stub is the copy."""
    planted = stub(
        "      classes: pgrx-extension",
        "      extension-crate-dir: crates/ext",
        "      pg-majors: 15,17",
    )
    assert found(planted, invariant_test.surface) == thin("15,17")


def test_an_extension_the_stub_does_not_build_is_not_held_to_it(
    invariant_test: InvariantTest,
) -> None:
    """The stub names one extension's directory: another's majors are its own."""
    beside = [*invariant_test.surface, crate("other", (15,))]
    assert found(invariant_test.stub, beside) == []


@pytest.mark.usefixtures("invariant_test")
def test_spaces_in_the_stub_major_list_are_not_a_disagreement() -> None:
    """`15, 17` and `15,17` are the same claim."""
    spaced = stub(
        "      classes: pgrx-extension",
        "      extension-crate-dir: crates/ext",
        "      pg-majors: 15, 17",
    )
    assert found(spaced, [crate("ext", (15, 17))]) == []


@pytest.mark.usefixtures("invariant_test")
def test_a_stub_with_no_classes_builds_nothing() -> None:
    """No class requested: no crate is built, so none is checked."""
    bare = stub("      extension-crate-dir: crates/ext")
    assert found(bare, surface()) == []


@pytest.mark.usefixtures("invariant_test")
def test_a_stub_that_still_states_exclude_is_one_finding() -> None:
    """GitHub would refuse the line only at the next release tag (#2966)."""
    kept = stub(
        "      classes: rust-crate,pgrx-extension",
        "      exclude: ext",
        "      extension-crate-dir: crates/ext",
        "      pg-majors: 17",
    )
    assert found(kept, surface()) == [f"{kept}: {EXCLUDE_LEFT}"]


@pytest.mark.usefixtures("invariant_test")
def test_stated_majors_the_mapping_pins_are_clean() -> None:
    """Features equal to the stub, every major served by the canon."""
    surface = [crate("ext", (15, 16, 17, 18))]
    full = stub(
        "      classes: pgrx-extension",
        "      extension-crate-dir: crates/ext",
        "      pg-majors: 15,16,17,18",
    )
    assert found(full, surface) == []


def test_stub_without_pg_majors_is_a_finding(invariant_test: InvariantTest) -> None:
    """No default matrix: an unstated request is not built at a guess."""
    bare = stub(
        "      classes: pgrx-extension",
        "      extension-crate-dir: crates/ext",
    )
    findings = found(bare, invariant_test.surface)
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
        "      classes: rust-crate, pgrx-extension",
        "      extension-crate-dir: crates/ext",
    )
    findings = found(listed, surface())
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
        "      classes: pgrx-extension",
        "      extension-crate-dir: crates/ext",
        "      pg-majors: 13,17",
    )
    findings = found(retired, surface)
    assert findings == [
        (
            "ext@1.3.1 declares features for 13,17, and the release would refuse"
            " it: pg13 has no digest-pinned base image in"
            " docker/pgrx-base-images.toml — drop the feature, or pin the canon at"
            " a release that still serves that major"
        )
    ]


# The one derivation, read in process by every Rust task (#2455).
def test_a_plain_workspace_is_all_plain_crates() -> None:
    """Every repo in the org that is not edtf or release-lab."""
    crates = gate_surface.surface(metadata(member("a"), member("b")))
    assert crates == [
        gate_surface.Crate("a", "a@1.3.1", (), "crates/a"),
        gate_surface.Crate("b", "b@1.3.1", (), "crates/b"),
    ]
    assert [c.kind for c in crates] == ["plain", "plain"]


def test_an_extension_carries_its_majors() -> None:
    """What test:pgrx iterates and lint:pg-clippy picks from."""
    doc = metadata(member("ext", features=PG_FEATURES, pgrx=True))
    (ext,) = gate_surface.surface(doc)
    assert ext.majors == (15, 16, 17, 18)
    assert ext.kind == "pgrx"
    assert ext.dir == "crates/ext"


@pytest.mark.parametrize(
    ("metadata_table", "want"),
    [
        ({"cargo-fuzz": True}, True),
        ({"cargo-fuzz": "true"}, False),
        ({"cargo-fuzz": False}, False),
        ({"other": True}, False),
        (1, False),
        (None, False),
    ],
)
def test_only_a_true_cargo_fuzz_marks_a_harness(
    *, metadata_table: object, want: bool
) -> None:
    """cargo-fuzz's own marker, in the member's `[package.metadata]` (#2930)."""
    marked = member("fuzz") | {"metadata": metadata_table}
    crates = gate_surface.surface(metadata(member("a"), marked))
    assert [c.harness for c in crates] == [False, want]
    assert [c.kind for c in crates] == ["plain", "plain"]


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
    crates = gate_surface.surface(doc)
    assert [c.name for c in crates] == ["a"]
    assert not crates[0].dir
    assert gate_surface.package({
        "id": 1,
        "name": [],
        "version": {},
        "features": [],
        "dependencies": {},
        "manifest_path": 2,
    }) == gate_surface.Package("", "", "", (), (), "", harness=False)


def test_a_mapping_that_cannot_be_read_is_no_reason_to_drop_a_feature(
    tmp_path: Path,
) -> None:
    """The line says the file could not be read, and nothing of the crate."""
    mapping = tmp_path / "images.toml"
    crate = gate_surface.Crate("ext", "ext@1.3.1", (17,), "")
    said = f"[Errno 2] No such file or directory: '{mapping}'"
    assert gate_surface.served(crate, "17", mapping) == [
        f"{mapping}: cannot be read ({said})"
    ]


def test_a_mapping_that_does_not_decode_is_named_by_its_file(tmp_path: Path) -> None:
    """The release's refusal carries the file, and the line says it (#3116)."""
    mapping = tmp_path / "images.toml"
    mapping.write_text("[build")
    crate = gate_surface.Crate("ext", "ext@1.3.1", (17,), "")
    assert gate_surface.served(crate, "17", mapping) == [
        (
            "ext@1.3.1 declares features for 17, and the release would refuse it:"
            f" {mapping}: Expected ']' at the end of a table declaration (at end of"
            " document) — drop the feature, or pin the canon at a release that"
            " still serves that major"
        )
    ]
