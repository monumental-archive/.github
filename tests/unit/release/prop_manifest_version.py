"""manifest_version.py's one version, on any workspace cargo describes.

The properties of `test_manifest_version.py`'s fixed rows (#3649):

- V: the versions read are those of the members that are no cargo-fuzz
  harness, each once; the release is let through exactly when they are
  one and it is the one asked for, and each refusal names its cause.
- R: any document and any cargo answer ends in a verdict or a refusal
  in the belt's words, never with another exception.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json

from hypothesis import assume, given
from hypothesis import strategies as st

from belt import findings
from belt.release import manifest_version
from tests.support import answering
from tests.support.ended import ended
from tests.support.prop_cargo_metadata import VERSION, WORKSPACES, Workspace
from tests.support.prop_json import JSON

TASK = "manifest-version"
# A document with any value where a field goes.
PACKAGE: st.SearchStrategy[object] = st.fixed_dictionaries(
    {},
    optional={
        "id": st.just("a") | JSON,
        "name": st.just("a") | JSON,
        "version": st.just("1.0.0") | JSON,
        "metadata": st.just({"cargo-fuzz": True}) | JSON,
    },
)
DOCUMENT: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
    {},
    optional={
        "packages": st.lists(PACKAGE | JSON, max_size=3) | JSON,
        "workspace_members": st.just(["a"]) | JSON,
    },
)


# V: the release goes on exactly when the workspace says its version.
@given(WORKSPACES, st.data())
def test_the_release_is_held_to_the_members(
    workspace: Workspace, data: st.DataObject
) -> None:
    """None, several, another or the same: each its own ending."""
    # What cargo prints under `--no-deps`: the members alone.
    assume(len(workspace.members) == len(workspace.packages))
    harnesses = {member.name for member in workspace.members if member.harness}
    stated = {m.version for m in workspace.members if m.name not in harnesses}
    asked = data.draw(st.sampled_from(sorted(stated)) if stated else VERSION)
    asked = data.draw(st.just(asked) | VERSION | st.text(max_size=6))
    out = json.dumps(workspace.document()).encode()
    with answering.answering(lambda _: answering.Answer(0, out)):
        assert manifest_version.versions(workspace.document()) == stated
        said = ended(TASK, lambda: manifest_version.main(["--", asked]))
    if stated == {asked}:
        assert said == (0, "", "")
        return
    assert (said.status, said.out) == (1, "")
    assert said.err.count(f"{TASK}: ") == 1
    if not stated:
        assert "no workspace member is released" in said.err
    elif len(stated) > 1:
        assert "workspace members disagree on version" in said.err
    else:
        assert f"manifest says {stated.pop()}" in said.err


# R: any document of the shape, or any object at all.
@given(DOCUMENT | st.dictionaries(st.text(max_size=6), JSON, max_size=3))
def test_any_document_is_read_or_refused(document: dict[str, object]) -> None:
    """Strings, or the reader's refusal."""
    try:
        read = manifest_version.versions(document)
    except findings.RefusedError as refused:
        said = str(refused)
    else:
        assert all(isinstance(version, str) for version in read)
        return
    assert "packages" in said


# R: any status over any bytes.
@given(st.integers(0, 255), st.binary() | JSON.map(json.dumps).map(str.encode))
def test_any_cargo_ends_by_name(status: int, out: bytes) -> None:
    """A cargo that fails gives its status, and no traceback."""
    with answering.answering(lambda _: answering.Answer(status, out)):
        said = ended(TASK, lambda: manifest_version.main(["1.0.0"]))
    assert said.status == (status or 1)
    assert said.out == ""
    assert said.err
