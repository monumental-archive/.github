"""Run belt/release/unpack_go_legs.py, publish.yml's go-binary unpack.

#1934 moved the step "Unpack the legs the SBOM will describe" out of
the workflow; #2191 moved it into the belt. Each row calls `main` in
this process, from a scratch workspace, as a run outside mise does.
"""

import sys
import tarfile
from typing import TYPE_CHECKING

import pytest

from belt import launcher
from belt.release import unpack_go_legs
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

COMMAND = "unpack-go-legs"
LEGS = ("tool_linux_amd64", "tool_linux_arm64")
NO_ARCHIVES = (
    "::error::unpack-go-legs: the go-binary build artifact holds no archives\n"
)


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Name the command by itself and work in a scratch workspace.

    An empty ORG_FINDINGS records nothing (#1976).

    Returns:
        The workspace.

    """
    monkeypatch.setattr(sys, "argv", [COMMAND])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")
    workspace = tmp_path / "work"
    workspace.mkdir()
    monkeypatch.chdir(workspace)
    return workspace


def archive(work: Path, leg: str) -> None:
    """Pack one leg's archive holding a `tool` command."""
    src = work.parent / "src" / leg
    src.mkdir(parents=True)
    (src / "tool").write_text(leg)
    (work / "shipped-archives").mkdir(exist_ok=True)
    with tarfile.open(work / "shipped-archives" / f"{leg}.tar.gz", "w:gz") as packed:
        packed.add(src / "tool", arcname="tool")


def test_each_leg_gets_its_own_directory(
    work: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two legs shipping one basename both survive, and are named."""
    for leg in LEGS:
        archive(work, leg)
    assert unpack_go_legs.main([]) == 0
    out, err = capfd.readouterr()
    assert (out, err) == (f"BINARIES_DIR={work.resolve()}/shipped\n", "")
    for leg in LEGS:
        assert (work / "shipped" / leg / "tool").read_text() == leg


def test_only_archives_are_unpacked(
    work: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A file that is not a `.tar.gz` is not a leg."""
    archive(work, LEGS[0])
    (work / "shipped-archives" / "checksums.txt").write_text("x")
    assert unpack_go_legs.main([]) == 0
    assert not capfd.readouterr().err
    assert sorted(p.name for p in (work / "shipped").iterdir()) == [LEGS[0]]


def test_a_leg_directory_already_there_is_unpacked_into(
    work: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workspace that already holds a leg's directory keeps its files."""
    archive(work, LEGS[0])
    (work / "shipped" / LEGS[0]).mkdir(parents=True)
    (work / "shipped" / LEGS[0] / "kept").write_text("x")
    assert unpack_go_legs.main([]) == 0
    assert capfd.readouterr() == (f"BINARIES_DIR={work.resolve()}/shipped\n", "")
    leg = work / "shipped" / LEGS[0]
    assert sorted(p.name for p in leg.iterdir()) == ["kept", "tool"]


@pytest.mark.parametrize("made", [True, False], ids=["empty", "absent"])
def test_no_archive_is_refused_by_name(
    work: Path, capfd: pytest.CaptureFixture[str], *, made: bool
) -> None:
    """An artifact with no archive: one finding, no BINARIES_DIR."""
    if made:
        (work / "shipped-archives").mkdir()
        (work / "shipped-archives" / "notes.txt").write_text("x")
    assert launcher.ended(lambda: unpack_go_legs.main([])) == 1
    assert capfd.readouterr() == ("", NO_ARCHIVES)
    assert not (work / "shipped").exists()


def test_an_argument_is_a_usage_error(
    work: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The step takes no argument: argparse refuses one."""
    with pytest.raises(SystemExit) as stopped:
        unpack_go_legs.main(["extra"])
    out, err = capfd.readouterr()
    assert (stopped.value.code, out) == (support.USAGE, "")
    assert err.endswith("belt unpack-go-legs: error: unrecognized arguments: extra\n")
    assert not (work / "shipped").exists()


def test_the_help_names_the_command(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` names the command and what it does."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        unpack_go_legs.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt unpack-go-legs [-h]\n\n"
            "Unpack the go-binary legs the release SBOM describes\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )
