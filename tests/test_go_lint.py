"""Table tests for `lint:go` and `fix:go`: belt/go_lint.py, in process (#2191).

Each row plants a git tree and, on a PATH of its own, a `go` and a
`golangci-lint` that log their directory, cache and arguments and exit
as the row says; it stands in the tree and calls the command's `main`.
Each branch's message is asserted whole, and each run's directory and
cache read back from the log.
"""

import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from belt import go_lint
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest

GIT = support.tool("git")
SH = support.tool("sh")
TASK = "lint:go"
RED = (
    "lint:go: {}: findings above — run fix:go for the fixable ones and the"
    " format; the rest by hand\n"
)
NO_CONFIG = (
    "lint:go: Go is tracked but no .golangci.yml is — copy"
    " scaffold/.golangci.yml (#392)\n"
    "  without it golangci-lint runs its five default linters, not the"
    " org's default: all\n"
)
NO_GO = "lint:go: go.mod present but go missing — pin go in mise.toml\n"
# The planted golangci-lint: log where it ran, its cache and arguments,
# then exit 3 in the module RED_IN names, a path from the tree's top.
LINTER = """#!{sh}
here=$(pwd -P)
printf '%s|%s|%s\\n' "$here" "$GOLANGCI_LINT_CACHE" "$*" >> "{log}"
[ "$here" != "$(cd "$TOP/${{RED_IN:-none}}" 2> /dev/null && pwd -P)" ] || exit 3
"""


class Tree:
    """A planted repository with tools of the row's making."""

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

    def tool(self, name: str, text: str) -> None:
        """Plant an executable on the row's PATH."""
        path = self.bin / name
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def runs(self) -> list[str]:
        """Read the planted linter's log, the tree's top written as `.`.

        Returns:
            One `directory|cache|arguments` entry per run, in order.

        """
        if not self.log.exists():
            return []
        top = str(self.dir.resolve())
        text = self.log.read_text(encoding="utf-8")
        return text.replace(top, ".").splitlines()


@fixture
def tree(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Tree:
    """Plant a repository with go, golangci-lint and a config, and stand in it.

    Returns:
        The tree; nothing is on its PATH but the row's tools.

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
    planted.tool("go", f"#!{SH}\n")
    planted.tool("golangci-lint", LINTER.format(sh=SH, log=planted.log))
    planted.track(".golangci.yml")
    return planted


def judged(capfd: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    """Run the command in the tree.

    Returns:
        Its status, standard output and standard error.

    """
    status = go_lint.main(list(argv))
    out, err = capfd.readouterr()
    return status, out, err


def cache(tree: Tree) -> str:
    """Name the cache every run in the tree is given.

    Returns:
        The planted checkout's git dir, then `golangci-lint`.

    """
    return f"{tree.dir / '.git'}/golangci-lint".replace(str(tree.dir), ".")


def test_every_module_is_linted_in_its_directory(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Root, nested and deeper modules, in git's order, each in its own directory."""
    tree.track("go.mod", "tools/go.mod", "a/b/c/go.mod", "vendor/x/go.mod")
    assert judged(capfd) == (0, "lint:go: 3 module(s) linted and format-checked\n", "")
    assert tree.runs() == [
        f"./a/b/c|{cache(tree)}|run",
        f".|{cache(tree)}|run",
        f"./tools|{cache(tree)}|run",
    ]


def test_the_first_red_module_is_named_and_stops_the_run(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A red module is the subject, and no module after it runs."""
    tree.track("a/go.mod", "b/go.mod", "c/go.mod")
    monkeypatch.setenv("RED_IN", "b")
    assert judged(capfd) == (1, "", RED.format("b"))
    assert [run.split("|")[0] for run in tree.runs()] == ["./a", "./b"]


def test_a_red_root_module_is_named_as_the_top(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The root module's directory is `.`, as dirname names it."""
    tree.track("go.mod")
    monkeypatch.setenv("RED_IN", ".")
    assert judged(capfd) == (1, "", RED.format("."))


def test_no_config_is_red_before_any_run(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Without .golangci.yml the linter runs five linters, so it never runs."""
    subprocess.run(
        [GIT, "rm", "-q", "--cached", ".golangci.yml"],
        cwd=tree.dir,
        env=tree.env,
        check=True,
    )
    tree.track("go.mod")
    assert judged(capfd) == (1, "", NO_CONFIG)
    assert tree.runs() == []


def test_no_linter_is_red(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """The belt pins golangci-lint; its absence is said by name."""
    (tree.bin / "golangci-lint").unlink()
    tree.track("go.mod")
    assert judged(capfd) == (1, "", "lint:go: golangci-lint missing from the belt\n")


def test_no_go_is_red(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A tracked go.mod and no go is a broken toolchain, never a skip."""
    (tree.bin / "go").unlink()
    tree.track("go.mod")
    assert judged(capfd) == (1, "", NO_GO)
    assert judged(capfd, "--fix") == (1, "", NO_GO)


def test_no_module_is_skipped(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A vendored go.mod is not the repository's own; both tasks skip by name."""
    tree.track("vendor/x/go.mod")
    assert judged(capfd) == (0, "lint:go: no go.mod tracked, skipped\n", "")
    assert judged(capfd, "--fix") == (0, "fix:go: no go.mod tracked, skipped\n", "")


def test_fix_fixes_then_formats_each_module(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """`run --fix`, then `fmt`, in each module; silent on success."""
    tree.track("a/go.mod", "b/go.mod")
    assert judged(capfd, "--fix") == (0, "", "")
    assert tree.runs() == [
        f"./a|{cache(tree)}|run --fix",
        f"./a|{cache(tree)}|fmt",
        f"./b|{cache(tree)}|run --fix",
        f"./b|{cache(tree)}|fmt",
    ]


def test_fix_stops_at_the_first_failure_with_its_status(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing fix ends the run with the linter's own status, as `set -e` did."""
    tree.track("a/go.mod", "b/go.mod")
    monkeypatch.setenv("RED_IN", "a")
    assert judged(capfd, "--fix") == (3, "", "")
    assert tree.runs() == [f"./a|{cache(tree)}|run --fix"]
