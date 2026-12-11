"""Table tests for capability_boundary.py, lint:capability-boundary's command (#1911).

Each row plants workflows in a tree it tracks and calls the command's
`main` in this process, as the launcher ends it, asserting the exit
status and every line: each way a workflow stays inside the boundary
(not called, no grant, a grant only in prose, a first-token marker),
each way it breaches it (no marker, a marker only in prose), a lone
carriage return and a form feed, a file that is not UTF-8 and one
tracked but gone, each a refusal naming it. The command reads the
tracked workflows itself (#2706): a tree with none says it skipped,
and a workflow git does not track is not judged. And the usage error
and the help.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

from typing import TYPE_CHECKING

import pytest

from belt import capability_boundary, findings, launcher

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# The task that runs the command, whose name its findings carry (#1934).
TASK = "lint:capability-boundary"
CALLED = "on:\n  workflow_call:\n"
GRANT = "permissions:\n  id-token: write\n"
MARKER = "# capability-boundary: signs only; runs no caller step\n"
JOBS = "jobs:\n  a:\n    runs-on: ubuntu-26.04\n    steps:\n      - run: true\n"


def red(*files: str) -> list[str]:
    """Build the red message naming some workflows.

    Returns:
        Its lines.

    """
    named = "".join(f" {f}" for f in files)
    return [
        "lint:capability-boundary: workflow_call workflow holds id-token",
        f"  without a capability-boundary marker:{named}",
    ]


class Boundary:
    """A tracked tree of workflows; the boundary's verdict on it."""

    def __init__(self, tmp_path: Path, track: support.Track) -> None:
        """Make an empty workflows directory."""
        self.tree = tmp_path
        self.track = track
        (self.tree / ".github" / "workflows").mkdir(parents=True)

    def plant(self, name: str, text: str | bytes) -> str:
        """Write one workflow, untracked until `run`.

        Returns:
            Its path from the tree's top.

        """
        rel = f".github/workflows/{name}"
        path = self.tree / rel
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)
        return rel

    def run(self, capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
        """Track the tree, and run the command in it as the launcher ends it.

        Returns:
            The status, stdout and stderr.

        """
        self.track(self.tree)
        status = launcher.ended(lambda: capability_boundary.main([]))
        out, err = capfd.readouterr()
        return status, out, err


@pytest.fixture
def boundary(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Boundary:
    """Give each row its own tree, stood in as the task.

    Returns:
        The row's Boundary.

    """
    as_task(TASK)
    monkeypatch.chdir(tmp_path)
    return Boundary(tmp_path, track)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("on: push\n" + GRANT + JOBS, id="not called"),
        pytest.param(CALLED + JOBS, id="no grant"),
        pytest.param(
            CALLED + "# no id-token: write, ever\n" + JOBS, id="grant in a comment"
        ),
        pytest.param(
            CALLED + "x: 1 # id-token: write\n" + JOBS, id="grant after a hash"
        ),
        pytest.param(CALLED + GRANT + MARKER + JOBS, id="marked"),
        pytest.param(
            CALLED + GRANT + JOBS + "  #  " + MARKER[2:], id="marked, indented"
        ),
    ],
)
def test_inside_the_boundary_is_ok(
    text: str, boundary: Boundary, capfd: pytest.CaptureFixture[str]
) -> None:
    """Not called, no grant, a grant in prose, a marked signer: ok."""
    boundary.plant("wf.yml", text)
    assert boundary.run(capfd) == (0, "lint:capability-boundary: ok\n", "")


def test_breaches_are_red_and_named(
    boundary: Boundary, capfd: pytest.CaptureFixture[str]
) -> None:
    """No marker, or a marker only in prose: red, every file named."""
    bare = boundary.plant("bare.yml", CALLED + GRANT + JOBS)
    boundary.plant("clean.yml", CALLED + JOBS)
    prose = boundary.plant(
        "prose.yml",
        CALLED + GRANT + "# see the capability-boundary: rule\n" + JOBS,
    )
    tabbed = boundary.plant("tabbed.yml", "on:\n\tworkflow_call:\n\tid-token:\twrite\n")
    status, out, err = boundary.run(capfd)
    assert (status, out, err.splitlines()) == (1, "", red(bare, prose, tabbed))


