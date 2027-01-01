"""Table tests for belt/cargo_workspace.py, the belt's reads of cargo.

One row per branch of `workspace` (#2455): cargo exits non-zero; cargo
prints what is not JSON, or JSON that is no object (#2444), each a
refusal carrying its words (#2690); the read
that succeeds, its `where` on cargo's argv, its `cwd` and `env` cargo's
own; and no cargo on PATH. cargo is a stub, first on PATH, that logs
its argv and directory and prints the row's answer.

One row per thing `tree` reads and refuses, and per answer of `built`
(#3974). The lines are in the forms cargo 1.100.1 printed them for a
workspace with a macro, a shared dependency and two packages asked for,
and for `half 2.7.1` from crates.io and from git at once.
"""

import os
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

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
    return store.toolchain(tmp_path / "cargo", CARGO)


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


def test_a_cargo_nothing_pins_is_not_started(
    cargo: Path, store: standins.Store
) -> None:
    """belt/pinned.py's refusal, and nothing ran."""
    store.plant(cargo.with_name("mise"), "#!/bin/sh\nexit 1\n")
    with pytest.raises(findings.RefusedError, match=r"^mise names no cargo "):
        cargo_workspace.workspace()
    assert not (cargo.parent / "log").exists()


@pytest.mark.parametrize(
    ("printed", "listed"),
    [
        pytest.param("half v2.7.1\n", {("half", "2.7.1"): 1}, id="a registry's"),
        pytest.param(
            "app v1.0.0-rc.1+b (/w/app)\n", {("app", "1.0.0-rc.1+b"): 1}, id="a path's"
        ),
        pytest.param("mac v1.0.0 (proc-macro)\n", {("mac", "1.0.0"): 1}, id="a macro"),
        pytest.param(
            "mac v1.0.0 (proc-macro) (/w/a b)\n",
            {("mac", "1.0.0"): 1},
            id="a macro at a path",
        ),
        pytest.param(
            "app v1.0.0 (/w/app)\ndeep v1.0.0\nleaf v2.0.0\ndeep v1.0.0 (*)\n",
            {("app", "1.0.0"): 1, ("deep", "1.0.0"): 1, ("leaf", "2.0.0"): 1},
            id="one printed again",
        ),
        pytest.param(
            "app v1.0.0 (/w/app)\n\nb v1.0.0 (/w/b)\napp v1.0.0 (/w/app) (*)\n",
            {("app", "1.0.0"): 1, ("b", "1.0.0"): 1},
            id="two packages",
        ),
        pytest.param(
            "half v2.7.1\nhalf v2.7.1 (file:///w/gitdep#a774697c)\n",
            {("half", "2.7.1"): 2},
            id="two sources",
        ),
    ],
)
@pytest.mark.usefixtures("cargo")
def test_each_crate_the_tree_prints_is_read_once(
    monkeypatch: pytest.MonkeyPatch, printed: str, listed: dict[tuple[str, str], int]
) -> None:
    """By its name and version, and two of one pair counted by their lines."""
    monkeypatch.setenv("PLANT_OUT", printed)
    assert cargo_workspace.tree(["app"], "normal", "all") == listed


def test_what_is_asked_of_the_tree_reaches_cargos_argv(
    cargo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The edges, the target, each package, and the rest as it is given."""
    monkeypatch.setenv("PLANT_OUT", "")
    asked = ("--manifest-path", "fuzz/Cargo.toml", "--all-features")
    assert not cargo_workspace.tree(["a", "b"], "normal,build", "all", asked)
    argv, _, _ = logged(cargo)[0].split("|")
    assert argv == (
        "tree --locked -e normal,build --target all --prefix none --format {p}"
        " -p a -p b --manifest-path fuzz/Cargo.toml --all-features"
    )


def test_no_package_builds_no_crate(cargo: Path) -> None:
    """And cargo, which answers for the whole workspace then, is not asked."""
    assert not cargo_workspace.tree([], "normal", "all")
    assert not (cargo.parent / "log").exists()


@pytest.mark.parametrize(
    "line",
    [
        "[build-dependencies]",
        "app",
        "app 1.0.0",
        "app vendored",
        "app v1.0.0 /w/app",
        "├── app v1.0.0",
    ],
)
@pytest.mark.usefixtures("cargo")
def test_a_line_that_is_no_crate_is_refused(
    monkeypatch: pytest.MonkeyPatch, line: str
) -> None:
    """By its text: a listing read in part would leave a crate out."""
    monkeypatch.setenv("PLANT_OUT", f"half v2.7.1\n{line}\n")
    with pytest.raises(findings.RefusedError) as refused:
        cargo_workspace.tree(["app"], "normal", "all")
    assert (str(refused.value), refused.value.status) == (
        f"cargo tree printed no crate: {line}",
        1,
    )


def test_a_tree_that_is_not_text_is_refused(
    tmp_path: Path, store: standins.Store, as_task: Callable[[str], None]
) -> None:
    """With the reader's own words."""
    as_task(TASK)
    store.toolchain(tmp_path / "cargo", "#!/usr/bin/env bash\nprintf '\\xff'\n")
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
        with pytest.raises(findings.RefusedError) as refused:
            cargo_workspace.tree(["app"], "normal", "all")
    assert (str(refused.value), refused.value.detail) == (
        "cargo tree did not give text",
        ("not UTF-8: byte 0 cannot be decoded",),
    )


@pytest.mark.usefixtures("cargo")
def test_a_failed_tree_is_cargos_status(monkeypatch: pytest.MonkeyPatch) -> None:
    """Refused in its argv's words, whatever it printed first."""
    monkeypatch.setenv("PLANT_OUT", "app v1.0.0\n")
    monkeypatch.setenv("PLANT_STATUS", str(FAILED))
    with pytest.raises(findings.RefusedError) as failed:
        cargo_workspace.tree(["app"], "normal", "all")
    assert (str(failed.value), failed.value.status) == (
        (
            "cargo tree --locked -e normal --target all --prefix none --format {p}"
            f" -p app exited {FAILED}"
        ),
        FAILED,
    )


class Crate(NamedTuple):
    """A package of cargo's metadata, and where it is from."""

    name: str
    version: str
    source: str


HALF = [Crate("half", "2.7.1", "crates.io"), Crate("half", "2.7.1", "git")]
OTHERS = [Crate("half", "2.7.0", "crates.io"), Crate("app", "2.7.1", "path")]


@pytest.mark.parametrize(
    ("listed", "built"),
    [
        ({}, []),
        ({("half", "2.7.1"): 2}, HALF),
        ({("half", "2.7.0"): 1, ("app", "2.7.1"): 1}, OTHERS),
        # A macro's own dependency, for the machine and not for the target.
        ({("app", "2.7.1"): 1, ("winapi", "0.3.9"): 1}, OTHERS[1:]),
    ],
)
def test_a_package_is_built_where_the_tree_lists_its_name_and_version(
    listed: dict[tuple[str, str], int], built: list[Crate]
) -> None:
    """Both, in cargo's order; of two of one pair, all or none."""
    assert cargo_workspace.built([*HALF, *OTHERS], Counter(listed)) == built


def test_one_of_two_crates_of_a_pair_is_refused() -> None:
    """Never a guess at which."""
    with pytest.raises(findings.RefusedError) as refused:
        cargo_workspace.built([*OTHERS, *HALF], Counter({("half", "2.7.1"): 1}))
    assert str(refused.value) == (
        "cargo does not tell which half@2.7.1 is built: the lock holds 2,"
        " and cargo tree lists 1"
    )
