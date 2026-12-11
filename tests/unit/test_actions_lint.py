"""Table tests for belt/actions_lint.py, lint:actions' command (#2007).

A row per branch, each in a tree it tracks, calling the command's
`main` in this process as the launcher ends it and asserting its
message: a clean workflow passes with nothing written in the tree, a
finding is actionlint's report and then the one refusal naming the fix,
both `-ignore` patterns reach actionlint (the `$/` self-reference and
the ubuntu-26.04 label pass), a runner label near the ignored one still
red (the ignore is anchored), no actionlint on PATH, and the usage
error and the help. The command reads the tracked workflows itself
(#2706): a tree with none says it skipped, and actionlint is handed
the tracked ones only. A stand-in actionlint holds what the command
hands it: SHELLCHECK_OPTS, its own flags kept, naming a directory whose
one entry is the `.org-canon` link to the canon tree, belt/tree.py's
`ROOT`, which one row plants on the module to show ORG_CANON_DIR is not
read (#2638). The shellcheck that link serves is held end to end by
the real actionlint, under the task's own environment from the belt's
config: a step sourcing the canon is followed (#1715).

The rows that run actionlint use the belt's, so this file runs under the
belt's tools (`mise run test`, or `mise x --`).
"""

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import actions_lint, decoded, findings, launcher, tree
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the command, whose name its findings carry (#1934).
TASK = "lint:actions"


CLEAN = (
    "name: clean\non: push\npermissions: {}\njobs:\n  a:\n"
    "    runs-on: ubuntu-26.04\n    steps:\n"
    "      - uses: $/.github/actions/canon\n      - run: echo ok\n"
)
# A stand-in actionlint: it records the SHELLCHECK_OPTS it was given,
# what its --source-path directory holds (the `.org-canon` link, by
# name, and where it leads) and the files it was handed. Then it passes.
RECORDER = """#!/usr/bin/env bash
printf '%s\\n' "${SHELLCHECK_OPTS-unset}" > "$RECORDED/opts"
src="${SHELLCHECK_OPTS##*--source-path=}"
ls -A "$src" > "$RECORDED/names"
readlink "$src/.org-canon" > "$RECORDED/link" || :
printf '%s\\n' "${@:6}" > "$RECORDED/files"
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
    """A tracked tree of workflows; actionlint's verdict through the command."""

    def __init__(self, tmp_path: Path, track: support.Track) -> None:
        """Plant an empty workflows directory."""
        self.tree = tmp_path
        self.track = track
        (self.tree / ".github" / "workflows").mkdir(parents=True)

    def plant(self, text: str, name: str = "w.yml") -> str:
        """Write one workflow, and track the tree.

        Returns:
            Its path from the tree's top.

        """
        rel = f".github/workflows/{name}"
        (self.tree / rel).write_text(text)
        self.track(self.tree)
        return rel

    def enter(self, monkeypatch: pytest.MonkeyPatch, **env: str) -> None:
        """Set the task's world in the planted tree."""
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.tree)

    def recorder(self, monkeypatch: pytest.MonkeyPatch) -> Path:
        """Put the stand-in actionlint first on PATH.

        Returns:
            The directory it records in.

        """
        recorded = self.tree / "recorded"
        recorded.mkdir()
        stub = recorded / "actionlint"
        stub.write_text(RECORDER)
        stub.chmod(0o755)
        monkeypatch.setenv("PATH", f"{recorded}{os.pathsep}{os.environ['PATH']}")
        return recorded


