"""lint:citation on the canon's own sources (#1911, #2706).

The sources are this repository's own REUSE.toml, .badge-states and
CITATION.cff, read from its tracked tree, so the agreeing row is the
canon's real render. Each row plants them in a tracked tree, stands in
it, and calls the command's `main` in this process, ended as the
launcher ends it. The command's own rows are
tests/unit/test_citation_check.py's.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

import subprocess
import tempfile
from typing import TYPE_CHECKING

import pytest

from belt import citation_check, decoded, launcher, project_licence
from tests.repo import support as repo_support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:citation"
AGREES = "lint:citation: CITATION.cff agrees with REUSE.toml\n"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def source(name: str) -> str:
    """Read one of this repository's citation sources.

    Returns:
        Its text.

    """
    return (repo_support.CANON / name).read_text()


@pytest.fixture
def planted(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> Callable[[dict[str, str]], None]:
    """Stand each row in a repository tracking the files it plants.

    Returns:
        The planter.

    """
    environ = env(tmp_path / ".home")

    def plant(files: dict[str, str]) -> None:
        for name, text in files.items():
            (tmp_path / name).write_text(text)
        for args in (["init", "-q"], ["add", "-A"]):
            subprocess.run(["git", *args], cwd=tmp_path, env=environ, check=True)
        monkeypatch.chdir(tmp_path)

    return plant


def sources(citation: str) -> dict[str, str]:
    """Name the canon's sources beside a citation.

    Returns:
        The files to plant.

    """
    return {
        "REUSE.toml": source("REUSE.toml"),
        ".badge-states": source(".badge-states"),
        "CITATION.cff": citation,
    }


def run(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command as the launcher ends it.

    Returns:
        Its status, stdout and stderr.

    """
    status = launcher.ended(lambda: citation_check.main([]))
    out, err = capfd.readouterr()
    return status, out, err


def test_agreeing_citation_is_ok(
    planted: Callable[[dict[str, str]], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """The canon's own citation against its own sources: ok."""
    planted(sources(source("CITATION.cff")))
    assert run(capfd) == (0, AGREES, "")


def test_drift_is_red_with_its_diff(
    planted: Callable[[dict[str, str]], None],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """A derived field edited by hand: the diff, the finding, nothing left."""
    scratch = tmp_path_factory.mktemp("scratch")
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    drifted = source("CITATION.cff").replace("license: 0BSD", "license: MIT")
    planted(sources(drifted))
    status, out, err = run(capfd)
    diff = out.splitlines()
    assert (status, err) == (
        1,
        (
            "lint:citation: CITATION.cff drifted from its sources — edit"
            " REUSE.toml (or the human fields) and run fix:citation\n"
        ),
    )
    assert diff[0].split("\t")[0] == "--- CITATION.cff"
    assert "-license: MIT" in diff
    assert "+license: 0BSD" in diff
    assert list(scratch.iterdir()) == []


def test_an_undecided_licence_is_red_with_the_refusal(
    planted: Callable[[dict[str, str]], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """Several expressions and no `.badge-states` line: the refusal is red (#2496)."""
    planted({"REUSE.toml": source("REUSE.toml"), "CITATION.cff": "x\n"})
    names = sorted(
        set(
            project_licence.expressions(
                decoded.load_toml(source("REUSE.toml").encode())
            )
        )
    )
    assert run(capfd) == (
        1,
        "",
        "".join([
            "lint:citation: REUSE.toml names several licence expressions:\n",
            *(f"  {name}\n" for name in names),
            f"  {project_licence.DECLARE}\n",
        ]),
    )


def test_a_git_dir_naming_another_repository_moves_nothing(
    planted: Callable[[dict[str, str]], None],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
    env: support.Env,
) -> None:
    """A hook's GIT_DIR naming another repository moves nothing (#2013)."""
    planted(sources(source("CITATION.cff")))
    other = tmp_path_factory.mktemp("other")
    subprocess.run(
        ["git", "init", "-q"], cwd=other, env=env(other / ".home"), check=True
    )
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert run(capfd) == (0, AGREES, "")
