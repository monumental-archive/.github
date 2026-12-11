"""Table tests for `lint:gate-surface`'s body: belt/gate_surface_lint.py (#2191).

The check itself is belt/gate_surface.py's, tabled in
tests/unit/test_gate_surface.py; these rows hold the body that feeds it
after the task file's two skips: its missing-cargo red, the hand-off of cargo's account
and the stub, and the count. Each row plants a git
tree and a `cargo` on PATH that prints a planted metadata document,
stands in the tree, and calls the command's `main`; each branch's
message is asserted whole.
"""

import json
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import gate_surface_lint, launcher
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

SH = support.tool("sh")
CAT = support.tool("cat")
TASK = "lint:gate-surface"
ROOT = "/w"
GREEN = (
    "lint:gate-surface: {} crate(s) compiled by the gate, and the publish"
    " path builds no others\n"
)
NO_MAJORS = (
    "lint:gate-surface: the publish path is not what the gate checks\n"
    "  .github/workflows/publish.yml requests pgrx-extension and states no"
    " pg-majors — the input has no default; state the majors the crate's"
    " pgNN features declare\n"
)
NO_CARGO = (
    "lint:gate-surface: Cargo.toml present but cargo missing — pin rust in mise.toml\n"
)
STUB = """\
on: push
jobs:
  publish:
    uses: monumental-archive/.github/.github/workflows/publish.yml@0
    with:
      classes: rust-crate
"""


def member(name: str) -> dict[str, object]:
    """Build one plain workspace member as cargo metadata reports it.

    Returns:
        The package object.

    """
    return {
        "id": f"path+file://{ROOT}/crates/{name}#1.3.1",
        "name": name,
        "version": "1.3.1",
        "features": {},
        "dependencies": [],
        "manifest_path": f"{ROOT}/crates/{name}/Cargo.toml",
    }


def metadata(*names: str) -> str:
    """Build cargo's account of a workspace of plain members.

    Returns:
        The document, as JSON.

    """
    document: dict[str, object] = {
        "workspace_root": ROOT,
        "workspace_members": [f"path+file://{ROOT}/crates/{n}#1.3.1" for n in names],
        "packages": [member(name) for name in names],
    }
    return json.dumps(document)


class Tree:
    """A planted repository with a `cargo` of the row's making."""

    def __init__(self, root: Path, bin_dir: Path, *, env: support.Env) -> None:
        """Hold the tree, its `cargo` directory, and its environment."""
        self.dir = root
        self.bin = bin_dir
        self.env = env(root.parent / "home")

    def track(self, name: str, text: str = "") -> None:
        """Write a file and stage it."""
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        subprocess.run(
            ["git", "add", "--", name], cwd=self.dir, env=self.env, check=True
        )

    def untrack(self, name: str) -> None:
        """Take a file out of git's index, leaving it on disk."""
        subprocess.run(
            ["git", "rm", "-q", "--cached", "--", name],
            cwd=self.dir,
            env=self.env,
            check=True,
        )

    def cargo(self, document: str, status: int = 0) -> None:
        """Plant a `cargo` that prints this document and exits this status.

        It records its arguments beside itself, for the row to read.
        """
        (self.bin / "metadata.json").write_text(document)
        script = self.bin / "cargo"
        script.write_text(
            f'#!{SH}\nprintf "%s\\n" "$*" > "{self.bin}/argv"\n'
            f'{CAT} "{self.bin}/metadata.json"\nexit {status}\n',
        )
        script.chmod(0o755)

    def argv(self) -> str:
        """Read what the planted cargo was called with.

        Returns:
            Its arguments, space-joined.

        """
        return (self.bin / "argv").read_text().strip()


@pytest.fixture
def tree(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Tree:
    """Plant a repository tracking the stub and a manifest, and stand in it.

    Returns:
        The tree; its PATH holds only the row's `cargo`.

    """
    base = Path(str(tmp_path))
    root = base / "repo"
    root.mkdir()
    bin_dir = base / "bin"
    bin_dir.mkdir()
    planted = Tree(root, bin_dir, env=env)
    for name, value in planted.env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PATH", support.git_only(bin_dir))
    monkeypatch.chdir(root)
    as_task(TASK)
    subprocess.run(["git", "init", "-q"], cwd=root, env=planted.env, check=True)
    planted.track(".github/workflows/publish.yml", STUB)
    planted.track("Cargo.toml")
    return planted


def judged(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command in the tree.

    Returns:
        Its status, standard output and standard error.

    """
    status = launcher.ended(lambda: gate_surface_lint.main([]))
    out, err = capfd.readouterr()
    return status, out, err


def test_every_published_crate_compiled_is_counted(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two members: green, counted, from a --locked read."""
    tree.cargo(metadata("a", "b"))
    assert judged(capfd) == (0, GREEN.format(2), "")
    assert tree.argv() == "metadata --no-deps --format-version 1 --locked"


def test_a_stub_the_crates_do_not_bear_out_is_red(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The check's finding is the task's, and the task is red."""
    stub = STUB.replace("classes: rust-crate", "classes: pgrx-extension")
    tree.track(".github/workflows/publish.yml", stub)
    tree.cargo(metadata("a", "b"))
    assert judged(capfd) == (1, "", NO_MAJORS)


def test_cargo_failing_is_red_with_cargos_status(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """No metadata on a red cargo: cargo's own status, cargo's words alone."""
    tree.cargo("", status=101)
    assert judged(capfd) == (
        support.CARGO_FAILED,
        "",
        f"{TASK}: {support.METADATA} exited {support.CARGO_FAILED}\n",
    )


def test_cargo_red_after_good_metadata_keeps_cargos_status(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The check passing does not hide cargo's own failure."""
    tree.cargo(metadata("a"), status=101)
    assert judged(capfd) == (
        support.CARGO_FAILED,
        "",
        f"{TASK}: {support.METADATA} exited {support.CARGO_FAILED}\n",
    )


def test_no_publish_stub_skips_before_cargo(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """No tracked publish.yml: the task's skip, and no cargo asked."""
    tree.untrack(".github/workflows/publish.yml")
    assert judged(capfd) == (
        0,
        f"{TASK}: no publish.yml, nothing is published from here, skipped\n",
        "",
    )


@pytest.mark.parametrize("vendored", [False, True])
def test_no_cargo_manifest_skips_before_cargo(
    tree: Tree, capfd: pytest.CaptureFixture[str], *, vendored: bool
) -> None:
    """No Cargo.toml tracked outside vendor/: the task's skip, no cargo asked."""
    tree.untrack("Cargo.toml")
    if vendored:
        tree.track("vendor/x/Cargo.toml")
    assert judged(capfd) == (0, f"{TASK}: no Cargo.toml tracked, skipped\n", "")


def test_no_cargo_is_red(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A tracked manifest and no cargo is a broken toolchain, never a skip."""
    assert not (tree.bin / "cargo").exists()
    assert judged(capfd) == (1, "", NO_CARGO)


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` names the command and the first line of its docstring."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        gate_surface_lint.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt gate-surface-lint [-h]\n\n"
            "lint:gate-surface: every crate the publish path builds is compiled"
            " by the gate.\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )
