"""Table tests for belt/go_toolchain.py, the one build-info reader (#2332).

WHAT RUNS. `toolchain` and `build_info`, called in this process, with a
stub `go` in a planted GOROOT first on PATH and the tool, an empty
file, in a directory whose name holds a space: the path the text
report's second word split (`/…/sp ace/probe: go1.27.4`). The stub
answers `env GOROOT`, `env GOVERSION` and `version -m -json`, printing
what the row plants; STUB_STATUS makes `version` exit with it instead,
after printing a text report whose words a positional reader would
take for a version. `decode` is given the report of a real cgo build,
as a runner recorded it (tests/testdata/SOURCE.md).

The callers' own rows (tests/unit/test_mutants_go.py,
tests/unit/test_coverage_go_branches.py,
tests/unit/release/test_check_go_stamps.py) run their legs through it; these
rows hold its own branches.
"""

import os
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import pytest

from belt import findings, go_toolchain, lazy_tools, tracked
from belt.go_toolchain import BuildInfo, GoRefusedError
from tests.support import shared as support
from tests.support import standins

if TYPE_CHECKING:
    from collections.abc import Callable


PIN = "go:example.com/probe"
REBUILD = "rebuild it with the repository's go:"
INSTALL = f"  MISE_ENV=go mise install {PIN}"
REBUILT = f"  MISE_ENV=go mise install --force {PIN}"
# go's own status for a file it cannot read, as a row plants it.
GO_FAILED = 3
CGO_REPORT = Path(__file__).parents[1] / "testdata" / "go-1.27.5-gobco-1.3.4-cgo.json"

GO_STUB = """#!/usr/bin/env bash
case "$1 $2 $3" in
  "env GOROOT ") printf '%s\\n' "${STUB_GOROOT}"; exit "${STUB_ROOT_STATUS:-0}" ;;
  "env GOVERSION ") printf '%s\\n' "${STUB_RUNNING-go1.27.4}" ;;
  "version -m -json")
    if [[ -n ${STUB_STATUS:-} ]]; then
      printf '%s: go1.99.9 sentinel\\n' "$4"
      exit "${STUB_STATUS}"
    fi
    if [[ -n ${STUB_REBUILT:-} && -s ${STUB_LOG} ]]; then
      printf '%s' "${STUB_REBUILT}"
    else
      printf '%s' "${STUB_REPORT}"
    fi
    ;;
  *) exit 99 ;;
esac
"""


# The mise beside that go, and the one a shim links to: an install is logged.
MISE = """#!/usr/bin/env bash
case "$1 $2" in
  "which go") command -v go ;;
  "which probe") printf '%s' "${STUB_WHICH}"; exit "${STUB_WHICH_STATUS}" ;;
  "install "*) echo "$*" >> "${STUB_LOG}" ;;
  *) exit 97 ;;
esac
"""


def asked(tmp_path: Path) -> list[str]:
    """Read the installs the row's mise was asked for.

    Returns:
        Its arguments, one line an install.

    """
    return (tmp_path / "installs.log").read_text().splitlines()


class Plant(Protocol):
    """What the `plant` fixture hands a row."""

    def __call__(self, report: str, *, status: int = ..., running: str = ...) -> str:
        """Plant go's answers; return the tool's path."""
        ...


@pytest.fixture
def plant(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    store: standins.Store,
    track: support.Track,
) -> Plant:
    """Lay out a GOROOT holding the stub go, and the tool beside it.

    The row stands in a tree that tracks its mise.go.toml.

    Returns:
        A function that plants go's answers and returns the tool's path.

    """
    goroot, tools = tmp_path / "goroot", tmp_path / "sp ace"
    store.plant(goroot / "bin" / "mise", MISE)
    store.toolchain(goroot / "bin" / "go", GO_STUB)
    store.plant(tools / "probe", "")
    path = os.pathsep.join([str(goroot / "bin"), str(tools), os.environ["PATH"]])
    monkeypatch.setenv("PATH", path)
    monkeypatch.setenv("STUB_GOROOT", str(goroot))
    monkeypatch.setenv("STUB_LOG", str(tmp_path / "installs.log"))
    (tmp_path / "installs.log").touch()
    for name in ("probe", "absent-2332"):
        held = lazy_tools.LazyTool(PIN, ("go",), ("version",))
        monkeypatch.setitem(lazy_tools.TOOLS, name, held)
    (tmp_path / "mise.go.toml").touch()
    track(tmp_path)
    monkeypatch.chdir(tmp_path)

    def planted(report: str, *, status: int = 0, running: str = "go1.27.4") -> str:
        monkeypatch.setenv("STUB_REPORT", report)
        monkeypatch.setenv("STUB_STATUS", str(status) if status else "")
        monkeypatch.setenv("STUB_RUNNING", running)
        return str(tools / "probe")

    return planted


