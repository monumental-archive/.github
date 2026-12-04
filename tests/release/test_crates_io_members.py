"""Read each shape of Cargo's `publish` key through crates_io_members.

#1310: the rust-crate class's build and publisher once carried two
answers to "which crates does this release ship"; this module is now
the one answer both call. Its rows are the key's four shapes as cargo
metadata reports them - measured on cargo 1.97.1 against a fixture
workspace: unset is `null`, `publish = false` is `[]`, a registry list
is the list - plus a package that is not a workspace member, which the
module must not name, and each field that is not cargo metadata's
shape, refused by name.

WHAT RUNS. `members`, in process, over a document shaped like cargo
metadata's. The callers' rows (test_build_rust_crate.py,
test_publish_rust_crate.py) run it under a stub `cargo`.
"""

import json

import pytest

from belt import decoded
from belt.release import crates_io_members


def metadata(packages: dict[str, list[str] | None], members: tuple[str, ...]) -> str:
    """Write cargo metadata for a workspace with these `publish` keys.

    Args:
        packages: each package's `publish` key, as cargo metadata has it.
        members: which of them are workspace members.

    Returns:
        The document, as cargo prints it.

    """
    ids = {n: f"path+file:///work/{n}#0.1.0" for n in packages}
    listed: list[dict[str, object]] = [
        {"name": n, "version": "0.1.0", "id": ids[n], "publish": key}
        for n, key in packages.items()
    ]
    document: dict[str, object] = {
        "packages": listed,
        "workspace_members": [ids[n] for n in members],
    }
    return json.dumps(document)


# Each shape of the key, alone in a workspace: does it ship.
KEYS: list[tuple[list[str] | None, bool]] = [
    (None, True),
    ([], False),
    (["crates-io"], True),
    (["x", "crates-io"], True),
    (["x"], False),
]


@pytest.mark.parametrize(
    ("key", "ships"),
    KEYS,
    ids=["unset", "false", "crates-io", "among others", "another registry only"],
)
def test_the_key_decides(key: list[str] | None, *, ships: bool) -> None:
    """Unset and a list naming crates-io ship; false and elsewhere do not."""
    shipped = crates_io_members.members(metadata({"fx": key}, ("fx",)))
    assert shipped == ([("fx", "0.1.0")] if ships else [])


# Every shape at once, plus a package outside the workspace.
def test_members_that_publish_to_crates_io_in_metadata_order() -> None:
    """Only workspace members, only crates.io's, in cargo's order."""
    packages: dict[str, list[str] | None] = {
        "fx-unset": None,
        "fx-false": [],
        "fx-crates-io": ["crates-io"],
        "fx-elsewhere": ["x"],
        "fx-outside": None,
    }
    shipped = crates_io_members.members(
        metadata(packages, ("fx-unset", "fx-false", "fx-crates-io", "fx-elsewhere"))
    )
    assert shipped == [("fx-unset", "0.1.0"), ("fx-crates-io", "0.1.0")]


def test_the_command_reads_members_only_and_the_lockfile_as_is() -> None:
    """The callers' cargo run: no dependencies, and --locked."""
    assert crates_io_members.METADATA == (
        "metadata",
        "--format-version",
        "1",
        "--no-deps",
        "--locked",
    )


# One workspace member, `fx`, as cargo writes it: each row breaks a field.
ONE = (
    '{{"workspace_members": ["fx"], "packages": [{{"id": "fx", "name": {name},'
    ' "version": {version}, "publish": {publish}}}]}}'
)
GOOD = {"name": '"fx"', "version": '"0.1.0"', "publish": "null"}


# A document that is not cargo metadata's shape is refused by field.
REFUSED: list[tuple[str, str]] = [
    ("[]", "cargo metadata is not an object"),
    ('{"packages": []}', "cargo metadata's workspace_members is not a list"),
    ('{"workspace_members": []}', "cargo metadata's packages is not a list"),
    (
        '{"workspace_members": [], "packages": [1]}',
        "a cargo metadata package is not an object",
    ),
    (
        ONE.format_map(GOOD | {"publish": '"crates-io"'}),
        "a cargo metadata package's publish is not a list",
    ),
    (
        ONE.format_map(GOOD | {"name": "null"}),
        "a cargo metadata package's name is not a string",
    ),
    (
        ONE.format_map(GOOD | {"version": "1"}),
        "a cargo metadata package's version is not a string",
    ),
]


@pytest.mark.parametrize(
    ("document", "said"),
    REFUSED,
    ids=[
        "not an object",
        "no workspace_members",
        "no packages",
        "a package not an object",
        "publish not a list",
        "name not a string",
        "version not a string",
    ],
)
def test_a_document_not_cargo_s_shape_is_refused(document: str, said: str) -> None:
    """Never read as an empty member set."""
    with pytest.raises(decoded.UndecodableError) as refused:
        crates_io_members.members(document)
    assert str(refused.value) == said


def test_a_package_outside_the_workspace_is_not_read() -> None:
    """Its fields are not this release's, whatever their shape."""
    document = (
        '{"workspace_members": [], "packages":'
        ' [{"name": null, "version": 1, "id": "fx-id", "publish": "x"}]}'
    )
    assert crates_io_members.members(document) == []
