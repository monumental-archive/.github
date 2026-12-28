"""Run belt/release/manifest_version.py: is the tag the manifest's? (#3385).

Each row runs `main` in this process with a stub `cargo` first on PATH,
which prints the row's workspace as `cargo metadata` does.
"""

import json
import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import launcher
from belt.release import manifest_version
from tests.unit.release import stubs

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import standins

    type Ask = Callable[[str, object], tuple[int, str, str]]


def member(
    name: str, version: str, *, harness: bool = False, pgrx: bool = False
) -> dict[str, object]:
    """Describe one workspace member as cargo metadata lists it.

    Returns:
        The package object, with cargo-fuzz's marker when it is a harness,
        and the dependency and the major that make a pgrx extension when
        it is one.

    """
    return {
        "id": f"path+file:///w/{name}#{version}",
        "name": name,
        "version": version,
        "dependencies": [{"name": "pgrx"}] if pgrx else [],
        "features": {"pg18": []} if pgrx else {},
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


TOOL = member("tool", "1.2.3")
CORE = member("core", "1.2.3")
FUZZ = member("tool-fuzz", "0.0.0", harness=True)
DISAGREE = (
    "::error::manifest-version: workspace members disagree on version;"
    " canon is [workspace.package] inheritance\n"
)


@pytest.fixture
def ask(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Ask:
    """Name the command by itself, and plant the workspace it reads.

    Returns:
        A function that asks of a version and a workspace, and says the
        status and what was printed.

    """
    stub = store.toolchain(tmp_path / "bin" / "cargo", stubs.CARGO_METADATA)
    metadata = tmp_path / "metadata.json"
    monkeypatch.setenv("STUB_METADATA", str(metadata))
    monkeypatch.setenv("PATH", f"{stub.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(sys, "argv", ["manifest-version"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")

    def run(version: str, document: object) -> tuple[int, str, str]:
        metadata.write_text(json.dumps(document))
        status = launcher.ended(lambda: manifest_version.main([version]))
        return status, *capfd.readouterr()

    return run


def test_the_manifest_s_version_is_accepted(ask: Ask) -> None:
    """Every member states it, and nothing is said."""
    assert ask("1.2.3", workspace(TOOL, CORE)) == (0, "", "")


def test_a_fuzz_harness_s_version_is_not_asked(ask: Ask) -> None:
    """No class ships it, so its version is its own: the tag's is refused."""
    document = workspace(TOOL, FUZZ, CORE)
    assert ask("1.2.3", document) == (0, "", "")
    assert ask("0.0.0", document) == (
        1,
        "",
        "::error::manifest-version: tag says 0.0.0, manifest says 1.2.3\n",
    )


def test_a_pgrx_extension_s_version_is_asked(ask: Ask) -> None:
    """It ships at the release's version, by a class of its own."""
    document = workspace(TOOL, member("pg_ext", "1.2.2", pgrx=True))
    assert ask("1.2.3", document) == (1, "", DISAGREE)


def test_another_version_is_refused_both_named(ask: Ask) -> None:
    """The tag was cut from another commit than the one it names."""
    assert ask("1.2.4", workspace(TOOL)) == (
        1,
        "",
        "::error::manifest-version: tag says 1.2.4, manifest says 1.2.3\n",
    )


def test_members_that_disagree_are_refused(ask: Ask) -> None:
    """Whichever of them the tag names: there is no one version to hold it to."""
    assert ask("1.2.3", workspace(TOOL, member("core", "1.2.4"))) == (1, "", DISAGREE)


@pytest.mark.parametrize("members", [(FUZZ,), ()], ids=["a harness alone", "none"])
def test_a_workspace_that_releases_nothing_is_refused(
    ask: Ask, members: tuple[dict[str, object], ...]
) -> None:
    """Nobody disagrees, and nobody states a version."""
    assert ask("0.0.0", workspace(*members)) == (
        1,
        "",
        (
            "::error::manifest-version: no workspace member is released:"
            " there is no version to hold the tag to\n"
        ),
    )


@pytest.mark.parametrize(
    ("packages", "why"),
    [
        (None, "packages is not a list"),
        (["tool"], "packages[0] is not an object"),
        ([TOOL, {}], "packages[1].version is not a string"),
    ],
    ids=["packages", "package", "version"],
)
def test_metadata_that_is_not_cargo_s_shape_is_refused(
    ask: Ask, packages: object, why: str
) -> None:
    """Refused by the reader's reason, never read as a version."""
    assert ask("1.2.3", {"packages": packages}) == (1, "", f"manifest-version: {why}\n")
