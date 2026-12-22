"""Table tests for `belt pgrx-plan`, the fan-out's planner (#1148, #2191).

Each row plants a git tree and, where cargo is wanted, a stub `cargo` on
PATH that answers `metadata` with the row's document, then calls the
command's `main` in this process and asserts its status, stdout and
stderr: the `[]` of an absent or untracked manifest, a git that cannot
answer, no cargo, cargo's own failure, an account that is not JSON or
not an object, and the planned list itself, strings in order.

The plan's job runs under no mise task, so a finding names the command.
"""

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher, pgrx_plan, tracked
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

# A cargo that answers the planner's one call with the planted document,
# says a line on stderr, and exits with the planted status.
CARGO = """\
import os, sys
want = ["metadata", "--no-deps", "--format-version", "1", "--locked"]
if sys.argv[1:] != want:
    sys.exit(99)
print("stub cargo: reading the workspace", file=sys.stderr)
with open(os.environ["STUB_METADATA"]) as doc:
    sys.stdout.write(doc.read())
sys.exit(int(os.environ["STUB_RC"]))
"""


def member(
    root: Path, name: str, deps: list[str], features: list[str]
) -> dict[str, object]:
    """Describe one workspace package as cargo metadata does.

    Returns:
        The package object.

    """
    return {
        "id": f"path+file://{root}/{name}#{name}@1.0.0",
        "name": name,
        "version": "1.0.0",
        "dependencies": [{"name": dep} for dep in deps],
        "features": {feature: [] for feature in features},
        "manifest_path": f"{root}/{name}/Cargo.toml",
    }


class Planted:
    """A git tree, a stub cargo and the document it answers with."""

    def __init__(self, tmp_path: Path) -> None:
        """Plant the tree, tracking a Cargo.toml, and the stub."""
        self.tree = tmp_path / "tree"
        self.tree.mkdir()
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        cargo = self.bin / "cargo"
        cargo.write_text(f"#!{sys.executable}\n{CARGO}")
        cargo.chmod(0o755)
        self.metadata = tmp_path / "metadata.json"
        self.metadata.write_text("{}")
        self.status = 0
        (self.tree / "Cargo.toml").write_text("[workspace]\n")
        self.git("init", "-q")
        self.git("add", "Cargo.toml")

    def git(self, *args: str) -> None:
        """Run git in the tree."""
        subprocess.run(
            ["git", *args], cwd=self.tree, env=support.environment(), check=True
        )

    def answer(self, text: str, status: int = 0) -> None:
        """Have cargo print `text` and exit `status`."""
        self.metadata.write_text(text)
        self.status = status

    def enter(self, monkeypatch: pytest.MonkeyPatch, *, cargo: bool = True) -> None:
        """Run the row from the tree, as the plan job does, under no task."""
        path = os.environ["PATH"]
        bare = support.git_only(self.bin.parent / "bare")
        monkeypatch.setenv("PATH", f"{self.bin}{os.pathsep}{path}" if cargo else bare)
        monkeypatch.setenv("STUB_METADATA", str(self.metadata))
        monkeypatch.setenv("STUB_RC", str(self.status))
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.delenv("MISE_TASK_NAME", raising=False)
        monkeypatch.setattr(sys, "argv", ["pgrx-plan"])
        monkeypatch.chdir(self.tree)


@pytest.fixture
def planted(tmp_path: Path) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path)


