"""Table tests for `lint:go` and `fix:go`: belt/go_lint.py, in process (#2191).

Each row plants a git tree and, on a PATH of its own, a `go` and a
`golangci-lint`: the first gives the module path a go.mod states, and the
second logs its directory, cache and arguments, keeps the config it was
handed, and exits as the row says. It stands in the tree and calls the
command's `main`, ended as the launcher ends it.
Each branch's message is asserted whole, and each run's directory and
cache read back from the log.
"""

import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    decoded,
    findings,
    go_lint,
    golangci_config,
    launcher,
    tracked,
    workflow_yaml,
)
from tests.support import shared as support
from tests.support import standins

if TYPE_CHECKING:
    from collections.abc import Callable


TASK = "lint:go"
RED = (
    "lint:go: {}: findings above — run fix:go for the fixable ones and the"
    " format; the rest by hand\n"
)
NO_LINTER = "lint:go: golangci-lint missing from the belt\n"
NO_GO = standins.refused("lint:go", "go")
# The planted go: `go mod edit -json`, of a go.mod that is its one line.
GO = """#!/bin/sh
[ "$*" = "mod edit -json" ] || exit 99
read -r _ module < go.mod
printf '{"Module": {"Path": "%s"}}' "$module"
"""
# The planted golangci-lint: log where it ran, its cache and arguments, the
# config last, and keep that config, a line with no end; then exit 3 in each
# module RED_IN names, paths from the tree's top.
LINTER = """#!/bin/sh
here=$(pwd -P)
for config; do :; done
given="$*"
printf '%s|%s|%s\\n' "$here" "$GOLANGCI_LINT_CACHE" "${given% "$config"}" >> "$LINT_LOG"
read -r held < "$config"
printf '%s\\n' "$held" >> "$LINT_LOG.configs"
for red in ${RED_IN:-}; do
  [ "$here" != "$(cd "$TOP/$red" 2> /dev/null && pwd -P)" ] || exit 3
done
"""
BANNED = """\
linters:
  settings:
    forbidigo:
      forbid:
        - pattern: ^gh\\.List$
          msg: why
"""
JOINED = """\
linters:
  settings:
    depguard:
      rules:
        jsonx:
          files: [$all]
          deny: [{pkg: encoding/json$, desc: x}]
  exclusions:
    rules:
      - {path: internal/gh/, linters: [forbidigo]}
"""
HOLE = "<module-path>"


class Tree:
    """A planted repository with tools of the row's making."""

    def __init__(self, root: Path, bin_dir: Path, *, env: support.Env) -> None:
        """Hold the tree, its tool directory, and its environment."""
        self.dir = root
        self.bin = bin_dir
        self.env = env(root.parent / "home")
        self.log = bin_dir / "log"

    def track(self, *names: str) -> None:
        """Write a go.mod at each path, its module named for it, and stage it."""
        self.write({name: f"module example.com/{name}\n" for name in names})

    def write(self, files: dict[str, str]) -> None:
        """Write each file's text and stage it."""
        for name, text in files.items():
            path = self.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        add = ["git", "add", "--", *files]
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

    def configs(self) -> list[dict[str, object]]:
        """Read the config each run was handed.

        Returns:
            The documents, in the order of the runs.

        """
        held = self.log.with_name("log.configs").read_bytes()
        return [
            decoded.as_object(decoded.load_json(line), "a config")
            for line in decoded.lines(held)
        ]


@pytest.fixture
def tree(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    store: standins.Store,
) -> Tree:
    """Plant a repository with go and golangci-lint, and stand in it.

    Returns:
        The tree; nothing is on its PATH but the row's tools.

    """
    base = Path(str(tmp_path)).resolve()
    root = base / "repo"
    root.mkdir()
    bin_dir = base / "bin"
    bin_dir.mkdir()
    planted = Tree(root, bin_dir, env=env)
    for name in ("git", "yq"):
        (bin_dir / name).symlink_to(support.tool(name))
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
        f"./a/b/c|{cache(tree)}|run --config",
        f".|{cache(tree)}|run --config",
        f"./tools|{cache(tree)}|run --config",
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


def linters(config: dict[str, object], *keys: str) -> object:
    """Look a key of the config's `linters` up.

    Returns:
        What it holds there; None where it holds nothing.

    """
    found: object = config["linters"]
    for key in keys:
        found = decoded.as_object(found, key).get(key)
    return found


