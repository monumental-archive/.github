"""Run belt/release/manifest_version.py: is the tag the manifest's? (#3332).

Each row runs `main` in this process with a stub `cargo` first on PATH,
which notes what it was asked and prints the row's workspace as `cargo
metadata` does.
"""

import json
import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import launcher
from belt.release import manifest_version

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import standins

    type Ask = Callable[[str, object], tuple[int, str, str]]

CARGO = """#!/usr/bin/env bash
echo "$*" > "${STUB_ASKED}"
cat "${STUB_METADATA}"
"""
# What the belt asks cargo of the workspace in the working directory.
HERE = "metadata --no-deps --format-version 1 --locked"


@pytest.fixture
def ask(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Ask:
    """Name the command by itself, and plant the workspace it reads.

    Returns:
        A function that runs a command line over a workspace's packages,
        and says the status and what was printed.

    """
    stub = store.plant(tmp_path / "bin" / "cargo", CARGO)
    metadata = tmp_path / "metadata.json"
    monkeypatch.setenv("STUB_METADATA", str(metadata))
    monkeypatch.setenv("STUB_ASKED", str(tmp_path / "asked"))
    monkeypatch.setenv("PATH", f"{stub.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(sys, "argv", ["manifest-version"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")

    def run(line: str, packages: object) -> tuple[int, str, str]:
        metadata.write_text(json.dumps({"packages": packages}))
        status = launcher.ended(lambda: manifest_version.main(line.split()))
        return status, *capfd.readouterr()

    return run


def test_the_manifest_s_version_is_accepted(ask: Ask) -> None:
    """Every member states it, and nothing is said."""
    members = [{"version": "1.2.3"}, {"version": "1.2.3"}]
    assert ask("1.2.3", members) == (0, "", "")


@pytest.mark.parametrize(
    ("line", "asked"),
    [
        ("1.2.3", HERE),
        (
            "--manifest-path crates/web/Cargo.toml -- 1.2.3",
            f"{HERE} --manifest-path crates/web/Cargo.toml",
        ),
    ],
    ids=["the one here", "the one named"],
)
def test_the_workspace_asked_is_the_one_the_version_belongs_to(
    ask: Ask, tmp_path: Path, line: str, asked: str
) -> None:
    """A wasm crate is named by its directory, as its build and tests are."""
    assert ask(line, [{"version": "1.2.3"}]) == (0, "", "")
    assert (tmp_path / "asked").read_text() == f"{asked}\n"


def test_another_version_is_refused_both_named(ask: Ask) -> None:
    """The tag was cut from another commit than the one it names."""
    assert ask("1.2.4", [{"version": "1.2.3"}]) == (
        1,
        "",
        "::error::manifest-version: tag says 1.2.4, manifest says 1.2.3\n",
    )


@pytest.mark.parametrize(
    "members",
    [[{"version": "1.2.3"}, {"version": "1.2.4"}], []],
    ids=["two versions", "no member"],
)
def test_members_that_disagree_are_refused(ask: Ask, members: object) -> None:
    """Whichever of them the tag names: there is no one version to hold it to."""
    assert ask("1.2.3", members) == (
        1,
        "",
        (
            "::error::manifest-version: workspace members disagree on version;"
            " canon is [workspace.package] inheritance\n"
        ),
    )


@pytest.mark.parametrize(
    ("packages", "why"),
    [
        (None, "packages is not a list"),
        (["tool"], "packages[0] is not an object"),
        ([{"version": "1.2.3"}, {}], "packages[1].version is not a string"),
    ],
    ids=["packages", "package", "version"],
)
def test_metadata_that_is_not_cargo_s_shape_is_refused(
    ask: Ask, packages: object, why: str
) -> None:
    """Refused by the reader's reason, never read as a version."""
    assert ask("1.2.3", packages) == (1, "", f"manifest-version: {why}\n")
