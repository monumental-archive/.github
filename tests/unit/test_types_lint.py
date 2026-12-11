"""Table tests for `lint:types`' command, `belt types-lint` (#445, #2191).

Each row calls `main` in this process. Two plant a tracked tree and
step into it: with no TypeScript tracked the command skips, and with
no project, no tsc, `@ts-nocheck`, a bare `@ts-expect-error` and no
dependencies installed every refusal before tsc runs is said in one run
(#2500). The rest hold the readers (the flags' words, tsc's listing, a
marked file's lines) and the usage. The rows whose project is the
canon's scaffold/tsconfig.json, run under the belt's own tsc and the
delivered `mise/tsc-flags.txt`, are tests/repo/test_types_lint.py's,
and plant their trees with `Planter`.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import re
from typing import TYPE_CHECKING

import pytest

from belt import types_lint
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:types"

SOURCE = "export const a = 1;\n"

MODULE = '{"name": "fixture", "private": true, "type": "module"}\n'

NOCHECK_REMEDY = (
    "  use @ts-expect-error with a written reason on the single line that needs it"
)

BARE_REMEDY = (
    "  the compiler retires the directive when the error goes; it cannot supply the why"
)


class Planter:
    """Plant a row's files as a tracked tree and stand in it, as the task does."""

    def __init__(
        self,
        tree: Path,
        monkeypatch: pytest.MonkeyPatch,
        as_task: Callable[[str], None],
        track: support.Track,
    ) -> None:
        """Hold the row's tree and the fixtures that stand it in."""
        self.tree = tree
        self.monkeypatch = monkeypatch
        self.as_task = as_task
        self.track = track

    def __call__(self, files: dict[str, str]) -> Path:
        """Plant and track `files`, make node_modules and step in.

        Returns:
            The tree.

        """
        self.as_task(TASK)
        for name, text in files.items():
            (self.tree / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / name).write_text(text)
        self.track(self.tree)
        (self.tree / "node_modules").mkdir()
        self.monkeypatch.chdir(self.tree)
        return self.tree


@pytest.fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    track: support.Track,
) -> Planter:
    """Give each row its own Planter.

    Returns:
        The row's Planter.

    """
    return Planter(tmp_path, monkeypatch, as_task, track)


def command() -> int:
    """Run the command as the task file does.

    Returns:
        Its status.

    """
    return types_lint.main([])


@pytest.mark.parametrize(
    "files",
    [
        pytest.param({"README": "x\n"}, id="nothing tracked"),
        pytest.param({"vendor/v.ts": SOURCE}, id="vendored only"),
    ],
)
def test_no_typescript_tracked_is_a_skip(
    files: dict[str, str],
    planted: Callable[[dict[str, str]], Path],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An untracked source is not one either."""
    tree = planted(files)
    (tree / "loose.ts").write_text(SOURCE)
    status = command()
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, f"{TASK}: no TypeScript tracked, skipped\n", "")


def test_every_refusal_before_tsc_is_said_in_one_run(
    planted: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No project, no tsc, both suppressions and no node_modules: five reds, one."""
    tree = planted({
        "package.json": MODULE,
        "src/b.ts": "// @ts-nocheck\n// @ts-expect-error\n",
    })
    (tree / "node_modules").rmdir()
    monkeypatch.setenv("PATH", support.git_only(tree.with_name(f"{tree.name}-bin")))
    status = command()
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        (
            f"{TASK}: TypeScript is tracked but no tsconfig.json is — copy"
            " scaffold/tsconfig.json"
        ),
        (
            "  tsc refuses a file list when a project exists, so a project is how"
            " the org checks"
        ),
        f"{TASK}: tsc missing from the belt",
        f"{TASK}: @ts-nocheck disables checking for an entire file",
        "  src/b.ts:1:// @ts-nocheck",
        NOCHECK_REMEDY,
        f"{TASK}: @ts-expect-error without a written reason",
        "  src/b.ts:2:// @ts-expect-error",
        BARE_REMEDY,
        f"{TASK}: dependencies are not installed, so their types cannot be read",
        (
            "  install from the tracked lockfile before checking (a check against"
            " absent types"
        ),
        "  is not a weaker check, it is a green one that resolved nothing)",
    ]


def test_the_flags_are_every_word_outside_the_comments() -> None:
    """Comments and blank lines are not flags; a value is its own word."""
    text = "--a\n\n# --no\n--b false  # why\n  --c\n"
    assert types_lint.flag_words(text) == ["--a", "--b", "false", "--c"]


def test_a_listing_is_read_relative_to_the_tree() -> None:
    """Under the tree, relative; anywhere else, as printed."""
    text = "/t/src/a.ts\n/lib/lib.es5.d.ts\n/tx/b.ts\n"
    assert types_lint.listed(text, "/t") == {
        "src/a.ts",
        "/lib/lib.es5.d.ts",
        "/tx/b.ts",
    }


def test_a_line_that_is_not_utf8_is_shown_replaced(tmp_path: Path) -> None:
    """The finding is text whatever the file's bytes."""
    path = tmp_path / "a.ts"
    path.write_bytes(b"\xff // @ts-nocheck\n")
    found = types_lint.marked([str(path)], re.compile(rb"@ts-nocheck"))
    assert found == [f"{path}:1:� // @ts-nocheck"]


def test_a_file_that_cannot_be_read_does_not_end_the_reading(tmp_path: Path) -> None:
    """Tracked and deleted, then a marked file: the marked file still named."""
    path = tmp_path / "b.ts"
    path.write_text("// @ts-nocheck\n")
    paths = [str(tmp_path / "gone.ts"), str(path)]
    found = types_lint.marked(paths, types_lint.NOCHECK)
    assert found == [f"{path}:1:// @ts-nocheck"]


def test_a_flags_file_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """--flags: argparse's exit 2, usage and error; the file is the belt's (#2681)."""
    with pytest.raises(SystemExit) as ended:
        types_lint.main(["--flags", "x"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt types-lint [-h]",
        "belt types-lint: error: unrecognized arguments: --flags x",
    ]


def test_the_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """`--help`: the usage line and what the command checks."""
    with pytest.raises(SystemExit) as ended:
        types_lint.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[:3] == [
        "usage: belt types-lint [-h]",
        "",
        "the org's TypeScript type check",
    ]
