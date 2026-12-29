"""tests/support/programs.py answers as `subprocess.run` does (#3651).

Each row makes one call twice, of a real `sh` and of the stand-in given
what that `sh` says, and holds the two alike: a stand-in that differed
would have the properties that use it hold a world of its own.
"""

import subprocess
from typing import TYPE_CHECKING, NamedTuple, Unpack

import pytest

from belt import pinned
from tests.support import programs

if TYPE_CHECKING:
    from pathlib import Path

SAYS = ["sh", "-c", "printf 'a\\r\\nb\\n'; printf 'bad\\n' >&2; exit 3"]
SAID = programs.Answer(3, b"a\r\nb\n", b"bad\n")
NOT_UTF8 = ["sh", "-c", "printf '\\377'"]
NUL = "embedded null byte"


class Seen(NamedTuple):
    """What a caller sees of a finished process, checked or not."""

    argv: object
    status: int
    stdout: object
    stderr: object
    raised: bool


def seen(argv: list[str], **options: Unpack[programs.Options]) -> Seen:
    """Make one call of whatever `subprocess.run` is now.

    Returns:
        What the caller sees.

    """
    try:
        done: subprocess.CompletedProcess[object] = subprocess.run(argv, **options)
    except subprocess.CalledProcessError as failed:
        out: object = failed.stdout
        err: object = failed.stderr
        return Seen(failed.cmd, failed.returncode, out, err, raised=True)
    return Seen(done.args, done.returncode, done.stdout, done.stderr, raised=False)


@pytest.mark.parametrize("check", [False, True])
@pytest.mark.parametrize(
    "options",
    [
        programs.Options(capture_output=True),
        programs.Options(capture_output=True, text=True),
        programs.Options(capture_output=True, encoding="latin-1"),
        programs.Options(stdout=subprocess.PIPE, stderr=subprocess.DEVNULL),
        programs.Options(stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True),
        programs.Options(stdout=subprocess.DEVNULL, stderr=subprocess.PIPE),
    ],
)
def test_a_call_is_answered_as_the_real_one(
    options: programs.Options, *, check: bool
) -> None:
    """Captured, merged or dropped, bytes or text, checked or not."""
    options |= {"check": check}
    real = seen(SAYS, **options)
    with programs.standing_in(lambda _call: SAID):
        assert seen(SAYS, **options) == real


def test_text_that_does_not_decode_is_the_callers_errors_to_say() -> None:
    """`errors` replaces what is not UTF-8, and without it the read fails."""
    real = seen(NOT_UTF8, check=True, capture_output=True, errors="replace")
    with programs.standing_in(lambda _call: programs.Answer(0, b"\xff")):
        got = seen(NOT_UTF8, check=True, capture_output=True, errors="replace")
        with pytest.raises(UnicodeDecodeError):
            seen(NOT_UTF8, check=True, capture_output=True, text=True)
    assert got == real


@pytest.mark.parametrize("mode", ["w", "wb"])
def test_a_file_handed_over_is_written(tmp_path: Path, mode: str) -> None:
    """The program writes where its caller's file stands, text or not."""
    log = tmp_path / "log"
    with programs.standing_in(lambda _call: SAID), log.open(mode) as out:
        done = subprocess.run(["go", "test"], stdout=out, stderr=subprocess.STDOUT)
    assert done.returncode == SAID.status
    assert log.read_bytes() == b"a\r\nb\nbad\n"


def test_each_call_is_kept(tmp_path: Path) -> None:
    """The arguments, the input as bytes, the directory and the environment."""
    with programs.standing_in(lambda _call: programs.Answer()) as calls:
        subprocess.run(["a", "b"], input="é", cwd=tmp_path, env={"N": "v"}, text=True)
        subprocess.run(["c"])
    assert calls == [
        programs.Call(["a", "b"], "é".encode(), tmp_path, {"N": "v"}),
        programs.Call(["c"], None, None, None),
    ]


@pytest.mark.parametrize(
    ("argv", "env"), [(["sh", "a\0"], None), (["sh"], {"N": "a\0"})]
)
def test_a_nul_starts_nothing(argv: list[str], env: dict[str, str] | None) -> None:
    """Refused in the real one's words, and no call is kept."""
    with pytest.raises(ValueError, match=NUL):
        subprocess.run(argv, env=env)
    with (
        programs.standing_in(lambda _call: programs.Answer()) as calls,
        pytest.raises(ValueError, match=NUL),
    ):
        subprocess.run(argv, env=env)
    assert calls == []


def test_a_lone_surrogate_starts_nothing() -> None:
    """One that no file name decodes to cannot be an argument."""
    with (
        programs.standing_in(lambda _call: programs.Answer()),
        pytest.raises(UnicodeEncodeError),
    ):
        subprocess.run(["sh", "\ud800"])


def test_a_keyword_it_does_not_know_is_refused() -> None:
    """A call it would answer wrongly is red, by the keyword's name."""
    with (
        programs.standing_in(lambda _call: programs.Answer()) as calls,
        pytest.raises(TypeError, match="knows no timeout"),
    ):
        subprocess.run(["sh"], timeout=1)
    assert calls == []


def test_a_pinned_program_is_its_own_name() -> None:
    """Found by no PATH and asked of no mise, in any environment or pin."""
    with programs.standing_in(lambda _call: programs.Answer()):
        assert pinned.tool("reuse", "pypi") == "reuse"
        assert pinned.toolchain("cargo", "rust@1.99.1") == "cargo"
