"""belt/release/notices_go.py, on a stub go (#3447).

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

from belt import findings, launcher
from belt.release import notices, notices_go
from tests.unit.release import texts

if TYPE_CHECKING:
    from tests.support import shared as support
    from tests.support import standins

GO_STUB = """#!/usr/bin/env bash
set -euo pipefail
printf '%s %s %s %s\\n' "${GOOS-}" "${GOARCH-}" "${CGO_ENABLED-}" "$*" >> "${STUB_LOG}"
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
    store.toolchain(tmp_path / "bin" / "go", GO_STUB)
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
    root = texts.unpacked(
        tmp_path / "work",
        "go/LICENSE",
        "go/PATENTS",
        "go/README.md",
        "mod/edwards25519/LICENSE",
        "mod/semver/LICENSE.txt",
        "mod/semver/NOTICE",
        "mod/semver/version.go",
        "stele/LICENSE",
        "THIRD-PARTY-LICENSES/filippo.io/edwards25519@v1.1.0/LICENSE",
    )
    track(root)
    monkeypatch.chdir(root)
    return root


def test_each_compiled_module_is_listed_once_in_name_order(
    monkeypatch: pytest.MonkeyPatch, go_log: Path
) -> None:
    """Many packages of one module are one module, for the target asked.

    It is asked without cgo, as the class builds, whatever the machine has.

    A standard package prints an empty line, and is no module; the main
    module is the repository's own, wherever go prints it.
    """
    monkeypatch.setenv("GOOS", "darwin")
    monkeypatch.setenv("CGO_ENABLED", "1")
    monkeypatch.setenv("STUB_LISTED", f"\n{SEMVER}\n{MAIN}{EDWARDS}{SEMVER}{MAIN}")
    commands = ["example.com/m/cmd/a", "example.com/m/cmd/b"]
    assert notices_go.modules(notices.Shipment(commands, "linux-arm64")) == [
        notices.Package("filippo.io/edwards25519", "v1.2.0", Path("mod/edwards25519")),
        notices.Package(
            "github.com/Masterminds/semver/v3", "v3.5.0", Path("mod/semver")
        ),
    ]
    assert go_log.read_text() == (
        'linux arm64 0 list -deps -f {{with .Module}}{{.Main}}{{"\\t"}}{{.Path}}'
        '{{"\\t"}}{{.Version}}{{"\\t"}}{{.Dir}}{{end}}'
        " example.com/m/cmd/a example.com/m/cmd/b\n"
    )


