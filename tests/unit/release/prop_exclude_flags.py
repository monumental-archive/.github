"""exclude_flags.py's variable, on any workspace (#3652).

The property of `test_exclude_flags.py`'s fixed rows, over generated
workspaces:

- V: EXCLUDE_FLAGS leaves out each member that is a pgrx extension or a
  cargo-fuzz harness, in cargo's order, and no other package; a document
  of any other shape still sets it, and nothing else.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

import pytest
from hypothesis import given

from belt import cargo_workspace, decoded
from belt.release import exclude_flags
from tests.support.ended import ended
from tests.support.prop_cargo_metadata import WORKSPACES, Workspace
from tests.support.prop_damaged import broken
from tests.support.workflow_command import read_back, runner_in


def flags(described: dict[str, object]) -> str:
    """Run the command on a workspace cargo describes so.

    Returns:
        The value of the one variable it sets for the job.

    """
    with (
        pytest.MonkeyPatch.context() as patched,
        tempfile.TemporaryDirectory() as files,
    ):
        runner = runner_in(Path(files), patched)
        patched.setattr(cargo_workspace, "workspace", lambda: described)
        did = ended("exclude-flags", lambda: exclude_flags.main([]))
        [(name, value)] = read_back(runner.variables())
    assert (did.status, did.out, did.err) == (0, "", "")
    assert name == "EXCLUDE_FLAGS"
    return value


@given(WORKSPACES)
def test_the_flags_name_what_a_release_leaves_out(workspace: Workspace) -> None:
    """V, against the packages as drawn."""
    left = [p.name for p in workspace.members if p.majors or p.harness]
    want = " ".join(f"--exclude {name}" for name in left)
    assert flags(workspace.document()) == want


@given(WORKSPACES.map(Workspace.document).flatmap(broken).filter(decoded.is_object))
def test_any_document_sets_the_variable(drawn: dict[str, object]) -> None:
    """A field that is not cargo's shape reads as absent."""
    said = flags(drawn)
    assert not said or said.startswith("--exclude ")
