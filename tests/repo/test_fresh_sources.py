"""`belt fresh-sources` before the real cargo, as a gate job runs it (#3389).

That cargo judges a crate by its files' times is a fact of the real
tool, so this row builds a scratch crate with it, and starts the command
as the workflows' step does. The command's own decisions are
tests/unit/test_fresh_sources.py's rows.
"""

import os
import subprocess
import sys
from typing import TYPE_CHECKING

from tests.repo import support as repo_support
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

FRESH = [sys.executable, "-I", str(repo_support.CANON), "fresh-sources"]
MANIFEST = (
    '[package]\nname = "race"\nversion = "0.1.0"\nedition = "2024"\n'
    '[lib]\npath = "lib.rs"\ndoctest = false\n'
)
PASSING = "#[test]\nfn judged() {}\n"
FAILING = "#[test]\nfn judged() {\n    panic!();\n}\n"
# A time before any build the row makes.
OLD = 1_000_000_000


def test_a_build_older_than_a_changed_source_is_rebuilt_after_fresh_sources(
    tmp_path: Path, env: support.Env, track: support.Track
) -> None:
    """The stale build passes a source that fails, until the command runs."""
    environ = env(CARGO_TARGET_DIR=str(tmp_path / "target"))
    crate = tmp_path / "race"
    crate.mkdir()

    def run(*command: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            command, cwd=crate, env=environ, capture_output=True, text=True
        )

    (crate / "Cargo.toml").write_text(MANIFEST)
    (crate / "lib.rs").write_text(PASSING)
    built = run("cargo", "test", "--offline")
    assert built.returncode == 0, built.stderr
    (crate / "lib.rs").write_text(FAILING)
    os.utime(crate / "lib.rs", (OLD, OLD))
    track(crate)

    stale = run("cargo", "test", "--offline")
    assert stale.returncode == 0, stale.stderr
    assert "Compiling" not in stale.stderr
    assert "1 passed" in stale.stdout

    fresh = run(*FRESH)
    assert fresh.returncode == 0, fresh.stderr
    rebuilt = run("cargo", "test", "--offline")
    assert rebuilt.returncode == support.CARGO_FAILED, rebuilt.stderr
    assert "Compiling race" in rebuilt.stderr
    assert "1 failed" in rebuilt.stdout
