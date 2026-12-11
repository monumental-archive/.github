"""Table tests for belt/rust_api.py, the population the API judges read.

Every row hands `population` a document shaped as cargo's `metadata
--no-deps --format-version 1` prints it, in this process. A field of
the wrong shape is refused through `decoded`'s readers, and each
refusing row asserts the field the refusal names (#1676).
"""

import pytest

from belt import decoded, rust_api


def package(name: str, **fields: object) -> dict[str, object]:
    """Build one package of the document, a library unless told otherwise.

    Returns:
        The package, its id its name.

    """
    return {
        "id": name,
        "name": name,
        "version": "1.0.0",
        "targets": [{"kind": ["lib"]}],
        **fields,
    }


def document(*packages: dict[str, object], members: list[str]) -> dict[str, object]:
    """Build cargo's document of a workspace.

    Returns:
        The document.

    """
    return {"workspace_members": members, "packages": list(packages)}


def test_each_member_in_cargos_order_with_where_library_and_majors() -> None:
    """Members only; a non-member before them is passed over, never an end."""
    got = rust_api.population(
        document(
            package("outside"),
            package("a", publish=None),
            package("b", publish=["crates-io", "mine"]),
            package("c", publish=[], targets=[{"kind": ["bin"]}]),
            package("d", publish=["mine", "theirs"], targets=[{"kind": ["cdylib"]}]),
            package("e"),
            members=["a", "b", "c", "d", "e"],
        )
    )
    assert got == [
        rust_api.Member("a", "any", library=True, majors=()),
        rust_api.Member("b", "any", library=True, majors=()),
        rust_api.Member("c", "none", library=False, majors=()),
        rust_api.Member("d", "mine,theirs", library=True, majors=()),
        rust_api.Member("e", "any", library=True, majors=()),
    ]


def test_a_member_with_no_targets_is_no_library() -> None:
    """No `targets` field: nothing cargo-semver-checks checks."""
    bare = package("a")
    del bare["targets"]
    got = rust_api.population(document(bare, members=["a"]))
    assert got == [rust_api.Member("a", "any", library=False, majors=())]


def test_an_extension_carries_its_majors() -> None:
    """gate_surface's derivation: the pgrx dependency and its features."""
    ext = package(
        "ext", features={"pg16": [], "pg17": []}, dependencies=[{"name": "pgrx"}]
    )
    got = rust_api.population(document(ext, members=["ext"]))
    assert got == [rust_api.Member("ext", "any", library=True, majors=(16, 17))]


REFUSALS: list[tuple[object, str]] = [
    ([], "the metadata is not an object"),
    ({"workspace_members": [], "packages": {}}, "packages is not a list"),
    (
        document(package("o"), package("a", publish="x"), members=["a"]),
        "packages[1].publish is not a list",
    ),
    (
        document(package("a", publish=["x", 1]), members=["a"]),
        "packages[0].publish[1] is not a string",
    ),
    (
        document(package("a", targets={}), members=["a"]),
        "packages[0].targets is not a list",
    ),
    (
        document(package("a", targets=[{"kind": ["bin"]}, 1]), members=["a"]),
        "packages[0].targets[1] is not an object",
    ),
    (
        document(package("a", targets=[{"kind": "lib"}]), members=["a"]),
        "packages[0].targets[0].kind is not a list",
    ),
    (
        document(package("a", targets=[{"kind": ["bin", 1]}]), members=["a"]),
        "packages[0].targets[0].kind[1] is not a string",
    ),
]


@pytest.mark.parametrize(("planted", "said"), REFUSALS)
def test_a_field_of_the_wrong_shape_is_refused_by_name(
    planted: object, said: str
) -> None:
    """The reader's refusal names the field, never a workspace of none."""
    with pytest.raises(decoded.UndecodableError) as refused:
        rust_api.population(planted)
    assert str(refused.value) == said
