"""Table tests for `lint:go` and `fix:go`: belt/go_lint.py, in process (#2191).

Each row plants a git tree and, on a PATH of its own, a `go` and a
`golangci-lint` that log their directory, cache and arguments and exit
as the row says; it stands in the tree and calls the command's `main`, ended as the
launcher ends it.
Each branch's message is asserted whole, and each run's directory and
cache read back from the log.
"""

import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, go_lint, launcher, tracked
from tests.support import shared as support
from tests.support import standins

if TYPE_CHECKING:
    from collections.abc import Callable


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
NO_LINTER = "lint:go: golangci-lint missing from the belt\n"
NO_GO = standins.refused("lint:go", "go")
GO = "#!/bin/sh\n"
# The planted golangci-lint: log where it ran, its cache and arguments,
# then exit 3 in each module RED_IN names, paths from the tree's top.
LINTER = """#!/bin/sh
here=$(pwd -P)
printf '%s|%s|%s\\n' "$here" "$GOLANGCI_LINT_CACHE" "$*" >> "$LINT_LOG"
for red in ${RED_IN:-}; do
  [ "$here" != "$(cd "$TOP/$red" 2> /dev/null && pwd -P)" ] || exit 3
done
"""


class Tree:
    """A planted repository with tools of the row's making."""

    def __init__(self, root: Path, bin_dir: Path, *, env: support.Env) -> None:
        """Hold the tree, its tool directory, and its environment."""
        self.dir = root
        self.bin = bin_dir
        self.env = env(root.parent / "home")
        self.log = bin_dir / "log"

    def track(self, *names: str) -> None:
        """Write each file empty and stage it."""
        for name in names:
            path = self.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")
        add = ["git", "add", "--", *names]
        subprocess.run(add, cwd=self.dir, env=self.env, check=True)

    def runs(self) -> list[str]:
        """Read the planted linter's log, the tree's top written as `.`.

        Returns:
            One `directory|cache|arguments` entry per run, in order.

        """
        if not self.log.exists():
            return []
        top = str(self.dir.resolve())
        text = self.log.read_text()
        return text.replace(top, ".").splitlines()


