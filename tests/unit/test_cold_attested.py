"""Table tests for cold_attested.py, lint:cold-attested's command (#117, #1934, #1911).

Each row of CASES plants workflows in a tree it tracks and asserts the
exit status and every line the lint prints, one row per branch of the
marker rules: a marked cache, an unmarked one, a marker on a step with
no cache, a marker a blank line or another line ends, a marker at
another indent, prose naming the marker below a block's first line,
the two cache-by-default shapes with and without `cache: false`, a
step closed by a dedent or by the next file, a nested list item that
is not a step, a commented-out cache, and an empty file. Each finding
is its own refusal, its own line, in the order found. Every row calls
the command's `main` in this process, as the launcher ends it. The
command reads the tracked workflows itself, in git's order (#2706): a
tree with none says it skipped, and a workflow git does not track is
not read. A missing and a non-UTF-8 workflow are refusals naming the
file. Every row asserts the whole of each stream: a red row scored on
exit alone can pass for the wrong reason.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

from typing import TYPE_CHECKING

import pytest

from belt import cold_attested, findings, launcher

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# The task that runs the command, whose name its findings carry (#1934).
TASK = "lint:cold-attested"
HEAD = "on: push\njobs:\n  a:\n    runs-on: ubuntu-26.04\n    steps:\n"
MARK = "      # unattested-path: a dev cache, nothing here is signed\n"
CACHE = "      - uses: actions/cache@v5\n        with:\n          path: x\n"
CHECKOUT = "      - uses: actions/checkout@v6\n"
SETUP = "      - uses: actions/setup-go@v7\n"
MISE = "      - uses: jdx/mise-action@v4\n"
OFF = "        with:\n          cache: false\n"
WF = ".github/workflows"
CLEAN = [cold_attested.CLEAN]


def red(*found: tuple[str, str]) -> list[str]:
    """Build the lines some findings print.

    Returns:
        One line per finding, `<task>: <file>:<line>: <message>`.

    """
    return [f"{TASK}: {where}: {message}" for where, message in found]


def default(kind: str) -> str:
    """Name the cache-by-default message for one shape.

    Returns:
        The message.

    """
    return cold_attested.DEFAULT.format(kind)


# name -> (files in order, status, stdout lines, stderr lines)
CASES: dict[str, tuple[dict[str, str], int, list[str], list[str]]] = {
    "a marked cache is clean": (
        {"a.yml": HEAD + CHECKOUT + MARK + CACHE},
        0,
        CLEAN,
        [],
    ),
    "an unmarked cache is red at its uses line": (
        {"a.yml": HEAD + CHECKOUT + CACHE},
        1,
        [],
        red((f"{WF}/a.yml:7", cold_attested.NO_MARKER)),
    ),
    "a marker on a step with no cache is red at the step": (
        {"a.yml": HEAD + MARK + CHECKOUT},
        1,
        [],
        red((f"{WF}/a.yml:7", cold_attested.NO_CACHE)),
    ),
    "a marker a blank line ends introduces no step": (
        {"a.yml": HEAD + MARK + "\n" + CACHE},
        1,
        [],
        red(
            (f"{WF}/a.yml:6", cold_attested.NO_STEP),
            (f"{WF}/a.yml:8", cold_attested.NO_MARKER),
        ),
    ),
    "a marker another line ends introduces no step": (
        {"a.yml": HEAD + CHECKOUT + "        with:\n" + MARK + "          x: y\n"},
        1,
        [],
        red((f"{WF}/a.yml:8", cold_attested.NO_STEP)),
    ),
    "a marker at another indent introduces no step": (
        {"a.yml": HEAD + "    " + MARK + CACHE},
        1,
        [],
        red(
            (f"{WF}/a.yml:6", cold_attested.NO_STEP),
            (f"{WF}/a.yml:7", cold_attested.NO_MARKER),
        ),
    ),
    "prose below a block's first line is no marker": (
        {"a.yml": HEAD + "      # Why:\n" + MARK + CACHE},
        1,
        [],
        red((f"{WF}/a.yml:8", cold_attested.NO_MARKER)),
    ),
    "a setup step that says cache: false is clean": (
        {"a.yml": HEAD + SETUP + OFF + MISE + OFF},
        0,
        CLEAN,
        [],
    ),
    "a setup step left at its default is red": (
        {"a.yml": HEAD + SETUP + CHECKOUT},
        1,
        [],
        red((f"{WF}/a.yml:6", default("actions/setup-*"))),
    ),
    "a mise-action step left at its default is red": (
        {"a.yml": HEAD + MISE},
        1,
        [],
        red((f"{WF}/a.yml:6", default("mise-action"))),
    ),
    "a marked setup step is clean": (
        {"a.yml": HEAD + MARK + SETUP},
        0,
        CLEAN,
        [],
    ),
    "a dedent closes the step": (
        {"a.yml": HEAD + SETUP + "  b:\n    runs-on: x\n"},
        1,
        [],
        red((f"{WF}/a.yml:6", default("actions/setup-*"))),
    ),
    "a nested list item is not a step": (
        {"a.yml": HEAD + MARK + CACHE + "          - name: x\n"},
        0,
        CLEAN,
        [],
    ),
    "a commented-out cache declares nothing": (
        {"a.yml": HEAD + "      # - uses: actions/cache@v5\n\n" + CHECKOUT},
        0,
        CLEAN,
        [],
    ),
    "the next file closes the last one's step, named in its file": (
        {"a.yml": HEAD + MISE, "b.yaml": HEAD + CHECKOUT},
        1,
        [],
        red((f"{WF}/a.yml:6", default("mise-action"))),
    ),
    "an empty file is read as no lines": (
        {"a.yml": HEAD + MARK + CACHE, "b.yml": ""},
        0,
        CLEAN,
        [],
    ),
    "a marker at a file's end is dropped with its file": (
        {"a.yml": HEAD + CHECKOUT + MARK, "b.yml": HEAD + CHECKOUT},
        0,
        CLEAN,
        [],
    ),
    # The leg's survivors (#1872).
    "a tab is no indent, so a step behind one is at column 0": (
        {"a.yml": HEAD + MARK + "\t     - uses: actions/cache@v5\n"},
        1,
        [],
        red(
            (f"{WF}/a.yml:6", cold_attested.NO_STEP),
            (f"{WF}/a.yml:7", cold_attested.NO_MARKER),
        ),
    ),
    "a key at the step's own indent closes the step": (
        {"a.yml": HEAD + MISE + "      Xy: 1\n" + OFF},
        1,
        [],
        red((f"{WF}/a.yml:6", default("mise-action"))),
    ),
    "a dedent closes a marked step before its own line is read": (
        {"a.yml": HEAD + MARK + CACHE + "    uses: actions/cache@v5\n"},
        1,
        [],
        red((f"{WF}/a.yml:10", cold_attested.NO_MARKER)),
    ),
    "a marker on a file's first line authorises its step": (
        {"a.yml": MARK + CACHE},
        0,
        CLEAN,
        [],
    ),
    "a blank first line is no marker": (
        {"a.yml": "\n" + HEAD + CHECKOUT},
        0,
        CLEAN,
        [],
    ),
    "a marker after blank lines starts its own block": (
        {"a.yml": HEAD + CHECKOUT + "\n\n" + MARK + CACHE},
        0,
        CLEAN,
        [],
    ),
    "a marker after another comment block ended starts its own": (
        {"a.yml": HEAD + "      # a note\n" + CHECKOUT + MARK + CACHE + "\n"},
        0,
        CLEAN,
        [],
    ),
    "a marker a line that is not a step ends introduces no step": (
        {"a.yml": "# unattested-path: x\non: push\n"},
        1,
        [],
        red((f"{WF}/a.yml:1", cold_attested.NO_STEP)),
    ),
    "a carriage return is a blank": (
        {"a.yml": HEAD + MARK + "\r\n" + CACHE},
        1,
        [],
        red(
            (f"{WF}/a.yml:6", cold_attested.NO_STEP),
            (f"{WF}/a.yml:8", cold_attested.NO_MARKER),
        ),
    ),
}


class ColdAttested:
    """A tracked tree of workflows; the lint's verdict on it."""

    def __init__(self, tmp_path: Path, track: support.Track) -> None:
        """Make an empty workflows directory."""
        self.tree = tmp_path
        self.track = track
        (self.tree / WF).mkdir(parents=True)

    def plant(self, files: dict[str, str]) -> None:
        """Write workflows, untracked until `run`."""
        for name, text in files.items():
            (self.tree / WF / name).write_text(text)

    def run(
        self, capfd: pytest.CaptureFixture[str]
    ) -> tuple[int, list[str], list[str]]:
        """Track the tree, and run the command in it as the launcher ends it.

        Returns:
            The status, then stdout's and stderr's lines.

        """
        self.track(self.tree)
        status = launcher.ended(lambda: cold_attested.main([]))
        out, err = capfd.readouterr()
        return status, out.splitlines(), err.splitlines()


