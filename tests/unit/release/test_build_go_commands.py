"""Run belt/release/build_go_commands.py, the go-binary build, on a stub go.

#1384 moved the step "Build every command" out of build-go-binary.yml
into the helper, refusals unchanged.

WHAT RUNS. The helper's `main`, called in this process (#1698) from a
module directory, with a stub `go` first on PATH. The stub answers
`list` with the row's main packages, one per line, and `build -o OUT
PKG` by writing OUT. For the licence texts beside the binaries (#3447)
it answers `list -deps` with one module, and `env GOROOT` with a
toolchain's root, both in the row's own directory; what they hold is
test_notices_go.py's.
"""

import itertools
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import findings, launcher
from belt.release import build_go_commands, notices, notices_go
from tests.unit.release import texts

if TYPE_CHECKING:
    from tests.support import shared as support
    from tests.support import standins

TARGET = "linux-arm64"
TEMPLATE = '{{if eq .Name "main"}}{{.ImportPath}}{{end}}'

GO_STUB = """#!/usr/bin/env bash
# Stub `go`: `list` prints STUB_MAINS, or fails where STUB_LIST_FAILS
# is set; `build -o OUT PKG` writes OUT, or fails when PKG is STUB_BROKEN.
set -euo pipefail
printf '%s\\n' "$*" >> "${STUB_LOG}"
case $1 in
  list)
    printf '%s\\n' "${GOOS}-${GOARCH} cgo=${CGO_ENABLED}" >> "${STUB_LOG}.targets"
    [[ -z ${STUB_LIST_FAILS-} ]] || { echo "go: no go.mod" >&2; exit 1; }
    if [[ $2 == -deps ]]; then
      printf 'false\\texample.com/dep\\tv1.0.0\\t%s\\n' "${STUB_MODULE}"
      exit 0
    fi
    printf '%s' "${STUB_MAINS}"
    ;;
  build)
    if [[ $4 == "${STUB_BROKEN}" ]]; then echo "$4: undefined: x" >&2; exit 1; fi
    echo "binary of $4" > "$3"
    ;;
  env) echo "${STUB_MODULE}" ;;
  *) echo "go stub: refusing $*" >&2; exit 2 ;;
esac
"""


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the helper by its command, as a run outside mise does (#1934).

    An in-process call reads argv, whatever task runs this suite; an
    empty ORG_FINDINGS records nothing (unset on a runner records to the
    job's file, #1976).
    """
    monkeypatch.setattr(sys, "argv", ["build-go-commands"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise")


@dataclass
class Run:
    """What the helper did."""

    returncode: int
    stdout: str
    stderr: str
    go: list[str]
    # Its binaries, the directories beside them left out.
    staged: list[str]


@dataclass
class Building:
    """One module laid out: where the stub logs and the helper stages."""

    go_log: Path
    staged: Path

    def ran(self, status: int, said: tuple[str, str]) -> Run:
        """Read what the helper's run did.

        Returns:
            Its status, output, the go log and what staged/ holds.

        """
        out, err = said
        log, staged = self.go_log, self.staged
        return Run(
            status,
            out,
            err,
            log.read_text().splitlines() if log.exists() else [],
            sorted(p.name for p in staged.iterdir() if p.is_file())
            if staged.is_dir()
            else [],
        )


class Build(Protocol):
    """What the `build` fixture hands a row."""

    def __call__(self, mains: str, broken: str = ...) -> Building:
        """Run build."""
        ...


@pytest.fixture
def build(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    env: support.Env,
    store: standins.Store,
    track: support.Track,
) -> Build:
    """Lay out a module whose `go list` prints a row's mains.

    Returns:
        A function that lays out one module and returns it.

    """
    made = itertools.count()

    def lay_out(mains: str, broken: str = "") -> Building:
        tmp = tmp_path / f"build{next(made)}"
        stubs, work = tmp / "bin", tmp / "work"
        (work / "LICENSES").mkdir(parents=True)
        (work / "LICENSES" / "MIT.txt").write_text("mit\n")
        track(work)
        # One directory is both the module's source and the toolchain.
        module = tmp / "module"
        module.mkdir()
        for name in ("LICENSE", "PATENTS"):
            (module / name).write_text(f"{name}\n")
        store.toolchain(stubs / "go", GO_STUB)
        log = tmp / "go.log"
        environ = env(
            PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}",
            STUB_LOG=str(log),
            STUB_MAINS=mains,
            STUB_BROKEN=broken,
            STUB_MODULE=str(module),
        )
        for name, value in environ.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(work)
        return Building(log, work / "staged")

    return lay_out


# Every main package becomes one staged binary.
def test_two_commands_build_two_binaries(
    capfd: pytest.CaptureFixture[str], build: Build
) -> None:
    """Each named by its import path's last element."""
    commands = "example.com/m/cmd/stele example.com/m/cmd/probe"
    building = build(commands.replace(" ", "\n") + "\n")
    status = build_go_commands.main([TARGET])
    run = building.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.staged == ["probe", "stele"]
    assert run.go == [
        f"list -f {TEMPLATE} ./...",
        "build -o staged/stele example.com/m/cmd/stele",
        "build -o staged/probe example.com/m/cmd/probe",
        f"list -deps -f {notices_go.MODULE} {commands}",
        "env GOROOT",
    ]
    assert not run.stdout


def test_a_staged_go_archive_holds_both_licence_directories(build: Build) -> None:
    """Beside the binary, and a second build of the same tree stages the same."""
    stages: list[dict[str, tuple[bytes, int]]] = []
    for _ in range(2):
        building = build("example.com/m/cmd/stele\n")
        assert build_go_commands.main([TARGET]) == 0
        stages.append(texts.held(building.staged))
    theirs = "THIRD-PARTY-LICENSES"
    expected = {
        "LICENSES/MIT.txt": b"mit\n",
        f"{theirs}/example.com/dep@v1.0.0/LICENSE": b"LICENSE\n",
        f"{theirs}/example.com/dep@v1.0.0/PATENTS": b"PATENTS\n",
        f"{theirs}/_toolchain/LICENSE": b"LICENSE\n",
        f"{theirs}/_toolchain/PATENTS": b"PATENTS\n",
    } | {
        f"{theirs}/_texts/{name}.txt": (notices.TEXTS / f"{name}.txt").read_bytes()
        for name in notices.held()
    }
    first, second = stages
    assert second == first
    binary, _ = first.pop("stele")
    assert binary == b"binary of example.com/m/cmd/stele\n"
    assert first == {path: (text, 0o644) for path, text in expected.items()}


def test_the_texts_are_listed_for_the_leg_s_target(
    build: Build, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The target is the leg's to name: the command has no default.

    What the build is filled for is what `shipments` gives for its target.
    """
    kept: list[tuple[object, notices.Shipment, Path]] = []
    monkeypatch.setattr(notices, "fill", lambda *handed: kept.append(handed))
    building = build("example.com/m/cmd/stele\n")
    assert build_go_commands.main([TARGET]) == 0
    shipment = notices.Shipment(["example.com/m/cmd/stele"], TARGET)
    assert kept == [(notices_go.go, shipment, Path("staged"))]
    other = "darwin-amd64"
    assert build_go_commands.shipments([other, TARGET]) == [
        notices.Shipment(["example.com/m/cmd/stele"], other),
        shipment,
    ]
    asked = building.go_log.with_name("go.log.targets").read_text().splitlines()
    assert asked == [f"{each} cgo=0" for each in (TARGET, other, TARGET)]
    with pytest.raises(SystemExit):
        build_go_commands.main([])


def test_the_blank_lines_of_go_list_are_no_package(
    capfd: pytest.CaptureFixture[str], build: Build
) -> None:
    """Non-main packages print an empty line each."""
    building = build("\n\nexample.com/m\n\n")
    status = build_go_commands.main([TARGET])
    run = building.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.staged == ["m"]


# One row per refusal, each message asserted.
def test_a_module_with_no_main_package_is_refused(
    capfd: pytest.CaptureFixture[str], build: Build
) -> None:
    """A library is the wrong class."""
    building = build("\n\n")
    status = launcher.ended(lambda: build_go_commands.main([TARGET]))
    run = building.ran(status, capfd.readouterr())
    assert run.returncode == 1
    assert run.stderr == (
        "::error::build-go-commands: no main packages in this module —"
        " go-binary is the wrong class\n"
    )
    assert run.staged == []


def test_no_main_package_raises_its_refusal(build: Build) -> None:
    """The listing raises the refusal, annotated, status 1, naming no file."""
    build("\n\n")
    with pytest.raises(findings.RefusedError) as refused:
        build_go_commands.commands(TARGET)
    error = refused.value
    assert (str(error), error.subject, error.status, error.annotate) == (
        "no main packages in this module — go-binary is the wrong class",
        "",
        1,
        True,
    )


def test_two_commands_with_one_binary_name_are_refused(
    capfd: pytest.CaptureFixture[str], build: Build
) -> None:
    """The second would overwrite the first; it is never built."""
    building = build("example.com/m/cmd/tool\nexample.com/m/internal/tool\n")
    status = launcher.ended(lambda: build_go_commands.main([TARGET]))
    run = building.ran(status, capfd.readouterr())
    assert run.returncode == 1
    assert run.stderr == (
        "::error::build-go-commands: two main packages both build a binary named tool\n"
    )
    assert run.staged == ["tool"]
    assert "build -o staged/tool example.com/m/internal/tool" not in run.go


def test_one_binary_name_twice_raises_its_refusal(build: Build) -> None:
    """The second package's name is the refusal's, annotated, status 1."""
    build("")
    packages = ["example.com/m/cmd/tool", "example.com/m/internal/tool"]
    with pytest.raises(findings.RefusedError) as refused:
        build_go_commands.build(packages)
    error = refused.value
    assert (str(error), error.subject, error.status, error.annotate) == (
        "two main packages both build a binary named tool",
        "",
        1,
        True,
    )


def test_a_failing_build_fails_the_step_with_its_status(
    capfd: pytest.CaptureFixture[str], build: Build
) -> None:
    """The failing build's run.returncode and message; none after it is built.

    The script row: go's message is on the child's own stderr.
    """
    building = build(
        "example.com/m/cmd/a\nexample.com/m/cmd/b\n", broken="example.com/m/cmd/a"
    )
    status = build_go_commands.main([TARGET])
    run = building.ran(status, capfd.readouterr())
    assert run.returncode == 1
    assert run.stderr == "example.com/m/cmd/a: undefined: x\n"
    assert not run.stdout
    assert run.staged == []


def test_a_staged_directory_already_there_is_built_into(
    capfd: pytest.CaptureFixture[str], build: Build
) -> None:
    """An empty staged/ left by an earlier step takes the binaries."""
    building = build("example.com/m/cmd/stele\n")
    building.staged.mkdir()
    status = build_go_commands.main([TARGET])
    run = building.ran(status, capfd.readouterr())
    assert run.returncode == 0, run.stdout + run.stderr
    assert run.staged == ["stele"]


def test_a_failing_list_fails_the_step_with_its_status(
    capfd: pytest.CaptureFixture[str], build: Build, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No package graph is no refusal of the class: go's own failure."""
    building = build("example.com/m/cmd/stele\n")
    monkeypatch.setenv("STUB_LIST_FAILS", "1")
    status = build_go_commands.main([TARGET])
    run = building.ran(status, capfd.readouterr())
    assert run.returncode == 1
    assert run.stderr == "go: no go.mod\n"
    assert run.staged == []


def test_a_list_that_is_not_utf_8_is_refused(build: Build) -> None:
    """By name, and nothing is built."""
    building = build("example.com/m/\udcff\n")
    with pytest.raises(findings.RefusedError) as refused:
        build_go_commands.commands(TARGET)
    assert str(refused.value) == "not UTF-8: byte 14 cannot be decoded"
    assert [line.split()[0] for line in building.go_log.read_text().splitlines()] == [
        "list"
    ]
