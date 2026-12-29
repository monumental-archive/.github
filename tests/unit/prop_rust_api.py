"""rust_api.py's population, on any workspace cargo can print (#3652).

The properties of `test_rust_api.py`'s fixed rows, over generated
workspaces:

- V: the population is the workspace's members, each once and in cargo's
  order: a library when a target is of a kind cargo-semver-checks checks,
  published where its `publish` says, with the majors of a pgrx
  extension.
- R: a document of any other shape is read or refused by the field's
  name, never ended by another exception.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import given

from belt import findings, rust_api
from tests.support.outcome import outcome
from tests.support.prop_cargo_metadata import WORKSPACES, Package, Workspace
from tests.support.prop_damaged import broken
from tests.support.prop_json import JSON

LIBRARY = {"lib", "rlib", "dylib", "cdylib", "staticlib"}


def published(package: Package) -> str:
    """Say where a drawn package publishes.

    Returns:
        The word the judges read.

    """
    if package.publish is None or "crates-io" in package.publish:
        return "any"
    return ",".join(package.publish) or "none"


@given(WORKSPACES)
def test_the_population_is_the_members(workspace: Workspace) -> None:
    """V, against the packages as drawn."""
    assert rust_api.population(workspace.document()) == [
        rust_api.Member(
            name=package.name,
            where=published(package),
            library=any(LIBRARY & set(kinds) for _, kinds in package.targets),
            majors=tuple(package.majors),
        )
        for package in workspace.members
    ]


@given(WORKSPACES.map(Workspace.document).flatmap(broken) | JSON)
def test_any_document_is_read_or_refused(drawn: object) -> None:
    """R: one refusal, naming what it could not read, or a population."""
    found = outcome(lambda: rust_api.population(drawn))
    if isinstance(found, findings.RefusedError):
        assert " is not a" in str(found)


@given(JSON)
def test_a_publish_key_is_a_list_of_names_or_refused(value: object) -> None:
    """A member's own field, in any shape."""
    found = outcome(lambda: rust_api.where(value, "a"))
    names = isinstance(value, list) and all(isinstance(v, str) for v in value)
    assert isinstance(found, findings.RefusedError) != (value is None or names)