def test_a_module_with_no_file_is_linted_by_the_policy(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Its module path the one its own go.mod states, in all three places (#3864)."""
    tree.track("go.mod", "tools/go.mod")
    assert judged(capfd) == (0, "lint:go: 2 module(s) linted and format-checked\n", "")
    policy = golangci_config.POLICY.read_text()
    assert policy.count(f": {HOLE}\n") == 1
    assert policy.count(f"- {HOLE}/*\n") == 1
    assert policy.count(f"- prefix({HOLE})\n") == 1
    assert tree.configs() == [
        workflow_yaml.load_document(policy.replace(HOLE, module).encode())
        | {"run": {"relative-path-mode": "gomod"}}
        for module in ("example.com/go.mod", "example.com/tools/go.mod")
    ]


def test_a_pattern_of_its_own_turns_forbidigo_on_with_it(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """For the module that states one, and off for the one that does not."""
    tree.track("a/go.mod", "b/go.mod")
    tree.write({"a/.golangci.yml": BANNED})
    status, _, err = judged(capfd)
    assert (status, err) == (0, "")
    on, off = tree.configs()
    assert linters(on, "settings", "forbidigo") == {
        "analyze-types": True,
        "forbid": [{"pattern": r"^gh\.List$", "msg": "why"}],
    }
    assert linters(off, "settings", "forbidigo") is None
    disabled = decoded.as_array(linters(off, "disable"), "disable")
    assert disabled.count("forbidigo") == 1
    assert linters(on, "disable") == [x for x in disabled if x != "forbidigo"]


def test_a_rule_and_an_exclusion_of_its_own_are_joined_in(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Beside the policy's rules, and after its exclusions."""
    tree.track("a/go.mod", "b/go.mod")
    tree.write({"a/.golangci.yml": JOINED})
    status, _, err = judged(capfd)
    assert (status, err) == (0, "")
    own, policy = tree.configs()
    rules = ("settings", "depguard", "rules")
    held = decoded.as_object(linters(policy, *rules), "rules")
    assert list(held) == ["stdlib"]
    assert linters(own, *rules) == held | {
        "jsonx": {"files": ["$all"], "deny": [{"pkg": "encoding/json$", "desc": "x"}]}
    }
    excluded = decoded.as_array(linters(policy, "exclusions", "rules"), "rules")
    assert [*excluded, {"path": "internal/gh/", "linters": ["forbidigo"]}] == linters(
        own, "exclusions", "rules"
    )


@pytest.mark.parametrize("argv", [[], ["--fix"]], ids=["lint", "fix"])
@pytest.mark.parametrize(
    ("text", "said"),
    [
        pytest.param(
            "linters: {settings: {depguard: {rules: {stdlib: {deny: []}}}}}\n",
            (
                "linters.settings.depguard.rules.stdlib is the org's rule — give"
                " this one another name\n"
            ),
            id="a rule under a policy name",
        ),
        pytest.param(
            "linters: {exclusions: {rules: [{path: a, linters: [gosec]}]}}\n",
            (
                "linters.exclusions.rules[0] is to name forbidigo alone in its"
                " `linters`: no other linter's finding is excluded by a module\n"
            ),
            id="an exclusion of another linter",
        ),
        pytest.param(
            "linters: {disable: [gosec]}\n",
            (
                "linters.disable is the org's policy — a module's .golangci.yml holds"
                f" its own bans\n  {golangci_config.REMEDY}\n"
            ),
            id="any other key",
        ),
    ],
)
def test_what_is_not_a_module_s_own_is_refused_and_no_linter_starts(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    text: str,
    said: str,
    argv: list[str],
) -> None:
    """By its name, on the file; nor does the module beside it run."""
    tree.track("a/go.mod", "b/go.mod")
    tree.write({"b/.golangci.yml": text})
    assert judged(capfd, *argv) == (1, "", f"{TASK}: b/.golangci.yml: {said}")
    assert tree.runs() == []


def lacks() -> str:
    """Give the line for the environment file no row's tree tracks.

    Returns:
        It, as printed.

    """
    return f"  {support.lacks('go')}\n"


@pytest.mark.parametrize("argv", [[], ["--fix"]], ids=["lint", "fix"])
def test_no_linter_is_red(
    tree: Tree, capfd: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    """The belt pins golangci-lint; its absence is said by name."""
    (tree.bin / "golangci-lint").unlink()
    tree.track("go.mod")
    assert judged(capfd, *argv) == (1, "", NO_LINTER + lacks())


def test_the_missing_linter_and_every_refused_file_raise_together(tree: Tree) -> None:
    """One refusal each, in that order, a file's several among them."""
    (tree.bin / "golangci-lint").unlink()
    tree.track("a/go.mod", "b/go.mod")
    tree.write({"a/.golangci.yml": "run: 1\nissues: 1\n", "b/.golangci.yml": "[]\n"})
    with pytest.RaisesGroup(
        *[findings.RefusedError] * 4, match=r"^golangci-lint cannot run$"
    ) as group:
        go_lint.main([])
    assert [
        (str(each), each.detail, each.subject, each.status)
        for each in group.value.exceptions
        if isinstance(each, findings.RefusedError)
    ] == [
        ("golangci-lint missing from the belt", (support.lacks("go"),), "", 1),
        *(
            (
                (
                    f"{key} is the org's policy — a module's .golangci.yml holds its"
                    " own bans"
                ),
                (golangci_config.REMEDY,),
                "a/.golangci.yml",
                1,
            )
            for key in ("run", "issues")
        ),
        ("the document is not an object", (), "b/.golangci.yml", 1),
    ]
    assert tree.runs() == []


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
        f"./a|{cache(tree)}|run --fix --issues-exit-code 0 --config",
        f"./a|{cache(tree)}|fmt --config",
        f"./b|{cache(tree)}|run --fix --issues-exit-code 0 --config",
        f"./b|{cache(tree)}|fmt --config",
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
    assert tree.runs() == [f"./a|{cache(tree)}|run --fix --issues-exit-code 0 --config"]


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
