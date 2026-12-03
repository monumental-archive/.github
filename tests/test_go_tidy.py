"""Table tests for `lint:go-tidy` and `fix:go-tidy`: belt/go_tidy.py (#2191).

Each row plants a git tree and, on a PATH of its own, a `go` that logs
its directory and arguments, prints a diff, and exits 1 in the module
the row names; it stands in the tree and calls the command's `main`.
Each branch's message is asserted whole, and each run read back from
the log.
"""

import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from belt import go_tidy
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest

GIT = support.tool("git")
SH = support.tool("sh")
TASK = "lint:go-tidy"
DIFF = "--- go.mod\n+++ go.mod\n"
SKIP_FIX = "fix:go-tidy: no go.mod tracked, skipped\n"
NO_GO = "lint:go-tidy: go.mod present but go missing — pin go in mise.toml\n"
UNTIDY = (
    "lint:go-tidy: {} does not match the source — apply the diff above\n"
    "  mise run fix:go-tidy\n"
)
# The planted go: log where it ran and its arguments, then in the module
# RED_IN names (a path from the tree's top) print a diff and exit 1.
GO = """#!{sh}
here=$(pwd -P)
printf '%s|%s\\n' "$here" "$*" >> "{log}"
[ "$here" != "$(cd "$TOP/${{RED_IN:-none}}" 2> /dev/null && pwd -P)" ] || {{
  printf '%s' '{diff}'
  exit 1
}}
"""


class Tree:
    """A planted repository with a `go` of the row's making."""

    def __init__(self, root: Path, bin_dir: Path, environ: dict[str, str]) -> None:
        """Hold the tree, its tool directory and its environment."""
        self.dir = root
        self.bin = bin_dir
        self.env = environ
        self.log = bin_dir / "log"

    def track(self, *names: str) -> None:
        """Write each file empty and stage it."""
        for name in names:
            path = self.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")
        add = [GIT, "add", "--", *names]
        subprocess.run(add, cwd=self.dir, env=self.env, check=True)

    def runs(self) -> list[str]:
        """Read the planted go's log, the tree's top written as `.`.

        Returns:
            One `directory|arguments` entry per run, in order.

        """
        if not self.log.exists():
            return []
        text = self.log.read_text(encoding="utf-8")
        return text.replace(str(self.dir), ".").splitlines()


@fixture
def tree(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Tree:
    """Plant a repository and a `go`, and stand in it.

    Returns:
        The tree; nothing is on its PATH but the row's `go`.

    """
    base = Path(str(tmp_path)).resolve()
    root = base / "repo"
    root.mkdir()
    bin_dir = base / "bin"
    bin_dir.mkdir()
    environ = env(base / "home")
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("TOP", str(root))
    monkeypatch.delenv("RED_IN", raising=False)
    monkeypatch.chdir(root)
    as_task(TASK)
    planted = Tree(root, bin_dir, environ)
    subprocess.run([GIT, "init", "-q"], cwd=root, env=environ, check=True)
    go = bin_dir / "go"
    go.write_text(GO.format(sh=SH, log=planted.log, diff=DIFF), encoding="utf-8")
    go.chmod(0o755)
    return planted


def judged(capfd: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    """Run the command in the tree.

    Returns:
        Its status, standard output and standard error.

    """
    status = go_tidy.main(list(argv))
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


def test_the_first_untidy_module_is_red_under_its_diff(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Go's diff, then the finding naming the manifest; nothing after it runs."""
    tree.track("a/go.mod", "b/go.mod", "c/go.mod")
    monkeypatch.setenv("RED_IN", "b")
    assert judged(capfd) == (1, DIFF, UNTIDY.format("b/go.mod"))
    assert [run.split("|")[0] for run in tree.runs()] == ["./a", "./b"]


def test_an_untidy_root_module_is_named_as_go_mod(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The root's manifest is named as tracked, `go.mod`."""
    tree.track("go.mod")
    monkeypatch.setenv("RED_IN", ".")
    assert judged(capfd) == (1, DIFF, UNTIDY.format("go.mod"))


def test_no_go_is_red(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A tracked go.mod and no go is a broken toolchain, never a skip."""
    (tree.bin / "go").unlink()
    tree.track("go.mod")
    assert judged(capfd) == (1, "", NO_GO)
    assert judged(capfd, "--fix") == (1, "", NO_GO)


def test_no_module_is_skipped(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A vendored go.mod is not the repository's own; both tasks skip by name."""
    tree.track("vendor/x/go.mod")
    assert judged(capfd) == (0, "lint:go-tidy: no go.mod tracked, skipped\n", "")
    assert judged(capfd, "--fix") == (0, SKIP_FIX, "")
    assert tree.runs() == []


def test_fix_tidies_each_module_silently(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """`go mod tidy` without `-diff`, in each module; nothing said."""
    tree.track("a/go.mod", "b/go.mod")
    assert judged(capfd, "--fix") == (0, "", "")
    assert tree.runs() == ["./a|mod tidy", "./b|mod tidy"]


def test_fix_stops_at_the_first_failure_with_its_status(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing tidy ends the run with go's status, as `set -e` did."""
    tree.track("a/go.mod", "b/go.mod")
    monkeypatch.setenv("RED_IN", "a")
    assert judged(capfd, "--fix") == (1, DIFF, "")
    assert tree.runs() == ["./a|mod tidy"]
