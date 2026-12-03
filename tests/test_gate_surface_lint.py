"""Table tests for `lint:gate-surface`'s body: belt/gate_surface_lint.py (#2191).

The check itself is belt/gate_surface.py's, tabled in
tests/test_gate_surface.py; these rows hold the body that feeds it:
its two skips, its missing-cargo red, the hand-off of cargo's account
with CLIPPY_EXCLUDE and the stub, and the count. Each row plants a git
tree and a `cargo` on PATH that prints a planted metadata document,
stands in the tree, and calls the command's `main`; each branch's
message is asserted whole.
"""

import json
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from belt import gate_surface_lint
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest

GIT = support.tool("git")
SH = support.tool("sh")
CAT = support.tool("cat")
TASK = "lint:gate-surface"
ROOT = "/w"
GREEN = (
    "lint:gate-surface: {} crate(s) compiled by the gate, and the publish"
    " path builds no others\n"
)
HELD_OUT = (
    "lint:gate-surface: the publish path is not what the gate checks\n"
    "  b@1.3.1 is built by the publish path and held out of the gate by"
    " CLIPPY_EXCLUDE — delete the exclusion; a crate the gate cannot"
    " compile is a crate the release finds out about\n"
)
NO_CARGO = (
    "lint:gate-surface: Cargo.toml present but cargo missing — pin rust in mise.toml\n"
)
NO_MANIFEST = "lint:gate-surface: no Cargo.toml tracked, skipped\n"
NO_STUB = "lint:gate-surface: no publish.yml, nothing is published from here, skipped\n"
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

    def __init__(self, root: Path, bin_dir: Path, environ: dict[str, str]) -> None:
        """Hold the tree, its `cargo` directory and its environment."""
        self.dir = root
        self.bin = bin_dir
        self.env = environ

    def track(self, name: str, text: str = "") -> None:
        """Write a file and stage it."""
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        subprocess.run([GIT, "add", "--", name], cwd=self.dir, env=self.env, check=True)

    def cargo(self, document: str, status: int = 0) -> None:
        """Plant a `cargo` that prints this document and exits this status.

        It records its arguments beside itself, for the row to read.
        """
        (self.bin / "metadata.json").write_text(document, encoding="utf-8")
        script = self.bin / "cargo"
        script.write_text(
            f'#!{SH}\nprintf "%s\\n" "$*" > "{self.bin}/argv"\n'
            f'{CAT} "{self.bin}/metadata.json"\nexit {status}\n',
            encoding="utf-8",
        )
        script.chmod(0o755)

    def argv(self) -> str:
        """Read what the planted cargo was called with.

        Returns:
            Its arguments, space-joined.

        """
        return (self.bin / "argv").read_text(encoding="utf-8").strip()


@fixture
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
    environ = env(base / "home")
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.delenv("CLIPPY_EXCLUDE", raising=False)
    monkeypatch.chdir(root)
    as_task(TASK)
    planted = Tree(root, bin_dir, environ)
    subprocess.run([GIT, "init", "-q"], cwd=root, env=environ, check=True)
    planted.track(".github/workflows/publish.yml", STUB)
    planted.track("Cargo.toml")
    return planted


def judged(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command in the tree.

    Returns:
        Its status, standard output and standard error.

    """
    status = gate_surface_lint.main([])
    out, err = capfd.readouterr()
    return status, out, err


def test_every_published_crate_compiled_is_counted(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two members, none held out: green, counted, from a --locked read."""
    tree.cargo(metadata("a", "b"))
    assert judged(capfd) == (0, GREEN.format(2), "")
    assert tree.argv() == "metadata --no-deps --format-version 1 --locked"


def test_a_published_crate_held_out_is_red(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """CLIPPY_EXCLUDE reaches the check, and its finding is the task's."""
    monkeypatch.setenv("CLIPPY_EXCLUDE", "b")
    tree.cargo(metadata("a", "b"))
    assert judged(capfd) == (1, "", HELD_OUT)


def test_an_unpublished_excluded_crate_is_not_counted(
    tree: Tree, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A member the stub and the gate both hold out is green, and uncounted."""
    tree.track(".github/workflows/publish.yml", STUB + "      exclude: b\n")
    monkeypatch.setenv("CLIPPY_EXCLUDE", "b")
    tree.cargo(metadata("a", "b"))
    assert judged(capfd) == (0, GREEN.format(1), "")


def test_cargo_failing_is_red_with_the_checks_status(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """No metadata on a red cargo: the check refuses it, as the pipe did."""
    tree.cargo("", status=101)
    status, out, err = judged(capfd)
    assert (status, out) == (1, "")
    assert err.startswith("lint:gate-surface: cargo metadata did not give JSON\n")


def test_cargo_red_after_good_metadata_keeps_cargos_status(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The check passing does not hide cargo's own failure."""
    tree.cargo(metadata("a"), status=101)
    assert judged(capfd) == (support.CARGO_FAILED, "", "")


def test_no_cargo_is_red(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A tracked manifest and no cargo is a broken toolchain, never a skip."""
    assert not (tree.bin / "cargo").exists()
    assert judged(capfd) == (1, "", NO_CARGO)


def test_no_publish_stub_is_skipped(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing is published from a repository without the stub."""
    subprocess.run(
        [GIT, "rm", "-q", "--cached", ".github/workflows/publish.yml"],
        cwd=tree.dir,
        env=tree.env,
        check=True,
    )
    assert judged(capfd) == (0, NO_STUB, "")


def test_no_manifest_outside_vendor_is_skipped(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A vendored manifest is not the repository's own."""
    subprocess.run(
        [GIT, "rm", "-q", "--cached", "Cargo.toml"],
        cwd=tree.dir,
        env=tree.env,
        check=True,
    )
    tree.track("vendor/x/Cargo.toml")
    assert judged(capfd) == (0, NO_MANIFEST, "")
