"""A first-line probe survives a listing longer than the pipe (#679).

`git ls-files | head -1` under `set -o pipefail`: head exits after one
line, git is still writing, and git dies of SIGPIPE, so the pipeline,
the command substitution and the task all exit 141. On a tree whose
listing fits the pipe buffer git has finished before head closes it,
which is why the failure looked intermittent; on a large tree it is
total. The belt's probes read the first line with `sed -n 1p`, which
reads its input to the end.

The row runs lint:licence's own file,
under the belt's task shell, in a planted git tree whose `git ls-files`
listing is several times a pipe buffer.
"""

import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from tests.repo import support as repo_support

if TYPE_CHECKING:
    from tests.support import shared as support

BELT = repo_support.MISE
# Tracked files, each named long enough that the listing passes 600 KB.
FILES = 3000
NAME = "f" * 200


# The probe reads the first tracked file, however many follow (#679).
def test_a_listing_past_the_pipe_buffer_is_read_whole(
    env: support.Env, task_run: repo_support.TaskRunner
) -> None:
    """lint:licence passes a licensed tree, never dying at 141."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tree = root / "repo"
        tree.mkdir()
        environ = env(root / "home", ORG_BELT_DIR=str(BELT))
        (tree / "LICENSE").write_text("0BSD\n")
        for i in range(FILES):
            (tree / f"{NAME}{i:05}").touch()
        subprocess.run(["git", "init", "-q"], cwd=tree, env=environ, check=True)
        subprocess.run(["git", "add", "."], cwd=tree, env=environ, check=True)
        listing = "".join(f"{name}\n" for name in repo_support.tracked(tree))
        assert len(listing.encode()) > 8 * 65536
        as_mise = task_run("lint:licence")
        done = subprocess.run(
            as_mise.argv,
            cwd=tree,
            env=environ | as_mise.env,
            capture_output=True,
            text=True,
        )
        assert done.returncode == 0, done.stderr
        assert done.stdout == "lint:licence: ok\n"
