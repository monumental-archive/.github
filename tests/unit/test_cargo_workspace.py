"""Table tests for belt/cargo_workspace.py, the belt's one read of the workspace.

One row per branch of `workspace` (#2455): cargo exits non-zero; cargo
prints what is not JSON, or JSON that is no object (#2444), each a
refusal carrying its words (#2690); the read
that succeeds, its `where` on cargo's argv, its `cwd` and `env` cargo's
own; and no cargo on PATH. cargo is a stub, first on PATH, that logs
its argv and directory and prints the row's answer.
"""

import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import cargo_workspace, decoded, findings
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import standins

TASK = "lint:rust"
FAILED = 101

CARGO = r"""#!/usr/bin/env bash
printf '%s|%s|%s\n' "$*" "${PWD}" "${PLANT_SEEN-unset}" >> "${PLANT_LOG}"
printf '%s' "${PLANT_OUT}"
exit "${PLANT_STATUS:-0}"
"""


@pytest.fixture
def cargo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    store: standins.Store,
) -> Path:
    """Plant the stub cargo first on PATH, logging beside it, as the task runs it.

    Returns:
        The stub's path.

    """
    as_task(TASK)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("PLANT_LOG", str(tmp_path / "log"))
    monkeypatch.setenv("PLANT_OUT", '{"workspace_root": "/w"}')
    return store.plant(tmp_path / "cargo", CARGO)


def logged(cargo: Path) -> list[str]:
    """Read what the stub was asked.

    Returns:
        One `argv|directory|PLANT_SEEN` line per run.

    """
    return (cargo.parent / "log").read_text().splitlines()


@pytest.mark.usefixtures("cargo")
def test_a_failed_cargo_is_its_status(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Cargo's own status, refused in its argv's words: cargo said why on stderr."""
    monkeypatch.setenv("PLANT_STATUS", str(FAILED))
    with pytest.raises(findings.RefusedError) as failed:
        cargo_workspace.workspace()
    assert (str(failed.value), failed.value.detail) == (
        f"{support.METADATA} exited {FAILED}",
        (),
    )
    assert failed.value.status == FAILED
    assert not capfd.readouterr().err


@pytest.mark.usefixtures("cargo")
def test_output_that_is_not_json_is_refused_with_the_loaders_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Never a workspace with no crates: 1, the refusal naming the loader's text."""
    monkeypatch.setenv("PLANT_OUT", "{")
    with pytest.raises(findings.RefusedError) as refused:
        cargo_workspace.workspace()
    with pytest.raises(decoded.UndecodableError) as loader:
        decoded.load_json(b"{")
    assert (str(refused.value), refused.value.detail, refused.value.status) == (
        "cargo metadata did not give JSON",
        (str(loader.value),),
        1,
    )


@pytest.mark.usefixtures("cargo")
def test_output_that_is_no_object_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """`[]` names no workspace, and never reads as one with no crates (#1555)."""
    monkeypatch.setenv("PLANT_OUT", "[]")
    with pytest.raises(findings.RefusedError) as refused:
        cargo_workspace.workspace()
    assert (str(refused.value), refused.value.status) == (
        "cargo metadata is not a JSON object",
        1,
    )


def test_where_reaches_cargos_argv(cargo: Path) -> None:
    """The one command line, `where` after it; the document decoded."""
    got = cargo_workspace.workspace(("--manifest-path", "fuzz/Cargo.toml"))
    assert got == {"workspace_root": "/w"}
    argv, _, _ = logged(cargo)[0].split("|")
    assert argv == (
        "metadata --no-deps --format-version 1 --locked --manifest-path fuzz/Cargo.toml"
    )


def test_cwd_and_env_are_cargos(cargo: Path, tmp_path: Path) -> None:
    """Cargo runs where it is told, under the environment it is given."""
    there = tmp_path / "there"
    there.mkdir()
    env = {
        "PATH": os.environ["PATH"],
        "PLANT_LOG": str(tmp_path / "log"),
        "PLANT_OUT": "{}",
        "PLANT_SEEN": "y",
    }
    assert cargo_workspace.workspace(cwd=there, env=env) == {}
    _, directory, seen = logged(cargo)[0].split("|")
    assert Path(directory).resolve() == there.resolve()
    assert seen == "y"


def test_no_cargo_on_path_is_not_started(
    cargo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A PATH that holds no cargo: the start fails naming it, and nothing ran."""
    monkeypatch.setenv("PATH", str(cargo.parent / "none"))
    with pytest.raises(FileNotFoundError, match=r": 'cargo'$"):
        cargo_workspace.workspace()
    assert not (cargo.parent / "log").exists()
