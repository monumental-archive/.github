"""Table tests for installer_pinned.py, lint:installer-pinned's command (#1911).

Each row plants workflows in a tree it tracks and calls the command's
`main` in this process, as the launcher ends it, asserting the exit
status and every line: each way a workflow holds (no mise-action step, a
pin on each step, another action's version beside it, a step only in a
comment), each way a step falls short (no pin, a pin on another step or
in a comment, a version that is no pin), a tree of two versions, a file
that is not UTF-8 and one tracked but gone, each a refusal naming it.
The command reads the tracked workflows and action definitions itself
(#2706, #2970): a tree with none says it skipped, and a file git does
not track is not judged. And the usage error.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

from typing import TYPE_CHECKING

import pytest

from belt import findings, installer_pinned, launcher

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# The task that runs the command, whose name its findings carry (#1934).
TASK = "lint:installer-pinned"
STEP = "      - uses: jdx/mise-action@0123456789abcdef0123456789abcdef01234567\n"
PIN = "        with:\n          version: 2026.11.3\n"


def workflow(*steps: str) -> str:
    """Render a workflow whose one job holds these steps.

    Returns:
        The YAML text.

    """
    return "on: push\njobs:\n  a:\n    runs-on: ubuntu-26.04\n    steps:\n" + "".join(
        steps
    )


def red(*short: str) -> list[str]:
    """Build the red message naming each unpinned step by file and line.

    Returns:
        Its lines.

    """
    named = "".join(f" {s}" for s in short)
    return [
        f"lint:installer-pinned: mise-action without a mise version pin:{named}",
        "  the installer is a build input — an unpinned mise delivers",
        "  same-day releases straight into attested builds (v0.18.2 darwin leg)",
    ]


class Pinned:
    """A tracked tree of workflows; the installer pin's verdict on it."""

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
        status = launcher.ended(lambda: installer_pinned.main([]))
        out, err = capfd.readouterr()
        return status, out, err


@pytest.fixture
def pinned(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Pinned:
    """Give each row its own tree, stood in as the task.

    Returns:
        The row's Pinned.

    """
    as_task(TASK)
    monkeypatch.chdir(tmp_path)
    return Pinned(tmp_path, track)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("on: push\n", id="no step"),
        pytest.param(workflow(STEP, PIN), id="pinned"),
        pytest.param(
            workflow(STEP, '        with: {"version": "2026.11.3"}\n'), id="quoted"
        ),
        pytest.param(
            workflow(
                "      - uses:\tjdx/mise-action@v3\n",
                "        with:\n          version:\t2026.1.1",
            ),
            id="tabs, no final newline",
        ),
        pytest.param(
            workflow(STEP, PIN, "      - uses: other/action@v1\n", PIN),
            id="spare pins",
        ),
        pytest.param(
            workflow("      # - uses: jdx/mise-action@v3\n", "      - run: true\n"),
            id="step in a comment",
        ),
        pytest.param(
            workflow("      - run: true # uses: jdx/mise-action@v3\n"),
            id="step after a hash",
        ),
    ],
)
def test_holding_workflows_are_ok(
    text: str, pinned: Pinned, capfd: pytest.CaptureFixture[str]
) -> None:
    """No step, a pin per step, spare pins, a step in a comment: ok."""
    pinned.plant("wf.yml", text)
    assert pinned.run(capfd) == (0, "lint:installer-pinned: ok\n", "")


def test_each_unpinned_step_is_named_in_gits_order(
    pinned: Pinned, capfd: pytest.CaptureFixture[str]
) -> None:
    """No pin, a pin on another step or in a comment, a short one: each by line."""
    bare = pinned.plant("bare.yml", workflow(STEP))
    pinned.plant("clean.yml", workflow(STEP, PIN))
    few = pinned.plant("few.yml", workflow(STEP, PIN, STEP))
    prose = pinned.plant("prose.yml", workflow(STEP, "        # version: 2026.11.3\n"))
    short = pinned.plant(
        "short.yml", workflow(STEP, "        with:\n          version: 2026.1\n")
    )
    status, out, err = pinned.run(capfd)
    want = red(
        f"{bare}:6",
        f"{few}:9",
        f"{prose}:6",
        f"{short}:6",
    )
    assert (status, out, err.splitlines()) == (1, "", want)


@pytest.mark.parametrize(
    "inputs",
    [
        pytest.param("", id="no with"),
        pytest.param("        with:\n          install: false\n", id="no version"),
        pytest.param("        with:\n          version: 2026\n", id="a number"),
        pytest.param("        with:\n          version: 2026.1.1-rc\n", id="a tail"),
        pytest.param("        with:\n          version: latest\n", id="a word"),
    ],
)
def test_a_step_is_named_by_its_first_line(
    inputs: str, pinned: Pinned, capfd: pytest.CaptureFixture[str]
) -> None:
    """The step's line, not its `uses`: whatever its version is not (#3454)."""
    step = "      - name: tools\n        uses: jdx/mise-action@v3\n"
    rel = pinned.plant("wf.yml", workflow(step, inputs))
    status, out, err = pinned.run(capfd)
    assert (status, out, err.splitlines()) == (1, "", red(f"{rel}:6"))


