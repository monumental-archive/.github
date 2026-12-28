"""Table tests for lint:toolbelt-lock, one row per branch, each on its message.

A pin Renovate moves without refreshing mise.lock is red at the pull
request, and so is an `npm:` tool whose dependencies the lock does not
hold (#3280): those rows read the lock `mise lock` wrote for one.
`belt toolbelt-lock` (belt/toolbelt_lock.py) is the check; every
row plants a real git tree, because `git ls-files` says which config and
lock are the tree's, calls its `main` in this process, and asserts every
line it prints as well as the status; a refusal is ended as the launcher
ends it (#2706). The rows that run the task's own file are
tests/repo/test_toolbelt_lock.py's.
"""

from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, toolbelt_lock
from tests.support import mise_npm
from tests.support import shared as support
from tests.support.toolbelt_lock import CONFIG, LOCK, TASK

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


UNREADABLE = "  a file this cannot read is not one it may pass"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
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
    assert lint(capfd) == (0, [f"{TASK}: {line}"], [])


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
    assert lint(capfd) == (
        1,
        [],
        [
            f"{TASK}: mise.go.toml pins tools absent from mise.go.lock: jq",
            f"{TASK}: mise.rust.toml pins tools absent from mise.rust.lock: zig",
        ],
    )


def test_an_environment_that_pins_nothing_owes_no_lock(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """One lock, one line: the empty config is no red and no count."""
    files = {"mise.toml": CONFIG, "mise.lock": LOCK, "mise.pgrx.toml": "[tools]\n"}
    tree.plant(files)
    assert lint(capfd) == (0, [f"{TASK}: 2 tools locked in mise.lock"], [])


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
    assert lint(capfd) == (
        1,
        [],
        [
            (
                f"{TASK}: mise.toml pins tools absent from mise.lock:"
                " zig npm:@biomejs/biome"
            )
        ],
    )


def test_a_lock_with_no_tools_holds_none(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A lock that is a comment alone: the pin is absent from it."""
    tree.plant({"mise.toml": '[tools]\njq = "1.8.2"\n', "mise.lock": "# empty\n"})
    said = f"{TASK}: mise.toml pins tools absent from mise.lock: jq"
    assert lint(capfd) == (1, [], [said])


def unheld(tools: str) -> str:
    """Spell the finding for npm tools whose lock entry has no tree.

    Returns:
        The finding's lines, joined.

    """
    return (
        f"{TASK}: mise.lock holds no dependency tree for: {tools}\n"
        "  an npm: tool's version pins none of the packages it installs. Run\n"
        "  `mise lock --upgrade`, then commit mise.lock and .mise/locks/"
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
    ("pin", "entry"),
    [
        pytest.param(
            "npm:rimraf",
            '[[tools."npm:rimraf"]]\nversion = "3.0.2"\nbackend = "npm:rimraf"\n',
            id="npm",
        ),
        pytest.param(
            "npm:rimraf", '[[tools."npm:rimraf"]]\nversion = "3.0.2"\n', id="no-backend"
        ),
        pytest.param(
            "prettier",
            '[[tools.prettier]]\nversion = "3.6.2"\nbackend = "npm:prettier"\n',
            id="short-name",
        ),
        pytest.param(
            "npm:rimraf",
            '[[tools."npm:rimraf"]]\nversion = "3.0.2"\naube = { digest = "x" }\n',
            id="no-path",
        ),
        pytest.param(
            "npm:rimraf",
            '[[tools."npm:rimraf"]]\nversion = "3.0.2"\naube = { path = 1 }\n',
            id="path-not-a-string",
        ),
    ],
)
def test_an_npm_tool_without_its_tree_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str], pin: str, entry: str
) -> None:
    """The tool and the remedy named, whichever way the entry says npm's."""
    tree.plant({"mise.toml": f'[tools]\n"{pin}" = "1"\n', "mise.lock": entry})
    assert lint(capfd) == (1, [], unheld(pin).splitlines())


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
    """A `pipx:` entry can hold no hash (#82): its version is all it is asked."""
    entry = '[[tools."pipx:reuse"]]\nversion = "6.2.0"\nbackend = "pipx:reuse"\n'
    tree.plant({"mise.toml": '[tools]\n"pipx:reuse" = "6.2.0"\n', "mise.lock": entry})
    assert lint(capfd) == (0, [f"{TASK}: 1 tools locked in mise.lock"], [])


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
            f"{TASK}: mise.lock names dependency trees git does not track; commit:",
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
    assert lint(capfd) == (
        1,
        [],
        [
            f"{TASK}: mise.toml pins tools absent from mise.lock: zig",
            *unheld("npm:semver").splitlines(),
            f"{TASK}: mise.lock names dependency trees git does not track; commit:",
            f"  {mise_npm.AUBE_LOCK}",
            f"  {mise_npm.PACKAGE}",
        ],
    )


def test_a_lock_entry_for_another_version_still_counts(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The lint asks for an entry; audit:lock-idempotent asks whether it is current."""
    tree.plant({"mise.toml": '[tools]\nnode = "27.0.0"\n', "mise.lock": LOCK})
    assert lint(capfd) == (0, [f"{TASK}: 1 tools locked in mise.lock"], [])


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


@pytest.mark.parametrize("gone", ["mise.toml", "mise.lock"])
def test_a_tracked_file_gone_from_the_disk_is_refused_by_name(
    tree: Tree, capfd: pytest.CaptureFixture[str], gone: str
) -> None:
    """A config or lock git tracks and the tree lacks: refused, exit 2."""
    tree.plant({"mise.toml": CONFIG, "mise.lock": LOCK})
    (tree.root / gone).unlink()
    said = f"{gone}: cannot be read — [Errno 2] No such file or directory: '{gone}'"
    assert lint(capfd) == (2, [], [f"{TASK}: {said}", UNREADABLE])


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
