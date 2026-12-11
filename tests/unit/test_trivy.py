"""lint:trivy scans a copy of the tracked files, its escapes refused (#86, #2415).

In CI the shared workflows check the canon out INTO the workspace, and
trivy walks directories rather than tracked files, so every
repository's gate scanned the belt's own Dockerfiles and failed on
findings whose `.trivyignore` then lived in the canon. belt/trivy.py
copies the tracked set into a scratch tree (belt/tracked_copy.py) and
points trivy there. trivy also reads an escape beside what it scans, a
`.trivyignore`; the command refuses it with `--ignorefile ""`.

The rows call the command's `main` in this process with the belt's
real trivy, in a tree they track: an untracked Dockerfile beside a
tracked clean file is never scanned, and a tracked escape over the one
finding it names is not honoured. This file runs under the belt's tools
(`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

import pytest

from belt import launcher, tracked_copy, trivy
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# A FROM scratch image with no health check: DS-0026 and no other
# finding (measured on trivy 0.76.2).
UNHEALTHY = """\
FROM scratch
USER 65534:65534
"""
EXIT_FINDING = 1


@pytest.fixture
def scanned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> Callable[[], tuple[int, str]]:
    """Give a row the command, run in its tree with the real trivy.

    Returns:
        The runner: the status and standard output, out.

    """
    support.tool("trivy")
    as_task("lint:trivy")

    def ran() -> tuple[int, str]:
        monkeypatch.chdir(tmp_path)
        status = launcher.ended(lambda: trivy.main([]))
        return status, capfd.readouterr().out

    return ran


def test_an_untracked_dockerfile_is_not_scanned(
    tmp_path: Path, track: support.Track, scanned: Callable[[], tuple[int, str]]
) -> None:
    """The checkout beside the tracked files never reaches the scanner (#86)."""
    (tmp_path / "README.md").write_text("# x\n")
    track(tmp_path)
    toolbelt = tmp_path / ".org-toolbelt"
    toolbelt.mkdir()
    (toolbelt / "Dockerfile").write_text(UNHEALTHY)
    status, out = scanned()
    assert status == 0, out
    assert "DS-0026" not in out


def test_the_escape_is_not_honoured(
    tmp_path: Path, track: support.Track, scanned: Callable[[], tuple[int, str]]
) -> None:
    """The finding the tracked .trivyignore names is read, and trivy is red."""
    (tmp_path / "Dockerfile").write_text(UNHEALTHY)
    (tmp_path / ".trivyignore").write_text("DS-0026\n")
    track(tmp_path)
    status, out = scanned()
    assert status == EXIT_FINDING, out
    assert "DS-0026" in out


def test_a_failed_copy_is_the_command_s_status(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """The copy's own status, and trivy never started."""
    as_task("lint:trivy")
    (tmp_path / "README.md").write_text("# x\n")
    track(tmp_path)
    monkeypatch.setattr(tracked_copy, "copied", lambda _scratch: 23)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    monkeypatch.chdir(tmp_path)
    assert (launcher.ended(lambda: trivy.main([])), capfd.readouterr()) == (
        23,
        ("", ""),
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes none: argparse's 2, naming the command."""
    with pytest.raises(SystemExit) as ended:
        trivy.main(["x"])
    assert ended.value.code == 2
    assert capfd.readouterr().err.startswith("usage: belt trivy")
