"""A tree a property plants for one example, and what a command says of it.

Hypothesis runs one test many times, so neither pytest's `tmp_path` nor its
captures, one for each test, can give an example its own:

    with planted.tree(track, {"mise.toml": text}):
        code, out, err = planted.ended(lambda: include_pin.main([ref]))

`tree` is a repository of the files, the working directory while it stands.
`ended` ends a command as the launcher does, so a refusal is its finding and
its status, and any other exception still fails the property.

    with planted.answering(mise=mise):

`answering` stands each function in for the program of its name, called with its
arguments and what the belt gave the call; every other program is the real one.
"""

import contextlib
import io
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Protocol
from unittest import mock

from belt import launcher

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping

    from tests.support import shared as support


class Answer(Protocol):
    """A stand-in program."""

    def __call__(
        self, args: list[str], *, env: Mapping[str, str] | None, cwd: Path
    ) -> tuple[int, str, str]:
        """Answer one call: its status, its standard output and its error."""
        ...


def write(root: Path, files: Mapping[str, str]) -> None:
    """Write each file at its path under `root`, its text as it is."""
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())


@contextlib.contextmanager
def scratch() -> Generator[Path]:
    """Make an empty directory for the block.

    Yields:
        The directory.

    """
    with tempfile.TemporaryDirectory() as made:
        yield Path(made).resolve()


@contextlib.contextmanager
def tree(track: support.Track, files: Mapping[str, str]) -> Generator[Path]:
    """Stand in a repository that tracks these files, until the block ends.

    Yields:
        Its root.

    """
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        write(root, files)
        track(root)
        with contextlib.chdir(root):
            yield root


def ended(call: Callable[[], int | None]) -> tuple[int, str, str]:
    """End a command as the launcher ends it, and keep what it said.

    Returns:
        Its status, its standard output and its standard error.

    """
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = launcher.ended(call)
    return status, out.getvalue(), err.getvalue()


@contextlib.contextmanager
def answering(**programs: Answer) -> Generator[None]:
    """Have each function answer the calls of the program of its name."""
    real = subprocess.run

    def run(
        command: list[str],
        *,
        env: Mapping[str, str] | None = None,
        cwd: Path | None = None,
        text: bool = False,
        **options: bool | int,
    ) -> subprocess.CompletedProcess[str] | subprocess.CompletedProcess[bytes]:
        stood = programs.get(Path(command[0]).name)
        if stood is not None:
            status, out, err = stood(command[1:], env=env, cwd=cwd or Path.cwd())
            if text:
                return subprocess.CompletedProcess(command, status, out, err)
            answer = out.encode(), err.encode()
            return subprocess.CompletedProcess(command, status, *answer)
        return real(command, env=env, cwd=cwd, text=text, **options)

    with mock.patch.object(subprocess, "run", run):
        yield
