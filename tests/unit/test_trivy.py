"""lint:trivy judges the tracked files by the pinned trivy alone (#86, #2415, #3509).

In CI the shared workflows check the canon out INTO the workspace, and
trivy walks directories rather than tracked files, so every
repository's gate scanned the belt's own Dockerfiles and failed on
findings whose `.trivyignore` then lived in the canon. belt/trivy.py
copies the tracked set into a scratch tree (belt/tracked_copy.py) and
points trivy there. Left at its defaults trivy also reads two files of
the repository's own, `.trivyignore` and `trivy.yaml`, downloads the
checks it judges by, and calls its vendor; the command turns each off.

The rows call the command's `main` in this process, in a tree they
track: trivy is started once, its arguments the task's, on a scratch
tree holding the tracked files and not an untracked Dockerfile beside
them (the start recorded, as the scratch tree stands when trivy would
read it); and with the belt's real trivy, a tracked `.trivyignore` or
`trivy.yaml` that would drop the one finding is not read, the checks are
the binary's own, and no version check is made. The rows of the real
trivy run under the belt's tools (`mise run test`, or `mise x --`).
"""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import launcher, tool_run, tracked_copy, trivy
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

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
) -> Callable[[], tuple[int, str, str]]:
    """Give a row the command, run in its tree with the real trivy.

    Returns:
        The runner: the status, standard output and standard error, out.

    """
    support.tool("trivy")
    as_task("lint:trivy")

    def ran() -> tuple[int, str, str]:
        monkeypatch.chdir(tmp_path)
        status = launcher.ended(lambda: trivy.main([]))
        out, err = capfd.readouterr()
        return status, out, err

    return ran


def test_an_untracked_dockerfile_is_not_scanned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
) -> None:
    """The checkout beside the tracked files never reaches the scanner (#86)."""
    as_task("lint:trivy")
    (tmp_path / "README.md").write_text("# x\n")
    track(tmp_path)
    toolbelt = tmp_path / ".org-toolbelt"
    toolbelt.mkdir()
    (toolbelt / "Dockerfile").write_text(UNHEALTHY)
    seen = []
    given: list[Path] = []

    copy = tool_run.run

    def run(command: list[str], stdin: bytes | None = None) -> int:
        if command[0] == "rsync":
            return copy(command, stdin=stdin)
        cache, scratch = Path(command[-2]), Path(command[-1])
        files = sorted(str(p.relative_to(scratch)) for p in scratch.rglob("*"))
        seen.append((command[:-2], list(cache.iterdir()), files))
        given.extend([cache, scratch])
        return 0

    monkeypatch.setattr(tool_run, "run", run)
    monkeypatch.chdir(tmp_path)
    assert launcher.ended(lambda: trivy.main([])) == 0
    flags = [
        "--scanners",
        "misconfig,secret",
        "--ignorefile",
        "",
        "--config",
        "",
        "--skip-check-update",
        "--skip-version-check",
        "--disable-telemetry",
        "--exit-code",
        "1",
        "--cache-dir",
    ]
    assert seen == [(["trivy", "fs", *flags], [], ["README.md"])]
    cache, scratch = given
    assert not cache.is_relative_to(scratch)
    assert [path for path in given if path.exists()] == []


def test_the_escape_is_not_honoured(
    tmp_path: Path, track: support.Track, scanned: Callable[[], tuple[int, str, str]]
) -> None:
    """The finding the tracked .trivyignore names is read, and trivy is red."""
    (tmp_path / "Dockerfile").write_text(UNHEALTHY)
    (tmp_path / ".trivyignore").write_text("DS-0026\n")
    track(tmp_path)
    status, out, err = scanned()
    assert status == EXIT_FINDING, err
    assert "DS-0026" in out


def test_a_repository_s_own_trivy_yaml_is_not_read(
    tmp_path: Path, track: support.Track, scanned: Callable[[], tuple[int, str, str]]
) -> None:
    """A severity floor above the one finding drops nothing (#3509)."""
    (tmp_path / "Dockerfile").write_text(UNHEALTHY)
    (tmp_path / "trivy.yaml").write_text("severity: [CRITICAL]\n")
    track(tmp_path)
    status, out, err = scanned()
    assert status == EXIT_FINDING, err
    assert "DS-0026" in out


def test_the_scan_is_judged_by_the_embedded_checks_and_downloads_none(
    tmp_path: Path, track: support.Track, scanned: Callable[[], tuple[int, str, str]]
) -> None:
    """The checks are the pinned binary's: no bundle fetched, none cached (#3509)."""
    (tmp_path / "Dockerfile").write_text(UNHEALTHY)
    track(tmp_path)
    status, _, err = scanned()
    assert status == EXIT_FINDING, err
    assert "Falling back to embedded checks" in err
    assert "cache does not exist" in err
    assert "Downloading the checks bundle" not in err


def test_the_scan_makes_no_version_check_and_sends_no_telemetry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    scanned: Callable[[], tuple[int, str, str]],
) -> None:
    """Trivy says it skipped the one request that carries both (#3509)."""
    (tmp_path / "Dockerfile").write_text(UNHEALTHY)
    track(tmp_path)
    monkeypatch.setenv("TRIVY_DEBUG", "true")
    status, _, err = scanned()
    assert status == EXIT_FINDING, err
    assert "Version check and telemetry are disabled, skipping request" in err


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
