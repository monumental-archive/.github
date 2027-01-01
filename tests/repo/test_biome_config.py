"""The belt's real `lint:biome` on the smoke file of a wasm-npm crate (#3976).

Each row plants a publish stub and the file a release of it starts with
node, which imports Node's own modules, and runs the task through mise:
green where a job of the stub ships the crate, and red without that job,
when nothing says where the file runs. The generator's own rows are
tests/unit/test_biome_config.py's.
"""

from __future__ import annotations

import re
import subprocess
from typing import TYPE_CHECKING

from tests.repo import support as repo_support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

TASK = "lint:biome"
# biome colours its report whatever NO_COLOR says; the rows read words.
STYLE = re.compile(r"\x1b\[[0-9;]*m")
SMOKE = "crates/lab-wasm/tests/smoke.mjs"
SOURCE = """\
import { strictEqual } from "node:assert/strict";
import { argv } from "node:process";

const { add } = await import(argv[2]);
strictEqual(add(1, 1), 2);
"""
STUB = """\
on: push
jobs:
  other:
    runs-on: ubuntu-26.04
    steps:
      - run: "true"
"""
JOB = """\
  publish:
    uses: monumental-archive/.github/.github/workflows/publish.yml@0
    with:
      classes: rust-crate,wasm-npm
      crate-dir: crates/lab-wasm
"""


def lint_biome(
    base: Path, stub: str, *, env: support.Env, track: support.Track
) -> tuple[int, str]:
    """Plant the smoke file beside a publish stub; run the task.

    Returns:
        The status of `mise run lint:biome`, and what it said, uncoloured.

    """
    tree = base / "tree"
    planted = {
        "mise.toml": repo_support.delivered(),
        ".github/workflows/publish.yml": stub,
        SMOKE: SOURCE,
    }
    for name, text in planted.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text)
    track(tree)
    done = subprocess.run(
        ["mise", "run", TASK],
        cwd=tree,
        env=repo_support.mise_env(base, env=env, NO_COLOR="1"),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=600,
    )
    return done.returncode, STYLE.sub("", done.stdout)


def test_the_smoke_file_of_a_published_crate_is_clean(
    tmp_path: Path, env: support.Env, track: support.Track
) -> None:
    """Its imports are Node's, and the release starts it with node."""
    status, said = lint_biome(tmp_path, STUB + JOB, env=env, track=track)
    assert status == 0, said
    assert "lint:biome: clean across 1 files" in said


def test_the_same_file_with_no_such_job_is_red(
    tmp_path: Path, env: support.Env, track: support.Track
) -> None:
    """One finding for each import, and no other."""
    status, said = lint_biome(tmp_path, STUB, env=env, track=track)
    assert status == 1, said
    assert "lint:biome: 0 error(s), 2 warning(s), 0 info(s)" in said
    assert said.count("lint/correctness/noNodejsModules") == 2, said
