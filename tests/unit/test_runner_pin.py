"""Table tests for lint:runner-pin, belt/runner_pin.py (#1911, #2706).

Each row plants workflows and templates in a tree it tracks, calls the
command's `main` there, ended as the launcher ends it, and asserts the
exit status and every line of the message: pinned labels (plain,
suffixed, quoted, commented), a matrix indirection, an expression that
is not one, an unpinned literal, an empty value, a list and a group
judged by label, a floating label reaching runs-on through a matrix
include, one in a script, by its own line, one in a YAML or a shell
comment (not counted), two floating lines (the first named), a carriage
return, the order across workflows and templates, a file that is not
UTF-8, a tracked file gone from the disk, and an argument it does not
take. With nothing tracked, or a workflow git does not track, it skips.
"""

from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, runner_pin

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# The task that runs the command, whose name its findings carry (#1934).
TASK = "lint:runner-pin"
OK = ["lint:runner-pin: every runs-on pinned or matrix-indirected, no floating labels"]
SKIPPED = ["lint:runner-pin: no workflows, skipped"]
TAIL = [
    "  pin every runs-on to a named image version (ubuntu-24.04, not",
    "  ubuntu-latest) — Renovate rolls named pins as visible diffs;",
    "  a floating label migrates with no diff at all (#290).",
]


def job(runs_on: str) -> str:
    """Write a workflow with one job on a runner.

    Returns:
        Its text.

    """
    return f"jobs:\n  a:\n    runs-on: {runs_on}\n    steps:\n      - run: true\n"


def red(*offences: str) -> list[str]:
    """Build the red message naming some offences.

    Returns:
        Its lines.

    """
    listed = "".join(f" {o}" for o in offences)
    return [f"{TASK}: floating or unpinned runner labels:{listed}", *TAIL]


class Planted:
    """A tree of workflows and templates, the command run in it."""

    def __init__(self, tree: Path, track: support.Track) -> None:
        """Make the row's tree a repository, with nothing tracked yet."""
        self.tree = tree
        self.track = track
        track(tree)

    def plant(self, rel: str, text: str | bytes, *, tracked: bool = True) -> str:
        """Write one file, tracked unless asked otherwise.

        Returns:
            Its path from the tree's top.

        """
        path = self.tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)
        if tracked:
            self.track(self.tree)
        return rel

    def flow(self, name: str, text: str | bytes) -> str:
        """Write one tracked workflow.

        Returns:
            Its path from the tree's top.

        """
        return self.plant(f".github/workflows/{name}", text)

    @staticmethod
    def run() -> int:
        """Run the command in the tree, ended as the launcher ends it.

        Returns:
            Its status.

        """
        return launcher.ended(lambda: runner_pin.main([]))


