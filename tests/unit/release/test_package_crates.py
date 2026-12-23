"""`belt package-crates`'s rows that read no workflow (#1384, #2706).

Its help, an EXCLUDE_FLAGS in its environment, which it does not read,
and a failing `cargo metadata` refused with cargo's own status and
message.
The rows that run the shipped Package, hash and
plan steps are tests/repo/release/test_package_crates.py's.
"""

import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import findings
from belt.release import package_crates
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

# A `cargo` for a workspace of no members, logging each call.
EMPTY_WORKSPACE = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${STUB_LOG}"
[[ $1 != metadata ]] || echo '{"packages": [], "workspace_members": []}'
"""


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the helper by its command, as a run outside mise does (#1934).

    An in-process call reads argv, whatever task runs this suite; an
    empty ORG_FINDINGS records nothing (unset on a runner records to the
    job's file, #1976).
    """
    monkeypatch.setattr(sys, "argv", ["package-crates"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise")


def test_help_names_the_command(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help prints the command's usage and what it runs.

    sys.argv holds no --help, so only the argv given asks for it.
    """
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as exited:
        package_crates.main(["--help"])
    assert exited.value.code == 0
    assert capfd.readouterr().out.splitlines()[:3] == [
        "usage: belt package-crates [-h]",
        "",
        "Run the Package step",
    ]


def test_a_failing_cargo_metadata_fails_with_its_status(
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Cargo's own status and message, and no member set."""
    stub = tmp_path / "cargo"
    stub.write_text(
        "#!/usr/bin/env bash\n[[ $1 == metadata ]] || exit 0\n"
        "echo 'error: lock file needs updating' >&2\nexit 101\n"
    )
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    with pytest.raises(findings.RefusedError) as failed:
        package_crates.package()
    assert (str(failed.value), failed.value.status) == (
        f"{support.METADATA} exited {support.CARGO_FAILED}",
        support.CARGO_FAILED,
    )
    assert capfd.readouterr() == ("", "error: lock file needs updating\n")


def test_the_step_reads_no_exclusion_from_its_environment(
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The workspace says what is left out, not EXCLUDE_FLAGS (#2966)."""
    log = tmp_path / "cargo.log"
    stub = tmp_path / "cargo"
    stub.write_text(EMPTY_WORKSPACE)
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STUB_LOG", str(log))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EXCLUDE_FLAGS", "--exclude stale")
    assert package_crates.main([]) == 0
    assert capfd.readouterr() == ("", "")
    assert log.read_text() == (
        "metadata --no-deps --format-version 1 --locked\npackage --workspace --locked\n"
    )