def test_two_versions_of_mise_in_one_tree_are_refused(
    pinned: Pinned, capfd: pytest.CaptureFixture[str]
) -> None:
    """A bump that missed a quoted pin: each file, line and version (#3487)."""
    one = pinned.plant("a.yml", workflow(STEP, PIN))
    quoted = '        with:\n          version: "2026.11.2"\n'
    two = pinned.plant("b.yml", workflow(STEP, PIN, STEP, quoted))
    status, out, err = pinned.run(capfd)
    assert (status, out, err.splitlines()) == (
        1,
        "",
        [
            f"{TASK}: mise pinned at more than one version — a tree installs one:",
            f"  {one}:6: 2026.11.3",
            f"  {two}:6: 2026.11.3",
            f"  {two}:9: 2026.11.2",
            "  a partial bump: move every pin to the same version",
        ],
    )


def test_an_unpinned_step_does_not_hide_two_versions(
    pinned: Pinned, capfd: pytest.CaptureFixture[str]
) -> None:
    """Both refusals are said, and the unpinned step is no version (#3487)."""
    other = "        with:\n          version: 2026.11.2\n"
    rel = pinned.plant("a.yml", workflow(STEP, STEP, PIN, STEP, other))
    status, out, err = pinned.run(capfd)
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        *red(f"{rel}:6"),
        f"{TASK}: mise pinned at more than one version — a tree installs one:",
        f"  {rel}:7: 2026.11.3",
        f"  {rel}:10: 2026.11.2",
        "  a partial bump: move every pin to the same version",
    ]


def test_an_unpinned_step_beside_another_actions_version_is_red(
    pinned: Pinned, capfd: pytest.CaptureFixture[str]
) -> None:
    """Another action's `with.version` is no pin of mise's: the step's line (#3454)."""
    rel = pinned.plant(
        "wf.yml",
        workflow(
            STEP,
            "      - uses: other/action@v1\n",
            "        with:\n          version: 2024.1.1\n",
        ),
    )
    status, out, err = pinned.run(capfd)
    assert (status, out, err.splitlines()) == (1, "", red(f"{rel}:6"))


def test_a_composite_actions_step_is_judged(
    pinned: Pinned, capfd: pytest.CaptureFixture[str]
) -> None:
    """An action definition is held as a workflow is (#2970)."""
    pinned.plant("clean.yml", workflow(STEP, PIN))
    rel = ".github/actions/x/action.yml"
    action = pinned.tree / rel
    action.parent.mkdir(parents=True)
    action.write_text("runs:\n  using: composite\n  steps:\n" + STEP)
    status, out, err = pinned.run(capfd)
    want = red(f"{rel}:4")
    assert (status, out, err.splitlines()) == (1, "", want)


def test_no_tracked_workflow_is_skipped_by_name(
    pinned: Pinned, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow git does not track: the command says it skipped (#2706)."""
    pinned.track(pinned.tree)
    pinned.plant("loose.yml", workflow(STEP))
    assert installer_pinned.main([]) == 0
    assert capfd.readouterr() == (
        "lint:installer-pinned: no workflows or actions, skipped\n",
        "",
    )


def test_only_the_tracked_workflows_are_judged(
    pinned: Pinned, capfd: pytest.CaptureFixture[str]
) -> None:
    """An untracked short workflow beside a tracked one is not named (#2706)."""
    bad = pinned.plant("bad.yaml", workflow(STEP))
    pinned.track(pinned.tree)
    pinned.plant("loose.yml", workflow(STEP))
    status = launcher.ended(lambda: installer_pinned.main([]))
    _out, err = capfd.readouterr()
    assert (status, err.splitlines()) == (1, red(f"{bad}:6"))


def test_not_utf8_is_refused_by_name(
    pinned: Pinned, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow that is not UTF-8 is a refusal naming it, status 2."""
    rel = pinned.plant("bad.yml", b"on: \xff\n")
    pinned.track(pinned.tree)
    with pytest.raises(findings.RefusedError) as refused:
        installer_pinned.main([])
    error = refused.value
    assert (str(error), error.subject, error.status) == (
        "not UTF-8: byte 4 cannot be decoded",
        rel,
        2,
    )
    assert pinned.run(capfd) == (
        2,
        "",
        f"{TASK}: {rel}: not UTF-8: byte 4 cannot be decoded\n",
    )


def test_a_tracked_workflow_that_is_gone_is_refused_by_name(
    pinned: Pinned, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked, then removed from the tree: the read's own words, status 2."""
    rel = pinned.plant("gone.yml", workflow(STEP))
    pinned.track(pinned.tree)
    (pinned.tree / rel).unlink()
    status = launcher.ended(lambda: installer_pinned.main([]))
    assert (status, capfd.readouterr()) == (
        2,
        ("", f"{TASK}: {rel}: [Errno 2] No such file or directory: '{rel}'\n"),
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes no argument: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        installer_pinned.main(["a.yml"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt installer-pinned [-h]",
        "belt installer-pinned: error: unrecognized arguments: a.yml",
    ]
