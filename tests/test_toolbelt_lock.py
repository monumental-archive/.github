"""Table tests for lint:toolbelt-lock, one row per branch, each on its message.

A pin Renovate moves without refreshing mise.lock is red at the pull
request. `belt toolbelt-lock` (belt/toolbelt_lock.py) is the check;
every row plants a real git tree, because `git ls-files` says which
config and lock are the tree's, calls its `main` in this process, and
asserts every line it prints as well as the status. Two rows run the
task's own file.
"""

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import toolbelt_lock
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:toolbelt-lock"
REFUSED = 2

CONFIG = """\
[tools]
node = "26.5.1"
"aqua:rust-lang/rust" = [
  { version = "1.97.1", components = "clippy" },
  "nightly-2026-11-01",
]
"""
LOCK = """\
[[tools.node]]
version = "26.5.1"
backend = "core:node"

[[tools."aqua:rust-lang/rust"]]
version = "1.97.1"

[[tools."aqua:rust-lang/rust"]]
version = "nightly-2026-11-01"
"""
UNREADABLE = "  a file this cannot read is not one it may pass"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def same[T](got: T, want: T, msg: str = "") -> None:
    """Assert two values equal, `want` typed by `got` (mypy.ini: no Any)."""
    assert got == want, msg or None


class Tree:
    """A planted git tree the lint reads."""

    def __init__(self, root: Path, track: support.Track) -> None:
        """Hold the tree and its tracker."""
        self.root = root
        self.track = track

    def plant(
        self, files: dict[str, str], untracked: dict[str, str] | None = None
    ) -> None:
        """Write each file, track `files`, then write `untracked` beside them."""
        for rel, body in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
        self.track(self.root)
        for rel, body in (untracked or {}).items():
            (self.root / rel).write_text(body)


@fixture
def tree(tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch) -> Tree:
    """Stand each row in its own git tree.

    Returns:
        The row's tree.

    """
    monkeypatch.chdir(tmp_path)
    return Tree(tmp_path, track)


def lint(capfd: pytest.CaptureFixture[str]) -> tuple[int, list[str], list[str]]:
    """Run the command in this process over the working directory.

    Returns:
        Its status, then its stdout and stderr lines.

    """
    status = toolbelt_lock.main([])
    out, err = capfd.readouterr()
    return status, out.splitlines(), err.splitlines()


@pytest.mark.parametrize(
    ("files", "untracked", "line"),
    [
        pytest.param({"README.md": "x\n"}, {}, "no mise config, skipped", id="none"),
        pytest.param(
            {"README.md": "x\n"},
            {"mise.toml": CONFIG, "mise.lock": LOCK},
            "no mise config, skipped",
            id="untracked-config",
        ),
        pytest.param({"mise.toml": CONFIG}, {}, "no mise.lock, skipped", id="no-lock"),
        pytest.param(
            {"mise.toml": CONFIG},
            {"mise.lock": LOCK},
            "no mise.lock, skipped",
            id="untracked-lock",
        ),
        pytest.param(
            {"mise/config.toml": CONFIG, "mise.lock": LOCK},
            {},
            "no mise/mise.lock, skipped",
            id="lock-beside-its-config",
        ),
    ],
)
def test_a_tree_without_both_files_skips(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    files: dict[str, str],
    untracked: dict[str, str],
    line: str,
) -> None:
    """Git, not the directory, says which config and lock are the tree's."""
    tree.plant(files, untracked)
    same(lint(capfd), (0, [f"{TASK}: {line}"], []))


@pytest.mark.parametrize(
    ("config", "lock"),
    [
        pytest.param("mise.toml", "mise.lock", id="root"),
        pytest.param("mise/config.toml", "mise/mise.lock", id="canon"),
        pytest.param(".mise.toml", "mise.lock", id="dotted"),
    ],
)
def test_every_pinned_tool_locked_passes(
    tree: Tree, capfd: pytest.CaptureFixture[str], config: str, lock: str
) -> None:
    """An array of versions is one tool; a quoted lock key is the same tool."""
    tree.plant({config: CONFIG, lock: LOCK})
    same(lint(capfd), (0, [f"{TASK}: 2 tools locked in {lock}"], []))


def test_the_first_config_in_order_is_read(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """mise/config.toml before mise.toml, as mise's own task looked."""
    tree.plant({
        "mise/config.toml": CONFIG,
        "mise/mise.lock": LOCK,
        "mise.toml": '[tools]\njq = "1.8.1"\n',
    })
    same(lint(capfd), (0, [f"{TASK}: 2 tools locked in mise/mise.lock"], []))


def test_pinned_tools_absent_from_the_lock_red_in_config_order(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each missing tool is named once, in the order the config pins it."""
    config = '[tools]\nzig = "0.15.1"\n' + CONFIG.removeprefix("[tools]\n")
    config += '"npm:@biomejs/biome" = "2.3.1"\n'
    tree.plant({"mise.toml": config, "mise.lock": LOCK})
    same(
        lint(capfd),
        (
            1,
            [],
            [
                (
                    f"{TASK}: mise.toml pins tools absent from mise.lock:"
                    " zig npm:@biomejs/biome"
                )
            ],
        ),
    )


def test_a_lock_entry_for_another_version_still_counts(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The lint asks for an entry; audit:lock-idempotent asks whether it is current."""
    tree.plant({"mise.toml": '[tools]\nnode = "27.0.0"\n', "mise.lock": LOCK})
    same(lint(capfd), (0, [f"{TASK}: 1 tools locked in mise.lock"], []))


@pytest.mark.parametrize(
    "config",
    [
        pytest.param('[tasks.x]\nrun = "true"\n', id="no-tools-table"),
        pytest.param("[tools]\n", id="empty-tools-table"),
    ],
)
def test_a_config_pinning_nothing_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str], config: str
) -> None:
    """A check that checked nothing does not pass."""
    tree.plant({"mise.toml": config, "mise.lock": LOCK})
    same(lint(capfd), (1, [], [f"{TASK}: no tools parsed from mise.toml"]))


