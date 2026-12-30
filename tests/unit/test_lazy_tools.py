"""belt/lazy_tools.py, and the command that calls it (#3611), in process.

A row stands in a tree that tracks its environments' files, on a PATH that
holds git and a stand-in `mise`, which logs each start of it. A link to it by
a tool's name is that tool's shim: started, it prints a version, and writes
the tool into its installs where PLANT_BUILDS names it. `which` answers as
mise 2026.12.20 was recorded to: with the binary and 0, or, for a lazy tool
that has a shim and is not installed, NOT_ACTIVE's words and 1.
"""

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import (
    decoded,
    findings,
    launcher,
    lazy_tool,
    lazy_tools,
    mise_config,
    workflow_yaml,
)
from belt.tree import ROOT
from tests.support import shared as support

if TYPE_CHECKING:
    from tests.support import standins

MISE = """#!/bin/bash
here="${0%/*}"
name="${0##*/}"
installs="${here}/../installs"
echo "${name} $*" >> "${here}/../log"
if [[ ${name} != mise ]]; then
  echo "${name} 1.0.0"
  if [[ ${PLANT_BUILDS:-} == "${name}" ]]; then
    echo '#!/bin/bash' > "${installs}/${name}"
    /bin/chmod +x "${installs}/${name}"
  fi
elif [[ $1 == which ]]; then
  if [[ -x ${installs}/$2 ]]; then
    echo "${installs}/$2"
  else
    echo "${PLANT_NOT_ACTIVE//COMMAND/$2}" >&2
    exit 1
  fi
fi
"""
NOT_ACTIVE = """\
mise ERROR COMMAND is a mise bin however it is not currently active. \
Use `mise use` to activate it in this directory.
mise ERROR Version: 2026.12.20 macos-arm64 (2026-12-27)
mise ERROR Run with --verbose or MISE_VERBOSE=1 for more information"""
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
ASKED = re.compile(r"lazy-tool (\S+)")
# How a tool that has a shim alone is had.
FUZZ = ["mise which cargo-fuzz", "cargo-fuzz --version", "mise which cargo-fuzz"]
GOMU = ["mise which gomu", "gomu version", "mise which gomu"]
MISSING = "cargo-fuzz missing — the belt pins it lazy; install it by name:"
REMEDY = "  MISE_ENV=rust,fuzz mise install cargo:cargo-fuzz"


class Machine:
    """The row's tree, the directory its tools are in, and mise's log."""

    def __init__(self, tmp: Path, store: standins.Store) -> None:
        """Plant the tree, and the PATH's one directory."""
        self.tree = tmp / "tree"
        self.bin = tmp / "bin"
        self.path = support.git_only(self.bin)
        self.installs = tmp / "installs"
        self.installs.mkdir()
        self.log = tmp / "log"
        self.log.touch()
        self.store = store
        self.tree.mkdir()
        for name in ("fuzz", "go"):
            (self.tree / f"mise.{name}.toml").touch()

    def started(self) -> list[str]:
        """Read how mise was started, by its own name or as a tool's shim.

        Returns:
            The name and the arguments, one line a start.

        """
        return self.log.read_text().splitlines()

    def shim(self, name: str) -> None:
        """Have mise's shim there for a tool, whatever is behind it."""
        (self.bin / name).symlink_to("mise")


@pytest.fixture
def machine(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    store: standins.Store,
    track: support.Track,
) -> Machine:
    """Give a row its machine, and stand it in the tree.

    Returns:
        The row's Machine.

    """
    made = Machine(tmp_path, store)
    store.plant(made.bin / "mise", MISE)
    track(made.tree)
    monkeypatch.chdir(made.tree)
    monkeypatch.setenv("PATH", made.path)
    monkeypatch.setenv("PLANT_NOT_ACTIVE", NOT_ACTIVE)
    return made


def test_a_tool_that_is_there_is_given_and_mise_not_started(machine: Machine) -> None:
    """A command on PATH that is no shim is the tool, and PATH stays as it is."""
    machine.store.plant(machine.bin / "cargo-fuzz", "")
    assert lazy_tools.tool("cargo-fuzz") == str(machine.bin / "cargo-fuzz")
    assert machine.started() == []
    assert os.environ["PATH"] == machine.path


def test_a_link_to_any_other_file_is_the_tool(machine: Machine) -> None:
    """Only a link to mise is a shim."""
    machine.store.plant(machine.installs / "real", "")
    (machine.bin / "cargo-fuzz").symlink_to(machine.installs / "real")
    assert lazy_tools.tool("cargo-fuzz") == str(machine.bin / "cargo-fuzz")
    assert machine.started() == []