@pytest.fixture
def cold_attested_state(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> ColdAttested:
    """Give each row its own tree, stood in as the task.

    Returns:
        The row's ColdAttested.

    """
    as_task(TASK)
    monkeypatch.chdir(tmp_path)
    return ColdAttested(tmp_path, track)


@pytest.mark.parametrize("case", CASES.values(), ids=list(CASES))
def test_cases(
    case: tuple[dict[str, str], int, list[str], list[str]],
    cold_attested_state: ColdAttested,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each row of CASES, through the command's main."""
    files, status, out, err = case
    cold_attested_state.plant(files)
    assert cold_attested_state.run(capfd) == (status, out, err)


def refusal(where: str, message: str) -> pytest.RaisesExc[findings.RefusedError]:
    """Expect one finding's refusal: its words and the line it names, status 1.

    Returns:
        The matcher.

    """
    return pytest.RaisesExc(
        findings.RefusedError,
        check=lambda error: (
            (str(error), error.subject, error.status) == (message, where, 1)
        ),
    )


def test_each_finding_is_its_own_refusal(
    cold_attested_state: ColdAttested, capfd: pytest.CaptureFixture[str]
) -> None:
    """A default-cache step and a stray marker: a group of two, written in order."""
    cold_attested_state.plant({"a.yml": HEAD + MISE + MARK + "\n"})
    cold_attested_state.track(cold_attested_state.tree)
    with pytest.RaisesGroup(
        refusal(f"{WF}/a.yml:7", cold_attested.NO_STEP),
        refusal(f"{WF}/a.yml:6", default("mise-action")),
        match=r"^lint:cold-attested$",
    ):
        cold_attested.main([])
    assert cold_attested_state.run(capfd) == (
        1,
        [],
        red(
            (f"{WF}/a.yml:7", cold_attested.NO_STEP),
            (f"{WF}/a.yml:6", default("mise-action")),
        ),
    )


def test_no_tracked_workflow_is_skipped_by_name(
    cold_attested_state: ColdAttested, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow git does not track: the command says it skipped (#2706)."""
    cold_attested_state.track(cold_attested_state.tree)
    cold_attested_state.plant({"a.yml": HEAD + CACHE})
    assert cold_attested.main([]) == 0
    assert capfd.readouterr() == ("lint:cold-attested: no workflows, skipped\n", "")


def test_only_the_tracked_workflows_are_read(
    cold_attested_state: ColdAttested, capfd: pytest.CaptureFixture[str]
) -> None:
    """An untracked unmarked cache beside a tracked one is not named (#2706)."""
    cold_attested_state.plant({"a.yaml": HEAD + CACHE, "b.yml": HEAD + MARK + CACHE})
    cold_attested_state.track(cold_attested_state.tree)
    cold_attested_state.plant({"c.yml": HEAD + CACHE})
    status = launcher.ended(lambda: cold_attested.main([]))
    out, err = capfd.readouterr()
    assert (status, out, err.splitlines()) == (
        1,
        "",
        red((f"{WF}/a.yaml:6", cold_attested.NO_MARKER)),
    )


def test_a_missing_workflow_is_refused_by_name(
    cold_attested_state: ColdAttested, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked, then removed from the tree: the read's own words, status 2."""
    cold_attested_state.plant({"gone.yml": HEAD})
    cold_attested_state.track(cold_attested_state.tree)
    (cold_attested_state.tree / WF / "gone.yml").unlink()
    status = launcher.ended(lambda: cold_attested.main([]))
    assert (status, capfd.readouterr()) == (
        2,
        (
            "",
            (
                f"{TASK}: {WF}/gone.yml: [Errno 2] No such file or directory:"
                f" '{WF}/gone.yml'\n"
            ),
        ),
    )


def test_a_workflow_not_utf8_is_refused_by_name(
    cold_attested_state: ColdAttested,
) -> None:
    """Bytes that are not UTF-8: a refusal naming the file, status 2."""
    (cold_attested_state.tree / WF / "a.yml").write_bytes(b"on: push\n# \xe9\n")
    cold_attested_state.track(cold_attested_state.tree)
    with pytest.raises(findings.RefusedError) as refused:
        cold_attested.main([])
    error = refused.value
    assert (str(error), error.subject, error.status) == (
        "not UTF-8: byte 11 cannot be decoded",
        f"{WF}/a.yml",
        2,
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes no argument: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        cold_attested.main([f"{WF}/a.yml"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt cold-attested [-h]",
        f"belt cold-attested: error: unrecognized arguments: {WF}/a.yml",
    ]


def test_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """Its prog and its description (#1872)."""
    with pytest.raises(SystemExit) as ended:
        cold_attested.main(["--help"])
    assert ended.value.code == 0
    said = " ".join(capfd.readouterr().out.split())
    assert said.startswith(
        "usage: belt cold-attested [-h] Check every tracked workflow "
    ), said
