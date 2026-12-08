"""Rows for go-test-exec, the program `go` runs binaries through (#1651).

Under a measured run `go test` starts every test binary as
`go-test-exec <pkg>.test -test.<flag>… [the test's own arguments]`.
For a `*.test` binary the program inserts
`-test.gocoverdir=$ORG_COVERAGE_RUN/go` after go's leading `-test.*`
arguments and runs it; any other binary (`go run` also goes through
`-exec`) runs unchanged. Each row calls `main` in this process with
`os.execvp` replaced by a recorder, so a row reads exactly what the
program handed on, or with a real binary that exec refuses. That the
launched process becomes the binary is read from the launcher run in a
child.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING, NoReturn

import pytest

from belt import go_test_exec
from tests import support

if TYPE_CHECKING:
    from pathlib import Path

# The leading arguments go 1.27.4 hands a test binary (measured).
LEAD = [
    "-test.paniconexit0",
    "-test.gocoverdir=/go-build/b001/gocoverdir",
    "-test.timeout=10m0s",
]
# A shell's status for a command it cannot find.
NOT_FOUND = 127
# A shell's status for a command it finds and cannot run.
NOT_EXECUTABLE = 126
# The belt's Python running the belt, as go's `-exec` starts it.
LAUNCHER = [sys.executable, "-I", str(support.CANON / "belt"), "go-test-exec"]


class ExecdError(Exception):
    """The command go-test-exec would have become."""

    def __init__(self, file: str, args: list[str]) -> None:
        """Hold what exec was handed."""
        super().__init__(args)
        self.file = file
        self.argv = args


def recorded(file: str, args: list[str]) -> NoReturn:
    """Stand in for `os.execvp`: raise what it was handed.

    Raises:
        ExecdError: always.

    """
    raise ExecdError(file, list(args))


def execd(argv: list[str], monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Call go-test-exec as go would, exec recorded.

    Returns:
        The command it handed on.

    """
    monkeypatch.setattr(os, "execvp", recorded)
    with pytest.raises(ExecdError) as caught:
        go_test_exec.main(argv)
    return caught.value.argv


# A `*.test` binary is handed the run's directory, after go's own.
def test_the_run_directory_follows_the_leading_flags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Inserted after go's -test.* arguments, where the later one wins."""
    monkeypatch.setenv("ORG_COVERAGE_RUN", "/run")
    want = ["/b/a.test", *LEAD, "-test.gocoverdir=/run/go"]
    assert want == execd(["/b/a.test", *LEAD], monkeypatch)


def test_the_tests_own_arguments_follow_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An `-args` tail reaches the test as given, after the inserted flag."""
    monkeypatch.setenv("ORG_COVERAGE_RUN", "/run")
    own = ["-mode=x", "two words", "-test.not-from-go"]
    want = ["/b/b.test", *LEAD, "-test.gocoverdir=/run/go", *own]
    assert want == execd(["/b/b.test", *LEAD, *own], monkeypatch)


def test_a_test_binary_with_no_arguments_is_handed_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing from go: the run's directory alone."""
    monkeypatch.setenv("ORG_COVERAGE_RUN", "/run")
    assert execd(["c.test"], monkeypatch) == ["c.test", "-test.gocoverdir=/run/go"]


@pytest.mark.parametrize("value", [None, ""], ids=["unset", "empty"])
def test_no_run_directory_is_refused(
    value: str | None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Without the belt's run directory there is nowhere to measure into."""
    if value is not None:
        monkeypatch.setenv("ORG_COVERAGE_RUN", value)
    monkeypatch.setattr(os, "execvp", recorded)
    assert go_test_exec.main(["a.test", *LEAD]) == 1
    assert capsys.readouterr() == (
        "",
        (
            "go-test-exec: ORG_COVERAGE_RUN: unset — the belt names the run"
            " directory (#1667)\n"
        ),
    )


def test_a_test_binary_with_no_flag_of_gos_is_handed_the_run_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Go's flags lead or are absent: a `-test.` flag after the test's own is its."""
    monkeypatch.setenv("ORG_COVERAGE_RUN", "/run")
    own = ["-mode=x", "-test.v"]
    want = ["d.test", "-test.gocoverdir=/run/go", *own]
    assert want == execd(["d.test", *own], monkeypatch)


def test_exec_is_handed_the_name_as_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exec searches PATH for the name go gave, and runs it so named."""
    monkeypatch.setattr(os, "execvp", recorded)
    with pytest.raises(ExecdError) as caught:
        go_test_exec.main(["echoargs", "one"])
    handed = caught.value
    assert (handed.file, handed.argv) == ("echoargs", ["echoargs", "one"])


def test_help_names_the_binary_and_its_arguments(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, the docstring's first line, and each argument."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        go_test_exec.main(["--help"])
    out, err = capsys.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[0] == "usage: belt go-test-exec [-h] [binary] ...", said[0]
    assert (
        "The program `go` runs each binary through under a measured run (#1651)."
        in said
    )
    assert "binary the binary go built" in said
    assert "arguments its arguments" in said


# `go run` goes through -exec too: anything else runs unchanged.
def test_a_program_is_handed_no_test_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    """Its own arguments, and nothing added, with or without a run."""
    assert execd(["echoargs", "one", "-test.v"], monkeypatch) == [
        "echoargs",
        "one",
        "-test.v",
    ]


def test_no_binary_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    """Called with nothing, it says how go calls it."""
    assert go_test_exec.main([]) == support.USAGE
    assert capsys.readouterr().err == (
        "go-test-exec: no binary — go runs it as <binary> [<argument>…]\n"
    )


def test_a_binary_not_found_is_a_shells_127(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No such binary: 127, as a shell's `exec`, with the reason."""
    assert go_test_exec.main(["/gone/prog"]) == NOT_FOUND
    assert capsys.readouterr().err == (
        "go-test-exec: /gone/prog: No such file or directory\n"
    )


def test_a_name_on_path_that_is_not_executable_is_126(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Found on PATH and not executable: 126, as a shell's `exec`."""
    (tmp_path / "prog").write_text("#!/bin/sh\n")
    (tmp_path / "prog").chmod(0o644)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert go_test_exec.main(["prog"]) == NOT_EXECUTABLE
    assert capsys.readouterr().err == "go-test-exec: prog: Permission denied\n"


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (FileNotFoundError(2, "No such file or directory"), 127),
        (PermissionError(13, "Permission denied"), 126),
    ],
    ids=["missing", "not executable"],
)
def test_a_binary_exec_refuses_is_a_shells_status(
    error: OSError,
    status: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exec refused: 127 or 126, as a shell's `exec`, with the reason."""

    def refused(*_args: object) -> NoReturn:
        raise error

    monkeypatch.setattr(os, "execvp", refused)
    assert go_test_exec.main(["/gone/prog"]) == status
    assert capsys.readouterr().err == f"go-test-exec: /gone/prog: {error.strerror}\n"


@pytest.mark.belt_child
def test_the_launched_process_is_the_binary() -> None:
    """Exec, not a child: the pid the binary prints is the launcher's."""
    call = subprocess.Popen(
        [*LAUNCHER, "sh", "-c", "echo $$"],
        env=support.environment(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out, err = call.communicate(timeout=60)
    assert (call.returncode, out) == (0, f"{call.pid}\n"), err