@pytest.fixture
def planted(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Planted:
    """Give each row its own tree, entered, under the task's name.

    Returns:
        The row's Planted.

    """
    as_task(TASK)
    monkeypatch.chdir(tmp_path)
    return Planted(tmp_path, track)


def test_nothing_tracked_is_skipped_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """No workflow and no template: the task's own skip line, and 0."""
    assert planted.run() == 0
    assert capfd.readouterr() == ("lint:runner-pin: no workflows, skipped\n", "")


def test_an_untracked_workflow_is_no_workflow(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow git does not track: still skipped, never read."""
    planted.plant(".github/workflows/ci.yml", job("ubuntu-latest"), tracked=False)
    assert planted.run() == 0
    assert capfd.readouterr() == ("lint:runner-pin: no workflows, skipped\n", "")


def test_a_template_alone_is_checked(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Templates and no workflow: checked, not skipped."""
    planted.plant("workflow-templates/a.yml", job("ubuntu-24.04-arm"))
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, out.splitlines(), err) == (0, OK, "")


@pytest.mark.parametrize(
    "value",
    [
        "ubuntu-24.04",
        "ubuntu-24.04-arm",
        "macos-15-intel",
        '"ubuntu-26.04"',
        "'windows-2025'",
        "ubuntu-24.04 # the named pin",
        "[ubuntu-24.04]",
        "${{ matrix.os }}",
        "${{matrix.runner}}",
        "${{ fromJSON(matrix.runner) }}",
    ],
)
def test_pinned_values_are_clean(
    planted: Planted, value: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """Pinned literals, suffixed, quoted or commented: clean."""
    planted.flow("ci.yml", job(value))
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, out.splitlines(), err) == (0, OK, "")


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        ("self-hosted", "self-hosted"),
        ("Ubuntu-24.04", "Ubuntu-24.04"),
        ("ubuntu-24.04 extra", "ubuntu-24.04 extra"),
        ("${{ inputs.runner }}", "${{ inputs.runner }}"),
        ("${{ matrix }}", "${{ matrix }}"),
        ("${{ matrix.os }} extra", "${{ matrix.os }} extra"),
        ("ubuntu-24.04# no blank", "ubuntu-24.04# no blank"),
        ("", ""),
        ("# just a comment", ""),
    ],
)
def test_unpinned_values_are_red(
    planted: Planted, value: str, shown: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A literal with no version, or an expression that is no matrix one."""
    rel = planted.flow("ci.yml", job(value))
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == runner_pin.EXIT_RED
    assert err.splitlines() == red(f"{rel}(runs-on: {shown})")


@pytest.mark.parametrize(
    ("value", "labels"),
    [
        pytest.param("[ubuntu-24.04, self-hosted, x]", ["self-hosted", "x"], id="list"),
        pytest.param(
            "\n      - ubuntu-24.04\n      - self-hosted",
            ["self-hosted"],
            id="block list",
        ),
        pytest.param(
            "\n      group: big\n      labels: x", ["x"], id="group and label"
        ),
        pytest.param(
            "\n      group: big\n      labels: [ubuntu-24.04, x, y]",
            ["x", "y"],
            id="group and labels",
        ),
        pytest.param(
            "\n      group: big", ["a group with no labels"], id="group alone"
        ),
    ],
)
def test_a_list_and_a_group_runs_on_are_judged_by_label(
    planted: Planted,
    value: str,
    labels: list[str],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each unpinned label is named, in every form; a group alone names none (#3454)."""
    rel = planted.flow("ci.yml", job(value))
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == runner_pin.EXIT_RED
    assert err.splitlines() == red(*(f"{rel}(runs-on: {label})" for label in labels))


def test_a_crlf_workflow_reads_as_lf(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A CRLF line ends at its line break, so its value is the pin."""
    planted.flow("ci.yml", "jobs:\n  a:\n    runs-on: ubuntu-24.04\r\n")
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out == (
        "lint:runner-pin: every runs-on pinned or matrix-indirected, no floating"
        " labels\n"
    )


def test_a_matrix_include_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """ubuntu-latest reaching runs-on through a matrix: the first line named."""
    planted.flow(
        "ci.yml",
        "jobs:\n  a:\n    strategy:\n      matrix:\n"
        "        os: [ubuntu-latest, windows-latest]\n"
        "        also: macos-latest\n"
        "    runs-on: ${{ matrix.os }}\n",
    )
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == runner_pin.EXIT_RED
    assert err.splitlines() == red(
        ".github/workflows/ci.yml(floating label: 5:ubuntu-latest)"
    )


def test_a_comment_is_not_a_label(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A comment line naming ubuntu-latest: not counted."""
    planted.flow(
        "ci.yml", "# never ubuntu-latest\n   # nor macos-latest\n" + job("ubuntu-24.04")
    )
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, out.splitlines(), err) == (0, OK, "")


def test_a_label_in_a_comment_beside_a_value_is_not_a_label(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A YAML comment that ends a line is no scalar: not counted (#3454)."""
    planted.flow("ci.yml", job("ubuntu-24.04 # was ubuntu-latest"))
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, out.splitlines(), err) == (0, OK, "")


def test_a_trailing_comment_still_counts(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A label before a comment on the same line is a float."""
    planted.flow(
        "ci.yml", job("ubuntu-24.04") + "      - run: echo ubuntu-latest # no\n"
    )
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == runner_pin.EXIT_RED
    assert err.splitlines() == red(
        ".github/workflows/ci.yml(floating label: 6:echo ubuntu-latest)"
    )


@pytest.mark.parametrize(
    ("run", "shown"),
    [
        pytest.param(
            "|\n          echo one\n            echo macos-latest\n",
            "8:  echo macos-latest",
            id="literal",
        ),
        pytest.param(
            ">-\n          echo one\n          ubuntu-latest\n",
            "7:echo one ubuntu-latest",
            id="folded",
        ),
        pytest.param(
            "|\n          # ubuntu-latest\n          echo windows-latest # no\n",
            "8:echo windows-latest # no",
            id="after a shell comment",
        ),
    ],
)
def test_a_label_in_a_run_block_is_named_by_its_own_line(
    planted: Planted, run: str, shown: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A literal line is its own, a folded one the first body line (#3454)."""
    rel = planted.flow("ci.yml", job("ubuntu-24.04") + f"      - run: {run}")
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == runner_pin.EXIT_RED
    assert err.splitlines() == red(f"{rel}(floating label: {shown})")


def test_a_shell_comment_in_a_run_block_is_not_a_label(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A comment line of a script reaches no runs-on: not counted (#3454)."""
    planted.flow(
        "ci.yml",
        job("ubuntu-24.04")
        + "      - run: |\n          # ubuntu-latest\n            # macos-latest\n"
        "          true\n",
    )
    status = planted.run()
    out, err = capfd.readouterr()
    assert (status, out.splitlines(), err) == (0, OK, "")


def test_a_hash_outside_a_script_is_no_comment(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """An action's input named `run` is no script: its every line is judged."""
    rel = planted.flow(
        "ci.yml",
        job("ubuntu-24.04")
        + "      - uses: x/y@v1\n        with:\n          run: '# ubuntu-latest'\n",
    )
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == runner_pin.EXIT_RED
    assert err.splitlines() == red(f"{rel}(floating label: 8:# ubuntu-latest)")


def test_a_reusable_workflow_caller_names_no_runner(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A job with no `runs-on` is passed over, and the job after it is judged."""
    rel = planted.flow(
        "ci.yml", "jobs:\n  c:\n    uses: x/y/z.yml@v1\n  a:\n    runs-on: x\n"
    )
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == runner_pin.EXIT_RED
    assert err.splitlines() == red(f"{rel}(runs-on: x)")


def test_a_wrong_shape_is_refused_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A label that is no string is refused, naming its file, exit 2."""
    rel = planted.flow("ci.yml", job("[1]"))
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == runner_pin.EXIT_ERROR
    assert err.startswith(f"{TASK}: {rel}: runs-on[0]"), err


def test_the_order_is_workflows_then_templates(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Workflows then templates, each in git's order, each runs-on before its float."""
    three = planted.plant("workflow-templates/a.yaml", job("y"))
    one = planted.flow("a.yml", job("ubuntu-latest"))
    two = planted.flow("b.yml", job("x"))
    planted.flow("ok.yaml", job("ubuntu-26.04"))
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == runner_pin.EXIT_RED
    assert err.splitlines() == red(
        f"{one}(runs-on: ubuntu-latest)",
        f"{one}(floating label: 3:ubuntu-latest)",
        f"{two}(runs-on: x)",
        f"{three}(runs-on: y)",
    )


def test_not_utf8_is_refused_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow that is not UTF-8 is refused by name, exit 2."""
    rel = planted.flow("ci.yml", b"jobs: \xff\n")
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == runner_pin.EXIT_ERROR
    assert err == f"{TASK}: {rel}: not UTF-8: byte 6 cannot be decoded\n"


def test_a_missing_file_is_refused_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tracked file gone from the disk is refused by name, exit 2."""
    rel = planted.plant("workflow-templates/gone.yml", job("ubuntu-24.04"))
    (planted.tree / rel).unlink()
    status = planted.run()
    _out, err = capfd.readouterr()
    assert status == runner_pin.EXIT_ERROR
    assert err == f"{TASK}: {rel}: [Errno 2] No such file or directory: '{rel}'\n"


def test_the_refusal_carries_its_file_and_status(planted: Planted) -> None:
    """The read refusal is raised where it is found: subject, words, status."""
    rel = planted.flow("ci.yml", b"jobs: \xff\n")
    with pytest.raises(findings.RefusedError) as refused:
        runner_pin.main([])
    assert (refused.value.subject, str(refused.value), refused.value.status) == (
        rel,
        "not UTF-8: byte 6 cannot be decoded",
        runner_pin.EXIT_ERROR,
    )


def test_an_argument_is_a_usage_error(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """It takes no file: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        runner_pin.main([".github/workflows/ci.yml"])
    _out, err = capfd.readouterr()
    assert ended.value.code == 2
    assert err.startswith("usage: belt runner-pin "), err
    assert (
        err.splitlines()[-1]
        == "belt runner-pin: error: unrecognized arguments: .github/workflows/ci.yml"
    )
