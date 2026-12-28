"""belt/lazy_tools.py, and the command that calls it (#3611), in process.

A row stands in a tree that tracks its environments' files, on a PATH that
holds git and a stand-in `mise`. That mise logs how it was started; `install`
writes the tool PLANT_BUILDS names into its installs, with mise's shim for it,
and `which` answers as mise 2026.12.20 was recorded to: with the binary and 0,
or, for a lazy tool that has a shim and is not installed, NOT_ACTIVE's words
and 1.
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
installs="${here}/../installs"
echo "$*" >> "${here}/../log"
case "$1" in
  install)
    if [[ -n ${PLANT_BUILDS:-} ]]; then
      echo '#!/bin/bash' > "${installs}/${PLANT_BUILDS}"
      /bin/chmod +x "${installs}/${PLANT_BUILDS}"
      /bin/ln -sf mise "${here}/${PLANT_BUILDS}"
    fi
    ;;
  which)
    if [[ -x ${installs}/$2 ]]; then
      echo "${installs}/$2"
    else
      echo "${PLANT_NOT_ACTIVE//COMMAND/$2}" >&2
      exit 1
    fi
    ;;
esac
"""
NOT_ACTIVE = """\
mise ERROR COMMAND is a mise bin however it is not currently active. \
Use `mise use` to activate it in this directory.
mise ERROR Version: 2026.12.20 macos-arm64 (2026-12-27)
mise ERROR Run with --verbose or MISE_VERBOSE=1 for more information"""
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
ASKED = re.compile(r"lazy-tool (\S+)")
FUZZ = "install cargo:cargo-fuzz"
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
        """Read how mise was started.

        Returns:
            Its arguments, one line a start.

        """
        return self.log.read_text().splitlines()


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


@pytest.mark.parametrize("shim", [False, True], ids=["no shim", "a shim of nothing"])
def test_a_lazy_tool_is_installed_where_it_is_not_there(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, *, shim: bool
) -> None:
    """By its name, once; and its binary, not the shim, comes first on PATH."""
    monkeypatch.setenv("PLANT_BUILDS", "cargo-fuzz")
    if shim:
        (machine.bin / "cargo-fuzz").symlink_to("mise")
    found = Path(lazy_tools.tool("cargo-fuzz"))
    assert found.samefile(machine.installs / "cargo-fuzz")
    asked = ["which cargo-fuzz"]
    assert machine.started() == [*(asked if shim else []), FUZZ, *asked]
    assert os.environ["PATH"] == f"{found.parent}{os.pathsep}{machine.path}"


def test_a_shim_of_an_installed_tool_installs_nothing(machine: Machine) -> None:
    """The binary mise names is given, and comes first on PATH."""
    machine.store.plant(machine.installs / "cargo-fuzz", "")
    (machine.bin / "cargo-fuzz").symlink_to("mise")
    found = Path(lazy_tools.tool("cargo-fuzz"))
    assert found.samefile(machine.installs / "cargo-fuzz")
    assert machine.started() == ["which cargo-fuzz"]
    assert os.environ["PATH"] == f"{found.parent}{os.pathsep}{machine.path}"


def test_a_tool_the_install_does_not_bring_is_refused(machine: Machine) -> None:
    """Asked for once, then the refusal, with the install that brings it."""
    with pytest.raises(findings.RefusedError) as refused:
        lazy_tools.tool("cargo-fuzz")
    assert (str(refused.value), refused.value.detail) == (MISSING, (REMEDY,))
    assert machine.started() == [FUZZ]


def test_a_tree_without_the_environments_file_installs_nothing(
    machine: Machine, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No config pins the tool there: the refusal names the file (#3589)."""
    monkeypatch.setenv("PLANT_BUILDS", "cargo-fuzz")
    (machine.tree / "mise.fuzz.toml").rename(machine.tree / "mise.rust.toml")
    track(machine.tree)
    with pytest.raises(findings.RefusedError) as refused:
        lazy_tools.tool("cargo-fuzz")
    assert refused.value.detail == (REMEDY, support.lacks("fuzz"))
    assert machine.started() == []


def test_a_machine_without_mise_is_refused(machine: Machine) -> None:
    """Nothing can install it: the same refusal, and no traceback."""
    (machine.bin / "mise").unlink()
    with pytest.raises(findings.RefusedError) as refused:
        lazy_tools.tool("cargo-fuzz")
    assert (str(refused.value), refused.value.detail) == (MISSING, (REMEDY,))


def test_a_forced_install_builds_again(machine: Machine) -> None:
    """Over the build that is there, which a plain one keeps."""
    lazy_tools.install("cargo-fuzz", force=True)
    assert machine.started() == ["install --force cargo:cargo-fuzz"]


def test_the_command_says_where_the_tool_is(
    machine: Machine,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Built, and then there already: 0, and its path."""
    monkeypatch.setenv("PLANT_BUILDS", "gomu")
    for _ in range(2):
        assert lazy_tool.main(["gomu"]) == 0
        first = os.environ["PATH"].split(os.pathsep)[0]
        assert capfd.readouterr() == (f"lazy-tool: gomu: {first}/gomu\n", "")
    asked = "install go:github.com/sivchari/gomu/cmd/gomu"
    assert machine.started() == [asked, "which gomu"]


def test_the_command_installs_a_tool_that_has_a_shim_alone(
    machine: Machine,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """What the gate's tool caches rest on: a shim on an empty store is no tool."""
    monkeypatch.setenv("PLANT_BUILDS", "gomu")
    (machine.bin / "gomu").symlink_to("mise")
    assert lazy_tool.main(["gomu"]) == 0
    first = os.environ["PATH"].split(os.pathsep)[0]
    assert Path(first).samefile(machine.installs)
    assert capfd.readouterr() == (f"lazy-tool: gomu: {first}/gomu\n", "")
    asked = "install go:github.com/sivchari/gomu/cmd/gomu"
    assert machine.started() == ["which gomu", asked, "which gomu"]


def test_the_command_is_red_where_the_tool_cannot_be_had(
    machine: Machine, capfd: pytest.CaptureFixture[str]
) -> None:
    """1, and the refusal."""
    assert launcher.ended(lambda: lazy_tool.main(["cargo-fuzz"])) == 1
    out, err = capfd.readouterr()
    assert not out
    assert err.endswith(f"{MISSING}\n  {REMEDY}\n")
    assert machine.started() == [FUZZ]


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
    """The two that start no command of it before they save (#3611)."""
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
