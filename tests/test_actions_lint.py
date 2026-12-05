"""Table tests for belt/actions_lint.py, lint:actions' call (#2007).

A row per branch, each asserting its message: a clean workflow passes
with nothing written in the tree, a finding is actionlint's report and
then the one finding naming the fix, both `-ignore` patterns reach
actionlint (the `$/` self-reference and the ubuntu-26.04 label pass), no
workflow named, a runner label near the ignored one still red (the
ignore is anchored), ORG_CANON_DIR empty or unset, no actionlint on PATH,
and the help. A stand-in actionlint holds what the helper hands it:
SHELLCHECK_OPTS, its own flags kept, naming a directory whose one
entry is the `.org-canon` link to the canon tree. The shellcheck that
link serves is held end to end by tests/test_action_lints.py; the
untracked-file rows by tests/test_workflow_files.py.

The rows that run actionlint use the belt's, so this file runs under the
belt's tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

import pytest

from belt import actions_lint
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:actions"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


BELT = support.MISE
CANON_DIR = BELT.parent
CLEAN = (
    "name: clean\non: push\npermissions: {}\njobs:\n  a:\n"
    "    runs-on: ubuntu-26.04\n    steps:\n"
    "      - uses: $/.github/actions/canon\n      - run: echo ok\n"
)
# A stand-in actionlint: it records the SHELLCHECK_OPTS it was given
# and what its --source-path directory holds: the `.org-canon` link, by
# name, and where it leads. Then it passes.
RECORDER = f"""#!{support.tool("bash")}
printf '%s\\n' "${{SHELLCHECK_OPTS-unset}}" > "$RECORDED/opts"
src="${{SHELLCHECK_OPTS##*--source-path=}}"
ls -A "$src" > "$RECORDED/names"
readlink "$src/.org-canon" > "$RECORDED/link" || :
"""
FIX = (
    "lint:actions: actionlint findings above — fixed by hand; fix:actions only"
    " re-pins uses: (pinact)"
)


def names(tree: Path) -> list[str]:
    """List every path under a tree, sorted.

    Returns:
        Each path's name.

    """
    found: list[str] = [p.name for p in tree.rglob("*")]
    return sorted(found)


class ActionsLint:
    """One planted workflow; actionlint's verdict through the helper."""

    def __init__(self, tmp_path: Path) -> None:
        """Plant an empty workflows directory."""
        self.tree = tmp_path
        (self.tree / ".github" / "workflows").mkdir(parents=True)

    def plant(self, text: str) -> str:
        """Write the one workflow.

        Returns:
            Its path from the tree's top.

        """
        rel = ".github/workflows/w.yml"
        (self.tree / rel).write_text(text, encoding="utf-8")
        return rel

    def enter(self, monkeypatch: pytest.MonkeyPatch, **env: str) -> None:
        """Set the task's world in the planted tree."""
        for name, value in ({"ORG_CANON_DIR": str(CANON_DIR)} | env).items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)


@fixture
def actions_lint_state(tmp_path: Path) -> ActionsLint:
    """Give each row its own ActionsLint.

    Returns:
        The row's ActionsLint.

    """
    return ActionsLint(tmp_path)


