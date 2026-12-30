"""`lint:deny` run as mise runs it, before the real cargo-deny (#3861).

What cargo-deny says of an allowance nothing uses is a fact of the real
tool, so these rows start the task's file on a planted workspace with the
one the belt pins. The workspace has one crate and no dependency, so
nothing is fetched. The decisions of the belt's own code are tests/unit/'s.
"""

import subprocess
from typing import TYPE_CHECKING, Protocol

import pytest

from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

# A crate only a build for Windows compiles, and the class that ships one.
WINDOWS = {
    "Cargo.toml": (
        '[package]\nname = "alone"\nversion = "0.1.0"\nedition = "2024"\n'
        "publish = false\n"
        "[target.'cfg(windows)'.dependencies]\nservice = { path = \"service\" }\n"
        "[workspace]\n"
    ),
    "Cargo.lock": (
        'version = 4\n\n[[package]]\nname = "alone"\nversion = "0.1.0"\n'
        'dependencies = [\n "service",\n]\n\n'
        '[[package]]\nname = "service"\nversion = "0.1.0"\n'
    ),
    "service/Cargo.toml": (
        '[package]\nname = "service"\nversion = "0.1.0"\nedition = "2024"\n'
        "publish = false\n"
    ),
    "service/src/lib.rs": "",
}
SHIPS = """\
default-branch = "main"
[workflows."publish.yml"]
classes = "rust-binary"
"""
CRATE = {
    "Cargo.toml": (
        '[package]\nname = "alone"\nversion = "0.1.0"\nedition = "2024"\n'
        "publish = false\n"
    ),
    "Cargo.lock": 'version = 4\n\n[[package]]\nname = "alone"\nversion = "0.1.0"\n',
    "src/lib.rs": "",
}


class Linted(Protocol):
    """The `linted` fixture: the task on a workspace with this deny.toml."""

    def __call__(
        self, lists: str, files: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Plant the workspace, `files` over its own, and run the task."""
        ...


@pytest.fixture
def linted(
    tmp_path: Path,
    env: support.Env,
    track: support.Track,
    task_run: repo_support.TaskRunner,
    machine_pins: None,
) -> Linted:
    """Give a row its runner.

    Returns:
        The runner: the finished run, both streams captured.

    """
    del machine_pins

    def run(
        lists: str, files: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        tree = tmp_path / "tree"
        for name, text in (CRATE | (files or {}) | {"deny.toml": lists}).items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_text(text)
        track(tree)
        as_mise = task_run("lint:deny")
        return subprocess.run(
            as_mise.argv,
            cwd=tree,
            env=env() | as_mise.env,
            capture_output=True,
            text=True,
        )

    return run


@pytest.mark.parametrize(
    ("lists", "said"),
    [
        (
            '[[bans.build.allow-build-scripts]]\ncrate = "gone"\n',
            "error[unmatched-allow-build-script]",
        ),
        ('[[bans.skip]]\ncrate = "gone"\n', "error[unmatched-skip]"),
        ('[[bans.skip]]\ncrate = "alone"\n', "error[unnecessary-skip]"),
        ('[[bans.skip-tree]]\ncrate = "gone"\n', "error[unmatched-skip-root]"),
    ],
)
def test_an_allowance_nothing_uses_is_red_on_its_line(
    linted: Linted, lists: str, said: str
) -> None:
    """In cargo-deny's words, at the line of the repository's own file."""
    done = linted(f"# why\n{lists}")
    assert done.returncode == 1, done.stdout + done.stderr
    assert said in done.stderr
    assert "/deny.toml:3:10\n" in done.stderr


@pytest.mark.parametrize(
    ("shipped", "said"),
    [
        ("", "error[unmatched-skip]"),
        (SHIPS, "error[unmatched-skip]"),
        (
            f'{SHIPS}binary-targets = "x86_64-pc-windows-msvc"\n',
            "error[unnecessary-skip]",
        ),
    ],
)
def test_the_graph_is_that_of_the_targets_tested_or_shipped(
    linted: Linted, shipped: str, said: str
) -> None:
    """A crate for Windows is in the graph where a release ships for Windows."""
    files = WINDOWS | ({".github/canon.toml": shipped} if shipped else {})
    done = linted('[[bans.skip]]\ncrate = "service"\n', files)
    assert done.returncode == 1, done.stdout + done.stderr
    assert said in done.stderr


def test_a_skip_tree_that_hides_nothing_is_red(linted: Linted) -> None:
    """cargo-deny says nothing of it, so the belt does."""
    done = linted('[[bans.skip-tree]]\ncrate = "alone"\n')
    assert done.returncode == 1, done.stdout + done.stderr
    assert "error[" not in done.stderr
    assert "lint:deny: skip-tree no longer needed: alone\n" in done.stderr


def test_the_scaffold_s_stub_is_green(linted: Linted) -> None:
    """The file every repository copies, as it is copied."""
    done = linted((repo_support.CANON / "scaffold" / "deny.toml").read_text())
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout == "bans ok, licenses ok, sources ok\n"
