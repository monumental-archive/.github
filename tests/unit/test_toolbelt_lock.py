"""Table tests for lint:toolbelt-lock, one row per branch, each on its message.

What a locked install would refuse is red at the pull request, in the
words of the real mise, which every row starts (#3548), and so is an
`npm:` or `pipx:` tool whose dependencies the lock does not hold (#3280,
#3618): those rows read the lock `mise lock` wrote for one of each.
`belt toolbelt-lock` (belt/toolbelt_lock.py) is the check; every
row plants a real git tree, because `git ls-files` says which config and
lock are the tree's, calls its `main` in this process, and asserts the
lines it prints as well as the status; a refusal is ended as the launcher
ends it (#2706). The rows that run the task's own file are
tests/repo/test_toolbelt_lock.py's.
"""

import os
import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, own_config, toolbelt_lock
from tests.support import mise_npm
from tests.support import shared as support
from tests.support.toolbelt_lock import CONFIG, LOCK, TASK, mise_env

if TYPE_CHECKING:
    from collections.abc import Callable


UNTRACKED = f"{TASK}: git does not track what mise reads to install; commit:"
# What `mise lock` locks for, where nothing says otherwise.
PLATFORMS = (
    "linux-arm64",
    "linux-arm64-musl",
    "linux-x64",
    "linux-x64-musl",
    "macos-arm64",
    "macos-x64",
    "windows-x64",
)
UNREADABLE = "  a file this cannot read is not one it may pass"


# What `mise lock` 2026.12.20 left for a gitsign tag with no release.
GITSIGN = (
    Path(__file__).parents[1] / "testdata" / "mise-2026.12.20-gitsign-0.18.1-lock.txt"
)
RELEASE = """\
[tools]
"aqua:google/osv-scanner" = "2.8.0"
"aqua:openvex/vexctl" = "0.4.4"
"aqua:sigstore/cosign" = "3.1.7"
"aqua:sigstore/gitsign" = "0.18.1"
"""
COSIGN = '[tools]\n"aqua:sigstore/cosign" = "3.1.7"\n'
REFUSED = f"{TASK}: `mise lock --check` refuses the locks"
# What `mise lock` wrote for a small `pipx:` tool (tests/testdata/SOURCE.md),
# each file by its own name.
PIPX = Path(__file__).parents[1] / "testdata" / "mise-2026.12.22-pipx-yamllint-1.38.0"
PIPX_TOOL = "pipx:yamllint"
PIPX_CONFIG = f'[tools]\n"{PIPX_TOOL}" = "1.38.0"\n'
PIPX_TREE = ".mise/locks/pipx-yamllint/1.38.0"
UV_LOCK = f"{PIPX_TREE}/uv.lock"
PYPROJECT = f"{PIPX_TREE}/pyproject.toml"
PIPX_FILES = {
    "mise.lock": "lock.txt",
    UV_LOCK: "uv-lock.txt",
    PYPROJECT: "pyproject.txt",
}


