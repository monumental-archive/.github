"""belt/audit_scheduled.py in process, lint:audit-scheduled's helper (#1911).

This file holds the in-process half. tests/repo/test_audit_scheduled_task.py
runs the task's own body for the named schedulers and the collecting
caller. These rows hold the rest of the helper, a row per branch, each
asserting its message: a belt config naming no audit task, a name that is a prefix
of another's, a workflow that starts the task's command by python and
one that starts another, no config and no own task, own tasks with no workflow
(alone and beside a red belt half), own tasks each run by a workflow,
collected by the canon itself (`./`), a scheduler in a tracked file the
selection does not name, own tasks with no identity to name the canon
by, own tasks that cannot be read, and a workflow or a belt
config that is not UTF-8. The command reads the tracked workflows
itself (#2706), so each row tracks what it plants, and each is ended
as the launcher ends a command: a file that cannot be read, or a canon
that cannot be named, is the one refusal.

The own tasks are belt/own_audits.py's, read from the tree's tracked config,
which defines what the row names. The mise first on PATH fails whatever it is
asked, so a row that reaches it is red (#3550).
"""

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import audit_scheduled, findings, identity, launcher, mise_config
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import standins

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:audit-scheduled"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


CANON = "monumental-archive/.github"
# The belt's audit tasks as the rows plant them, and the command each starts.
BELT_AUDITS = {
    "audit:fuzz": "fuzz-search rust",
    "audit:fuzz-long": "fuzz-search rust-long",
}
FROM_TASK = 'python -I "${MISE_TASK_DIR:?}/../../.."'
FROM_CANON = 'python -I "${CANON_PATH:?}"'
COLLECTED = (
    "lint:audit-scheduled: 1 repo-defined audit task(s), collected by"
    " repo-own-audits.yml"
)
NONE_OWN = "lint:audit-scheduled: this repository defines no audit:* of its own"
NO_FLOWS = [
    "lint:audit-scheduled: repo-defined audit task(s) and NO workflows at all:",
    "    audit:custom",
    "    audit:other",
    '  add [workflows."own-audits.yml"] to .github/canon.toml and run',
    "  mise run fix:canon-files: the workflow it writes",
    "  calls repo-own-audits.yml, which runs every audit:* task",
    "  this repository defines, a job each (#704, #3305).",
]


def running(*commands: str) -> str:
    """Write a workflow whose one job runs these commands, a step each.

    Returns:
        The workflow's text.

    """
    steps = "".join(f"      - run: {command}\n" for command in commands)
    return f"jobs:\n  a:\n    steps:\n{steps}"


def calling(callee: str) -> str:
    """Write a workflow whose one job calls a reusable workflow.

    Returns:
        The workflow's text.

    """
    return f"jobs:\n  a:\n    uses: {callee}\n"


def unscheduled(names: str) -> list[str]:
    """Build the belt half's red message.

    Returns:
        Its lines.

    """
    return [
        f"lint:audit-scheduled: belt audit task(s) no workflow ever runs:{names}",
        "  schedule each in .github/workflows/ (slsa.yml or a sibling, publish.yml, a",
        (
            "  repo-*.yml subject workflow or repo-mutants.yml) or delete the"
            " task — a check"
        ),
        "  nobody runs is a claim, not a check (#358 seam 1).",
    ]