@pytest.fixture
def tree(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    store: standins.Store,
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
    planted = Tree(root, bin_dir, env=env)
    (bin_dir / "git").symlink_to(support.tool("git"))
    for name, value in planted.env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("TOP", str(root))
    monkeypatch.setenv("LINT_LOG", str(planted.log))
    monkeypatch.chdir(root)
    as_task(TASK)
    subprocess.run(["git", "init", "-q"], cwd=root, env=planted.env, check=True)
    store.toolchain(bin_dir / "go", GO)
    store.plant(bin_dir / "golangci-lint", LINTER)
    planted.track(".golangci.yml")
    return planted


def judged(capfd: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    """Run the command in the tree.

    Returns:
        Its status, standard output and standard error.

    """
    status = launcher.ended(lambda: go_lint.main(list(argv)))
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


def test_every_red_module_is_named_in_one_run(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A red module does not stop the run: each red one is the subject."""
    tree.track("a/go.mod", "b/go.mod", "c/go.mod")
    monkeypatch.setenv("RED_IN", "a c")
    assert judged(capfd) == (1, "", RED.format("a") + RED.format("c"))
    assert [run.split("|")[0] for run in tree.runs()] == ["./a", "./b", "./c"]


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
        ["git", "rm", "-q", "--cached", ".golangci.yml"],
        cwd=tree.dir,
        env=tree.env,
        check=True,
    )
    tree.track("go.mod")
    assert judged(capfd) == (1, "", NO_CONFIG)
    assert tree.runs() == []


def lacks() -> str:
    """Give the line for the environment file no row's tree tracks.

    Returns:
        It, as printed.

    """
    return f"  {support.lacks('go')}\n"


def test_no_linter_is_red(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """The belt pins golangci-lint; its absence is said by name."""
    (tree.bin / "golangci-lint").unlink()
    tree.track("go.mod")
    assert judged(capfd) == (1, "", NO_LINTER + lacks())


def test_no_linter_and_no_config_are_both_said(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two missing inputs are each said, then red once, and nothing runs."""
    (tree.bin / "golangci-lint").unlink()
    subprocess.run(
        ["git", "rm", "-q", "--cached", ".golangci.yml"],
        cwd=tree.dir,
        env=tree.env,
        check=True,
    )
    tree.track("go.mod")
    assert judged(capfd) == (1, "", NO_LINTER + lacks() + NO_CONFIG)


def test_the_missing_linter_and_config_raise_one_refusal_each(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A group of the two refusals, in that order, before any module runs."""
    (tree.bin / "golangci-lint").unlink()
    subprocess.run(
        ["git", "rm", "-q", "--cached", ".golangci.yml"],
        cwd=tree.dir,
        env=tree.env,
        check=True,
    )
    tree.track("go.mod")
    with pytest.RaisesGroup(
        findings.RefusedError,
        findings.RefusedError,
        match=r"^lint:go cannot run$",
    ) as group:
        go_lint.main([])
    assert [
        (str(each), each.detail, each.subject, each.status)
        for each in group.value.exceptions
        if isinstance(each, findings.RefusedError)
    ] == [
        (
            "golangci-lint missing from the belt",
            (support.lacks("go"),),
            "",
            1,
        ),
        (
            (
                "Go is tracked but no .golangci.yml is — copy"
                " scaffold/.golangci.yml (#392)"
            ),
            (go_lint.DEFAULTS,),
            "",
            1,
        ),
    ]
    assert len(group.value.exceptions) == 2
    assert tree.runs() == []
    capfd.readouterr()


@pytest.mark.parametrize(
    ("task", "argv"), [("lint:go", []), ("fix:go", ["--fix"])], ids=["lint", "fix"]
)
def test_no_go_mod_is_the_task_s_skip(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
    task: str,
    argv: list[str],
) -> None:
    """No go.mod tracked (a vendored one is not the repository's): the skip.

    Said before go is looked for, and nothing runs.
    """
    (tree.bin / "go").unlink()
    tree.track("vendor/x/go.mod")
    as_task(task)
    assert judged(capfd, *argv) == (0, f"{task}: no go.mod tracked, skipped\n", "")
    assert tree.runs() == []


def test_no_go_is_red(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A tracked go.mod and no go is a broken toolchain, never a skip."""
    (tree.bin / "go").unlink()
    tree.track("go.mod")
    assert judged(capfd) == (1, "", NO_GO)
    assert judged(capfd, "--fix") == (1, "", NO_GO)


def test_fix_fixes_then_formats_each_module(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """`run --fix` with findings at 0, then `fmt`, in each module; silent."""
    tree.track("a/go.mod", "b/go.mod")
    assert judged(capfd, "--fix") == (0, "", "")
    assert tree.runs() == [
        f"./a|{cache(tree)}|run --fix --issues-exit-code 0",
        f"./a|{cache(tree)}|fmt",
        f"./b|{cache(tree)}|run --fix --issues-exit-code 0",
        f"./b|{cache(tree)}|fmt",
    ]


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

    The lint's one run and the fix's two; online, each is as it was.
    """
    tree.track("go.mod")
    asked = "${GOPROXY-unset},${GONOPROXY-unset},${GOSUMDB-unset}"
    linter = f'#!/bin/sh\necho "{asked}" >> "{tree.log}"\n'
    store.plant(tree.bin / "golangci-lint", linter)
    monkeypatch.setenv("MISE_OFFLINE", switch)
    assert [go_lint.main([]), go_lint.main(["--fix"])] == [0, 0]
    assert tree.runs() == [told] * 3


def test_fix_stops_at_the_first_failure_with_its_status(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing fix ends the run with the linter's own status (#2496)."""
    tree.track("a/go.mod", "b/go.mod")
    monkeypatch.setenv("RED_IN", "a")
    assert judged(capfd, "--fix") == (3, "", "")
    assert tree.runs() == [f"./a|{cache(tree)}|run --fix --issues-exit-code 0"]


def test_a_git_that_cannot_name_its_dir_ends_the_run(
    tree: Tree, capfd: pytest.CaptureFixture[str], store: standins.Store
) -> None:
    """No git dir to pin the cache in: git's failure, and no module runs (#572)."""
    tree.track("go.mod")
    real = (tree.bin / "git").readlink()
    refuses = f'[ "$1" != rev-parse ] || exit {support.GIT_FATAL}'
    store.plant(tree.bin / "git", f'#!/bin/sh\n{refuses}\nexec {real} "$@"\n')
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=rf"^git could not name its directory \(exit {support.GIT_FATAL}\): $",
    ):
        go_lint.main([])
    assert tree.runs() == []
    capfd.readouterr()