def run(capfd: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """Run the command in the working directory, as the launcher ends it.

    Returns:
        The status, stdout and stderr.

    """
    status = launcher.ended(lambda: actions_lint.main([]))
    out, err = capfd.readouterr()
    return status, out, err


@pytest.fixture
def actions_lint_state(
    tmp_path: Path, track: support.Track, as_task: Callable[[str], None]
) -> ActionsLint:
    """Give each row its own ActionsLint, run as the task.

    Returns:
        The row's ActionsLint.

    """
    as_task(TASK)
    return ActionsLint(tmp_path, track)


def test_a_clean_workflow_passes_and_writes_nothing(
    actions_lint_state: ActionsLint,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`$/` and ubuntu-26.04 pass under the two ignores; the tree is untouched."""
    actions_lint_state.plant(CLEAN)
    before = names(actions_lint_state.tree)
    actions_lint_state.enter(monkeypatch)
    assert run(capfd) == (0, "", "")
    assert names(actions_lint_state.tree) == before


def test_a_finding_names_the_fix(
    actions_lint_state: ActionsLint,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Actionlint's report, then the one refusal, exit 1."""
    actions_lint_state.plant(CLEAN.replace("echo ok", 'echo "${{ nope.x }}"'))
    actions_lint_state.enter(monkeypatch)
    status, out, err = run(capfd)
    assert status == 1
    assert "nope" in out
    assert err.splitlines() == [FIX]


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
    actions_lint_state.plant(CLEAN.replace("ubuntu-26.04", label))
    actions_lint_state.enter(monkeypatch)
    status, out, err = run(capfd)
    assert status == 1
    assert f'label "{label}" is unknown' in out
    assert err.splitlines() == [FIX]


def test_no_tracked_workflow_is_skipped_by_name(
    actions_lint_state: ActionsLint,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A workflow git does not track: the command says it skipped (#2706)."""
    actions_lint_state.track(actions_lint_state.tree)
    (actions_lint_state.tree / ".github" / "workflows" / "w.yml").write_text(CLEAN)
    actions_lint_state.enter(monkeypatch)
    assert actions_lint.main([]) == 0
    assert capfd.readouterr() == ("lint:actions: no workflows, skipped\n", "")


def test_actionlint_is_handed_the_tracked_workflows(
    actions_lint_state: ActionsLint,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every tracked workflow, in git's order, and no untracked one (#2706)."""
    actions_lint_state.plant(CLEAN, "b.yml")
    actions_lint_state.plant(CLEAN, "a.yaml")
    (actions_lint_state.tree / ".github" / "workflows" / "c.yml").write_text(CLEAN)
    recorded = actions_lint_state.recorder(monkeypatch)
    actions_lint_state.enter(monkeypatch, RECORDED=str(recorded))
    assert run(capfd) == (0, "", "")
    assert (recorded / "files").read_text() == (
        ".github/workflows/a.yaml\n.github/workflows/b.yml\n"
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command takes no argument: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        actions_lint.main(["w.yml"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines() == [
        "usage: belt actions-lint [-h]",
        "belt actions-lint: error: unrecognized arguments: w.yml",
    ]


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
    actions_lint_state.plant(CLEAN)
    recorded = actions_lint_state.recorder(monkeypatch)
    actions_lint_state.enter(monkeypatch, RECORDED=str(recorded))
    if given is None:
        monkeypatch.delenv("SHELLCHECK_OPTS", raising=False)
    else:
        monkeypatch.setenv("SHELLCHECK_OPTS", given)
    assert run(capfd) == (0, "", "")
    opts = (recorded / "opts").read_text()
    head, _, src = opts.partition(" --source-path=")
    assert (head, src.startswith("/"), src.endswith("\n")) == (prefix, True, True)
    names = (recorded / "names").read_text()
    link = (recorded / "link").read_text()
    assert (names, link) == (".org-canon\n", f"{tree.ROOT}\n")


def test_the_variable_is_not_read(
    actions_lint_state: ActionsLint,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """ORG_BELT_DIR and ORG_CANON_DIR naming an empty tree: the planted one."""
    actions_lint_state.plant(CLEAN)
    recorded = actions_lint_state.recorder(monkeypatch)
    canon = actions_lint_state.tree / "canon"
    empty = actions_lint_state.tree / "empty"
    canon.mkdir()
    empty.mkdir()
    monkeypatch.setattr(actions_lint, "ROOT", canon)
    actions_lint_state.enter(
        monkeypatch,
        RECORDED=str(recorded),
        ORG_BELT_DIR=str(empty),
        ORG_CANON_DIR=str(empty),
    )
    assert run(capfd) == (0, "", "")
    assert (recorded / "link").read_text() == f"{canon}\n"


def test_no_actionlint_is_refused(
    actions_lint_state: ActionsLint,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Actionlint not found: a refusal, status 2, named, never a pass."""
    actions_lint_state.plant(CLEAN)
    environ = env(MISE_TASK_NAME=TASK, ORG_FINDINGS="")
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    only_git = actions_lint_state.tree / "bin"
    only_git.mkdir()
    (only_git / "git").symlink_to(support.tool("git"))
    monkeypatch.setenv("PATH", str(only_git))
    monkeypatch.chdir(actions_lint_state.tree)
    with pytest.raises(findings.RefusedError) as refused:
        actions_lint.main([])
    error = refused.value
    assert (str(error), error.subject, error.status) == (
        "actionlint is not on PATH",
        "",
        2,
    )
    assert run(capfd) == (
        2,
        "",
        "lint:actions: actionlint is not on PATH\n",
    )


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
    assert "Run actionlint on the tracked workflows" in said


# A step sourcing the canon's writer and calling org_error with no
# arguments, which it reads: SC2119, a finding shellcheck can make only
# once it has followed the source into the canon. Unfollowed, the same
# line gives SC1091 alone (#1715, #1997). The runner red #1710 met was
# such a source, which a laptop with no `.org-canon` never saw.
SOURCED = (
    "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n"
    "      - name: Refuse\n        run: |\n"
    "          set -euo pipefail\n"
    "          . .org-canon/mise/workflow-command.sh\n"
    "          [[ -n ${X:-} ]] || { org_error; exit 1; }\n"
)


def task_env() -> dict[str, str]:
    """Read lint:actions' own env table from the belt's config.

    Returns:
        The variables `mise run` would set for it.

    """
    config = decoded.load_toml((tree.MISE / "config.toml").read_bytes())
    tasks = decoded.as_object(config["tasks"], "tasks")
    table = decoded.as_object(tasks[TASK], TASK)
    env = decoded.as_object(table.get("env", {}), f"{TASK}.env")
    return {name: decoded.as_str(value, name) for name, value in env.items()}


def test_the_real_shellcheck_follows_the_canon_source(
    actions_lint_state: ActionsLint,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """SC2119 is named, with no `.org-canon` in the tree, and nothing written."""
    actions_lint_state.plant(SOURCED)
    actions_lint_state.enter(monkeypatch, **task_env())
    porcelain = ["git", "status", "--porcelain", "--untracked-files=all"]
    before = subprocess.run(porcelain, capture_output=True, text=True, check=True)
    assert not (actions_lint_state.tree / ".org-canon").exists()
    status, out, err = run(capfd)
    assert status == 1, out + err
    assert "SC2119" in out + err
    after = subprocess.run(porcelain, capture_output=True, text=True, check=True)
    assert after.stdout == before.stdout
