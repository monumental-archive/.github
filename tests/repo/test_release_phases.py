"""lint:release-phases on the canon's own orchestrators (#349, #1280, #2397).

The rules' rows are tests/unit/test_release_phases.py's, on planted
graphs. These rows read the canon's real publish.yml and continuous.yml
from its tree, so the orchestrators and the lint cannot drift apart:
each passes as it ships, and each red row is a real graph with one edge
cut. One row runs the task's own file, a red graph end to end.
"""

import re
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import launcher, release_phases
from tests.repo import support as repo_support
from tests.support.release_phases import (
    CONTINUOUS,
    PUBLISH,
    STREAM,
    STREAM_RED,
    fixture_graph,
    intact,
    planted,
    red,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

TASK = "lint:release-phases"
INTACT = r"lint:release-phases: {}: \d+ jobs, barrier intact"
FLOWS = repo_support.CANON / ".github" / "workflows"
# The canon's own graphs, read by the rows that judge them.
REAL_PUBLISH = FLOWS / "publish.yml"
REAL_CONTINUOUS = FLOWS / "continuous.yml"


@pytest.fixture
def judged(
    tmp_path: Path,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Callable[[str, str], tuple[int, list[str], list[str]]]:
    """Give a row the helper's verdict on one planted orchestrator.

    Returns:
        The judge: it plants `text` as `name`, tracks the tree, and
        calls the helper there, ended as the launcher ends it.

    """
    as_task(TASK)
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)

    def judge(text: str, name: str) -> tuple[int, list[str], list[str]]:
        (tmp_path / name).write_text(text)
        track(tmp_path)
        status = launcher.ended(lambda: release_phases.main([]))
        out, err = capfd.readouterr()
        return status, out.splitlines(), err.splitlines()

    return judge


@pytest.mark.parametrize(
    ("name", "real"),
    [
        pytest.param(PUBLISH, REAL_PUBLISH, id="the canon's publish graph"),
        pytest.param(CONTINUOUS, REAL_CONTINUOUS, id="the canon's stream graph"),
    ],
)
def test_the_canons_barriers_pass(
    judged: Callable[[str, str], tuple[int, list[str], list[str]]],
    name: str,
    real: Path,
) -> None:
    """Each graph as it ships is clean; it grows, so its count is any count."""
    status, out, err = judged(real.read_text(), name)
    assert status == 0, "\n".join(err)
    assert re.fullmatch(INTACT.format(re.escape(name)), "\n".join(out)), out
    assert err == []


def test_the_canons_level_job_without_doi_is_red(
    judged: Callable[[str, str], tuple[int, list[str], list[str]]],
) -> None:
    """The real publish graph, the level job's doi edge dropped."""
    text = planted(
        "      - vsa-extension-images\n      - doi\n",
        "      - vsa-extension-images\n",
        REAL_PUBLISH.read_text(),
    )
    assert judged(text, PUBLISH) == (
        1,
        [],
        red(
            "level cannot reach attest job doi through needs"
            " — the levels would be re-judged before it finishes (#2397)"
        ),
    )


def test_the_canons_stream_tag_job_without_sign_is_red(
    judged: Callable[[str, str], tuple[int, list[str], list[str]]],
) -> None:
    """The real stream graph, the tag job's sign edge dropped.

    The level job follows `sign` only through `tag`, so the same cut
    takes the signer out from behind it and both rules name it.
    """
    text = planted(
        "      - assemble\n      - commit-point\n      - sign\n",
        "      - assemble\n      - commit-point\n",
        REAL_CONTINUOUS.read_text(),
    )
    status, out, err = judged(text, CONTINUOUS)
    assert status == 1
    assert out == []
    assert err == red(
        STREAM_RED,
        "level cannot reach attest job sign through needs"
        " — the levels would be re-judged before it finishes (#2397)",
        name=CONTINUOUS,
    )


@pytest.mark.parametrize(
    ("old", "new", "job"),
    [
        pytest.param(
            "      - build-extension-images\n      - commit-point\n      - attach\n",
            "      - build-extension-images\n      - commit-point\n",
            "tag-extension-images",
            id="the pgrx tag job",
        ),
        pytest.param(
            "      - assemble-oci\n      - commit-point\n      - attach\n",
            "      - assemble-oci\n      - commit-point\n",
            "tag-image",
            id="the oci-image tag job",
        ),
    ],
)
def test_the_canons_tag_jobs_without_attach_are_red(
    judged: Callable[[str, str], tuple[int, list[str], list[str]]],
    old: str,
    new: str,
    job: str,
) -> None:
    """The real publish graph, one tag job's attach edge dropped."""
    text = planted(old, new, REAL_PUBLISH.read_text())
    status, out, err = judged(text, PUBLISH)
    assert status == 1
    assert out == []
    assert err == red(
        f"tag job {job} calls tag-images.yml without needing attach"
        " — a registry tag is the last thing a release does (#1280)"
    )


def test_a_red_graph_is_red_through_the_task(
    tmp_path: Path,
    env: support.Env,
    track: support.Track,
    task_run: repo_support.TaskRunner,
) -> None:
    """The task's one belt start judges each tracked orchestrator."""
    flows = tmp_path / ".github" / "workflows"
    flows.mkdir(parents=True)
    (tmp_path / PUBLISH).write_text(fixture_graph("commit-point"))
    (tmp_path / CONTINUOUS).write_text(
        fixture_graph("commit-point", "sign", graph=STREAM)
    )
    track(tmp_path)
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=tmp_path,
        env=env(ORG_BELT_DIR=str(repo_support.MISE), ORG_PYTHON=sys.executable)
        | as_mise.env,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 1
    assert done.stdout.splitlines() == intact(7, CONTINUOUS)
    assert done.stderr.splitlines() == red(
        "tag job tag-extension-images calls tag-images.yml without needing"
        " attach — a registry tag is the last thing a release does (#1280)"
    )