@pytest.mark.parametrize(
    ("files", "said"),
    [
        pytest.param(
            {"mise.toml": "[tools\n", "mise.lock": LOCK},
            "cannot read mise.toml — ",
            id="config-not-toml",
        ),
        pytest.param(
            {"mise.toml": "tools = 1\n", "mise.lock": LOCK},
            "cannot read mise.toml — tools is not an object",
            id="config-tools-not-a-table",
        ),
        pytest.param(
            {"mise.toml": CONFIG, "mise.lock": "[[tools\n"},
            "cannot read mise.lock — ",
            id="lock-not-toml",
        ),
        pytest.param(
            {"mise.toml": CONFIG, "mise.lock": "tools = 1\n"},
            "cannot read mise.lock — tools is not an object",
            id="lock-tools-not-a-table",
        ),
    ],
)
def test_a_file_it_cannot_read_is_refused_by_name(
    tree: Tree, capfd: pytest.CaptureFixture[str], files: dict[str, str], said: str
) -> None:
    """Not TOML, or `tools` not a table: the file named, exit 2."""
    tree.plant(files)
    status, out, err = lint(capfd)
    same((status, out, len(err), err[1]), (REFUSED, [], 2, UNREADABLE))
    assert err[0].startswith(f"{TASK}: {said}"), err


def test_a_config_and_a_lock_it_cannot_read_are_both_named(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """An unreadable config does not hide an unreadable lock: both, one exit 2."""
    tree.plant({"mise.toml": "tools = 1\n", "mise.lock": "tools = 1\n"})
    same(
        lint(capfd),
        (
            REFUSED,
            [],
            [
                f"{TASK}: cannot read mise.toml — tools is not an object",
                UNREADABLE,
                f"{TASK}: cannot read mise.lock — tools is not an object",
                UNREADABLE,
            ],
        ),
    )


def test_a_lock_that_is_not_utf8_is_refused_by_name(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Bytes that are not UTF-8: the loader's refusal, named, exit 2."""
    tree.plant({"mise.toml": CONFIG, "mise.lock": LOCK})
    (tree.root / "mise.lock").write_bytes(b"\xff" + LOCK.encode())
    same(
        lint(capfd),
        (
            REFUSED,
            [],
            [
                f"{TASK}: cannot read mise.lock — not UTF-8: byte 0 cannot be decoded",
                UNREADABLE,
            ],
        ),
    )


def test_the_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """`--help`: the usage line and what the command holds."""
    with pytest.raises(SystemExit) as raised:
        toolbelt_lock.main(["--help"])
    out, err = capfd.readouterr()
    same((raised.value.code, err), (0, ""))
    said = [" ".join(line.split()) for line in out.splitlines()]
    same(
        said[:3],
        [
            "usage: belt toolbelt-lock [-h]",
            "",
            "Every pinned tool has a locked entry (mise config vs mise.lock)",
        ],
    )


def test_toolbelt_lock_takes_no_argument(capfd: pytest.CaptureFixture[str]) -> None:
    """An argument: argparse's usage error."""
    with pytest.raises(SystemExit) as raised:
        toolbelt_lock.main(["mise.toml"])
    same(raised.value.code, support.USAGE)
    _, err = capfd.readouterr()
    assert "unrecognized arguments: mise.toml" in err, err


TASK_ROWS = [
    pytest.param(
        (
            {"mise.toml": CONFIG, "mise.lock": LOCK},
            0,
            [f"{TASK}: 2 tools locked in mise.lock"],
            [],
        ),
        id="pass",
    ),
    pytest.param(
        (
            {"mise.toml": '[tools]\nzig = "0.15.1"\n', "mise.lock": LOCK},
            1,
            [],
            [f"{TASK}: mise.toml pins tools absent from mise.lock: zig"],
        ),
        id="red",
    ),
]


@pytest.mark.parametrize("row", TASK_ROWS)
def test_the_task_file_runs_the_lint(
    tree: Tree,
    env: support.Env,
    task_run: support.TaskRunner,
    row: tuple[dict[str, str], int, list[str], list[str]],
) -> None:
    """lint:toolbelt-lock's own file starts the belt and keeps its status."""
    files, status, out, err = row
    tree.plant(files)
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=tree.root,
        env=env(ORG_PYTHON=sys.executable, ORG_FINDINGS="") | as_mise.env,
        capture_output=True,
        text=True,
    )
    same(done.returncode, status, done.stderr)
    same((done.stdout.splitlines(), done.stderr.splitlines()), (out, err))
