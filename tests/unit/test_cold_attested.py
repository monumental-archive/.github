"""Table tests for cold_attested.py, lint:cold-attested's command (#117, #1934, #1911).

Each row of CASES plants workflows in a tree it tracks and asserts the
exit status and every line the lint prints, one row per branch of the
marker rules: a marked cache, an unmarked one, a marker on a step with
no cache, a marker a blank line or another line ends, a marker at
another indent, prose naming the marker below a block's first line,
the two cache-by-default shapes with and without `cache: false`, a
step ended by the next step, job or file, a nested list item that is
not a step, a commented-out cache, and an empty file. The
rows on where a marker stands hold it to its own line and column,
wherever yq attaches the comment (#3455). Each row
of ACTIONS does the same for action definitions, where no marker is
accepted (#3124). Each finding is its own refusal, its own line, a
file's by line. Every row calls the command's `main` in this process, as
the launcher ends it. The command reads the tracked workflows and
actions itself, in git's order (#2706): a tree with neither says it
skipped, and a file git does not track is not read. A missing and a
non-UTF-8 workflow are refusals naming the file. Every row asserts the
whole of each stream: a red row scored on exit alone can pass for the
wrong reason.

GIT ENVIRONMENT IS SCRUBBED (#857), the belt's idiom.
"""

from typing import TYPE_CHECKING

import pytest