def said(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command and read what it printed.

    Returns:
        The status, stdout and stderr.

    """
    status = pgrx_plan.main([])
    out, err = capfd.readouterr()
    return status, out, err


def test_the_plan_is_every_pgrx_members_majors_as_strings(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two extensions' majors, each once, ascending, compact; nothing else counts."""
    root = planted.tree
    ext = member(root, "ext", ["pgrx"], ["pg_test", "pg17", "pg15", "default"])
    other = member(root, "other", ["pgrx"], ["pg18", "pg15"])
    plain = member(root, "plain", ["serde"], ["pg14"])
    dep = member(root, "dep", ["pgrx"], ["pg13"])
    document: dict[str, object] = {
        "packages": [ext, other, plain, dep],
        "workspace_members": [ext["id"], other["id"], plain["id"]],
        "workspace_root": str(root),
    }
    planted.answer(json.dumps(document))
    planted.enter(monkeypatch)
    want = (0, '["15","17","18"]\n', "stub cargo: reading the workspace\n")
    assert want == said(capfd)


def test_a_workspace_with_no_extension_plans_nothing(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A plain member: `[]`."""
    plain = member(planted.tree, "plain", ["serde"], ["default"])
    document: dict[str, object] = {
        "packages": [plain],
        "workspace_members": [plain["id"]],
    }
    planted.answer(json.dumps(document))
    planted.enter(monkeypatch)
    assert said(capfd) == (0, "[]\n", "stub cargo: reading the workspace\n")


def test_an_untracked_manifest_plans_nothing(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An untracked Cargo.toml is no crate: `[]`, and cargo is never asked."""
    planted.git("rm", "-q", "--cached", "Cargo.toml")
    planted.enter(monkeypatch, cargo=False)
    assert said(capfd) == (0, "[]\n", "")


def test_no_manifest_plans_nothing(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tree with no Cargo.toml at all: `[]`."""
    planted.git("rm", "-qf", "Cargo.toml")
    planted.enter(monkeypatch, cargo=False)
    assert said(capfd) == (0, "[]\n", "")


def test_a_git_that_cannot_answer_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Outside a repository git exits 128, never read as absent (#2013)."""
    planted.enter(monkeypatch)
    monkeypatch.setenv("GIT_DIR", str(planted.tree / "nowhere"))
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not say whether Cargo\.toml is tracked"
            rf" \(exit {support.GIT_FATAL}\): fatal: not a git repository"
        ),
    ):
        said(capfd)
    assert capfd.readouterr() == ("", "")


def test_no_cargo_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A runner with no cargo cannot plan, and says so."""
    planted.enter(monkeypatch, cargo=False)
    status = launcher.ended(lambda: pgrx_plan.main([]))
    want = (
        1,
        "",
        "pgrx-plan: cargo is not on this runner, so the fan-out cannot be planned\n",
    )
    assert want == (status, *capfd.readouterr())


def test_cargos_failure_is_its_status(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cargo's own words and status, and no plan printed."""
    planted.answer("{}", support.CARGO_FAILED)
    planted.enter(monkeypatch)
    with pytest.raises(findings.RefusedError) as failed:
        said(capfd)
    assert (str(failed.value), failed.value.status) == (
        f"{support.METADATA} exited {support.CARGO_FAILED}",
        support.CARGO_FAILED,
    )
    assert capfd.readouterr() == ("", "stub cargo: reading the workspace\n")


def test_an_account_that_is_not_json_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not JSON: the refusal, and the decoder's reason under it."""
    planted.answer("not json")
    planted.enter(monkeypatch)
    with pytest.raises(findings.RefusedError) as failed:
        said(capfd)
    with pytest.raises(decoded.UndecodableError) as loader:
        decoded.load_json(b"not json")
    assert (str(failed.value), failed.value.detail, failed.value.status) == (
        "cargo metadata did not give JSON",
        (str(loader.value),),
        1,
    )
    assert capfd.readouterr() == ("", "stub cargo: reading the workspace\n")


def test_an_account_that_is_not_an_object_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An array names no workspace, and is not read as one with no crates."""
    planted.answer("[]")
    planted.enter(monkeypatch)
    with pytest.raises(findings.RefusedError) as failed:
        said(capfd)
    assert (str(failed.value), failed.value.status) == (
        "cargo metadata is not a JSON object",
        1,
    )
    assert capfd.readouterr() == ("", "stub cargo: reading the workspace\n")


def test_an_argument_is_a_usage_error(
    planted: Planted, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The planner takes nothing: the canon tree it ran from is its own."""
    planted.enter(monkeypatch)
    with pytest.raises(SystemExit) as stopped:
        pgrx_plan.main([".org-canon"])
    out, err = capfd.readouterr()
    assert (stopped.value.code, out) == (support.USAGE, "")
    assert "unrecognized arguments: .org-canon" in err


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        pgrx_plan.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt pgrx-plan [-h]",
        "",
        "the Postgres majors the gate's fan-out owes a leg",
    ]
