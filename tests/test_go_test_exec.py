"""Rows for go-test-exec, the program `go` runs binaries through (#1651).

Under a measured run `go test` starts every test binary as
`go-test-exec <pkg>.test -test.<flag>… [the test's own arguments]`.
For a `*.test` binary the program inserts
`-test.gocoverdir=$ORG_COVERAGE_RUN/go` after go's leading `-test.*`
arguments and runs it; any other binary (`go run` also goes through
`-exec`) runs unchanged. Each row calls `main` in this process with
`passthrough.run` replaced by a recorder, so a row reads exactly what the
program handed on.
"""

from __future__ import annotations

from typing import NoReturn

import pytest

from belt import go_test_exec, passthrough
from tests import support

# The leading arguments go 1.27.4 hands a test binary (measured).
LEAD = [
    "-test.paniconexit0",
    "-test.gocoverdir=/go-build/b001/gocoverdir",
    "-test.timeout=10m0s",
]


class ExecdError(Exception):
    """The command go-test-exec would have become."""

    def __init__(self, args: list[str]) -> None:
        """Hold what exec was handed."""
        super().__init__(args)
        self.argv = args


def recorded(args: list[str]) -> NoReturn:
    """Stand in for `passthrough.run`: raise what it was handed.

    Raises:
        ExecdError: always.

    """
    raise ExecdError(list(args))


def execd(argv: list[str], monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Call go-test-exec as go would, exec recorded.

    Returns:
        The command it handed on.

    """
    monkeypatch.setattr(passthrough, "run", recorded)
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
    monkeypatch.setattr(passthrough, "run", recorded)
    assert go_test_exec.main(["a.test", *LEAD]) == 1
    assert capsys.readouterr() == (
        "",
        (
            "go-test-exec: ORG_COVERAGE_RUN: unset — the belt names the run"
            " directory (#1667)\n"
        ),
    )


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


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (FileNotFoundError(2, "No such file or directory"), 127),
        (PermissionError(13, "Permission denied"), 126),
    ],
    ids=["missing", "not executable"],
)
def test_a_binary_that_cannot_start_is_a_shells_status(
    error: OSError,
    status: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exec refused: 127 or 126, as a shell's `exec`, with the reason."""

    def refused(*_args: object) -> NoReturn:
        raise error

    monkeypatch.setattr(passthrough, "run", refused)
    assert go_test_exec.main(["/gone/prog"]) == status
    assert capsys.readouterr().err == f"go-test-exec: /gone/prog: {error.strerror}\n"
