"""lint:trivy scans a copy of the tracked files, its escapes refused (#86, #2415).

In CI the shared workflows check the canon out INTO the workspace, and
trivy walks directories rather than tracked files, so every
repository's gate scanned the belt's own Dockerfiles and failed on
findings whose `.trivyignore` then lived in the canon. belt/trivy.py
copies the tracked set into a scratch tree (belt/tracked_copy.py) and
points trivy there. trivy also reads an escape beside what it scans, a
`.trivyignore`; the command refuses it with `--ignorefile ""`.

The rows call the command's `main` in this process, in a tree they
track: trivy is started once, its arguments the task's, on a scratch
tree holding the tracked files and not an untracked Dockerfile beside
them (the start recorded, as the scratch tree stands when trivy would
read it); and with the belt's real trivy, a tracked escape over the
one finding it names is not honoured. One row runs the real trivy: two
at once, on parallel workers, share trivy's one cache. That row runs
under the belt's tools (`mise run test`, or `mise x --`).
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

    copy = tool_run.run

    def run(command: list[str], stdin: bytes | None = None) -> int:
        if command[0] == "rsync":
            return copy(command, stdin=stdin)
        scratch = Path(command[-1])
        files = sorted(str(p.relative_to(scratch)) for p in scratch.rglob("*"))
        seen.append((command[:-1], files))
        return 0

    monkeypatch.setattr(tool_run, "run", run)
    monkeypatch.chdir(tmp_path)
    assert launcher.ended(lambda: trivy.main([])) == 0
    flags = ["--scanners", "misconfig,secret", "--ignorefile", "", "--exit-code", "1"]
    assert seen == [(["trivy", "fs", *flags], ["README.md"])]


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


def test_help_names_the_command_and_its_rule(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` is the usage and the rule, the module's first line."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        trivy.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr().out == (
        "usage: belt trivy [-h]\n\n"
        "lint:trivy: misconfiguration and committed-secret scan of the tracked"
        " files.\n\n"
        "options:\n  -h, --help  show this help message and exit\n"
    )