class Helper:
    """A planted tree; the helper's verdict on it."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, store: standins.Store
    ) -> None:
        """Plant an empty repository with a workflows directory.

        The helper asks git whether the belt config is tracked (#2013).
        """
        self.make_env = env
        self.store = store
        self.tmp = tmp_path
        self.tree = self.tmp / "tree"
        (self.tree / ".github" / "workflows").mkdir(parents=True)
        self.env = self.make_env(MISE_TASK_NAME=TASK, ORG_FINDINGS="")
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the planted tree."""
        subprocess.run(["git", *args], cwd=self.tree, env=self.env, check=True)

    def belt(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Make the tree the belt's, defining two audit tasks."""
        base = self.tree / "mise" / "include" / "base.toml"
        base.parent.mkdir(parents=True)
        base.touch()
        self.git("add", "--", "mise/include/base.toml")
        for name, command in BELT_AUDITS.items():
            file = self.tmp / "mise" / "tasks" / name.replace(":", "/")
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(f"set -euo pipefail\n{FROM_TASK} {command}\n")
        monkeypatch.setattr(audit_scheduled, "MISE", self.tmp / "mise")
        monkeypatch.setattr(mise_config, "MISE", self.tmp / "mise")
        monkeypatch.setattr(mise_config, "ROOT", self.tmp)

    def plant(self, name: str, text: str | bytes) -> str:
        """Write one file in the workflows directory, and track it.

        Returns:
            Its path from the tree's top.

        """
        rel = f".github/workflows/{name}"
        path = self.tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)
        self.git("add", "--", rel)
        return rel

    def enter(self, monkeypatch: pytest.MonkeyPatch, *own: str) -> None:
        """Stand in the planted tree, its config defining `own`, as main meets it.

        The mise on PATH fails whatever it is asked: nothing here asks it.
        """
        tables = "".join(f'[tasks."{name}"]\nrun = "true"\n' for name in own)
        (self.tree / "mise.toml").write_text(tables)
        self.git("add", "--", "mise.toml")
        self.store.plant(self.tmp / "bin" / "mise", "#!/bin/sh\nexit 9\n")
        for name, value in self.env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("PATH", f"{self.tmp / 'bin'}:{os.environ['PATH']}")
        monkeypatch.chdir(self.tree)


def checked() -> int:
    """Run the command in the working tree, ended as the launcher ends it.

    Returns:
        Its status.

    """
    return launcher.ended(lambda: audit_scheduled.main([]))


@pytest.fixture
def helper_state(tmp_path: Path, env: support.Env, store: standins.Store) -> Helper:
    """Give each row its own Helper.

    Returns:
        The row's Helper.

    """
    return Helper(tmp_path, env=env, store=store)


def test_a_prefix_name_is_not_its_longer_sibling(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Running audit:fuzz-long does not schedule audit:fuzz."""
    helper_state.belt(monkeypatch)
    helper_state.plant("x.yml", running("mise run audit:fuzz-long"))
    helper_state.enter(monkeypatch)
    status = checked()
    _out, err = capfd.readouterr()
    assert status == 1
    assert err.splitlines() == unscheduled(" audit:fuzz")


def test_both_scheduled_at_a_line_end_and_before_a_blank(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A name at the line's end, and one followed by a blank, both count."""
    helper_state.belt(monkeypatch)
    helper_state.plant(
        "x.yml", running("mise run audit:fuzz", "mise run audit:fuzz-long --x")
    )
    helper_state.enter(monkeypatch)
    status = checked()
    out, err = capfd.readouterr()
    assert status == 0, err
    expected = [
        "lint:audit-scheduled: 2 belt audit task(s), every one scheduled",
        NONE_OWN,
    ]
    assert out.splitlines() == expected


def test_a_workflow_that_starts_the_tasks_command_by_python_is_a_run(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The command each task file starts, from the canon's tree (#3559)."""
    helper_state.belt(monkeypatch)
    helper_state.plant(
        "x.yml",
        running(*(f"{FROM_CANON} {command}" for command in BELT_AUDITS.values())),
    )
    helper_state.enter(monkeypatch)
    status = checked()
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == [
        "lint:audit-scheduled: 2 belt audit task(s), every one scheduled",
        NONE_OWN,
    ]


@pytest.mark.parametrize(
    "command",
    [
        pytest.param("fuzz-search go", id="another argument"),
        pytest.param("fuzz-search", id="the command without its argument"),
        pytest.param("fuzz-search rust-long", id="a longer one"),
    ],
)
def test_a_workflow_that_starts_another_command_is_not_a_run(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    """Only the whole command audit:fuzz's file starts schedules it."""
    helper_state.belt(monkeypatch)
    helper_state.plant(
        "x.yml", running(f"{FROM_CANON} {command}", "mise run audit:fuzz-long")
    )
    helper_state.enter(monkeypatch)
    status = checked()
    _out, err = capfd.readouterr()
    assert status == 1
    assert err.splitlines() == unscheduled(" audit:fuzz")


def test_mise_run_in_a_comment_schedules_nothing(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A comment that names the command runs nothing: only a `run` value does."""
    helper_state.belt(monkeypatch)
    helper_state.plant("x.yml", f"# mise run audit:fuzz\n{running('true')}")
    helper_state.enter(monkeypatch)
    status = checked()
    _out, err = capfd.readouterr()
    assert status == 1
    assert err.splitlines() == unscheduled(" audit:fuzz audit:fuzz-long")


def test_no_config_and_no_own_task(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A consumer with no audit task of its own: one line, ok."""
    helper_state.enter(monkeypatch)
    status = checked()
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == [NONE_OWN]


def test_own_tasks_and_no_workflow_are_red(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Own tasks with no workflow at all: red, each task listed."""
    helper_state.enter(monkeypatch, "audit:custom", "audit:other")
    status = checked()
    out, err = capfd.readouterr()
    assert status == 1
    assert err.splitlines() == NO_FLOWS
    assert out == ""


def test_a_red_belt_half_stays_red(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The belt half red and own tasks collected: still red."""
    helper_state.belt(monkeypatch)
    caller = calling(f"{CANON}/.github/workflows/repo-own-audits.yml@x")
    helper_state.plant("x.yml", caller)
    helper_state.enter(monkeypatch, "audit:custom")
    status = checked()
    out, err = capfd.readouterr()
    assert status == 1
    assert err.splitlines() == unscheduled(" audit:fuzz audit:fuzz-long")
    assert out.splitlines() == [COLLECTED]


def test_own_tasks_each_run_by_a_workflow(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each own task run directly: ok, counted."""
    helper_state.plant("a.yml", running("mise run audit:custom"))
    helper_state.plant("b.yaml", running("mise run audit:other # weekly"))
    helper_state.enter(monkeypatch, "audit:custom", "audit:other")
    status = checked()
    out, err = capfd.readouterr()
    assert status == 0, err
    each = (
        "lint:audit-scheduled: 2 repo-defined audit task(s), each run by a"
        " workflow here"
    )
    assert out.splitlines() == [each]


def test_the_canon_collects_its_own_by_path(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`./.github/workflows/repo-own-audits.yaml` collects in the canon."""
    caller = calling("\t./.github/workflows/repo-own-audits.yaml")
    helper_state.plant("own.yml", caller)
    helper_state.enter(monkeypatch, "audit:custom")
    status = checked()
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == [COLLECTED]


def test_a_file_outside_the_workflows_schedules_nothing(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tracked file the selection does not name schedules nothing."""
    helper_state.belt(monkeypatch)
    helper_state.plant("top.yml", running("true"))
    helper_state.plant("notes.md", "run: mise run audit:fuzz\n")
    helper_state.enter(monkeypatch)
    status = checked()
    _out, err = capfd.readouterr()
    assert status == 1
    assert err.splitlines() == unscheduled(" audit:fuzz audit:fuzz-long")


def test_own_tasks_need_the_identity(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Own tasks and workflows, no identity to name the canon by: red."""
    helper_state.plant("a.yml", running("mise run audit:custom"))
    helper_state.enter(monkeypatch, "audit:custom")
    monkeypatch.setattr(identity, "ROOT", helper_state.tmp)
    status = checked()
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    declaration = helper_state.tmp / "security" / "identity.toml"
    assert err.splitlines() == [
        (
            f"lint:audit-scheduled: {declaration} missing — a tree carrying"
            " the belt owes the identity declaration (#579)"
        )
    ]


def test_not_utf8_is_an_error(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A workflow that is not UTF-8 is refused by name, exit 2."""
    rel = helper_state.plant("bad.yml", b"run: \xff\n")
    helper_state.enter(monkeypatch)
    status = checked()
    _out, err = capfd.readouterr()
    assert status == audit_scheduled.EXIT_ERROR
    assert err == f"lint:audit-scheduled: {rel}: not UTF-8: byte 5 cannot be decoded\n"


def test_own_tasks_that_cannot_be_read_are_red(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A config that does not decode: red by its file, never "defines none"."""
    helper_state.belt(monkeypatch)
    helper_state.enter(monkeypatch)
    (helper_state.tree / "mise.toml").write_text("tasks = 1\n")
    status = checked()
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == "lint:audit-scheduled: mise.toml: tasks is not a table\n"


def test_own_tasks_some_unrun_are_red_each_named(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A workflow runs one own task of three: red, the other two named."""
    helper_state.plant("a.yml", running("mise run audit:third"))
    helper_state.enter(monkeypatch, "audit:custom", "audit:other", "audit:third")
    status = checked()
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        (
            "lint:audit-scheduled: repo-defined audit task(s) no workflow"
            " runs: audit:custom audit:other"
        ),
        '  add [workflows."own-audits.yml"] to .github/canon.toml and run',
        "  mise run fix:canon-files: the workflow it writes",
        ("  calls repo-own-audits.yml and runs every audit:* this repository defines,"),
        "  or run each from a workflow here — or delete the task. A check",
        "  nobody runs is a claim, not a check (#358 seam 1, #704).",
    ]


def test_no_own_task_never_asks_for_the_canon(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Workflows and no own task: the identity is never read, so none is owed."""
    helper_state.plant("a.yml", running("true"))
    helper_state.enter(monkeypatch)
    monkeypatch.setattr(identity, "ROOT", helper_state.tmp)
    status = checked()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out.splitlines() == [NONE_OWN]


def test_the_tree_asked_about_is_the_working_one(
    helper_state: Helper,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A GIT_DIR naming another repository hides neither config nor workflow."""
    helper_state.belt(monkeypatch)
    helper_state.plant(
        "x.yml", running("mise run audit:fuzz", "mise run audit:fuzz-long")
    )
    other = helper_state.tmp / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=other, env=helper_state.env, check=True)
    helper_state.enter(monkeypatch)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    status = checked()
    out, err = capfd.readouterr()
    assert (status, err) == (0, "")
    assert out.splitlines() == [
        "lint:audit-scheduled: 2 belt audit task(s), every one scheduled",
        NONE_OWN,
    ]


def test_a_bad_call_names_the_command(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The usage error names `belt audit-scheduled`."""
    with pytest.raises(SystemExit) as ended:
        audit_scheduled.main(["--x"])
    _out, err = capfd.readouterr()
    assert ended.value.code == support.USAGE
    assert err.startswith("usage: belt audit-scheduled "), err


def test_each_line_is_flushed_as_it_is_printed(
    helper_state: Helper,
    monkeypatch: pytest.MonkeyPatch,
    flushed: Callable[[], support.Flushed],
) -> None:
    """The belt half's line and the no-own line each reach the log at once."""
    helper_state.belt(monkeypatch)
    helper_state.plant(
        "x.yml", running("mise run audit:fuzz", "mise run audit:fuzz-long")
    )
    helper_state.enter(monkeypatch)
    out = flushed()
    status = checked()
    assert status == 0
    belt = "lint:audit-scheduled: 2 belt audit task(s), every one scheduled\n"
    assert out.at == [belt, f"{belt}{NONE_OWN}\n"]


@pytest.mark.parametrize(
    ("callers", "line"),
    [
        pytest.param(
            {"own.yml": calling("./.github/workflows/repo-own-audits.yml")},
            "1 repo-defined audit task(s), collected by repo-own-audits.yml",
            id="collected",
        ),
        pytest.param(
            {"a.yml": running("mise run audit:custom")},
            "1 repo-defined audit task(s), each run by a workflow here",
            id="each run",
        ),
    ],
)
def test_the_own_half_line_is_flushed(
    helper_state: Helper,
    monkeypatch: pytest.MonkeyPatch,
    flushed: Callable[[], support.Flushed],
    callers: dict[str, str],
    line: str,
) -> None:
    """The own half's green line reaches the log as it is printed."""
    for name, text in callers.items():
        helper_state.plant(name, text)
    helper_state.enter(monkeypatch, "audit:custom")
    out = flushed()
    status = checked()
    assert status == 0
    assert out.at[-1:] == [f"lint:audit-scheduled: {line}\n"]
    assert out.getvalue() == f"lint:audit-scheduled: {line}\n"


def test_an_unreadable_file_is_the_one_refusal(tmp_path: Path) -> None:
    """A file that is not UTF-8 is refused with its path as the subject."""
    bad = tmp_path / "bad.yml"
    bad.write_bytes(b"run: \xff\n")
    with pytest.raises(findings.RefusedError) as refused:
        audit_scheduled.read(bad)
    assert str(refused.value) == "not UTF-8: byte 5 cannot be decoded"
    assert (refused.value.subject, refused.value.status) == (
        str(bad),
        audit_scheduled.EXIT_ERROR,
    )
