"""`belt lock-follow` with the real mise: the locked run it is for (#3461).

A scratch repository includes a scratch canon from git at a commit, as a
repository takes the belt. No row reaches the network: git is told to
read the canon's address from the scratch canon, and the tools are
archives a server on this machine hands out. Python and uv are among
them under the belt's own names, Python by an alias and uv, whose name
says its backend, by an aqua registry of the row's own. Neither stand-in
is asked for a graph, because no tool here is a `pipx:` one.
"""

from __future__ import annotations

import functools
import io
import subprocess
import sys
import tarfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING

import pytest

from belt import lock_follow
from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from pathlib import Path

ADDRESS = "https://canon.invalid/canon.git"
OLD, NEW = "1.0.0", "2.0.0"
REGISTRY = """\
packages:
  - type: http
    repo_owner: astral-sh
    repo_name: uv
    url: %s/uv-{{.Version}}.tar.gz
    format: tar.gz
"""


@pytest.fixture
def served(tmp_path: Path) -> Iterator[str]:
    """Serve each tool's archive, by name and version, from this machine.

    Yields:
        The server's address.

    """
    files = tmp_path / "served"
    files.mkdir()
    for tool in ("thing", "other", "python", "uv"):
        for version in (OLD, NEW):
            text = f"#!/bin/sh\necho {tool} {version}\n".encode()
            entry = tarfile.TarInfo(tool)
            entry.size, entry.mode = len(text), 0o755
            with tarfile.open(files / f"{tool}-{version}.tar.gz", "w:gz") as archive:
                archive.addfile(entry, io.BytesIO(text))
    handler = functools.partial(SimpleHTTPRequestHandler, directory=files)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        yield f"http://127.0.0.1:{server.server_port}"
        server.shutdown()
        thread.join()


class Scratch:
    """A repository that includes a canon of two commits, OLD's and NEW's."""

    def __init__(self, tmp_path: Path, served: str) -> None:
        """Commit the canon at both versions, then an empty repository."""
        self.canon = tmp_path / "canon"
        self.repo = tmp_path / "repo"
        registry = tmp_path / "registry.yaml"
        registry.write_text(REGISTRY % served)
        self.env = support.environment(
            tmp_path / "home",
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0=f"url.file://{self.canon}.insteadOf",
            GIT_CONFIG_VALUE_0=ADDRESS,
            MISE_TRUSTED_CONFIG_PATHS=str(tmp_path),
            MISE_YES="1",
            MISE_LOCKED="1",
            MISE_AQUA_REGISTRIES=f"file://{registry}",
        )
        for tree in (self.canon, self.repo):
            tree.mkdir()
            self.git(tree, "init", "-q")
        self.commits = {
            version: self.release(served, version) for version in (OLD, NEW)
        }

    def git(self, tree: Path, *args: str) -> str:
        """Run git in one of the trees.

        Returns:
            What it printed, stripped.

        """
        command = ["git", "-C", str(tree), *args]
        done = subprocess.run(
            command, env=self.env, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    def commit(self, tree: Path, files: Mapping[str, str]) -> str:
        """Write files in one of the trees and commit all of it.

        Returns:
            The commit.

        """
        for name, text in files.items():
            (tree / name).write_text(text)
        self.git(tree, "add", "-A")
        self.git(tree, "commit", "-q", "--no-gpg-sign", "-m", "planted")
        return self.git(tree, "rev-parse", "HEAD")

    def release(self, served: str, version: str) -> str:
        """Commit the canon with each environment's tool at `version`.

        Returns:
            The commit.

        """

        def tool(name: str, at: str) -> str:
            url = f"{served}/{name}-{at}.tar.gz"
            return f'"http:{name}" = {{ version = "{at}", url = "{url}" }}\n'

        python, uv = lock_follow.GRAPH_TOOLS
        base = (
            f'[tool_alias]\n{python} = "http:python"\n[tools]\n"{uv}" = "{version}"\n'
            + tool("python", version).replace('"http:python"', python, 1)
            + tool("thing", version)
        )
        return self.commit(
            self.canon,
            {
                "base.toml": base,
                "rust.toml": "[tools]\n" + tool("other", version),
            },
        )

    def pin(self, version: str) -> None:
        """Commit the repository with both its includes at a canon release."""
        at = self.commits[version]
        settings = "[settings]\nexperimental = true\nlockfile = true\n"
        self.commit(
            self.repo,
            {
                "mise.toml": (
                    f'include = ["git::{ADDRESS}//base.toml?ref={at}"]\n{settings}'
                ),
                "mise.rust.toml": (
                    f'include = ["git::{ADDRESS}//rust.toml?ref={at}"]\n'
                ),
            },
        )

    def run(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        """Run a command in the repository.

        Returns:
            The finished process, its output captured.

        """
        return subprocess.run(
            args, cwd=self.repo, env=self.env | env, capture_output=True, text=True
        )

    def follow(self) -> None:
        """Run the command as the job does, and commit what it wrote."""
        done = self.run(sys.executable, "-I", str(repo_support.CANON), "lock-follow")
        assert done.returncode == 0, done.stderr
        self.commit(self.repo, {})


@pytest.mark.parametrize(
    ("environment", "tool", "refusal"),
    [
        (
            "",
            "thing",
            (
                f"aqua:astral-sh/uv@{NEW}, python@{NEW}, http:thing@{NEW}"
                " are not in the lockfile {}/mise.lock\n"
            ),
        ),
        (
            "rust",
            "other",
            f"http:other@{NEW} is not in the lockfile {{}}/mise.rust.lock\n",
        ),
    ],
    ids=["the base", "an environment"],
)
def test_a_pin_moved_alone_is_refused_by_the_locked_run_and_passes_after_lock_follow(
    tmp_path: Path, served: str, environment: str, tool: str, refusal: str
) -> None:
    """In the base and in an environment, whose lock is a file of its own.

    mise names each lock with every tool that one lacks.
    """
    support.tool("mise")
    scratch = Scratch(tmp_path, served)
    scratch.pin(OLD)
    scratch.follow()
    scratch.pin(NEW)
    call = ("mise", "x", "--", tool)
    refused = scratch.run(*call, MISE_ENV=environment)
    assert refused.returncode != 0
    assert refusal.format(scratch.repo.resolve()) in refused.stderr
    scratch.follow()
    passed = scratch.run(*call, MISE_ENV=environment)
    assert (passed.returncode, passed.stdout) == (0, f"{tool} {NEW}\n"), passed.stderr