@pytest.fixture
def _task(
    as_task: Callable[[str], None],
    env: support.Env,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run every row as the task does, on a mise that knows nothing else."""
    mise = Path(support.tool("mise")).parent
    git = Path(support.tool("git")).parent
    for name in [name for name in os.environ if name.startswith(("MISE_", "__MISE"))]:
        monkeypatch.delenv(name)
    home = tmp_path_factory.mktemp("home")
    for name, value in (env(home) | mise_env(home)).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PATH", f"{mise}:{git}:/usr/bin:/bin")
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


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


@pytest.fixture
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
    status = launcher.ended(lambda: toolbelt_lock.main([]))
    out, err = capfd.readouterr()
    return status, out.splitlines(), err.splitlines()


def problems(err: list[str]) -> list[str]:
    """Read what mise's finding names, one line for each problem.

    Returns:
        Each problem, in mise's words.

    """
    return [line.removeprefix("    - ") for line in err if line.startswith("    - ")]


def entry(lock: str, tool: str) -> str:
    """Cut one tool's entry, its platform tables with it, out of a lock.

    Returns:
        The entry's text.

    """
    found = re.search(rf'(?ms)^\[\[tools\."{tool}"\]\]$.*?(?=^\[\[|\Z)', lock)
    assert found is not None
    return found[0]


@pytest.mark.parametrize(
    "untracked",
    [
        pytest.param({}, id="none"),
        pytest.param({"mise.toml": CONFIG, "mise.lock": LOCK}, id="untracked-config"),
    ],
)
def test_a_tree_with_no_config_skips(
    tree: Tree, capfd: pytest.CaptureFixture[str], untracked: dict[str, str]
) -> None:
    """Git, not the directory, says which config is the tree's."""
    tree.plant({"README.md": "x\n"}, untracked)
    assert lint(capfd) == (0, [f"{TASK}: no mise config, skipped"], [])


@pytest.mark.parametrize("untracked", [{}, {"mise.lock": LOCK}], ids=["none", "lock"])
def test_configs_that_pin_nothing_with_no_lock_skip(
    tree: Tree, capfd: pytest.CaptureFixture[str], untracked: dict[str, str]
) -> None:
    """An install there takes nothing, so nothing is refused and none is owed."""
    tree.plant({"mise.toml": "[tools]\n", "mise.go.toml": ""}, untracked)
    said = f"{TASK}: no tool pinned and no mise.lock, skipped"
    assert lint(capfd) == (0, [said], [])


def test_a_lock_that_is_not_there_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A lock file deleted, or never written: mise says it does not exist."""
    tree.plant({"mise.toml": CONFIG, "mise.lock": LOCK})
    (tree.root / "mise.lock").unlink()
    status, out, err = lint(capfd)
    assert (status, out, err[0]) == (1, [], REFUSED)
    assert problems(err) == ["the lockfile does not exist"]


def test_a_tree_no_path_can_hold_is_a_lock_that_cannot_be_read(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Refused by the lock and the entry, before mise is asked."""
    lock = '[[tools."npm:x"]]\n[tools."npm:x".aube]\npath = "a\\u0000b"\n'
    tree.plant({"mise.toml": '[tools]\n"npm:x" = "1"\n', "mise.lock": lock})
    said = "tools.npm:x[0].aube.path is not a path"
    assert lint(capfd) == (
        2,
        [],
        [f"{TASK}: mise.lock: cannot be read — {said}", UNREADABLE],
    )


def test_no_mise_reds_by_name(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """The system's reason, never a traceback."""
    tree.plant({"mise.toml": CONFIG, "mise.lock": LOCK})
    bare = tmp_path_factory.mktemp("bare")
    monkeypatch.setenv("PATH", support.git_only(bare))
    assert lint(capfd) == (1, [], [f"{TASK}: mise: No such file or directory"])


def test_a_lock_git_does_not_track_reds_by_file(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """On disk, where mise reads it, and in no other clone."""
    tree.plant({"mise.toml": CONFIG}, {"mise.lock": LOCK})
    assert lint(capfd) == (1, [], [UNTRACKED, "  mise.lock"])


def test_a_version_with_no_release_reds_on_every_platform(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The lock that turned main red (#3548): gitsign, a tag with no release."""
    lock = GITSIGN.read_text()
    tree.plant({
        "mise.toml": CONFIG,
        "mise.lock": LOCK,
        "mise.release.toml": RELEASE,
        "mise.release.lock": lock,
    })
    status, out, err = lint(capfd)
    assert (status, out, err[0]) == (1, [], REFUSED)
    assert problems(err) == [
        "No lockfile URL found for aqua:sigstore/gitsign@0.18.1 on platform"
        f" {platform} (--locked mode)"
        for platform in PLATFORMS
    ]


def test_in_the_gate_the_lock_judged_is_still_the_trees(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """The mise that started the lint reads another config, and this one not (#3550)."""
    pin = '[tools]\n"aqua:casey/just" = "1.40.0"\n'
    tree.plant({"mise.toml": pin, "mise.lock": ""})
    written = tmp_path_factory.mktemp("gate-config")
    (written / "mise.toml").write_text("")
    for name, value in own_config.held(written, tree.root).items():
        monkeypatch.setenv(name, value)
    status, _, err = lint(capfd)
    assert status == 1
    assert err[0].endswith("`mise lock --check` refuses the locks")


def test_an_entry_with_no_platform_table_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """What mise writes for a tool with no provenance and no release (#3548)."""
    held = entry(GITSIGN.read_text(), "aqua:sigstore/cosign").split("\n\n")[0]
    tree.plant({"mise.toml": COSIGN, "mise.lock": f"{held}\n"})
    status, out, err = lint(capfd)
    assert (status, out, err[0]) == (1, [], REFUSED)
    assert problems(err) == [
        "No lockfile URL found for aqua:sigstore/cosign@3.1.7 on platform"
        f" {platform} (--locked mode)"
        for platform in PLATFORMS
    ]


def test_a_platform_with_no_checksum_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """One checksum line gone: that platform is named, and no other."""
    held = entry(GITSIGN.read_text(), "aqua:sigstore/cosign")
    lock = re.sub(r"(?m)^checksum = .*\n", "", held, count=1)
    tree.plant({"mise.toml": COSIGN, "mise.lock": lock})
    status, out, err = lint(capfd)
    assert (status, out, err[0]) == (1, [], REFUSED)
    (said,) = problems(err)
    assert said.startswith(
        "No lockfile checksum found for aqua:sigstore/cosign@3.1.7"
        " on platform linux-arm64 "
    )


def test_an_entry_with_every_download_passes(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The same entry whole: url and checksum on each platform."""
    held = entry(GITSIGN.read_text(), "aqua:sigstore/cosign")
    tree.plant({"mise.toml": COSIGN, "mise.lock": held})
    assert lint(capfd) == (0, [f"{TASK}: 1 tools locked in mise.lock"], [])


@pytest.mark.parametrize("name", ["mise", "mise.rust"], ids=["root", "environment"])
def test_every_pinned_tool_locked_passes(
    tree: Tree, capfd: pytest.CaptureFixture[str], name: str
) -> None:
    """An array of versions is one tool; a quoted lock key is the same tool."""
    tree.plant({f"{name}.toml": CONFIG, f"{name}.lock": LOCK})
    assert lint(capfd) == (0, [f"{TASK}: 2 tools locked in {name}.lock"], [])


def test_each_environment_is_held_to_its_own_lock(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tool in another file's lock is not locked, and every red is said (#3460)."""
    tree.plant({
        "mise.toml": CONFIG,
        "mise.lock": LOCK,
        "mise.go.toml": '[tools]\njq = "1.8.2"\n',
        "mise.rust.toml": '[tools]\nzig = "0.15.1"\n',
        "mise.rust.lock": LOCK,
    })
    status, out, err = lint(capfd)
    assert (status, out, err[0]) == (1, [], REFUSED)
    assert sorted(problems(err)) == [
        "the lockfile does not exist",
        "zig@0.15.1 is not in the lockfile",
    ]


def test_an_environment_that_pins_nothing_owes_no_lock(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """One lock, one line: the empty config is no red and no count."""
    files = {"mise.toml": CONFIG, "mise.lock": LOCK, "mise.pgrx.toml": "[tools]\n"}
    tree.plant(files)
    assert lint(capfd) == (0, [f"{TASK}: 2 tools locked in mise.lock"], [])


def test_the_lock_is_asked_of_the_tree_not_the_environments_git(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """A hook's GIT_DIR naming a repository with no lock is no skip (#2013)."""
    tree.plant({"mise.toml": "", "mise.lock": LOCK})
    other = tmp_path_factory.mktemp("other")
    track(other)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert lint(capfd) == (1, [], [f"{TASK}: no tools parsed from mise.toml"])


def test_configs_that_pin_nothing_are_all_named(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The refusal names each config it read."""
    tree.plant({"mise.toml": "", "mise.go.toml": "", "mise.lock": LOCK})
    said = f"{TASK}: no tools parsed from mise.toml, mise.go.toml"
    assert lint(capfd) == (1, [], [said])


def test_pinned_tools_absent_from_the_lock_red_in_config_order(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each missing tool is named once, in the order the config pins it."""
    config = '[tools]\nzig = "0.15.1"\n' + CONFIG.removeprefix("[tools]\n")
    config += '"npm:@biomejs/biome" = "2.3.1"\n'
    tree.plant({"mise.toml": config, "mise.lock": LOCK})
    status, out, err = lint(capfd)
    assert (status, out, err[0]) == (1, [], REFUSED)
    assert problems(err) == [
        "zig@0.15.1 is not in the lockfile",
        "npm:@biomejs/biome@2.3.1 is not in the lockfile",
    ]


def test_a_lock_with_no_tools_holds_none(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A lock that is a comment alone: the pin is absent from it."""
    tree.plant({"mise.toml": '[tools]\njq = "1.8.2"\n', "mise.lock": "# empty\n"})
    status, out, err = lint(capfd)
    assert (status, out, err[0]) == (1, [], REFUSED)
    assert problems(err) == ["jq@1.8.2 is not in the lockfile"]


def pipx_locked() -> dict[str, str]:
    """Read the config of the recorded `pipx:` tool, its lock and its tree.

    Returns:
        Each file's text, by its path.

    """
    read = {
        path: (PIPX / recorded).read_text() for path, recorded in PIPX_FILES.items()
    }
    return {"mise.toml": PIPX_CONFIG, **read}


def unheld(tools: str) -> str:
    """Spell the finding for tools whose lock entry has no tree.

    Returns:
        The finding's lines, joined.

    """
    return (
        f"{TASK}: mise.lock holds no dependency tree for: {tools}\n"
        "  a version pins none of the packages such a tool installs. Run\n"
        "  `mise lock --upgrade`, then `MISE_LOCKED=0 mise run belt -- lock-follow`,"
        " and commit each lock they write and .mise/locks/"
    )


def test_an_npm_tool_with_its_tree_tracked_passes(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """What `mise lock` wrote, all of it tracked."""
    mise_npm.plant(tree.root)
    tree.plant({})
    assert lint(capfd) == (0, [f"{TASK}: 1 tools locked in mise.lock"], [])


def test_the_trees_are_asked_of_the_tree_not_the_environments_git(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """A hook's GIT_DIR naming another repository is not the answer (#2013)."""
    mise_npm.plant(tree.root)
    tree.plant({})
    other = tmp_path_factory.mktemp("other")
    track(other)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert lint(capfd) == (0, [f"{TASK}: 1 tools locked in mise.lock"], [])


@pytest.mark.parametrize(
    ("pin", "version", "held"),
    [
        pytest.param(
            "npm:rimraf",
            "3.0.2",
            '[[tools."npm:rimraf"]]\nversion = "3.0.2"\nbackend = "npm:rimraf"\n',
            id="npm",
        ),
        pytest.param(
            "npm:rimraf",
            "3.0.2",
            '[[tools."npm:rimraf"]]\nversion = "3.0.2"\n',
            id="no-backend",
        ),
        pytest.param(
            "prettier",
            "3.6.2",
            '[[tools.prettier]]\nversion = "3.6.2"\nbackend = "npm:prettier"\n',
            id="short-name",
        ),
    ],
)
def test_an_npm_tool_without_its_tree_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str], pin: str, version: str, held: str
) -> None:
    """In a lock older than format 5 mise takes it, so the lint's rule alone reds."""
    tree.plant({"mise.toml": f'[tools]\n"{pin}" = "{version}"\n', "mise.lock": held})
    assert lint(capfd) == (1, [], unheld(pin).splitlines())


@pytest.mark.parametrize("aube", ['{ digest = "x" }', "{ path = 1 }"])
def test_an_npm_tree_with_no_path_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str], aube: str
) -> None:
    """Mise cannot read such a lock, says so with no colour, and the tool is named."""
    lock = f'[[tools."npm:rimraf"]]\nversion = "3.0.2"\naube = {aube}\n'
    tree.plant({"mise.toml": mise_npm.CONFIG, "mise.lock": lock})
    status, out, err = lint(capfd)
    named = unheld("npm:rimraf").splitlines()
    assert (status, out, err[0], err[-len(named) :]) == (1, [], REFUSED, named)
    assert problems(err) == ["npm:rimraf@3.0.2 is not in the lockfile"]
    assert not [line for line in err if "\x1b" in line]


def test_every_npm_tool_without_its_tree_is_named_in_config_order(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two tools with no tree: one finding, in the order the config pins them."""
    config = '[tools]\n"npm:semver" = "7.7.3"\n"npm:rimraf" = "3.0.2"\n'
    lock = (
        '[[tools."npm:rimraf"]]\nversion = "3.0.2"\n\n'
        '[[tools."npm:semver"]]\nversion = "7.7.3"\n'
    )
    tree.plant({"mise.toml": config, "mise.lock": lock})
    assert lint(capfd) == (1, [], unheld("npm:semver npm:rimraf").splitlines())


def test_each_entry_of_an_npm_tool_needs_its_tree(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two versions more with no tree: the tool is named, once."""
    mise_npm.plant(tree.root)
    more = '\n[[tools."npm:rimraf"]]\nversion = "{}"\nbackend = "npm:rimraf"\n'
    with (tree.root / "mise.lock").open("a") as lock:
        lock.write(more.format("4.0.0") + more.format("5.0.0"))
    tree.plant({})
    assert lint(capfd) == (1, [], unheld("npm:rimraf").splitlines())


def test_a_tool_of_another_backend_needs_no_tree(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A `cargo:` entry holds a version alone in every format (#3618)."""
    name = "cargo:cargo-mutants"
    entry = f'[[tools."{name}"]]\nversion = "27.1.0"\nbackend = "{name}"\n'
    tree.plant({"mise.toml": f'[tools]\n"{name}" = "27.1.0"\n', "mise.lock": entry})
    assert lint(capfd) == (0, [f"{TASK}: 1 tools locked in mise.lock"], [])


def test_a_pipx_tool_with_its_tree_tracked_passes(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """What `mise lock` wrote, all of it tracked (#3618)."""
    tree.plant(pipx_locked())
    assert lint(capfd) == (0, [f"{TASK}: 1 tools locked in mise.lock"], [])


@pytest.mark.parametrize(
    ("pin", "backend"),
    [
        pytest.param(PIPX_TOOL, f'backend = "{PIPX_TOOL}"\n', id="pipx"),
        pytest.param(PIPX_TOOL, "", id="no-backend"),
        pytest.param("yamllint", 'backend = "pypi:yamllint"\n', id="short-name"),
    ],
)
def test_a_pipx_tool_with_no_tree_is_refused(
    tree: Tree, capfd: pytest.CaptureFixture[str], pin: str, backend: str
) -> None:
    """In a lock older than format 5 mise takes it, so the lint's rule alone reds."""
    held = f'[[tools."{pin}"]]\nversion = "1.38.0"\n{backend}'
    tree.plant({"mise.toml": f'[tools]\n"{pin}" = "1.38.0"\n', "mise.lock": held})
    assert lint(capfd) == (1, [], unheld(pin).splitlines())


def test_a_pipx_entry_that_lost_its_tree_reds_in_a_new_format_too(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The `uv` line taken out of a lock of format 5: mise's red, and the lint's."""
    files = pipx_locked()
    files["mise.lock"] = re.sub(r"(?m)^uv = .*\n", "", files["mise.lock"])
    tree.plant(files)
    status, out, err = lint(capfd)
    named = unheld(PIPX_TOOL).splitlines()
    assert (status, out, err[0], err[-len(named) :]) == (1, [], REFUSED, named)
    (said,) = problems(err)
    assert "has no uv dependency graph" in said


@pytest.mark.parametrize(
    "untracked",
    [
        pytest.param([UV_LOCK], id="uv-lock"),
        pytest.param([PYPROJECT], id="pyproject"),
        pytest.param([UV_LOCK, PYPROJECT], id="both"),
    ],
)
def test_a_pipx_tree_git_does_not_track_reds_by_file(
    tree: Tree, capfd: pytest.CaptureFixture[str], untracked: list[str]
) -> None:
    """On disk and not tracked: no other clone holds it, so it is named (#3618)."""
    files = pipx_locked()
    (tree.root / PIPX_TREE).mkdir(parents=True)
    tree.plant(files, {path: files.pop(path) for path in untracked})
    assert lint(capfd) == (1, [], [UNTRACKED, *(f"  {path}" for path in untracked)])


def test_an_environments_lock_is_upgraded_under_its_environment(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A plain `mise lock` writes the root's lock alone, so the command says whose."""
    held = f'[[tools."{PIPX_TOOL}"]]\nversion = "1.38.0"\n'
    tree.plant({"mise.pypi.toml": PIPX_CONFIG, "mise.pypi.lock": held})
    assert lint(capfd) == (
        1,
        [],
        [
            f"{TASK}: mise.pypi.lock holds no dependency tree for: {PIPX_TOOL}",
            "  a version pins none of the packages such a tool installs. Run",
            (
                "  `MISE_ENV=pypi mise lock --upgrade`, then"
                " `MISE_LOCKED=0 mise run belt -- lock-follow`, and commit each lock"
                " they write and .mise/locks/"
            ),
        ],
    )


def test_a_locked_npm_tool_the_config_does_not_pin_is_not_judged(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A stale entry is never installed; audit:lock-idempotent finds it."""
    stale = '\n[[tools."npm:rimraf"]]\nversion = "3.0.2"\n'
    tree.plant({"mise.toml": CONFIG, "mise.lock": LOCK + stale})
    assert lint(capfd) == (0, [f"{TASK}: 2 tools locked in mise.lock"], [])


@pytest.mark.parametrize(
    "untracked",
    [
        pytest.param([mise_npm.AUBE_LOCK], id="aube-lock"),
        pytest.param([mise_npm.PACKAGE], id="package"),
        pytest.param([mise_npm.AUBE_LOCK, mise_npm.PACKAGE], id="both"),
    ],
)
def test_a_tree_git_does_not_track_reds_by_file(
    tree: Tree, capfd: pytest.CaptureFixture[str], untracked: list[str]
) -> None:
    """On disk and not tracked: no other clone holds it, so it is named."""
    mise_npm.plant(tree.root)
    written = {path: (tree.root / path).read_text() for path in untracked}
    for path in untracked:
        (tree.root / path).unlink()
    tree.plant({}, written)
    assert lint(capfd) == (
        1,
        [],
        [
            UNTRACKED,
            *(f"  {path}" for path in untracked),
        ],
    )


def test_every_fault_of_the_lock_is_said_in_one_run(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A missing entry, an entry with no tree, an untracked tree: red once."""
    mise_npm.plant(tree.root)
    written = {
        path: (tree.root / path).read_text()
        for path in (mise_npm.AUBE_LOCK, mise_npm.PACKAGE)
    }
    for path in written:
        (tree.root / path).unlink()
    config = mise_npm.CONFIG + '"npm:semver" = "7.7.3"\nzig = "0.15.1"\n'
    lock = (tree.root / "mise.lock").read_text()
    lock += '\n[[tools."npm:semver"]]\nversion = "7.7.3"\n'
    tree.plant({"mise.toml": config, "mise.lock": lock}, written)
    status, out, err = lint(capfd)
    named = [
        *unheld("npm:semver").splitlines(),
        UNTRACKED,
        f"  {mise_npm.AUBE_LOCK}",
        f"  {mise_npm.PACKAGE}",
    ]
    assert (status, out, err[0], err[-len(named) :]) == (1, [], REFUSED, named)
    graph, missing = problems(err)
    assert graph.startswith("npm:semver@7.7.3: npm:semver has no embedded-aube")
    assert missing == "zig@0.15.1 is not in the lockfile"


def test_a_lock_entry_for_another_version_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A pin that moved while its lock stayed behind."""
    pin = '[tools]\n"cargo:cargo-mutants" = "27.2.0"\n'
    tree.plant({"mise.toml": pin, "mise.lock": LOCK})
    status, out, err = lint(capfd)
    assert (status, out, err[0]) == (1, [], REFUSED)
    assert problems(err) == ["cargo:cargo-mutants@27.2.0 is not in the lockfile"]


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
    assert lint(capfd) == (1, [], [f"{TASK}: no tools parsed from mise.toml"])


@pytest.mark.parametrize(
    ("files", "said"),
    [
        pytest.param(
            {"mise.toml": "[tools\n", "mise.lock": LOCK},
            "mise.toml: cannot be read — ",
            id="config-not-toml",
        ),
        pytest.param(
            {"mise.toml": "tools = 1\n", "mise.lock": LOCK},
            "mise.toml: cannot be read — tools is not an object",
            id="config-tools-not-a-table",
        ),
        pytest.param(
            {"mise.toml": CONFIG, "mise.lock": "[[tools\n"},
            "mise.lock: cannot be read — ",
            id="lock-not-toml",
        ),
        pytest.param(
            {"mise.toml": CONFIG, "mise.lock": "tools = 1\n"},
            "mise.lock: cannot be read — tools is not an object",
            id="lock-tools-not-a-table",
        ),
        pytest.param(
            {"mise.toml": CONFIG, "mise.lock": "[tools]\nnode = 1\n"},
            "mise.lock: cannot be read — tools.node is not a list",
            id="lock-tool-not-a-list",
        ),
        pytest.param(
            {"mise.toml": CONFIG, "mise.lock": "[tools]\nnode = [{}, 1]\n"},
            "mise.lock: cannot be read — tools.node[1] is not an object",
            id="lock-entry-not-a-table",
        ),
    ],
)
def test_a_file_it_cannot_read_is_refused_by_name(
    tree: Tree, capfd: pytest.CaptureFixture[str], files: dict[str, str], said: str
) -> None:
    """Not TOML, or `tools` not a table: the file named, exit 2."""
    tree.plant(files)
    status, out, err = lint(capfd)
    assert (status, out, len(err), err[1]) == (2, [], 2, UNREADABLE)
    assert err[0].startswith(f"{TASK}: {said}"), err


def test_a_config_and_a_lock_it_cannot_read_are_both_named(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """An unreadable config does not hide an unreadable lock: both, one exit 2."""
    tree.plant({"mise.toml": "tools = 1\n", "mise.lock": "tools = 1\n"})
    assert lint(capfd) == (
        2,
        [],
        [
            f"{TASK}: mise.toml: cannot be read — tools is not an object",
            UNREADABLE,
            f"{TASK}: mise.lock: cannot be read — tools is not an object",
            UNREADABLE,
        ],
    )


def test_a_tracked_config_gone_from_the_disk_is_refused_by_name(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A config git tracks and the tree lacks: refused, exit 2."""
    tree.plant({"mise.toml": CONFIG, "mise.lock": LOCK})
    (tree.root / "mise.toml").unlink()
    said = "cannot be read — [Errno 2] No such file or directory: 'mise.toml'"
    assert lint(capfd) == (2, [], [f"{TASK}: mise.toml: {said}", UNREADABLE])


def test_a_lock_that_is_not_utf8_is_refused_by_name(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Bytes that are not UTF-8: the loader's refusal, named, exit 2."""
    tree.plant({"mise.toml": CONFIG, "mise.lock": LOCK})
    (tree.root / "mise.lock").write_bytes(b"\xff" + LOCK.encode())
    assert lint(capfd) == (
        2,
        [],
        [
            f"{TASK}: mise.lock: cannot be read — not UTF-8: byte 0 cannot be decoded",
            UNREADABLE,
        ],
    )


def test_files_it_cannot_read_are_one_group_of_refusals(tree: Tree) -> None:
    """Each file's own refusal, status 2, in one group that says what they are."""
    tree.plant({"mise.toml": "tools = 1\n", "mise.lock": "tools = 1\n"})
    with pytest.RaisesGroup(
        pytest.RaisesExc(
            findings.RefusedError,
            match=r"^cannot be read — ",
            check=lambda error: (error.subject, error.status) == ("mise.toml", 2),
        ),
        pytest.RaisesExc(
            findings.RefusedError,
            match=r"^cannot be read — ",
            check=lambda error: (error.subject, error.status) == ("mise.lock", 2),
        ),
        match=r"^a config or a lock cannot be read$",
    ):
        toolbelt_lock.main([])


def test_toolbelt_lock_takes_no_argument(capfd: pytest.CaptureFixture[str]) -> None:
    """An argument: argparse's usage error."""
    with pytest.raises(SystemExit) as raised:
        toolbelt_lock.main(["mise.toml"])
    assert raised.value.code == support.USAGE
    _, err = capfd.readouterr()
    assert "unrecognized arguments: mise.toml" in err, err


def test_an_included_tool_is_held_to_the_lock(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Mise locks it in the including config's lock, so it counts here (#3459)."""
    tree.plant({
        "mise.toml": 'include = ["belt.toml"]\n',
        "belt.toml": CONFIG,
        "mise.lock": LOCK,
    })
    assert lint(capfd) == (0, [f"{TASK}: 2 tools locked in mise.lock"], [])


@pytest.fixture
def included(
    tree: Tree,
    track: support.Track,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> str:
    """Plant a tree whose environment includes a file of a canon's by `git::`.

    git reads the canon's address from a repository on this machine, so no
    row reaches the network.

    Returns:
        The canon's commit the environment names.

    """
    canon = tmp_path_factory.mktemp("canon")
    (canon / "mise" / "include").mkdir(parents=True)
    (canon / "mise" / "include" / "rust.toml").write_text(CONFIG)
    track(canon)
    git = ["git", "-C", str(canon)]
    message = ["commit", "-q", "--no-gpg-sign", "-m", "planted"]
    subprocess.run([*git, *message], check=True)
    head = subprocess.run(
        [*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.file://{canon}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://canon.invalid/canon.git")
    address = "git::https://canon.invalid/canon.git//mise/include/rust.toml"
    tree.plant({
        "mise.toml": f"{CONFIG}[settings]\nexperimental = true\n",
        "mise.lock": LOCK,
        "mise.rust.toml": f'include = ["{address}?ref={head}"]\n',
        "mise.rust.lock": LOCK,
    })
    return head


@pytest.mark.usefixtures("included")
def test_an_environments_include_is_fetched_before_the_check(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No task has named the environment, so mise has not cached its include."""
    status, out, err = lint(capfd)
    assert (status, err) == (0, [])
    assert [line.rsplit(" ", 1)[1] for line in out] == ["mise.lock", "mise.rust.lock"]


def test_an_include_that_cannot_be_fetched_reds(
    included: str, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The canon's address answers nothing: mise's words, and no check."""
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "url.file:///nowhere.insteadOf")
    status, out, err = lint(capfd)
    said = f"{TASK}: `mise config ls` cannot load the tree's configs"
    assert (status, out, err[0]) == (1, [], said)
    assert any(f"rust.toml?ref={included}" in line for line in err[1:]), err
    assert REFUSED not in err