def test_a_clean_workflow_passes_and_writes_nothing(
    actions_lint_state: ActionsLint,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`$/` and ubuntu-26.04 pass under the two ignores; the tree is untouched."""
    rel = actions_lint_state.plant(CLEAN)
    before = names(actions_lint_state.tree)
    actions_lint_state.enter(monkeypatch)
    status = actions_lint.main([rel])
    out, err = capfd.readouterr()
    assert status == 0, out + err
    assert (out, err) == ("", "")
    assert names(actions_lint_state.tree) == before


def test_a_finding_names_the_fix(
    actions_lint_state: ActionsLint,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Actionlint's report, then the one finding, exit 1."""
    rel = actions_lint_state.plant(CLEAN.replace("echo ok", 'echo "${{ nope.x }}"'))
    actions_lint_state.enter(monkeypatch)
    status = actions_lint.main([rel])
    out, err = capfd.readouterr()
    assert status == actions_lint.EXIT_RED
    assert "nope" in out
    fix: list[str] = [FIX]
    assert err.splitlines() == fix


@pytest.mark.parametrize(
    "label", ["ubuntu-26.04-large", "ubuntu-26x04", "my-ubuntu-26.04"]
)
def test_a_label_near_the_ignored_one_stays_red(
    label: str,
    actions_lint_state: ActionsLint,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The runner ignore is anchored: a longer or look-alike label is red."""
    rel = actions_lint_state.plant(CLEAN.replace("ubuntu-26.04", label))
    actions_lint_state.enter(monkeypatch)
    status = actions_lint.main([rel])
    out, err = capfd.readouterr()
    assert status == actions_lint.EXIT_RED
    assert f'label "{label}" is unknown' in out
    fix: list[str] = [FIX]
    assert err.splitlines() == fix


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(
            [],
            "belt actions-lint: error: the following arguments are required: WORKFLOW",
            id="nothing",
        ),
    ],
)
def test_no_workflow_is_a_usage_error(
    argv: list[str], error: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """No file named: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        actions_lint.main(argv)
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt actions-lint "), err
    assert err.splitlines()[-1] == error


def test_no_canon_tree_is_refused(
    actions_lint_state: ActionsLint,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No ORG_CANON_DIR: exit 2, named."""
    rel = actions_lint_state.plant(CLEAN)
    actions_lint_state.enter(monkeypatch, ORG_CANON_DIR="")
    status = actions_lint.main([rel])
    _out, err = capfd.readouterr()
    assert status == actions_lint.EXIT_ERROR
    refused: list[str] = [
        (
            "lint:actions: ORG_CANON_DIR is unset — no canon tree for"
            " shellcheck to follow"
        )
    ]
    assert err.splitlines() == refused


def test_an_unset_canon_tree_is_refused(
    actions_lint_state: ActionsLint,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """ORG_CANON_DIR absent, not only empty: exit 2, named."""
    rel = actions_lint_state.plant(CLEAN)
    actions_lint_state.enter(monkeypatch)
    monkeypatch.delenv("ORG_CANON_DIR")
    status = actions_lint.main([rel])
    _out, err = capfd.readouterr()
    assert (status, err) == (
        actions_lint.EXIT_ERROR,
        (
            "lint:actions: ORG_CANON_DIR is unset — no canon tree for shellcheck"
            " to follow\n"
        ),
    )


@pytest.mark.parametrize(
    ("given", "prefix"),
    [
        pytest.param(None, "", id="unset"),
        pytest.param("-x -S style", "-x -S style", id="set"),
    ],
)
def test_shellcheck_is_pointed_at_the_canon_link(
    given: str | None,
    prefix: str,
    actions_lint_state: ActionsLint,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """SHELLCHECK_OPTS keeps its own flags, then names the link's directory."""
    rel = actions_lint_state.plant(CLEAN)
    recorded = actions_lint_state.tree / "recorded"
    recorded.mkdir()
    stub = recorded / "actionlint"
    stub.write_text(RECORDER, encoding="utf-8")
    stub.chmod(0o755)
    actions_lint_state.enter(monkeypatch, RECORDED=str(recorded))
    if given is None:
        monkeypatch.delenv("SHELLCHECK_OPTS", raising=False)
    else:
        monkeypatch.setenv("SHELLCHECK_OPTS", given)
    monkeypatch.setattr(actions_lint, "ACTIONLINT", str(stub))
    status = actions_lint.main([rel])
    assert (status, capfd.readouterr()) == (0, ("", ""))
    opts = (recorded / "opts").read_text(encoding="utf-8")
    head, _, src = opts.partition(" --source-path=")
    assert (head, src.startswith("/"), src.endswith("\n")) == (prefix, True, True)
    names = (recorded / "names").read_text(encoding="utf-8")
    link = (recorded / "link").read_text(encoding="utf-8")
    assert (names, link) == (".org-canon\n", f"{CANON_DIR}\n")


def test_no_actionlint_is_refused(
    actions_lint_state: ActionsLint,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Actionlint not found: exit 2, named, never a pass."""
    rel = actions_lint_state.plant(CLEAN)
    missing = str(actions_lint_state.tree / "no-such-actionlint")
    environ = env(MISE_TASK_NAME=TASK, ORG_FINDINGS="", ORG_CANON_DIR=str(CANON_DIR))
    monkeypatch.setattr(actions_lint, "ACTIONLINT", missing)
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(actions_lint_state.tree)
    status = actions_lint.main([rel])
    _out, err = capfd.readouterr()
    assert status == actions_lint.EXIT_ERROR
    missing_tool: list[str] = ["lint:actions: actionlint is not on PATH"]
    assert err.splitlines() == missing_tool


def test_the_help_says_what_the_command_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, then the description."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        actions_lint.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[0].startswith("usage: belt actions-lint "), said[0]
    assert "Run actionlint on the workflows named" in said
