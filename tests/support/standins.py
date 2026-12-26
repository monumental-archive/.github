"""The stand-in programs both suites plant, each text written once (#3250).

A row that stands in for `cargo`, `go` or `git` puts a program of its own
first on a PATH. macOS checks a new file the first time it runs, about a
second for each, and a hard link to a program that has run is not a new
file. So a program's text is written once in a session, and a row's
program is a hard link to it: a regular file at the row's own path, which
is what anything that resolves a path sees.

    store.plant(bins / "cargo", CARGO)            # bins/cargo, made with bins

The `store` fixture (tests/conftest.py) hands it to a row, and a row hands
it to the helper that plants for it.

Two rules follow from the sharing. A program's text holds no row's
answers: they are in the environment it reads, or in a file beside it. And
a planted program is not written to, nor its mode changed, since every row
that has the text has the same file: the file is read-only, so a write is
refused, and a row plants again to put another program at the path. A row
that has to change its program, or whose subject is the file's own mode or
identity, writes a file of its own.
"""

import hashlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


class Store:
    """The programs of one session, each named by a digest of its text."""

    def __init__(self, folder: Path) -> None:
        """Keep the programs in `folder`, which exists and is empty."""
        self.folder = folder

    def plant(self, path: Path, text: str) -> Path:
        """Put the program with this text at `path`, in place of what is there.

        The directory is made when absent.

        Returns:
            `path`.

        """
        content = text.encode()
        program = self.folder / hashlib.sha256(content).hexdigest()
        if not program.exists():
            program.write_bytes(content)
            program.chmod(0o555)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        path.hardlink_to(program)
        return path
