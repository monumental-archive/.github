"""A repository's toolchain is its own pin or none, over a real mise (#3568).

The function's own rows are tests/unit/test_pinned.py's, over a stand-in
mise. This runs a belt task as the gate runs it, in a tree that tracks Rust
and pins none, on a machine that has a cargo as a runner's image does.
"""

import os
import subprocess
from typing import TYPE_CHECKING

from belt import pinned
from tests.repo import support as repo_support
from tests.support import standins

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

TASK = "lint:workspace-inherit"
# The machine's own cargo: started for anything, it says so in a file.
CARGO = '#!/bin/sh\n: > "${0%/*}/ran"\nexit 1\n'


def test_a_crate_in_a_tree_that_pins_no_rust_is_refused(
    tmp_path: Path, env: support.Env, store: standins.Store, track: support.Track
) -> None:
    """The refusal names cargo, the task and the fix, and no cargo runs.

    Before #3568 the task ran the image's and ended 0.
    """
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "mise.toml").write_text(repo_support.delivered())
    (tree / "Cargo.toml").write_text('[package]\nname = "a"\nversion = "0.1.0"\n')
    track(tree)
    image = store.plant(tmp_path / "image" / "cargo", CARGO)
    done = subprocess.run(
        ["mise", "run", TASK],
        cwd=tree,
        env=repo_support.mise_env(
            tmp_path,
            env=env,
            PATH=os.pathsep.join((str(image.parent), os.environ["PATH"])),
        ),
        capture_output=True,
        text=True,
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"{TASK}: {standins.unpinned('cargo')}\n" in done.stderr
    for line in pinned.PIN:
        assert f"\n  {line}\n" in done.stderr
    assert not image.with_name("ran").exists()
