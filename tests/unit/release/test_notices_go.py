"""List what a Go program compiles in, on a stub go (#3447).

The stub answers `list` with lines in the shape go 1.27.5 printed for
stele's command on 2026-12-28, module names and versions included, and
`env GOROOT` with a toolchain's root.
"""

import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt.release import notices_go
from belt.release.notices_go import Module

if TYPE_CHECKING:
    from tests.support import shared as support
    from tests.support import standins

GO_STUB = """#!/usr/bin/env bash
set -euo pipefail
printf '%s %s %s\\n' "${GOOS-}" "${GOARCH-}" "$*" >> "${STUB_LOG}"
[[ -z ${STUB_FAILS-} ]] || { echo "go: no go.mod" >&2; exit 3; }
case $1 in
  list) printf '%s' "${STUB_LISTED}" ;;
  env) echo /opt/go ;;
  *) echo "go stub: refusing $*" >&2; exit 2 ;;
esac
"""
MAIN = "true\tgithub.com/monumental-archive/stele\t\t/work/stele\n"
SEMVER = (
    "false\tgithub.com/Masterminds/semver/v3\tv3.5.0"
    "\t/mod/github.com/!masterminds/semver/v3@v3.5.0\n"
)
EDWARDS = (
    "false\tfilippo.io/edwards25519\tv1.2.0\t/mod/filippo.io/edwards25519@v1.2.0\n"
)


@pytest.fixture
def go_log(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    env: support.Env,
    store: standins.Store,
) -> Path:
    """Put the stub go first on PATH.

    Returns:
        The file it logs each call to.

    """
    store.plant(tmp_path / "bin" / "go", GO_STUB)
    log = tmp_path / "go.log"
    environ = env(
        PATH=f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
        STUB_LOG=str(log),
        STUB_LISTED="",
    )
    monkeypatch.delenv("GOOS", raising=False)
    monkeypatch.delenv("GOARCH", raising=False)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    return log


def test_each_compiled_module_is_listed_once_in_name_order(
    monkeypatch: pytest.MonkeyPatch, go_log: Path
) -> None:
    """Many packages of one module are one module, for the target asked.

    A standard package prints an empty line, and is no module.
    """
    monkeypatch.setenv("GOOS", "darwin")
    monkeypatch.setenv("STUB_LISTED", f"\n{SEMVER}\n{EDWARDS}{SEMVER}{MAIN}")
    assert notices_go.modules(
        ["example.com/m/cmd/a", "example.com/m/cmd/b"], "linux-arm64"
    ) == [
        Module(
            "filippo.io/edwards25519",
            "v1.2.0",
            Path("/mod/filippo.io/edwards25519@v1.2.0"),
        ),
        Module(
            "github.com/Masterminds/semver/v3",
            "v3.5.0",
            Path("/mod/github.com/!masterminds/semver/v3@v3.5.0"),
        ),
    ]
    assert go_log.read_text() == (
        'linux arm64 list -deps -f {{with .Module}}{{.Main}}{{"\\t"}}{{.Path}}{{"\\t"}}'
        '{{.Version}}{{"\\t"}}{{.Dir}}{{end}}'
        " example.com/m/cmd/a example.com/m/cmd/b\n"
    )


@pytest.mark.usefixtures("go_log")
def test_the_main_module_is_not_carried(monkeypatch: pytest.MonkeyPatch) -> None:
    """A command that compiles in only its own module owes no notice."""
    monkeypatch.setenv("STUB_LISTED", f"\n{MAIN}{MAIN}")
    assert notices_go.modules(["example.com/m"], "linux-arm64") == []


def test_the_toolchain_names_its_licence_and_its_patents(go_log: Path) -> None:
    """Both, at the root of the go on PATH."""
    assert notices_go.toolchain_notices() == [
        Path("/opt/go/LICENSE"),
        Path("/opt/go/PATENTS"),
    ]
    assert go_log.read_text() == "  env GOROOT\n"


@pytest.mark.usefixtures("go_log")
def test_a_failing_go_ends_the_listing_with_its_status(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No listing is never an empty one."""
    monkeypatch.setenv("STUB_FAILS", "1")
    with pytest.raises(subprocess.CalledProcessError) as failed:
        notices_go.modules(["example.com/m"], "linux-arm64")
    assert failed.value.returncode == 3
    assert capfd.readouterr().err == "go: no go.mod\n"
