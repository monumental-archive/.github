"""Run belt/release/exclude_flags.py: what a Rust release leaves out (#2960).

The rows of `left_out` hand it a document in the shape `cargo metadata`
prints. The command's rows run `main` in process with a stub `cargo`
first on PATH, which prints the row's document.
"""

import json
import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import launcher
from belt.release import exclude_flags

if TYPE_CHECKING:
    from pathlib import Path

CARGO_STUB = """#!/usr/bin/env bash
cat "${STUB_METADATA}"
"""


def workspace(*harnesses: str) -> dict[str, object]:
    """Describe a workspace of four members, `harnesses` marked as such.

    Returns:
        The document, its packages in the order cargo lists them.

    """
    names = ("tool-fuzz", "tool", "pg_ext", "core-fuzz")
    return {
        "packages": [
            {
                "id": f"path+file:///w/{name}#1.0.0",
                "name": name,
                "version": "1.0.0",
                "metadata": {"cargo-fuzz": True} if name in harnesses else None,
            }
            for name in names
        ],
        "workspace_members": [f"path+file:///w/{name}#1.0.0" for name in names],
    }


@pytest.mark.parametrize(
    ("harnesses", "exclude", "expected"),
    [
        pytest.param((), "", [], id="neither"),
        pytest.param((), " pg_ext, tool,", ["tool", "pg_ext"], id="an exclude"),
        pytest.param(("tool-fuzz",), "", ["tool-fuzz"], id="a harness"),
        pytest.param(
            ("tool-fuzz", "core-fuzz"),
            "pg_ext",
            ["tool-fuzz", "pg_ext", "core-fuzz"],
            id="both",
        ),
        pytest.param(
            ("tool-fuzz",), "tool-fuzz", ["tool-fuzz"], id="a harness also named"
        ),
        pytest.param((), "gone", [], id="a name that is no member"),
    ],
)
def test_a_release_leaves_out_the_named_and_the_harnesses(
    harnesses: tuple[str, ...], exclude: str, expected: list[str]
) -> None:
    """Each once, in cargo's order, whatever order the caller wrote."""
    assert exclude_flags.left_out(workspace(*harnesses), exclude) == expected


@pytest.fixture
def _cargo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Put a cargo that describes a harness and a pgrx crate on PATH."""
    stub = tmp_path / "bin" / "cargo"
    stub.parent.mkdir()
    stub.write_text(CARGO_STUB)
    stub.chmod(0o755)
    metadata = tmp_path / "metadata.json"
    metadata.write_text(json.dumps(workspace("tool-fuzz")))
    monkeypatch.setenv("STUB_METADATA", str(metadata))
    monkeypatch.setenv("PATH", f"{stub.parent}{os.pathsep}{os.environ['PATH']}")


@pytest.mark.usefixtures("_cargo")
@pytest.mark.parametrize(
    ("exclude", "line"),
    [
        ("", "EXCLUDE_FLAGS=--exclude tool-fuzz\n"),
        ("pg_ext", "EXCLUDE_FLAGS=--exclude tool-fuzz --exclude pg_ext\n"),
    ],
)
def test_the_command_prints_the_line_github_env_takes(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    exclude: str,
    line: str,
) -> None:
    """The harness is there with a blank `exclude`, and beside a named one."""
    monkeypatch.setenv("EXCLUDE", exclude)
    assert exclude_flags.main([]) == 0
    assert capfd.readouterr() == (line, "")


def test_an_exclude_not_stated_is_refused(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A step that forgot the input prints no line for GITHUB_ENV."""
    monkeypatch.setattr(sys, "argv", ["exclude-flags"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")
    monkeypatch.delenv("EXCLUDE", raising=False)
    assert launcher.ended(lambda: exclude_flags.main([])) == 1
    assert capfd.readouterr() == ("", "exclude-flags: EXCLUDE must be set\n")


def test_the_help_is_argparses(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--help` names the command and what it does, and takes no other."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        exclude_flags.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt exclude-flags [-h]\n\n"
            "Print EXCLUDE_FLAGS, the members a Rust release leaves out\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )
