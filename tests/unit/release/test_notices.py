"""Tests for belt/release/notices.py, which fills a release's stage (#3446).

Each row stands in a repository of its own, its files tracked, and calls
the helper in process. A language's half is a stand-in here, which keeps
what it was handed: this file is about what every class shares.
"""

import os
import stat
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, tree
from belt.release import notices

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support
    from tests.support import standins

TARGET = "x86_64-unknown-linux-musl"
SHIPMENT = notices.Shipment(["tool"], TARGET)
TEXTS = {
    "LICENSES/0BSD.txt": "zero clause\n",
    "LICENSES/deep/MIT.txt": "mit \r\n",
    "README.md": "not a licence\n",
}
# The status a stand-in tool fails with.
TOOL_FAILED = 3

MISE_STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" "${MISE_GLOBAL_CONFIG_FILE}" "${MISE_LOCKED}"
exit "${STUB_STATUS}"
"""


@pytest.fixture
def repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> Callable[[dict[str, str]], Path]:
    """Stand each row in a repository of its own, its files tracked.

    Returns:
        A function that writes and tracks the files, steps in and gives
        the root.

    """

    def planted(files: dict[str, str]) -> Path:
        root = tmp_path / "repo"
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())
        root.mkdir(exist_ok=True)
        track(root)
        monkeypatch.chdir(root)
        return root

    return planted


@pytest.fixture
def handed(monkeypatch: pytest.MonkeyPatch) -> list[notices.Shipment]:
    """Stand a language in, which writes one text and keeps what it is handed.

    Returns:
        Each shipment the half was handed, in order.

    """
    kept: list[notices.Shipment] = []

    def half(shipment: notices.Shipment, directory: Path) -> None:
        kept.append(shipment)
        notices.write(b"theirs\n", directory / "tool.txt")

    monkeypatch.setattr(notices, "WRITERS", {"standin": half})
    return kept


def held(stage: Path) -> dict[str, tuple[bytes, int]]:
    """Read every file of a stage.

    Returns:
        Each path to its bytes and its mode bits.

    """
    return {
        str(p.relative_to(stage)): (p.read_bytes(), stat.S_IMODE(p.stat().st_mode))
        for p in stage.rglob("*")
        if p.is_file()
    }


FILLED = {
    "LICENSES/0BSD.txt": (b"zero clause\n", 0o644),
    "LICENSES/deep/MIT.txt": (b"mit \r\n", 0o644),
    "THIRD-PARTY-LICENSES/tool.txt": (b"theirs\n", 0o644),
}


@pytest.mark.usefixtures("handed")
def test_a_stage_holds_both_directories_beside_the_program(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """The tracked texts whole, byte for byte, and nothing untracked."""
    root = repo(TEXTS)
    (root / "LICENSES" / "stray.txt").write_text("untracked\n")
    (root / "LICENSES" / "0BSD.txt").chmod(0o600)
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "tool").write_text("program\n")
    (stage / "tool").chmod(0o755)
    notices.fill("standin", SHIPMENT, stage)
    assert held(stage) == FILLED | {"tool": (b"program\n", 0o755)}


@pytest.mark.usefixtures("handed")
def test_two_fills_of_one_stage_give_identical_bytes(
    repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    """The rebuild's stage is the build's, and a second fill changes nothing."""
    repo(TEXTS)
    first, second = tmp_path / "first", tmp_path / "second"
    notices.fill("standin", SHIPMENT, first)
    notices.fill("standin", SHIPMENT, second)
    notices.fill("standin", SHIPMENT, second)
    assert held(first) == held(second) == FILLED


def test_a_repository_with_no_licence_text_is_refused(
    repo: Callable[[dict[str, str]], Path],
    handed: list[notices.Shipment],
    tmp_path: Path,
) -> None:
    """Before the language's half runs, and nothing is staged."""
    repo({"README.md": "none\n"})
    with pytest.raises(findings.RefusedError) as refused:
        notices.fill("standin", SHIPMENT, tmp_path / "stage")
    assert (str(refused.value), refused.value.annotate) == (
        "no tracked LICENSES/ — an artifact carries its repository's licence texts",
        True,
    )
    assert handed == []
    assert not (tmp_path / "stage").exists()


@pytest.mark.parametrize(
    ("argv", "shipment"),
    [
        (["tool"], notices.Shipment(["tool"], TARGET)),
        (
            ["--features", "pg18,extra", "tool", "other"],
            notices.Shipment(["tool", "other"], TARGET, "pg18,extra"),
        ),
    ],
)
def test_the_command_hands_the_shipment_on(
    repo: Callable[[dict[str, str]], Path],
    handed: list[notices.Shipment],
    tmp_path: Path,
    argv: list[str],
    shipment: notices.Shipment,
) -> None:
    """Every package named, for the target, into the stage named."""
    repo(TEXTS)
    stage = tmp_path / "stage"
    given = ["standin", "--target", TARGET, "--stage", str(stage), *argv]
    assert launcher.ended(lambda: notices.main(given)) == 0
    assert handed == [shipment]
    assert held(stage) == FILLED


@pytest.mark.parametrize("missing", ["--target", "--stage"])
@pytest.mark.usefixtures("handed")
def test_a_target_and_a_stage_are_the_caller_s(
    missing: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Neither has a default."""
    flags = {"--target": TARGET, "--stage": "stage"}
    del flags[missing]
    argv = [word for flag in flags.items() for word in flag]
    with pytest.raises(SystemExit):
        notices.main(["standin", *argv, "tool"])
    said = capsys.readouterr().err
    assert said.endswith(f"error: the following arguments are required: {missing}\n")


@pytest.fixture
def mise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Callable[[int], None]:
    """Put a stand-in mise first on PATH.

    Returns:
        A function that says what status it ends with.

    """

    def ends(status: int) -> None:
        store.plant(tmp_path / "bin" / "mise", MISE_STUB)
        path = f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"
        monkeypatch.setenv("PATH", path)
        monkeypatch.setenv("STUB_STATUS", str(status))
        # What a leg with no belt has, and one that turned the lock off.
        monkeypatch.delenv("MISE_GLOBAL_CONFIG_FILE", raising=False)
        monkeypatch.setenv("MISE_LOCKED", "0")

    return ends


def test_a_belt_tool_runs_from_the_belt_s_config_and_lock(
    mise: Callable[[int], None],
) -> None:
    """A job that states no belt gets the belt's pin of the one tool named."""
    mise(0)
    said = notices.belt_tool("cargo:a-tool", "a-tool", "--flag").decode()
    config = tree.MISE / "config.toml"
    assert said == f"x cargo:a-tool -- a-tool --flag\n{config}\n1\n"


def test_a_tool_that_fails_ends_the_command_with_its_status(
    mise: Callable[[int], None],
    repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The tool has said why on stderr, so no finding is added."""
    mise(TOOL_FAILED)
    repo(TEXTS)

    def half(_shipment: notices.Shipment, _directory: Path) -> None:
        notices.belt_tool("cargo:a-tool", "a-tool")

    monkeypatch.setattr(notices, "WRITERS", {"standin": half})
    argv = ["standin", "--target", TARGET, "--stage", "stage", "tool"]
    assert launcher.ended(lambda: notices.main(argv)) == TOOL_FAILED
