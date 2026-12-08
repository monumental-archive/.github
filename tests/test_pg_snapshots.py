"""Table tests for the snapshots the belt owns, `derive` in process (#1240).

lint:pg-schema and fix:pg-schema write and judge them, and lint:sql and
fix:sql leave them out of sqlfluff's file list; `derive` is the one
answer all four take. Each row plants a git repository and a cargo
first on PATH that answers `metadata` with the planted document and
fails anything else, so a row that reaches for a build is red. Every
row asserts the snapshots derived and everything printed.

GIT ENVIRONMENT IS SCRUBBED (#857): the row's environment is the
suite's `env`, never the caller's.
"""

import json
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, pg_snapshots
from belt.pg_snapshots import Snapshot
from belt.rust_task import NO_CARGO
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

# The task whose findings the derivation writes.
TASK = "lint:pg-schema"
SNAPSHOT = "crates/ext/schema.snapshot.sql"
# Stands in for cargo: answers `metadata` with the planted document and
# fails anything else.
CARGO = """#!/usr/bin/env bash
[[ ${1:-} == metadata ]] || exit 99
[[ -f ${PLANT_METADATA} ]] || exit 101
cat "${PLANT_METADATA}"
"""


class Planted:
    """A planted repository, its cargo metadata, and the cargo shim."""

    def __init__(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, env: support.Env
    ) -> None:
        """Make the repository and the shim, and stand in the repository."""
        self.root = tmp_path / "tree"
        self.root.mkdir()
        self.shims = tmp_path / "shims"
        self.shims.mkdir()
        (self.shims / "cargo").write_text(CARGO)
        (self.shims / "cargo").chmod(0o755)
        self.metadata = tmp_path / "metadata.json"
        self.packages: list[dict[str, object]] = []
        base = env(
            MISE_TASK_NAME=TASK, ORG_FINDINGS="", PLANT_METADATA=str(self.metadata)
        )
        for name in list(os.environ):
            monkeypatch.delenv(name)
        for name, value in base.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("PATH", f"{self.shims}{os.pathsep}{base['PATH']}")
        monkeypatch.chdir(self.root)
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the planted repository."""
        subprocess.run(["git", *args], cwd=self.root, capture_output=True, check=True)

    def member(
        self,
        where: str,
        *,
        pgrx: bool,
        manifest: str | None = None,
        majors: tuple[int, ...] = (17, 18),
    ) -> None:
        """Plant a tracked crate, an extension when `pgrx` is set.

        `manifest` is the path cargo reports for it; by default the
        crate's own Cargo.toml. An extension declares `majors`.
        """
        crate = self.root / where
        crate.mkdir(parents=True, exist_ok=True)
        (crate / "Cargo.toml").write_text("[package]\n")
        self.git("add", str(Path(where) / "Cargo.toml"))
        name = Path(where).name if where != "." else "rootext"
        features: dict[str, list[str]] = (
            {**{f"pg{major}": [] for major in majors}, "pg_test": []} if pgrx else {}
        )
        self.packages.append({
            "id": f"path+file://{crate}#0.1.0",
            "name": name,
            "version": "0.1.0",
            "features": features,
            "dependencies": [{"name": "pgrx" if pgrx else "serde"}],
            "manifest_path": manifest or str(crate / "Cargo.toml"),
        })
        document: dict[str, object] = {
            "workspace_root": str(self.root),
            "workspace_members": [pkg["id"] for pkg in self.packages],
            "packages": self.packages,
        }
        self.metadata.write_text(json.dumps(document))


@fixture
def planted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, monkeypatch, env=env)


type Derived = Callable[[], tuple[int, list[Snapshot], str, str]]


@fixture
def derived(capfd: pytest.CaptureFixture[str]) -> Derived:
    """Give a row the derivation and what it printed.

    Returns:
        The runner: the status, the snapshots, stdout and stderr.

    """

    def called() -> tuple[int, list[Snapshot], str, str]:
        status, owned = pg_snapshots.derive()
        out, err = capfd.readouterr()
        return status, owned, out, err

    return called


def test_one_snapshot_per_extension(planted: Planted, derived: Derived) -> None:
    """Path, package name, highest major, directory; plain crates none."""
    planted.member(".", pgrx=True)
    planted.member("crates/ext", pgrx=True)
    planted.member("crates/plain", pgrx=False)
    assert derived() == (
        0,
        [
            Snapshot(path="schema.snapshot.sql", name="rootext", major=18, dir="."),
            Snapshot(path=SNAPSHOT, name="ext", major=18, dir="crates/ext"),
        ],
        "",
        "",
    )


def test_an_extension_after_a_plain_crate_at_its_highest_of_three(
    planted: Planted, derived: Derived
) -> None:
    """A plain crate first is passed over; of 16, 17, 18 the snapshot is 18."""
    planted.member("crates/plain", pgrx=False)
    planted.member("crates/ext", pgrx=True, majors=(16, 17, 18))
    assert derived() == (
        0,
        [Snapshot(path=SNAPSHOT, name="ext", major=18, dir="crates/ext")],
        "",
        "",
    )


def test_no_manifest_is_no_snapshot(planted: Planted, derived: Derived) -> None:
    """No Cargo.toml tracked (vendor/ is not): none, and no cargo asked."""
    (planted.root / "vendor" / "dep").mkdir(parents=True)
    (planted.root / "vendor" / "dep" / "Cargo.toml").write_text("[package]\n")
    (planted.shims / "cargo").unlink()
    assert derived() == (0, [], "", "")


def test_no_cargo_is_red(
    planted: Planted, derived: Derived, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tracked Cargo.toml and no cargo: the pin is the remedy."""
    planted.member("crates/ext", pgrx=True)
    (planted.shims / "cargo").unlink()
    monkeypatch.setenv("PATH", support.git_only(planted.shims))
    assert derived() == (pg_snapshots.EXIT_RED, [], "", f"{TASK}: {NO_CARGO}\n")


def test_a_failed_cargo_is_its_status(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Cargo metadata fails: its status, never an empty answer."""
    planted.member("crates/ext", pgrx=True)
    planted.metadata.unlink()
    with pytest.raises(findings.RefusedError) as failed:
        pg_snapshots.derive()
    assert (str(failed.value), failed.value.status, *capfd.readouterr()) == (
        f"{support.METADATA} exited {support.CARGO_FAILED}",
        support.CARGO_FAILED,
        "",
        "",
    )


def test_unreadable_metadata_is_the_reads_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A document that is not JSON: cargo_workspace.py's refusal, status 1."""
    planted.member("crates/ext", pgrx=True)
    planted.metadata.write_text("not json\n")
    with pytest.raises(findings.RefusedError) as failed:
        pg_snapshots.derive()
    assert (str(failed.value), failed.value.status) == (
        "cargo metadata did not give JSON",
        1,
    )
    assert capfd.readouterr() == ("", "")


def test_an_extension_with_no_directory_is_red(
    planted: Planted, derived: Derived
) -> None:
    """Cargo reports a manifest outside the workspace: no snapshot to name."""
    planted.member("crates/ext", pgrx=True, manifest="/elsewhere/Cargo.toml")
    assert derived() == (
        pg_snapshots.EXIT_RED,
        [],
        "",
        f"{TASK}: ext@0.1.0 is a pgrx extension cargo reports no directory for\n",
    )
