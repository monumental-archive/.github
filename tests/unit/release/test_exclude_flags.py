"""Run belt/release/exclude_flags.py: what a Rust release leaves out (#2966).

The rows of `left_out` hand it a document in the shape `cargo metadata`
prints. The command's row runs `main` in process with a stub `cargo`
first on PATH, which prints its document.
"""

import json
import os
from typing import TYPE_CHECKING

import pytest

from belt.release import exclude_flags
from tests.unit.release import stubs

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins
    from tests.support.workflow_command import Runner


def member(
    name: str,
    *,
    pgrx: bool = False,
    features: tuple[str, ...] = (),
    harness: bool = False,
) -> dict[str, object]:
    """Describe one workspace member as cargo metadata lists it.

    Returns:
        The package object. The two halves of a pgrx extension, the
        dependency and the features, are set apart, so a row can give
        one without the other.

    """
    return {
        "id": f"path+file:///w/{name}#1.0.0",
        "name": name,
        "version": "1.0.0",
        "dependencies": [{"name": "pgrx"}] if pgrx else [],
        "features": {feature: [] for feature in features},
        "metadata": {"cargo-fuzz": True} if harness else None,
    }


def workspace(*members: dict[str, object]) -> dict[str, object]:
    """Describe a workspace of these members.

    Returns:
        The document, its packages in the order cargo lists them.

    """
    return {
        "packages": list(members),
        "workspace_members": [m["id"] for m in members],
    }


TOOL = member("tool")
EXTENSION = member("pg_ext", pgrx=True, features=("pg18", "pg_test"))
HARNESS = member("tool-fuzz", harness=True)


@pytest.mark.parametrize(
    ("members", "left_out", "harnesses"),
    [
        pytest.param([TOOL], [], [], id="neither"),
        pytest.param([TOOL, EXTENSION], ["pg_ext"], [], id="a pgrx member"),
        pytest.param([HARNESS, TOOL], ["tool-fuzz"], ["tool-fuzz"], id="a harness"),
        pytest.param(
            [HARNESS, TOOL, EXTENSION, member("core-fuzz", harness=True)],
            ["tool-fuzz", "pg_ext", "core-fuzz"],
            ["tool-fuzz", "core-fuzz"],
            id="both",
        ),
        pytest.param(
            [TOOL, member("pg_macros", pgrx=True, features=("pg_test",))],
            [],
            [],
            id="pgrx with no major",
        ),
    ],
)
def test_a_release_leaves_out_the_extensions_and_the_harnesses(
    members: list[dict[str, object]], left_out: list[str], harnesses: list[str]
) -> None:
    """Each once, in cargo's order, derived from the workspace alone (#2966)."""
    document = workspace(*members)
    assert exclude_flags.left_out(document) == left_out
    assert exclude_flags.harnesses(document) == harnesses


@pytest.fixture
def _cargo(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, store: standins.Store
) -> None:
    """Put a cargo that describes a harness and a pgrx crate on PATH."""
    stub = store.toolchain(tmp_path / "bin" / "cargo", stubs.CARGO_METADATA)
    metadata = tmp_path / "metadata.json"
    metadata.write_text(json.dumps(workspace(HARNESS, TOOL, EXTENSION)))
    monkeypatch.setenv("STUB_METADATA", str(metadata))
    monkeypatch.setenv("PATH", f"{stub.parent}{os.pathsep}{os.environ['PATH']}")


@pytest.mark.usefixtures("_cargo")
def test_the_command_sets_the_jobs_variable(
    capfd: pytest.CaptureFixture[str], runner: Runner
) -> None:
    """Both kinds, as the flags `cargo test` takes."""
    assert exclude_flags.main([]) == 0
    assert capfd.readouterr() == ("", "")
    want = "EXCLUDE_FLAGS=--exclude tool-fuzz --exclude pg_ext\n"
    assert runner.variables() == want
