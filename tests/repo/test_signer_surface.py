"""audit:signer-surface's task file starts `belt signer-surface` (#349 S5).

On a canon tree, the task's file runs as mise runs it, against the
canon's own identity, with a stand-in gh first on PATH serving the
signer's case statement: the command agrees. The command's rows are
tests/unit/test_signer_surface.py's.
"""

import subprocess
from typing import TYPE_CHECKING

from belt import pinned

if TYPE_CHECKING:
    from pathlib import Path

    from tests.repo import support as repo_support
    from tests.support import shared as support
    from tests.support import standins

TASK = "audit:signer-surface"
VEX = "https://openvex.dev/ns/v0.2.0"
CALLER = ".github/workflows/vex-attest.yml"
ENDPOINT = "repos/monumental-archive/signer/contents/.github/workflows/sign.yml"
FILES = {
    "security/identity.toml": "",
    "security/signing-surface.toml": (
        f'[[surface]]\ntype = "{VEX}"\ncaller = "{CALLER}"\nreason = "x"\n'
    ),
    CALLER: (
        "jobs:\n  sign:\n    uses: o/signer/.github/workflows/sign.yml@v1\n"
        f"    with:\n      predicate-type: {VEX}\n"
    ),
}


def test_the_task_runs_the_command(
    tmp_path: Path,
    env: support.Env,
    task_run: repo_support.TaskRunner,
    track: support.Track,
    store: standins.Store,
) -> None:
    """On a canon tree the task's file starts the command, which agrees."""
    tree = tmp_path / "tree"
    for name, text in FILES.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text)
    track(tree)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    signer = bin_dir / "sign.yml"
    signer.write_text(f"            case x in\n              {VEX}) ;; # OpenVEX\n")
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/bin/sh\n"
        f'[ "$1 $2 $3 $4" = "api {ENDPOINT} -H '
        'Accept: application/vnd.github.raw" ] || exit 1\n'
        f'cat "{signer}"\n'
    )
    gh.chmod(0o755)
    store.install(bin_dir / "yq", pinned.tool("yq"))
    as_mise = task_run(TASK)
    environ = env(ORG_FINDINGS="")
    environ["PATH"] = f"{bin_dir}:{environ['PATH']}"
    environ["MISE_INSTALLS_DIR"] = str(bin_dir)
    done = subprocess.run(
        as_mise.argv,
        cwd=tree,
        env=environ | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stdout) == (
        0,
        f"{TASK}: 1 declared type(s), allowlist and callers agree\n",
    ), done.stderr
