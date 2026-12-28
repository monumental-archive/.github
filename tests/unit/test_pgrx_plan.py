"""Table tests for `belt pgrx-plan`, the fan-out's planner (#1148, #3463).

Each row plants a git tree, a stub `cargo` that answers `metadata` with
the crate's features, and a stub `mise` that answers the planner's two
calls, what the repository pins and the matrix over it, then calls the
command's `main` in this process. mise's own answers, over a tree that pins two
versions, are tests/repo/test_pgrx_matrix.py's.

The plan's job runs under no mise task, so a finding names the command.
"""

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import launcher, pgrx_plan
from belt.pgrx_postgres import PACKAGE
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

LISTED = ["-E", "pgrx", "ls", "--current", "--json", PACKAGE]
CARGO = """#!/usr/bin/env bash
[[ "$1 $2" == "metadata --no-deps" ]] || exit 99
printf '%s' "${STUB_METADATA}"
"""
# A mise that answers each call the row planted, by its arguments, and
# exits 99 for one it did not.
MISE = """\
import json, os, shutil, sys
if sys.argv[1] == "which":
    found = shutil.which(sys.argv[2])
    sys.exit(print(found) if found else f"mise ERROR {sys.argv[2]} is not a mise bin")
answers = json.loads(os.environ["STUB_ANSWERS"])
key = " ".join(sys.argv[1:])
if key not in answers:
    sys.exit(99)
text, status = answers[key]
sys.stdout.write(text)
sys.exit(status)
"""


def metadata(*features: str) -> str:
    """Answer as cargo does for one crate that depends on pgrx.

    Returns:
        The workspace's account.

    """
    crate: dict[str, object] = {
        "id": "path+file:///tree/ext#1.0.0",
        "name": "ext",
        "version": "1.0.0",
        "dependencies": [{"name": "pgrx"}],
        "features": {feature: [] for feature in features},
        "manifest_path": "/tree/ext/Cargo.toml",
    }
    return json.dumps({
        "packages": [crate],
        "workspace_members": [crate["id"]],
        "workspace_root": "/tree",
        "target_directory": "/tree/target",
    })


class Planted:
    """A tracked workspace, and what cargo and mise say of it."""

    def __init__(
        self,
        tmp_path: Path,
        store: standins.Store,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Plant the tree and the stubs, under no task."""
        self.bins = tmp_path / "bin"
        store.plant(self.bins / "mise", f"#!{sys.executable}\n{MISE}")
        store.toolchain(self.bins / "cargo", CARGO)
        git = support.git_only(tmp_path / "git")
        monkeypatch.setenv("PATH", os.pathsep.join((str(self.bins), git, "/bin")))
        monkeypatch.setenv("STUB_METADATA", metadata("pg19", "pg17", "pg_test"))
        self.tree = tmp_path / "tree"
        self.tree.mkdir()
        (self.tree / "Cargo.toml").write_text("[workspace]\n")
        self.git("init", "-q")
        self.git("add", "Cargo.toml")
        monkeypatch.chdir(self.tree)
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.delenv("MISE_TASK_NAME", raising=False)
        monkeypatch.setattr(sys, "argv", ["pgrx-plan"])
        self.monkeypatch = monkeypatch
        self.capfd = capfd

    def git(self, *args: str) -> None:
        """Run git in the tree."""
        subprocess.run(
            ["git", *args], cwd=self.tree, env=support.environment(), check=True
        )

    def said(self, *answers: tuple[list[str], str, int]) -> tuple[int, str, str]:
        """Run the command over mise's answers.

        Returns:
            The status, stdout and stderr.

        """
        table = {" ".join(argv): (text, status) for argv, text, status in answers}
        self.monkeypatch.setenv("STUB_ANSWERS", json.dumps(table))
        status = launcher.ended(lambda: pgrx_plan.main([]))
        return status, *self.capfd.readouterr()


@pytest.fixture
def planted(
    tmp_path: Path,
    store: standins.Store,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, store, monkeypatch, capfd)


def test_the_plan_is_mises_matrix_over_the_pins(planted: Planted) -> None:
    """Every requested version is handed over, and mise's answer is the output."""
    pins = [{"requested_version": "19.0.0"}, {"requested_version": "17.12.0"}]
    asked = ["run", "--matrix", f"{PACKAGE}=19.0.0,17.12.0", "--matrix-json"]
    assert planted.said(
        (LISTED, json.dumps(pins), 0),
        ([*asked, "test:pgrx:major"], "the matrix\n", 0),
    ) == (0, "the matrix\n", "")


def test_an_extension_with_no_pin_found_is_red(planted: Planted) -> None:
    """The tool and the file by name, never a matrix of nothing (#3463)."""
    assert planted.said((LISTED, "[]", 0)) == (
        1,
        "",
        (
            f"pgrx-plan: mise.pgrx.toml pins {PACKAGE} at majors []; the crate"
            " declares [17,19]\n"
            "  pin one Postgres in mise.pgrx.toml for each major the crate's"
            " features\n"
            "  declare, and no other: a major with no pin is a major nothing"
            " tested (#1148)\n"
        ),
    )


def test_a_workspace_with_no_extension_plans_nothing(planted: Planted) -> None:
    """`[]`, and mise is not asked: the stub answers no call."""
    planted.monkeypatch.setenv("STUB_METADATA", metadata("default"))
    assert planted.said() == (0, "[]\n", "")


def test_no_tracked_manifest_plans_nothing(planted: Planted) -> None:
    """An untracked Cargo.toml is no crate: `[]`, and cargo is never asked."""
    planted.git("rm", "-q", "--cached", "Cargo.toml")
    (planted.bins / "cargo").unlink()
    assert planted.said() == (0, "[]\n", "")


def test_no_cargo_is_red(planted: Planted) -> None:
    """A runner with no cargo cannot plan, and says so."""
    (planted.bins / "cargo").unlink()
    assert planted.said() == (
        1,
        "",
        "pgrx-plan: cargo is not on this runner, so the fan-out cannot be planned\n",
    )


def test_a_mise_that_refuses_the_matrix_is_red(planted: Planted) -> None:
    """No plan is printed for a matrix mise did not give."""
    planted.monkeypatch.setenv("STUB_METADATA", metadata("pg18"))
    status, out, err = planted.said((LISTED, '[{"requested_version": "18.7.0"}]', 0))
    assert (status, out) == (1, "")
    assert err == (
        f"pgrx-plan: mise run --matrix {PACKAGE}=18.7.0 --matrix-json"
        " test:pgrx:major exited 99\n"
    )


def test_an_argument_is_a_usage_error(planted: Planted) -> None:
    """The planner takes nothing: the pins are the working tree's."""
    with pytest.raises(SystemExit) as stopped:
        pgrx_plan.main(["canon"])
    out, err = planted.capfd.readouterr()
    assert (stopped.value.code, out) == (support.USAGE, "")
    assert "unrecognized arguments: canon" in err
