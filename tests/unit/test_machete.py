"""lint:machete reads the tracked manifests only (#2008).

cargo-machete with no arguments walks the directory itself and reads
every Cargo.toml git does not ignore, tracked or not: an untracked
scratch crate with an unused dependency reddened the gate for a file
that is not in the commit. belt/machete.py hands the tool the tracked
manifests (belt/selections.py) as its arguments.

The rows call the command's `main` in this process with the belt's real
cargo-machete, in a tree they track. Red rows assert the manifest the
tool names, not just the status. The table of every branch is
tests/unit/test_tool_commands.py's; this file runs under the belt's
tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

import pytest

from belt import launcher, machete
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

CLEAN = '[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n'
UNUSED = CLEAN + '\n[dependencies]\nserde = "1"\n'


def crate(tree: Path, where: str, manifest: str) -> None:
    """Plant a crate: its manifest and an empty library."""
    root = tree / where
    (root / "src").mkdir(parents=True)
    (root / "Cargo.toml").write_text(manifest.format(name=root.name or "root"))
    (root / "src" / "lib.rs").write_text("")


def linted(
    tree: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> tuple[int, str]:
    """Run the command in the tree with the real cargo-machete.

    Returns:
        Its status and standard output.

    """
    support.tool("cargo-machete")
    as_task("lint:machete")
    monkeypatch.chdir(tree)
    status = launcher.ended(lambda: machete.main([]))
    return status, capfd.readouterr().out


def test_an_untracked_crate_is_not_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """An unused dependency in an untracked crate: green."""
    crate(tmp_path, "root", CLEAN)
    track(tmp_path)
    crate(tmp_path, "scratch", UNUSED)
    status, out = linted(tmp_path, monkeypatch, capfd, as_task)
    assert status == 0, out
    assert "scratch" not in out
    assert out.endswith("lint:machete: no unused dependencies\n")


def test_a_tracked_unused_dependency_reds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """An unused dependency in a tracked member: red, naming it."""
    crate(tmp_path, "root", CLEAN)
    crate(tmp_path, "fuzz", UNUSED)
    track(tmp_path)
    status, out = linted(tmp_path, monkeypatch, capfd, as_task)
    assert status != 0, out
    assert "fuzz/Cargo.toml" in out
    assert "serde" in out
    assert "no unused dependencies" not in out


def test_help_names_the_command_and_its_rule(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` is the usage and the rule, the module's first line."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        machete.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr().out == (
        "usage: belt machete [-h]\n\n"
        "lint:machete: no unused Rust dependency, read statically.\n\n"
        "options:\n  -h, --help  show this help message and exit\n"
    )