# The Done-when rows: an older build, a failing go, a path with a space.
def test_a_build_older_than_the_running_go_is_refused_naming_it(
    plant: Plant, tmp_path: Path
) -> None:
    """The v0.3.0 gomu's Go under Go 1.27, built again once: the version named."""
    tool = plant('{"GoVersion": "go1.24.13"}')
    with pytest.raises(GoRefusedError) as caught:
        go_toolchain.toolchain("probe")
    assert str(caught.value) == (
        f"{tool} was built with go1.24.13, older than the go1.27.4 it runs under —"
    )
    assert caught.value.detail == (REBUILD, REBUILT)
    assert asked(tmp_path) == [f"install --force {PIN}"]
    assert (caught.value.subject, caught.value.status) == ("", 1)
    assert isinstance(caught.value, findings.RefusedError)


def test_a_build_older_than_the_running_go_is_built_again(
    plant: Plant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the forced install leaves is read again, and runs (#3611)."""
    tool = plant('{"GoVersion": "go1.24.13"}')
    monkeypatch.setenv("STUB_REBUILT", '{"GoVersion": "go1.27.4"}')
    assert go_toolchain.toolchain("probe").binary == tool
    assert asked(tmp_path) == [f"install --force {PIN}"]


def test_a_failing_go_is_refused_with_no_word_of_its_output(
    plant: Plant,
) -> None:
    """Not a Go executable: the one message, nothing of go's report."""
    tool = plant("", status=1)
    with pytest.raises(GoRefusedError) as caught:
        go_toolchain.toolchain("probe")
    said = caught.value
    assert str(said) == f"{tool} carries no Go build information —"
    assert said.detail == (REBUILD, REBUILT)
    assert "go1.99.9" not in str(said)
    assert "sentinel" not in str(said)


def test_a_tool_at_a_path_with_a_space_reads_its_version(plant: Plant) -> None:
    """`/…/sp ace/probe` is read whole; its second word is no version."""
    tool = plant('{"GoVersion": "go1.27.4"}')
    assert " " in tool
    found = go_toolchain.toolchain("probe")
    assert (found.go.endswith("/goroot/bin/go"), found.binary) == (True, tool)
    assert found.env["PATH"].startswith(found.go.removesuffix("/go"))


# Every other way a report carries no readable build Go: one message.
@pytest.mark.parametrize(
    "report",
    [
        pytest.param("probe: go1.27.4\n", id="the text report"),
        pytest.param('["go1.27.4"]', id="not an object"),
        pytest.param("{}", id="no GoVersion"),
        pytest.param('{"GoVersion": 1.27}', id="a number"),
        pytest.param('{"GoVersion": "devel +abc123"}', id="no release"),
        pytest.param('{"GoVersion": "ace/probe:"}', id="a path's word"),
        pytest.param('{"GoVersion": "go1.27.4 X:nocoverage"}', id="not whole"),
    ],
)
def test_no_readable_build_go_is_refused_by_one_message(
    plant: Plant, report: str
) -> None:
    """The report's words are never printed as a version."""
    tool = plant(report)
    with pytest.raises(GoRefusedError) as caught:
        go_toolchain.toolchain("probe")
    assert str(caught.value) == f"{tool} carries no Go build information —"
    assert caught.value.detail == (REBUILD, REBUILT)


@pytest.mark.parametrize("version", ["go1.27.4", "go1.28", "go1.28.0"])
def test_a_build_as_new_or_newer_runs(plant: Plant, version: str) -> None:
    """Equal, or later (a missing patch is .0), reads this toolchain."""
    tool = plant(f'{{\n\t"GoVersion": "{version}"\n}}\n')
    assert go_toolchain.toolchain("probe").binary == tool


# The guards before the build Go is read.
def test_a_go_nothing_names_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """belt/pinned.py's refusal, before the tool is looked for."""
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(findings.RefusedError) as caught:
        go_toolchain.toolchain("probe")
    assert str(caught.value) == standins.unasked("go")


def test_a_go_that_prints_no_text_is_refused(
    plant: Plant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Named with the command, never a UnicodeDecodeError (#3666)."""
    plant('{"GoVersion": "go1.27.4"}')
    monkeypatch.setenv("STUB_RUNNING", os.fsdecode(b"go1.27.4\xff"))
    with pytest.raises(GoRefusedError) as caught:
        go_toolchain.toolchain("probe")
    assert (str(caught.value), caught.value.detail) == (
        "go env GOVERSION did not print text",
        ("not UTF-8: byte 8 cannot be decoded",),
    )


@pytest.mark.parametrize(
    ("name", "value", "said"),
    [
        ("STUB_GOROOT", "", "go env GOROOT printed nothing"),
        ("STUB_ROOT_STATUS", "2", "go env GOROOT exited 2"),
        ("STUB_RUNNING", "", "go env GOVERSION printed nothing"),
    ],
)
def test_a_go_that_does_not_say_what_it_is_is_refused(
    plant: Plant, monkeypatch: pytest.MonkeyPatch, name: str, value: str, said: str
) -> None:
    """No root is `/bin/go`, the machine's own, which a runner has (#3666)."""
    plant('{"GoVersion": "go1.27.4"}')
    monkeypatch.setenv(name, value)
    with pytest.raises(GoRefusedError) as caught:
        go_toolchain.toolchain("probe")
    assert str(caught.value) == said


def test_a_missing_tool_is_refused_with_its_install(plant: Plant) -> None:
    """The belt pins it lazy: the install that brings it."""
    plant('{"GoVersion": "go1.27.4"}')
    with pytest.raises(GoRefusedError) as caught:
        go_toolchain.toolchain("absent-2332")
    assert str(caught.value) == (
        "absent-2332 missing — the belt pins it lazy; install it by name:"
    )
    assert caught.value.detail == (INSTALL,)


@pytest.mark.parametrize(
    ("name", "install"), [("absent-2332", INSTALL), ("probe", REBUILT)]
)
def test_an_install_names_the_file_the_tree_lacks(
    name: str, install: str, plant: Plant, tmp_path: Path
) -> None:
    """Missing, or built by an older go: neither is mended without it (#3589)."""
    plant('{"GoVersion": "go1.24.13"}')
    tracked.answer("untrack", ["rm", "-q", "--cached", "mise.go.toml"], tmp_path)
    with pytest.raises(GoRefusedError) as caught:
        go_toolchain.toolchain(name)
    assert caught.value.detail[-2:] == (install, support.lacks("go"))
    assert asked(tmp_path) == []


# build_info: the decoded object, none, or go's failure refused.
def test_build_info_reads_settings_by_key_and_the_main_module(
    plant: Plant,
) -> None:
    """A setting's first value by its key; another's value is not it."""
    tool = plant(
        '{"GoVersion": "go1.26.6", "Path": "example.com/m/cmd/tool",'
        ' "Main": {"Path": "example.com/m", "Version": "v1.0.0"},'
        ' "Settings": ['
        '{"Key": "-ldflags", "Value": "-X=main.v=vcs.revision=abc"},'
        ' {"Key": "vcs.revision", "Value": "def"},'
        ' {"Key": "vcs.revision", "Value": "ghi"}]}'
    )
    assert go_toolchain.build_info("go", tool) == BuildInfo(
        "go1.26.6",
        "example.com/m",
        {"-ldflags": "-X=main.v=vcs.revision=abc", "vcs.revision": "def"},
    )


def test_a_setting_go_left_empty_is_read() -> None:
    """Go leaves out the `Value` of an empty setting: a cgo build has four (#3625)."""
    info = go_toolchain.decode(CGO_REPORT.read_bytes())
    assert info is not None
    assert (info.go_version, info.main) == ("go1.27.5", "github.com/rillig/gobco")
    assert {k: v for k, v in info.settings.items() if k.startswith("CGO_")} == {
        "CGO_ENABLED": "1",
        "CGO_CFLAGS": "",
        "CGO_CPPFLAGS": "",
        "CGO_CXXFLAGS": "",
        "CGO_LDFLAGS": "",
    }


def test_build_info_with_no_main_module_reads_it_empty(plant: Plant) -> None:
    """Go prints `"Main": {}` for a binary built outside a module."""
    tool = plant('{"GoVersion": "go1.27.4", "Main": {}, "Settings": []}')
    assert go_toolchain.build_info("go", tool) == BuildInfo("go1.27.4", "", {})


@pytest.mark.parametrize(
    "report",
    [
        pytest.param("probe: go1.27.4\n", id="undecodable"),
        pytest.param('{"GoVersion": "go1.27.4", "Main": []}', id="bad Main"),
        pytest.param(
            '{"GoVersion": "go1.27.4", "Settings": [{"Key": "k", "Value": 1}]}',
            id="a value that is no string",
        ),
        pytest.param('{"GoVersion": "go1.27.4", "Main": {"Path": 1}}', id="bad Path"),
        pytest.param('{"GoVersion": "go1.27.4", "Settings": {}}', id="bad Settings"),
        pytest.param(
            '{"GoVersion": "go1.27.4", "Settings": ["k"]}', id="a bad setting"
        ),
        pytest.param(
            '{"GoVersion": "go1.27.4", "Settings": [{"Key": 1, "Value": "v"}]}',
            id="a key that is no string",
        ),
        pytest.param(
            '{"GoVersion": "go1.27.4", "Settings": [{"Value": "v"}]}',
            id="a setting with no key",
        ),
    ],
)
def test_build_info_reads_none_from_what_does_not_decode(
    plant: Plant, report: str
) -> None:
    """Go exits 0 with what is not its object: no build information."""
    assert go_toolchain.build_info("go", plant(report)) is None


def test_build_info_refuses_gos_failure_in_its_words(plant: Plant) -> None:
    """Go's own status, refused as its argv exited (#2690)."""
    tool = plant("", status=GO_FAILED)
    with pytest.raises(findings.RefusedError) as caught:
        go_toolchain.build_info("go", tool)
    assert (str(caught.value), caught.value.status) == (
        f"go version -m -json {tool} exited {GO_FAILED}",
        GO_FAILED,
    )


# The comparison: an older or unreadable build Go cannot be trusted.
@pytest.mark.parametrize(
    ("have", "need"),
    [
        pytest.param("go1.24.13", "go1.27.4", id="an older minor"),
        pytest.param("go1.27.3", "go1.27.4", id="a patch behind"),
        pytest.param("", "go1.27.4", id="none"),
        pytest.param("devel +abc123", "go1.27.4", id="no release"),
    ],
)
def test_an_older_or_unreadable_build_is_older(have: str, need: str) -> None:
    """An earlier release, or none readable, cannot read this toolchain."""
    assert go_toolchain.older(have, need)


@pytest.mark.parametrize(
    ("have", "need"),
    [
        pytest.param("go1.27.4", "go1.27.4", id="equal"),
        pytest.param("go1.27", "go1.27.0", id="a missing patch is 0"),
        pytest.param("go1.28.0", "go1.27.4", id="newer"),
        pytest.param("go1.27rc1", "go1.27.0", id="a release candidate's prefix"),
        pytest.param("go1.27.4", "devel", id="an unreadable running go"),
    ],
)
def test_an_equal_or_newer_build_is_not_older(have: str, need: str) -> None:
    """A build Go equal to or later than the running one reads it."""
    assert not go_toolchain.older(have, need)


@pytest.mark.parametrize(
    ("spelled", "read"),
    [
        pytest.param("go1.27.4", (1, 27, 4), id="whole"),
        pytest.param("go1.28", (1, 28, 0), id="no patch"),
        pytest.param("go2.0.1", (2, 0, 1), id="a major"),
        pytest.param("go1.27rc1", (1, 27, 0), id="a release candidate"),
        pytest.param("devel +abc123", None, id="no release"),
        pytest.param("go1.\u0662\u0667", None, id="digits that are not ASCII"),
        pytest.param("go1." + "9" * 4301, None, id="more than int() takes"),
        pytest.param("go1.27.12345678901", None, id="a patch too long to be one"),
        pytest.param("go1.27.", (1, 27, 0), id="a dot and no patch"),
    ],
)
def test_a_release_is_read_by_its_numbers(
    spelled: str, read: tuple[int, int, int] | None
) -> None:
    """Major, minor and patch as numbers; a missing patch is 0."""
    assert go_toolchain.release(spelled) == read


# A shim first on PATH: the toolchain's own go, and the tool's binary.
SHIM_GO = """#!/usr/bin/env bash
case "$1 $2" in
  "env GOROOT") printf '%s\\n' "${STUB_GOROOT}" ;;
  *) exit 98 ;;
esac
"""


@pytest.fixture
def shims(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, store: standins.Store
) -> Callable[[], Path]:
    """Give a row a shim directory: a go that answers only GOROOT.

    Returns:
        A function that puts the directory first on PATH and returns it.

    """

    def first() -> Path:
        directory = tmp_path / "shims"
        store.toolchain(directory / "go", SHIM_GO)
        path = os.pathsep.join([str(directory), os.environ["PATH"]])
        monkeypatch.setenv("PATH", path)
        return directory

    return first


@pytest.fixture
def mise(
    shims: Callable[[], Path], monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Callable[[str, int], None]:
    """Give a row a probe that is mise's shim, a link to mise, first on PATH.

    Returns:
        A function that plants what `mise which probe` prints and its status.

    """

    def which(named: str, status: int) -> None:
        shim = shims()
        store.plant(shim / "mise", MISE)
        (shim / "probe").symlink_to("mise")
        monkeypatch.setenv("STUB_WHICH", named)
        monkeypatch.setenv("STUB_WHICH_STATUS", str(status))

    return which


def test_the_build_go_is_the_toolchains_not_the_first_on_path(
    plant: Plant, shims: Callable[[], Path]
) -> None:
    """A go first on PATH only finds GOROOT; the build is read by GOROOT's go."""
    tool = plant('{"GoVersion": "go1.27.4"}')
    shims()
    assert go_toolchain.toolchain("probe").binary == tool


def test_a_tool_that_is_mises_shim_runs_as_the_binary_mise_names(
    plant: Plant, mise: Callable[[str, int], None]
) -> None:
    """The shim is a link to mise: `mise which` names the binary that runs."""
    tool = plant('{"GoVersion": "go1.27.4"}')
    mise(f"{tool}\n", 0)
    assert go_toolchain.toolchain("probe").binary == tool


@pytest.mark.parametrize(
    ("named", "status"),
    [
        pytest.param("", 0, id="names nothing"),
        pytest.param("/elsewhere/probe\n", 1, id="fails"),
    ],
)
def test_a_shim_mise_names_no_binary_for_is_no_tool(
    plant: Plant,
    mise: Callable[[str, int], None],
    tmp_path: Path,
    named: str,
    status: int,
) -> None:
    """No binary behind the shim, nor after its start: refused, none installed."""
    plant('{"GoVersion": "go1.27.4"}')
    mise(named, status)
    with pytest.raises(GoRefusedError) as caught:
        go_toolchain.toolchain("probe")
    assert str(caught.value) == (
        "probe missing — the belt pins it lazy; install it by name:"
    )
    assert caught.value.detail == (INSTALL,)
    assert asked(tmp_path) == []


def test_a_tool_linked_to_any_other_file_runs_as_found(
    plant: Plant, shims: Callable[[], Path]
) -> None:
    """Only a link to mise is a shim: another link is the tool, as found."""
    tool = plant('{"GoVersion": "go1.27.4"}')
    shim = shims()
    (shim / "probe").symlink_to(tool)
    found = go_toolchain.toolchain("probe")
    assert found.binary == str(shim / "probe")