def test_a_lazy_tool_is_installed_by_its_shims_first_start(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Started once; and its binary, not the shim, comes first on PATH."""
    monkeypatch.setenv("PLANT_BUILDS", "cargo-fuzz")
    machine.shim("cargo-fuzz")
    found = Path(lazy_tools.tool("cargo-fuzz"))
    assert found.samefile(machine.installs / "cargo-fuzz")
    assert machine.started() == FUZZ
    assert os.environ["PATH"] == f"{found.parent}{os.pathsep}{machine.path}"


def test_a_shim_of_an_installed_tool_installs_nothing(machine: Machine) -> None:
    """The binary mise names is given, and comes first on PATH."""
    machine.store.plant(machine.installs / "cargo-fuzz", "")
    machine.shim("cargo-fuzz")
    found = Path(lazy_tools.tool("cargo-fuzz"))
    assert found.samefile(machine.installs / "cargo-fuzz")
    assert machine.started() == ["mise which cargo-fuzz"]
    assert os.environ["PATH"] == f"{found.parent}{os.pathsep}{machine.path}"


@pytest.mark.parametrize("shim", [False, True], ids=["no shim", "a shim of nothing"])
def test_a_tool_that_cannot_be_had_is_refused(machine: Machine, *, shim: bool) -> None:
    """Started once where there is a shim, and the refusal says what brings it."""
    if shim:
        machine.shim("cargo-fuzz")
    with pytest.raises(findings.RefusedError) as refused:
        lazy_tools.tool("cargo-fuzz")
    assert (str(refused.value), refused.value.detail) == (MISSING, (REMEDY,))
    assert machine.started() == (FUZZ if shim else [])


def test_a_tree_without_the_environments_file_is_told_so(
    machine: Machine, track: support.Track
) -> None:
    """No config pins the tool there: the refusal names the file (#3589)."""
    (machine.tree / "mise.fuzz.toml").rename(machine.tree / "mise.rust.toml")
    track(machine.tree)
    with pytest.raises(findings.RefusedError) as refused:
        lazy_tools.tool("cargo-fuzz")
    assert refused.value.detail == (REMEDY, support.lacks("fuzz"))


def test_a_rebuild_is_over_the_build_that_is_there(machine: Machine) -> None:
    """Forced: mise keeps the one it has otherwise."""
    lazy_tools.rebuild("cargo-fuzz")
    assert machine.started() == ["mise install --force cargo:cargo-fuzz"]


def test_a_rebuild_without_the_environments_file_starts_nothing(
    machine: Machine, track: support.Track
) -> None:
    """No config pins what it would build (#3589)."""
    (machine.tree / "mise.fuzz.toml").unlink()
    track(machine.tree)
    lazy_tools.rebuild("cargo-fuzz")
    assert machine.started() == []


def test_the_command_says_where_the_tool_is(
    machine: Machine,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Built from the shim alone, and then there already: 0, and its path.

    What the gate's tool caches rest on: a shim on an empty store is no tool.
    The version its start prints is not the command's answer.
    """
    monkeypatch.setenv("PLANT_BUILDS", "gomu")
    machine.shim("gomu")
    for _ in range(2):
        assert lazy_tool.main(["gomu"]) == 0
        first = os.environ["PATH"].split(os.pathsep)[0]
        assert Path(first).samefile(machine.installs)
        assert capfd.readouterr() == (f"lazy-tool: gomu: {first}/gomu\n", "")
    assert machine.started() == GOMU


@pytest.mark.usefixtures("machine")
def test_the_command_is_red_where_the_tool_cannot_be_had(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """1, and the refusal."""
    assert launcher.ended(lambda: lazy_tool.main(["cargo-fuzz"])) == 1
    out, err = capfd.readouterr()
    assert not out
    assert err.endswith(f"{MISSING}\n  {REMEDY}\n")


def test_a_name_that_is_no_lazy_tool_is_a_usage_error(
    machine: Machine, capfd: pytest.CaptureFixture[str]
) -> None:
    """2, and nothing asked of mise: no install would bring it."""
    with pytest.raises(SystemExit) as ended:
        lazy_tool.main(["cargo-deny"])
    assert ended.value.code == support.USAGE
    err = capfd.readouterr().err
    assert "invalid choice: 'cargo-deny'" in err
    assert "install it by name" not in err
    assert machine.started() == []


def test_every_lazy_pin_of_the_belts_is_known_by_its_command() -> None:
    """And by its environment: what mise is asked for is what the belt pins."""
    pinned = {
        command: (pin, file.stem)
        for file in (ROOT / "mise" / "include").glob("*.toml")
        for pin, value in mise_config.read(file).tools.items()
        if decoded.is_object(value) and value.get("lazy")
        for command in decoded.as_array(value["lazy_bins"], "lazy_bins")
    }
    known = {
        name: (tool.pin, tool.environments[-1])
        for name, tool in lazy_tools.TOOLS.items()
    }
    assert known == pinned


def test_each_job_that_builds_a_tool_for_its_cache_names_one() -> None:
    """The two that start it for nothing else before they save (#3611)."""
    asked = {
        name: found[1]
        for name, job in workflow_yaml.jobs(workflow_yaml.document(WORKFLOW)).items()
        for step in (workflow_yaml.steps(job) if "steps" in job else [])
        if (found := ASKED.search(str(step.get("run"))))
    }
    assert asked == {
        "go-mutants-build": "gomu",
        "rust-mutants-build": "cargo-mutants",
    }
    assert lazy_tools.TOOLS.keys() >= set(asked.values())