from belt import cold_attested, findings, launcher

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# What yq says of a line indented by a tab, the seventh.
TAB_REFUSED = (
    "Error: bad file '-': go-yaml load error in scanner (while scanning for"
    " the next token) at L7.C1: found character that cannot start any token"
)
# The task that runs the command, whose name its findings carry (#1934).
TASK = "lint:cold-attested"
HEAD = "on: push\njobs:\n  a:\n    runs-on: ubuntu-26.04\n    steps:\n"
MARK = "      # unattested-path: a dev cache, nothing here is signed\n"
CACHE = "      - uses: actions/cache@v5\n        with:\n          path: x\n"
CHECKOUT = "      - uses: actions/checkout@v6\n"
TRAILING = " # unattested-path: x\n"
CACHE_ITEM = "      - uses: actions/cache@v5\n"
SETUP = "      - uses: actions/setup-go@v7\n"
MISE = "      - uses: jdx/mise-action@v4\n"
OFF = "        with:\n          cache: false\n"
WF = ".github/workflows"
CLEAN = [cold_attested.CLEAN]
# An action definition to its steps, and what is red in one (#3124).
STEPS = "name: x\nruns:\n  using: composite\n  steps:\n"
ACTION = ".github/actions/x/action.yml"
MARKED_ACTION = (
    "unattested-path marker in an action: an action has no path of its own,"
    " and a cache belongs to the workflow that runs it"
)
CACHE_ACTION = (
    "actions/cache step in an action: a cache belongs to the workflow that runs it"
)
MISE_ACTION = "mise-action step in an action does not say `cache: false`"
SETUP_ACTION = "actions/setup-* step in an action does not say `cache: false`"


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
        {"a.yml": HEAD + MARK + CACHE + "          y:\n      " + CACHE_ITEM},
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
    "the next step's cache: false is not this step's": (
        {"a.yml": HEAD + MISE + CHECKOUT + OFF},
        1,
        [],
        red((f"{WF}/a.yml:6", default("mise-action"))),
    ),
    "a marker authorises no step of the next job": (
        {"a.yml": HEAD + MARK + CACHE + "  b:\n    steps:\n" + CACHE},
        1,
        [],
        red((f"{WF}/a.yml:12", cold_attested.NO_MARKER)),
    ),
    "a marker on a job's first step authorises it": (
        {"a.yml": HEAD + MARK + CACHE},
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
    # Where a marker stands, not the node yq gives it to (#3452, item 2).
    "a marker after a key with no value authorises the step below it": (
        {"a.yml": HEAD + CHECKOUT + "        with:\n" + MARK + CACHE},
        0,
        CLEAN,
        [],
    ),
    "a marker right of a later step introduces no step": (
        {"a.yml": HEAD + CHECKOUT + "    " + MARK + CACHE},
        1,
        [],
        red(
            (f"{WF}/a.yml:7", cold_attested.NO_STEP),
            (f"{WF}/a.yml:8", cold_attested.NO_MARKER),
        ),
    ),
    "a marker left of a later step introduces no step": (
        {"a.yml": HEAD + CHECKOUT + MARK.removeprefix("  ") + CACHE},
        1,
        [],
        red(
            (f"{WF}/a.yml:7", cold_attested.NO_STEP),
            (f"{WF}/a.yml:8", cold_attested.NO_MARKER),
        ),
    ),
    "a marker after the last step, then a blank line, introduces no step": (
        {"a.yml": HEAD + CHECKOUT + MARK + "\n"},
        1,
        [],
        red((f"{WF}/a.yml:7", cold_attested.NO_STEP)),
    ),
    "a marker authorises one of two steps on a line": (
        {
            "a.yml": HEAD.replace("steps:\n", "steps: [\n")
            + MARK
            + "      {uses: actions/cache@v5}, {uses: actions/cache@v5}]\n"
        },
        1,
        [],
        red((f"{WF}/a.yml:7", cold_attested.NO_MARKER)),
    ),
    "a step written by an alias is judged": (
        {
            "a.yml": HEAD
            + MARK
            + "      - &c\n        uses: actions/cache@v5\n      - *c\n"
        },
        1,
        [],
        red((f"{WF}/a.yml:8", cold_attested.NO_MARKER)),
    ),
    "a marker of two lines, below a trailing comment, authorises its step": (
        {
            "a.yml": HEAD
            + CHECKOUT.replace("\n", " # v6\n")
            + MARK
            + "      # and nothing here is published\n"
            + CACHE
        },
        0,
        CLEAN,
        [],
    ),
    "a marker on a step that uses nothing is red at the step": (
        {"a.yml": HEAD + MARK + "      - run: true\n"},
        1,
        [],
        red((f"{WF}/a.yml:7", cold_attested.NO_CACHE)),
    ),
    "a marker on a list item that is no step introduces no step": (
        {
            "a.yml": HEAD.replace(
                "    steps:", "    needs:\n" + MARK + "      - b\n    steps:"
            )
            + CHECKOUT
        },
        1,
        [],
        red((f"{WF}/a.yml:6", cold_attested.NO_STEP)),
    ),
    "a marker inside a step introduces no step": (
        {"a.yml": HEAD + CACHE + "    " + MARK + "          key: y\n"},
        1,
        [],
        red(
            (f"{WF}/a.yml:6", cold_attested.NO_MARKER),
            (f"{WF}/a.yml:9", cold_attested.NO_STEP),
        ),
    ),
    "a marker line inside a run block is no comment": (
        {"a.yml": HEAD + "      - run: |\n    " + MARK + "          true\n"},
        0,
        CLEAN,
        [],
    ),
    "a trailing comment is no marker: it authorises nothing, unreported": (
        {"a.yml": HEAD + CACHE_ITEM[:-1] + TRAILING + CHECKOUT[:-1] + TRAILING},
        1,
        [],
        red((f"{WF}/a.yml:6", cold_attested.NO_MARKER)),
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

# As CASES, each file named from the tree's top.
ACTIONS: dict[str, tuple[dict[str, str], int, list[str], list[str]]] = {
    "an unmarked cache is red at its uses line": (
        {ACTION: STEPS + CACHE, f"{WF}/a.yml": HEAD + CHECKOUT},
        1,
        [],
        red((f"{ACTION}:5", CACHE_ACTION)),
    ),
    "a marked cache is red at the marker and at the cache": (
        {ACTION: STEPS + MARK + CACHE},
        1,
        [],
        red((f"{ACTION}:5", MARKED_ACTION), (f"{ACTION}:6", CACHE_ACTION)),
    ),
    "a mise-action step left at its default is red": (
        {ACTION: STEPS + MISE},
        1,
        [],
        red((f"{ACTION}:5", MISE_ACTION)),
    ),
    "a marked mise-action step is red at both": (
        {ACTION: STEPS + MARK + MISE},
        1,
        [],
        red((f"{ACTION}:5", MARKED_ACTION), (f"{ACTION}:6", MISE_ACTION)),
    ),
    "a setup step left at its default is red": (
        {ACTION: STEPS + SETUP},
        1,
        [],
        red((f"{ACTION}:5", SETUP_ACTION)),
    ),
    "a marked setup step is red at both": (
        {ACTION: STEPS + MARK + SETUP},
        1,
        [],
        red((f"{ACTION}:5", MARKED_ACTION), (f"{ACTION}:6", SETUP_ACTION)),
    ),
    "a step that says cache: false is clean": (
        {ACTION: STEPS + MISE + OFF + SETUP + OFF},
        0,
        CLEAN,
        [],
    ),
    "a marker on a step with no cache is one finding": (
        {ACTION: STEPS + MARK + CHECKOUT},
        1,
        [],
        red((f"{ACTION}:5", MARKED_ACTION)),
    ),
    "a marker that introduces no step is one finding": (
        {ACTION: STEPS + MARK + "\n" + CHECKOUT},
        1,
        [],
        red((f"{ACTION}:5", MARKED_ACTION)),
    ),
    "a marker below its block's first line is red at its own line": (
        {ACTION: STEPS + "      # Why:\n" + MARK + CHECKOUT},
        1,
        [],
        red((f"{ACTION}:6", MARKED_ACTION)),
    ),
    "a comment that is no marker, and a commented-out cache, are clean": (
        {ACTION: STEPS + "      # - uses: actions/cache@v5\n" + CHECKOUT},
        0,
        CLEAN,
        [],
    ),
    "a trailing comment is no marker, and is not reported": (
        {ACTION: STEPS + CACHE_ITEM[:-1] + TRAILING + CHECKOUT[:-1] + TRAILING},
        1,
        [],
        red((f"{ACTION}:5", CACHE_ACTION)),
    ),
    "a root action.yml and an action.yaml are actions": (
        {"action.yml": STEPS + CACHE, "x/action.yaml": STEPS + CACHE},
        1,
        [],
        red(("action.yml:5", CACHE_ACTION), ("x/action.yaml:5", CACHE_ACTION)),
    ),
    "each file is held to the rules of its own kind": (
        {
            ACTION: STEPS + CACHE,
            f"{WF}/a.yml": HEAD + MARK + CACHE + CACHE,
            "action.yml": STEPS + MARK + CHECKOUT,
        },
        1,
        [],
        red(
            (f"{ACTION}:5", CACHE_ACTION),
            (f"{WF}/a.yml:10", cold_attested.NO_MARKER),
            ("action.yml:5", MARKED_ACTION),
        ),
    ),
}


class ColdAttested:
    """A tracked tree of workflows and actions; the lint's verdict on it."""

    def __init__(self, tmp_path: Path, track: support.Track) -> None:
        """Make an empty workflows directory."""
        self.tree = tmp_path
        self.track = track
        (self.tree / WF).mkdir(parents=True)

    def write(self, files: dict[str, str]) -> None:
        """Write files, each named from the tree's top, untracked until `run`."""
        for name, text in files.items():
            path = self.tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def plant(self, files: dict[str, str]) -> None:
        """Write workflows, untracked until `run`."""
        self.write({f"{WF}/{name}": text for name, text in files.items()})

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


@pytest.mark.parametrize("case", ACTIONS.values(), ids=list(ACTIONS))
def test_actions(
    case: tuple[dict[str, str], int, list[str], list[str]],
    cold_attested_state: ColdAttested,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each row of ACTIONS: an action declares no cache, under any marker (#3124)."""
    files, status, out, err = case
    cold_attested_state.write(files)
    assert cold_attested_state.run(capfd) == (status, out, err)


def test_a_cache_step_with_a_quoted_uses_key_is_judged(
    cold_attested_state: ColdAttested, capfd: pytest.CaptureFixture[str]
) -> None:
    """A quoted key is its key: the unmarked cache under one is red (#3455)."""
    cold_attested_state.plant({"a.yml": HEAD + CACHE.replace("uses:", '"uses":')})
    assert cold_attested_state.run(capfd) == (
        1,
        [],
        red((f"{WF}/a.yml:6", cold_attested.NO_MARKER)),
    )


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
    """A default-cache step and a stray marker: a group of two, by line."""
    cold_attested_state.plant({"a.yml": HEAD + MISE + MARK + "\n"})
    cold_attested_state.track(cold_attested_state.tree)
    with pytest.RaisesGroup(
        refusal(f"{WF}/a.yml:6", default("mise-action")),
        refusal(f"{WF}/a.yml:7", cold_attested.NO_STEP),
        match=r"^lint:cold-attested$",
    ):
        cold_attested.main([])
    assert cold_attested_state.run(capfd) == (
        1,
        [],
        red(
            (f"{WF}/a.yml:6", default("mise-action")),
            (f"{WF}/a.yml:7", cold_attested.NO_STEP),
        ),
    )


def test_no_tracked_workflow_or_action_is_skipped_by_name(
    cold_attested_state: ColdAttested, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow and an action git does not track: it says it skipped (#2706)."""
    cold_attested_state.track(cold_attested_state.tree)
    cold_attested_state.write({f"{WF}/a.yml": HEAD + CACHE, ACTION: STEPS + CACHE})
    assert cold_attested.main([]) == 0
    assert capfd.readouterr() == (
        "lint:cold-attested: no workflows or actions, skipped\n",
        "",
    )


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


def test_a_workflow_no_parser_reads_is_refused_by_name(
    cold_attested_state: ColdAttested, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tab for indentation: the parser's own words, status 2 (#3452)."""
    cold_attested_state.plant({
        "a.yml": HEAD + MARK + "\t     - uses: actions/cache@v5\n"
    })
    assert cold_attested_state.run(capfd) == (
        2,
        [],
        [f"{TASK}: {WF}/a.yml: {TAB_REFUSED}"],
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
