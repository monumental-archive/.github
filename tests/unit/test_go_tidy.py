"""Table tests for `lint:go-tidy` and `fix:go-tidy`: belt/go_tidy.py (#2191).

Each row plants a git tree and, on a PATH of its own, a `go` that logs
its directory and arguments, prints a diff, and exits 1 in the module
the row names; it stands in the tree and calls the command's `main`,
ended as the launcher ends it.
Each branch's message is asserted whole, and each run read back from
the log.
"""

from typing import TYPE_CHECKING

import pytest

from belt import go_tidy, launcher
from tests.support import shared as support
from tests.support import standins
from tests.support.go_tree import Tree

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

SH = support.tool("sh")
TASK = "lint:go-tidy"
DIFF = "--- go.mod\n+++ go.mod\n"
NO_GO = standins.refused("lint:go-tidy", "go")
UNTIDY = (
    "lint:go-tidy: {} does not match the source — apply the diff above\n"
    "  mise run fix:go-tidy\n"
)
# The planted go: log where it ran and its arguments, then in each module
# RED_IN names (paths from the tree's top, space-separated) print a diff
# and exit 1.
GO = """#!{sh}
here=$(pwd -P)
printf '%s|%s\\n' "$here" "$*" >> "{log}"
for red in $RED_IN; do
  [ "$here" != "$(cd "$TOP/$red" 2> /dev/null && pwd -P)" ] || {{
    printf '%s' '{diff}'
    exit 1
  }}
done
"""


@pytest.fixture
def tree(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    store: standins.Store,
) -> Tree:
    """Plant a repository and a `go`, and stand in it.

    Returns:
        The tree; nothing is on its PATH but the row's `go`.

    """
    planted = Tree(tmp_path, env=env, monkeypatch=monkeypatch)
    as_task(TASK)
    go = GO.format(sh=SH, log=planted.log, diff=DIFF)
    store.toolchain(planted.bin / "go", go)
    return planted


def judged(capfd: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    """Run the command in the tree.

    Returns:
        Its status, standard output and standard error.

    """
    status = launcher.ended(lambda: go_tidy.main(list(argv)))
    out, err = capfd.readouterr()
    return status, out, err


def test_every_module_is_checked_in_its_directory(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each module outside vendor/ runs `-diff`, in git's order."""
    tree.track("go.mod", "tools/go.mod", "a/b/go.mod", "vendor/x/go.mod")
    assert judged(capfd) == (0, "lint:go-tidy: 3 module(s) match their source\n", "")
    assert tree.runs() == [
        "./a/b|mod tidy -diff",
        ".|mod tidy -diff",
        "./tools|mod tidy -diff",
    ]


def test_every_untidy_module_is_named_under_its_diff(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each untidy module's diff and finding; every module runs; red once."""
    tree.track("a/go.mod", "b/go.mod", "c/go.mod")
    monkeypatch.setenv("RED_IN", "a c")
    expected = UNTIDY.format("a/go.mod") + UNTIDY.format("c/go.mod")
    assert judged(capfd) == (1, DIFF + DIFF, expected)
    assert [run.split("|")[0] for run in tree.runs()] == ["./a", "./b", "./c"]


def test_an_untidy_root_module_is_named_as_go_mod(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The root's manifest is named as tracked, `go.mod`."""
    tree.track("go.mod")
    monkeypatch.setenv("RED_IN", ".")
    assert judged(capfd) == (1, DIFF, UNTIDY.format("go.mod"))


@pytest.mark.parametrize(
    ("task", "argv"),
    [("lint:go-tidy", []), ("fix:go-tidy", ["--fix"])],
    ids=["lint", "fix"],
)
def test_no_go_mod_is_the_task_s_skip(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
    task: str,
    argv: list[str],
) -> None:
    """No go.mod tracked (a vendored one is not the repository's): the skip.

    Said before go is looked for, and go never runs.
    """
    (tree.bin / "go").unlink()
    tree.track("vendor/x/go.mod")
    as_task(task)
    assert judged(capfd, *argv) == (0, f"{task}: no go.mod tracked, skipped\n", "")


def test_no_go_is_red(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A tracked go.mod and no go is a broken toolchain, never a skip."""
    (tree.bin / "go").unlink()
    tree.track("go.mod")
    assert judged(capfd) == (1, "", NO_GO)
    assert judged(capfd, "--fix") == (1, "", NO_GO)


def test_fix_tidies_each_module_silently(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """`go mod tidy` without `-diff`, in each module; nothing said."""
    tree.track("a/go.mod", "b/go.mod")
    assert judged(capfd, "--fix") == (0, "", "")
    assert tree.runs() == ["./a|mod tidy", "./b|mod tidy"]


@pytest.mark.parametrize(
    ("switch", "told"),
    [
        ("1", "off,none,sum.golang.org file:///dev/null"),
        ("0", "unset,unset,unset"),
    ],
)
def test_go_makes_no_request_where_the_run_is_offline(
    tree: Tree,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
    switch: str,
    told: str,
) -> None:
    """No proxy, no module past it, no checksum database in reach (#3753).

    The lint and the fix; online, each is as it was.
    """
    tree.track("go.mod")
    asked = "${GOPROXY-unset},${GONOPROXY-unset},${GOSUMDB-unset}"
    store.plant(tree.bin / "go", f'#!{SH}\necho "{asked}" >> "{tree.log}"\n')
    monkeypatch.setenv("MISE_OFFLINE", switch)
    assert [go_tidy.main([]), go_tidy.main(["--fix"])] == [0, 0]
    assert tree.runs() == [told, told]


def test_fix_stops_at_the_first_failure_with_its_status(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing tidy ends the run with go's status (#2496)."""
    tree.track("a/go.mod", "b/go.mod")
    monkeypatch.setenv("RED_IN", "a")
    assert judged(capfd, "--fix") == (1, DIFF, "")
    assert tree.runs() == ["./a|mod tidy"]
