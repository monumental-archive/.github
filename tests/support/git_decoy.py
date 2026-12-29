"""git_decoy's helpers, shared by both suites (#2706).

tests/unit/test_git_decoy.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""

import os
import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

IDENTITY = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}


def throwaway(root: Path, *, env: support.Env) -> Path:
    """Make a repository standing in for the real one.

    Returns:
        Its path.

    """
    root.mkdir()
    environ = {**env(), **IDENTITY}
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "real"]):
        subprocess.run(["git", "-C", str(root), *args], env=environ, check=True)
    return root


def snapshot(repo: Path, *, env: support.Env) -> tuple[bytes, str]:
    """Read what a leak would change in a repository.

    Returns:
        The index file's bytes and the refs.

    """
    refs = subprocess.run(
        ["git", "-C", str(repo), "for-each-ref"],
        env={**env(), **IDENTITY},
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return (repo / ".git" / "index").read_bytes(), refs


def made(message: str) -> str:
    """Write the shell that puts a commit on HEAD, its message `message`'s output.

    The object is made whole, so no identity is asked for, and a byte that
    is no text stays, where `git commit` reads it as Latin-1.

    Returns:
        The command.

    """
    who = "t <t@example.invalid> 1 +0000"
    head = f"tree %s\\nauthor {who}\\ncommitter {who}\\n\\n"
    return (
        f"git update-ref HEAD $({{ printf '{head}' $(git rev-parse 'HEAD^{{tree}}');"
        f" {message}; }} | git hash-object -t commit -w --stdin)"
    )