def test_a_lone_carriage_return_ends_the_line(
    boundary: Boundary, capfd: pytest.CaptureFixture[str]
) -> None:
    """A lone CR is a line break, as YAML reads it: the grant after it is one."""
    rel = boundary.plant("cr.yml", "on:\n  workflow_call:\nx: '#'\rid-token: write\n")
    assert boundary.run(capfd) == (1, "", "".join(f"{line}\n" for line in red(rel)))


def test_a_form_feed_does_not_end_the_line(
    boundary: Boundary, capfd: pytest.CaptureFixture[str]
) -> None:
    """A form feed inside a line does not end it: the grant stays behind a `#`."""
    boundary.plant("ff.yml", "on:\n  workflow_call:\nx: '#'\fid-token: write\n")
    assert boundary.run(capfd) == (0, "lint:capability-boundary: ok\n", "")


def test_no_tracked_workflow_is_skipped_by_name(
    boundary: Boundary, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow git does not track: the command says it skipped (#2706)."""
    boundary.track(boundary.tree)
    boundary.plant("loose.yml", CALLED + GRANT + JOBS)
    assert capability_boundary.main([]) == 0
    assert capfd.readouterr() == (
        "lint:capability-boundary: no workflows, skipped\n",
        "",
    )


def test_only_the_tracked_workflows_are_judged(
    boundary: Boundary, capfd: pytest.CaptureFixture[str]
) -> None:
    """An untracked breach beside a tracked one is not named (#2706)."""
    bad = boundary.plant("sign.yaml", CALLED + GRANT + JOBS)
    boundary.track(boundary.tree)
    boundary.plant("loose.yml", CALLED + GRANT + JOBS)
    status = launcher.ended(lambda: capability_boundary.main([]))
    _out, err = capfd.readouterr()
    assert (status, err.splitlines()) == (1, red(bad))


def test_not_utf8_is_refused_by_name(
    boundary: Boundary, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow that is not UTF-8 is a refusal naming it, status 2."""
    rel = boundary.plant("bad.yml", b"on: \xff\n")
    boundary.track(boundary.tree)
    with pytest.raises(findings.RefusedError) as refused:
        capability_boundary.main([])
    error = refused.value
    assert (str(error), error.subject, error.status) == (
        "not UTF-8: byte 4 cannot be decoded",
        rel,
        2,
    )
    assert boundary.run(capfd) == (
        2,
        "",
        f"{TASK}: {rel}: not UTF-8: byte 4 cannot be decoded\n",
    )


def test_a_tracked_workflow_that_is_gone_is_refused_by_name(
    boundary: Boundary, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked, then removed from the tree: the read's own words, status 2."""
    rel = boundary.plant("gone.yml", CALLED)
    boundary.track(boundary.tree)
    (boundary.tree / rel).unlink()
    status = launcher.ended(lambda: capability_boundary.main([]))
    assert (status, capfd.readouterr()) == (
        2,
        ("", f"{TASK}: {rel}: [Errno 2] No such file or directory: '{rel}'\n"),
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes no argument: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        capability_boundary.main(["a.yml"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt capability-boundary [-h]",
        "belt capability-boundary: error: unrecognized arguments: a.yml",
    ]


def test_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """Its prog and its description (#1872)."""
    with pytest.raises(SystemExit) as ended:
        capability_boundary.main(["--help"])
    assert ended.value.code == 0
    said = " ".join(capfd.readouterr().out.split())
    assert said.startswith(
        "usage: belt capability-boundary [-h] Judge every tracked workflow "
    ), said
