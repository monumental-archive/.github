"""The Go half of belt/release/notices.py, on a stub go (#3447).

The stub answers `list` with lines in the shape go 1.27.5 printed for
stele's command on 2026-12-28, module names and versions included, each
module's source under the row's own directory, and `env GOROOT` with a
toolchain's root there.
"""

import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings
from belt.release import notices

if TYPE_CHECKING:
    from tests.support import shared as support
    from tests.support import standins

GO_STUB = """#!/usr/bin/env bash
set -euo pipefail
printf '%s %s %s\\n' "${GOOS-}" "${GOARCH-}" "$*" >> "${STUB_LOG}"
[[ -z ${STUB_FAILS-} ]] || { echo "go: no go.mod" >&2; exit 3; }
case $1 in
  list) printf '%s' "${STUB_LISTED}" ;;
  env) echo "${STUB_GOROOT}" ;;
  *) echo "go stub: refusing $*" >&2; exit 2 ;;
esac
"""
MAIN = "true\tgithub.com/monumental-archive/stele\t\tstele\n"
SEMVER = "false\tgithub.com/Masterminds/semver/v3\tv3.5.0\tmod/semver\n"
EDWARDS = "false\tfilippo.io/edwards25519\tv1.2.0\tmod/edwards25519\n"
SHIPMENT = notices.Shipment(["example.com/m/cmd/a"], "linux-arm64")


@pytest.fixture
def go_log(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    env: support.Env,
    store: standins.Store,
) -> Path:
    """Put the stub go first on PATH, and stand in the released repository.

    Returns:
        The file it logs each call to.

    """
    store.plant(tmp_path / "bin" / "go", GO_STUB)
    log = tmp_path / "go.log"
    environ = env(
        PATH=f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
        STUB_LOG=str(log),
        STUB_LISTED="",
        STUB_GOROOT="go",
    )
    monkeypatch.delenv("GOOS", raising=False)
    monkeypatch.delenv("GOARCH", raising=False)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    return log


@pytest.fixture
def source(
    go_log: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, track: support.Track
) -> Path:
    """Unpack the two modules, the main one and a toolchain, each file its name.

    Returns:
        The repository's root, the working directory.

    """
    assert not go_log.exists()
    root = tmp_path / "work"
    for name in (
        "go/LICENSE",
        "go/PATENTS",
        "go/README.md",
        "mod/edwards25519/LICENSE",
        "mod/semver/LICENSE.txt",
        "mod/semver/NOTICE",
        "mod/semver/version.go",
        "stele/LICENSE",
        "THIRD-PARTY-LICENSES/filippo.io/edwards25519@v1.1.0/LICENSE",
    ):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{name}\n")
    track(root)
    monkeypatch.chdir(root)
    return root


def carried(directory: Path) -> dict[str, str]:
    """Read every file under a directory but the full texts.

    Returns:
        Each path to its text.

    """
    return {
        str(path.relative_to(directory)): path.read_text()
        for path in directory.rglob("*")
        if path.is_file() and path.parent.name != "_texts"
    }


def test_each_compiled_module_is_listed_once_in_name_order(
    monkeypatch: pytest.MonkeyPatch, go_log: Path
) -> None:
    """Many packages of one module are one module, for the target asked.

    A standard package prints an empty line, and is no module; the main
    module is the repository's own.
    """
    monkeypatch.setenv("GOOS", "darwin")
    monkeypatch.setenv("STUB_LISTED", f"\n{SEMVER}\n{EDWARDS}{SEMVER}{MAIN}")
    commands = ["example.com/m/cmd/a", "example.com/m/cmd/b"]
    assert notices.go_modules(notices.Shipment(commands, "linux-arm64")) == [
        notices.Package("filippo.io/edwards25519", "v1.2.0", Path("mod/edwards25519")),
        notices.Package(
            "github.com/Masterminds/semver/v3", "v3.5.0", Path("mod/semver")
        ),
    ]
    assert go_log.read_text() == (
        'linux arm64 list -deps -f {{with .Module}}{{.Main}}{{"\\t"}}{{.Path}}{{"\\t"}}'
        '{{.Version}}{{"\\t"}}{{.Dir}}{{end}}'
        " example.com/m/cmd/a example.com/m/cmd/b\n"
    )


@pytest.mark.usefixtures("go_log")
def test_a_failing_go_ends_the_listing_with_its_status(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No listing is never an empty one."""
    monkeypatch.setenv("STUB_FAILS", "1")
    with pytest.raises(subprocess.CalledProcessError) as failed:
        notices.go_modules(SHIPMENT)
    assert failed.value.returncode == 3
    assert capfd.readouterr().err == "go: no go.mod\n"


@pytest.mark.usefixtures("source")
def test_a_go_artifact_s_notices_are_the_modules_and_the_toolchain_s(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Whole, by path and version; the main module's are not carried."""
    monkeypatch.setenv("STUB_LISTED", f"\n{SEMVER}{EDWARDS}{MAIN}")
    out = tmp_path / "out"
    notices.WRITERS["go"](SHIPMENT, out)
    semver = "github.com/Masterminds/semver/v3@v3.5.0"
    assert carried(out) == {
        "_toolchain/LICENSE": "go/LICENSE\n",
        "_toolchain/PATENTS": "go/PATENTS\n",
        "filippo.io/edwards25519@v1.2.0/LICENSE": "mod/edwards25519/LICENSE\n",
        f"{semver}/LICENSE.txt": "mod/semver/LICENSE.txt\n",
        f"{semver}/NOTICE": "mod/semver/NOTICE\n",
    }
    # A module declares no licence, so every text the canon holds is there.
    assert {path.stem: path.read_bytes() for path in (out / "_texts").iterdir()} == {
        name: (notices.TEXTS / f"{name}.txt").read_bytes() for name in notices.held()
    }


def test_a_licence_below_a_module_s_root_is_carried_at_its_path(
    source: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Another project's code in the module keeps its own notice."""
    below = source / "mod/edwards25519/third_party/x/LICENSE"
    below.parent.mkdir(parents=True)
    below.write_text("x's own\n")
    monkeypatch.setenv("STUB_LISTED", EDWARDS)
    notices.go(SHIPMENT, tmp_path / "out")
    held = tmp_path / "out" / "filippo.io/edwards25519@v1.2.0"
    assert carried(held) == {
        "LICENSE": "mod/edwards25519/LICENSE\n",
        "third_party/x/LICENSE": "x's own\n",
    }


def test_a_module_with_no_file_is_refused_at_the_version_go_mod_resolves(
    source: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Texts tracked for another version are not its own, and are named."""
    (source / "mod/edwards25519/LICENSE").unlink()
    monkeypatch.setenv("STUB_LISTED", f"{SEMVER}{EDWARDS}")
    with pytest.RaisesGroup(findings.RefusedError) as every:
        notices.go(SHIPMENT, tmp_path / "out")
    (refused,) = every.value.exceptions
    assert isinstance(refused, findings.RefusedError)
    assert str(refused) == (
        "filippo.io/edwards25519@v1.2.0 ships no licence file, and this repository"
        " tracks none for it at THIRD-PARTY-LICENSES/filippo.io/edwards25519@v1.2.0/"
    )
    assert refused.detail == ("tracked at another version: v1.1.0",)
