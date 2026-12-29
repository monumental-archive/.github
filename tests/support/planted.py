"""One repository a property plants again for every example (#3655).

Hypothesis runs a property's body many times under one set of fixtures, so
a property that reads the tracked files takes one repository for its module,
and each example says the whole of what it holds:

    @pytest.fixture(scope="module")
    def repository(
        tmp_path_factory: pytest.TempPathFactory, env: support.Env
    ) -> planted.Repository:
        return planted.Repository(tmp_path_factory.mktemp("planted"), env)

    repository.hold({"a.yml": "on: push"}, gone=("a.yml",))
    ran = repository.run("lint:x", lambda: x.main([]))

A command is ended as the launcher ends it (`launcher.ended`), and what it
found is read back from the records the finding writer leaves.
"""

import io
import shutil
import subprocess
import tempfile
from contextlib import chdir, redirect_stderr, redirect_stdout
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import finding_records, launcher

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from belt.finding_records import Finding
    from tests.support import shared as support


class Ran(NamedTuple):
    """How a command ended: its status, what it printed, what it found."""

    status: int
    out: str
    found: list[Finding]


class Repository:
    """A git repository whose files each example replaces."""

    def __init__(self, root: Path, env: support.Env) -> None:
        """Make `root`, an empty directory, a repository."""
        self.root = root
        self.env = env()
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the repository."""
        subprocess.run(
            ["git", *args], cwd=self.root, env=self.env, capture_output=True, check=True
        )

    def write(self, files: Mapping[str, bytes | str]) -> None:
        """Write each file, tracked or not as it was."""
        for name, content in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            data = content if isinstance(content, bytes) else content.encode()
            path.write_bytes(data)

    def track(self) -> None:
        """Track every file there is, and no other."""
        (self.root / ".git" / "index").unlink(missing_ok=True)
        self.git("add", "-A", "-f")

    def hold(
        self,
        files: Mapping[str, bytes | str],
        *,
        untracked: Mapping[str, bytes | str] | None = None,
        gone: Iterable[str] = (),
    ) -> None:
        """Hold these files tracked, in place of all the repository held.

        `untracked` are on disk and no more; each of `gone` is tracked and
        deleted from the disk.
        """
        for entry in self.root.iterdir():
            if entry.name == ".git":
                continue
            if entry.is_dir():
                shutil.rmtree(entry)
            else:
                entry.unlink()
        self.write(files)
        self.track()
        self.write(untracked or {})
        for name in gone:
            (self.root / name).unlink()

    def run(self, task: str, command: Callable[[], int | None]) -> Ran:
        """Run a command as `task`, standing in the repository.

        Returns:
            Its status, its standard output and its findings, in order.

        """
        out = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as scratch,
            pytest.MonkeyPatch.context() as patched,
            chdir(self.root),
            redirect_stdout(out),
            redirect_stderr(io.StringIO()),
        ):
            records = Path(scratch) / "findings.jsonl"
            records.touch()
            patched.setenv("MISE_TASK_NAME", task)
            patched.setenv("ORG_FINDINGS", str(records))
            status = launcher.ended(command)
            lines = records.read_bytes().splitlines()
        return Ran(
            status, out.getvalue(), [finding_records.record(0, line) for line in lines]
        )