@pytest.mark.usefixtures("go_log")
def test_a_failing_go_ends_the_listing_with_its_status(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No listing is never an empty one."""
    monkeypatch.setenv("STUB_FAILS", "1")
    with pytest.raises(subprocess.CalledProcessError) as failed:
        notices_go.modules(SHIPMENT)
    assert failed.value.returncode == 3
    assert capfd.readouterr().err == "go: no go.mod\n"


def refused(target: str = SHIPMENT.target) -> tuple[str, bool]:
    """List a command's modules, which is refused.

    Returns:
        The refusal's words, and whether it is annotated.

    """
    with pytest.raises(findings.RefusedError) as refusal:
        notices_go.modules(notices.Shipment(SHIPMENT.packages, target))
    return str(refusal.value), refusal.value.annotate


@pytest.mark.usefixtures("go_log")
def test_a_module_go_names_no_directory_for_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As go 1.27.5 prints one of a `vendor/`: never read as the repository."""
    monkeypatch.setenv("STUB_LISTED", "false\texample.com/dep\tv1.0.0\t\n")
    assert refused() == (
        (
            "go names no directory for example.com/dep@v1.0.0, whose licence files"
            " are owed"
        ),
        True,
    )


@pytest.mark.usefixtures("go_log")
def test_an_answer_that_is_not_utf_8_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A module's directory may have any bytes for a name."""
    monkeypatch.setenv("STUB_LISTED", "false\tx.org/d\tv1.0.0\t/\udcff\n")
    assert refused() == ("not UTF-8: byte 22 cannot be decoded", False)


@pytest.mark.parametrize("target", ["linux", "linux-", "-arm64", ""])
def test_a_target_that_names_no_platform_is_refused(go_log: Path, target: str) -> None:
    """Before go is asked, which would answer for this machine."""
    assert refused(target) == (f"{target!r} is not <goos>-<goarch>", True)
    assert not go_log.exists()


def test_an_architecture_is_all_that_follows_the_first_dash(go_log: Path) -> None:
    """One go does not know is go's to refuse, by the name it was given."""
    shipment = notices.Shipment(["./a"], "linux-arm64-v8")
    assert notices_go.modules(shipment) == []
    assert go_log.read_text().startswith("linux arm64-v8 0 list ")


def test_a_module_s_directory_may_have_any_name(
    go_log: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tab or a line separator in it is a part of its name."""
    assert not go_log.exists()
    monkeypatch.setenv("STUB_LISTED", "false\tx.org/d\tv1.0.0\t/a\tb\u2028c\n")
    assert notices_go.modules(SHIPMENT) == [
        notices.Package("x.org/d", "v1.0.0", Path("/a\tb\u2028c"))
    ]


@pytest.mark.usefixtures("source")
def test_a_go_artifact_s_notices_are_the_modules_and_the_toolchain_s(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Whole, by path and version; the main module's are not carried."""
    monkeypatch.setenv("STUB_LISTED", f"\n{SEMVER}{EDWARDS}{MAIN}")
    out = tmp_path / "out"
    notices_go.go(SHIPMENT, out)
    semver = "github.com/Masterminds/semver/v3@v3.5.0"
    # A module declares no licence, so every text the canon holds is there.
    full = {
        f"_texts/{name}.txt": (notices.TEXTS / f"{name}.txt").read_text()
        for name in notices.held()
    }
    assert texts.names(out) == full | {
        "_toolchain/LICENSE": "go/LICENSE\n",
        "_toolchain/PATENTS": "go/PATENTS\n",
        "filippo.io/edwards25519@v1.2.0/LICENSE": "mod/edwards25519/LICENSE\n",
        f"{semver}/LICENSE.txt": "mod/semver/LICENSE.txt\n",
        f"{semver}/NOTICE": "mod/semver/NOTICE\n",
    }


@pytest.mark.usefixtures("source")
def test_what_the_modules_owe_asks_nothing_of_the_toolchain(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The stage less the toolchain's part."""
    monkeypatch.setenv("STUB_LISTED", EDWARDS)
    monkeypatch.setenv("STUB_GOROOT", "nowhere")
    notices_go.owed(SHIPMENT, tmp_path / "out")
    carried = texts.names(tmp_path / "out")
    module = "filippo.io/edwards25519@v1.2.0/LICENSE"
    assert set(carried) == {module, *(f"_texts/{n}.txt" for n in notices.held())}
    assert carried[module] == "mod/edwards25519/LICENSE\n"


def test_a_licence_below_a_module_s_root_is_carried_at_its_path(
    source: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Another project's code in the module keeps its own notice."""
    below = source / "mod/edwards25519/third_party/x/LICENSE"
    below.parent.mkdir(parents=True)
    below.write_text("x's own\n")
    monkeypatch.setenv("STUB_LISTED", EDWARDS)
    notices_go.go(SHIPMENT, tmp_path / "out")
    module = tmp_path / "out" / "filippo.io/edwards25519@v1.2.0"
    assert texts.names(module) == {
        "LICENSE": "mod/edwards25519/LICENSE\n",
        "third_party/x/LICENSE": "x's own\n",
    }


def test_a_module_with_no_file_is_refused_at_the_version_go_mod_resolves(
    source: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Texts tracked for another version are not its own, and are named."""
    (source / "mod/edwards25519/LICENSE").unlink()
    monkeypatch.setenv("STUB_LISTED", f"{SEMVER}{EDWARDS}")
    group = pytest.RaisesGroup(findings.RefusedError)
    with pytest.RaisesGroup(group) as every:
        notices_go.go(SHIPMENT, tmp_path / "out")
    (refused,) = launcher.leaves(every.value)
    assert isinstance(refused, findings.RefusedError)
    assert str(refused) == (
        "filippo.io/edwards25519@v1.2.0 ships no licence file, and this repository"
        " tracks none for it at THIRD-PARTY-LICENSES/filippo.io/edwards25519@v1.2.0/"
    )
    assert refused.detail == ("tracked at another version: v1.1.0",)
