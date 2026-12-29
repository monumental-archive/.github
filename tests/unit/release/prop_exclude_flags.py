"""exclude_flags.py's line, on any workspace (#3652).

The property of `test_exclude_flags.py`'s fixed rows, over generated
workspaces:

- V: the line leaves out each member that is a pgrx extension or a
  cargo-fuzz harness, in cargo's order, and no other package; a document
  of any other shape still gives one line.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import pytest
from hypothesis import given

from belt import cargo_workspace, decoded
from belt.release import exclude_flags
from tests.support.ended import ended
from tests.support.prop_cargo_metadata import WORKSPACES, Workspace
from tests.support.prop_damaged import broken


def printed(described: dict[str, object]) -> str:
    """Run the command on a workspace cargo describes so.

    Returns:
        What it printed.

    """
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(cargo_workspace, "workspace", lambda: described)
        did = ended("exclude-flags", lambda: exclude_flags.main([]))
    assert (did.status, did.err) == (0, "")
    return did.out


@given(WORKSPACES)
def test_the_line_names_what_a_release_leaves_out(workspace: Workspace) -> None:
    """V, against the packages as drawn."""
    left = [p.name for p in workspace.members if p.majors or p.harness]
    flags = " ".join(f"--exclude {name}" for name in left)
    assert printed(workspace.document()) == f"EXCLUDE_FLAGS={flags}\n"


@given(WORKSPACES.map(Workspace.document).flatmap(broken).filter(decoded.is_object))
def test_any_document_gives_a_line(drawn: dict[str, object]) -> None:
    """A field that is not cargo's shape reads as absent."""
    assert printed(drawn).startswith("EXCLUDE_FLAGS=")
