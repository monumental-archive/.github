"""Table tests for `belt task-shell`: the rules on mise task files (#1544).

One row per guard branch of lint:task-shell, each asserting the
MESSAGE, not just the outcome: a red that fires for the wrong reason
looks exactly like a red that fires for the right one.
"""

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

import pytest

from belt import decoded, mise_config, shell_tree, task_shell
from tests.support import trees
from tests.support.ended import ended
from tests.support.shell_lints import OPENING, Planted

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support


def config(root: Path, **tasks: int) -> str:
    """Plant file tasks of the given weights, and the config naming them.

    Each task's file opens as every task file does (#2189), then holds a
    comment, a blank line and that many counted lines.

    Returns:
        The TOML text, each stanza naming its file under mise-tasks/.

    """
    out = ""
    for name, lines in tasks.items():
        task = name.replace("_", ":")
        rel = f"mise-tasks/{task.replace(':', '/')}"
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        body = "# why\n\n" + "".join(f"echo {i}\n" for i in range(lines))
        path.write_text(OPENING + body)
        out += f'[tasks."{task}"]\nfile = "{rel}"\n'
    return out


class Tasks:
    """The Done-when rows of #1544: task bodies under the same ceiling."""

    def __init__(self, tmp_path: Path) -> None:
        """Give each row a scratch directory for the config."""
        self.root = tmp_path
        self.cfg = self.root / "mise.toml"

    def enter(self, monkeypatch: pytest.MonkeyPatch, text: str) -> None:
        """Write the config, and run as the task that weighs it."""
        self.cfg.write_text(text)
        monkeypatch.setenv("MISE_TASK_NAME", "lint:task-shell")
        monkeypatch.setenv("ORG_FINDINGS", "")


@pytest.fixture
def tasks_state(tmp_path: Path) -> Tasks:
    """Give each row its own Tasks.

    Returns:
        The row's Tasks.

    """
    return Tasks(tmp_path)


def test_tasks_at_the_ceiling_passes(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Fifteen counted lines pass, comments and blanks free."""
    tasks_state.enter(monkeypatch, config(tasks_state.root, lint_a=15))
    rc = task_shell.task_ceiling([str(tasks_state.cfg)])
    assert (rc, capfd.readouterr()) == (
        0,
        ("task-shell: every task body fits 15 lines\n", ""),
    )


def test_a_config_that_is_not_toml_is_refused_by_name(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An undecodable config is a refusal naming it (#1681)."""
    with pytest.raises(decoded.UndecodableError) as refused:
        decoded.load_toml(b"lint")
    why = str(refused.value)
    tasks_state.enter(monkeypatch, "lint")
    rc = task_shell.task_ceiling([str(tasks_state.cfg)])
    out, err = capfd.readouterr()
    assert (rc, out) == (1, "")
    refusal, tally = err.splitlines()
    assert refusal == f"lint:task-shell: {tasks_state.cfg}: {why}"
    assert tally.startswith("lint:task-shell: 1 finding(s) — ")


def test_tasks_that_is_not_a_table_is_refused_by_name(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`tasks = 1` has no bodies to weigh; it is named, not a crash."""
    tasks_state.enter(monkeypatch, "tasks = 1\n")
    rc = task_shell.task_ceiling([str(tasks_state.cfg)])
    out, err = capfd.readouterr()
    assert (rc, out) == (1, "")
    assert err.splitlines()[0] == (
        f"lint:task-shell: {tasks_state.cfg}: tasks is not a table"
    )


def test_an_undecodable_config_does_not_hide_the_rest(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """#2500: the decoded config is judged, and no task file on its own.

    With a config unread, a task file is not known to be undeclared: it
    may be the unread config's.
    """
    with pytest.raises(decoded.UndecodableError) as refused:
        decoded.load_toml(b"lint")
    why = str(refused.value)
    other = tasks_state.root / "other"
    other.mkdir()
    second = other / "mise.toml"
    second.write_text(config(other, lint_a=16))
    config(tasks_state.root, fix_b=16)
    task = tasks_state.root / "mise-tasks" / "fix" / "b"
    files = [str(tasks_state.cfg), str(second), str(task)]
    tasks_state.enter(monkeypatch, "lint")
    rc = task_shell.task_ceiling(files)
    out, err = capfd.readouterr()
    assert (rc, out) == (1, "")
    assert err.splitlines() == [
        f"lint:task-shell: {tasks_state.cfg}: {why}",
        (
            f"lint:task-shell: {second}: task 'lint:a' holds a body of 16 lines, "
            "over the 15-line ceiling — move the logic out (CONTRIBUTING.md)"
        ),
        (
            "lint:task-shell: 2 finding(s) — task shell lives in a file that opens "
            "strict and holds at most 15 lines, no task runs `mise run` unanswered"
            " or sets a variable it loses there, and no comment opens as a directive"
        ),
    ]


def test_a_body_over_the_ceiling_is_red_by_name(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Sixteen lines is red, naming the task."""
    tasks_state.enter(monkeypatch, config(tasks_state.root, lint_a=16))
    rc = task_shell.task_ceiling([str(tasks_state.cfg)])
    err = capfd.readouterr().err
    assert rc == 1
    assert err.splitlines() == [
        (
            f"lint:task-shell: {tasks_state.cfg}: task 'lint:a' holds a body of 16 "
            "lines, over the 15-line ceiling — move the logic out (CONTRIBUTING.md)"
        ),
        (
            "lint:task-shell: 1 finding(s) — task shell lives in a file that opens "
            "strict and holds at most 15 lines, no task runs `mise run` unanswered"
            " or sets a variable it loses there, and no comment opens as a directive"
        ),
    ]


# Shell in a `run` (#2189): a string, or a list holding one, is red by
# file and task; a list of task references is mise's sequence and
# passes. On main the lint weighed a `run` string as a body, so the
# first row's message is one main's lint never printed.
def test_a_run_string_is_red_naming_the_file_and_task(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`run = "echo x"` is shell outside a file."""
    tasks_state.enter(monkeypatch, '[tasks."lint:x"]\nrun = "echo x"\n')
    rc = task_shell.task_ceiling([str(tasks_state.cfg)])
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"lint:task-shell: {tasks_state.cfg}: task 'lint:x' carries shell in `run`"
        " — move it to an executable file and name it with `file =` (a `run`"
        " may only list task references, #2189)\n"
    ) in err


def test_a_run_list_holding_a_string_is_red(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A string beside a task reference is shell in a `run`."""
    text = '[tasks."cov:a"]\nrun = [{ task = "test" }, "echo x"]\n'
    tasks_state.enter(monkeypatch, text)
    rc = task_shell.task_ceiling([str(tasks_state.cfg)])
    err = capfd.readouterr().err
    assert rc == 1
    assert f"{tasks_state.cfg}: task 'cov:a' carries shell in `run`" in err


def test_a_run_list_of_task_references_is_green(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """coverage:adopt's shape: references alone are mise's sequence."""
    text = '[tasks."cov:a"]\nrun = [{ task = "cov:start" }, { task = "test" }]\n'
    tasks_state.enter(monkeypatch, text)
    rc = task_shell.task_ceiling([str(tasks_state.cfg)])
    out, err = capfd.readouterr()
    assert (rc, err) == (0, "")
    assert "every task body fits 15 lines" in out


# mise's short forms are a `run` (#3113): the same rule judges them.
@pytest.mark.parametrize(
    "value",
    ['"echo hi"', '["echo hi", "echo ho"]', '[{ task = "y" }, "echo arr"]'],
    ids=["a string", "a list of strings", "a mixed list"],
)
def test_shell_in_a_short_task_is_red_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str], value: str
) -> None:
    """`x = "echo hi"` is `run = "echo hi"`: shell outside a file."""
    planted.write("mise.toml", f"[tasks]\nx = {value}\n")
    assert planted.task("lint:task-shell") == 1
    assert capfd.readouterr() == (
        "",
        (
            "lint:task-shell: mise.toml: task 'x' carries shell in `run` — move it"
            " to an executable file and name it with `file =` (a `run` may only list"
            " task references, #2189)\n"
            "lint:task-shell: 1 finding(s) — task shell lives in a file that opens"
            " strict and holds at most 15 lines, no task runs `mise run`"
            " unanswered or sets a variable it loses there, and no comment"
            " opens as a directive\n"
        ),
    )


def test_a_short_task_of_references_alone_is_clean(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """`x = [{ task = "y" }]` is mise's sequence, as in a `run`."""
    planted.write("mise.toml", '[tasks]\nx = [{ task = "y" }]\n')
    assert (planted.task("lint:task-shell"), capfd.readouterr()) == (
        0,
        ("task-shell: every task body fits 15 lines\n", ""),
    )


def test_a_refused_config_is_a_finding_on_its_file(
    planted: Planted, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The record's subject is the config; its words do not repeat it (#3113)."""
    planted.write("mise.toml", "tasks = 1\n")
    records = planted.root / "findings.jsonl"
    monkeypatch.setenv("MISE_TASK_NAME", "lint:task-shell")
    monkeypatch.setenv("ORG_FINDINGS", str(records))
    assert task_shell.task_ceiling(["mise.toml"]) == 1
    refusal = decoded.as_object(
        decoded.load_json(records.read_bytes().splitlines()[0]), "a record"
    )
    assert (refusal["subject"], refusal["message"]) == (
        "mise.toml",
        "tasks is not a table",
    )


def test_a_file_that_names_nothing_is_red(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A stanza's `file` that is not there has no shell to hold."""
    text = '[tasks."lint:x"]\nfile = "mise-tasks/lint/x"\n'
    tasks_state.enter(monkeypatch, text)
    rc = task_shell.task_ceiling([str(tasks_state.cfg)])
    err = capfd.readouterr().err
    assert rc == 1
    gone = tasks_state.root / "mise-tasks" / "lint" / "x"
    assert f"{tasks_state.cfg}: task 'lint:x': {gone} is not a file" in err


def test_a_templated_file_is_red(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A `file` this reader cannot follow is a finding, never a skip."""
    text = config(tasks_state.root, lint_a=1).replace(
        '"mise-tasks/', '"{{ env.ORG_PROBE_DIR }}/mise-tasks/'
    )
    tasks_state.enter(monkeypatch, text)
    monkeypatch.setenv("ORG_PROBE_DIR", str(tasks_state.root))
    assert task_shell.task_ceiling([str(tasks_state.cfg)]) == 1
    err = capfd.readouterr().err
    assert f"{tasks_state.cfg}: task 'lint:a': " in err
    assert "{{ env.ORG_PROBE_DIR }}/mise-tasks/lint/a" in err


def test_an_undeclared_task_file_is_a_task_of_its_own(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A file in mise-tasks/ no stanza names is weighed, named by its path."""
    config(tasks_state.root, lint_a=16)
    path = tasks_state.root / "mise-tasks" / "lint" / "a"
    tasks_state.enter(monkeypatch, "")
    rc = task_shell.task_ceiling([str(tasks_state.cfg), str(path)])
    err = capfd.readouterr().err
    assert rc == 1
    assert f"{path}: task 'lint:a' holds a body of 16 lines" in err


# The leading `set -euo pipefail` is the old pin's flags, moved into the
# file (#2189): the ceiling does not count it. Anywhere else it is a line.
@pytest.mark.parametrize(
    ("source", "weight"),
    [
        pytest.param(OPENING + "echo 1\necho 2\n", 2, id="leading set"),
        pytest.param("#!/usr/bin/env bash\necho 1\necho 2\n", 2, id="no set"),
        pytest.param(
            "#!/usr/bin/env bash\n# why\n\nset -euo pipefail\necho 1\n",
            1,
            id="set after comments",
        ),
        pytest.param(
            "#!/usr/bin/env bash\necho 1\nset -euo pipefail\n", 2, id="set not leading"
        ),
        pytest.param(OPENING + "set -euo pipefail\n", 1, id="a second set"),
        pytest.param(OPENING + "echo 'a\u2028b\fc'\n", 1, id="a newline alone ends"),
    ],
)
def test_the_leading_set_line_is_not_counted(source: str, weight: int) -> None:
    """One leading `set -euo pipefail` is free; any other counts."""
    assert task_shell.task_weight(source) == weight


@pytest.fixture
def planted(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Planted:
    """Give each row its own tree, entered.

    Returns:
        The row's Planted.

    """
    root = tmp_path / "tree"
    root.mkdir()
    monkeypatch.chdir(root)
    return Planted(root, track, as_task)


# How a task file opens (#3114). With no shebang the file runs under the
# machine's `sh`, and lint:shell, which finds shell by its shebang, never
# reads it.
UNOPENED = (
    ": a task file opens `#!/usr/bin/env bash` then `set -euo pipefail` (#2189)\n"
)


def opened(planted: Planted, source: str) -> int:
    """Run the lint over one task file, in a task directory and undeclared.

    Returns:
        Its status.

    """
    planted.write("mise-tasks/lint/x", source)
    return planted.task("lint:task-shell")


def test_a_task_file_with_no_shebang_is_red_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """#3114: strict mode alone does not say which shell runs the file."""
    assert opened(planted, "set -euo pipefail\necho hi\n") == 1
    assert capfd.readouterr() == (
        "",
        (
            f"lint:task-shell: mise-tasks/lint/x{UNOPENED}"
            "lint:task-shell: 1 finding(s) — task shell lives in a file that opens"
            " strict and holds at most 15 lines, no task runs `mise run`"
            " unanswered or sets a variable it loses there, and no comment"
            " opens as a directive\n"
        ),
    )


def test_an_empty_task_file_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A file of no line has no shebang: named, never a crash (#3566)."""
    assert opened(planted, "") == 1
    assert f"lint:task-shell: mise-tasks/lint/x{UNOPENED}" in capfd.readouterr().err


@pytest.mark.parametrize(
    "shebang",
    [
        pytest.param("#!/bin/sh", id="sh"),
        pytest.param("#!/bin/bash", id="bash by path"),
        pytest.param("\n#!/usr/bin/env bash", id="on line two"),
    ],
)
def test_another_shell_s_shebang_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], shebang: str
) -> None:
    """Line 1 is the one spelling, whole: any other is a second way."""
    assert opened(planted, f"{shebang}\nset -euo pipefail\n") == 1
    assert f"lint:task-shell: mise-tasks/lint/x{UNOPENED}" in capfd.readouterr().err


@pytest.mark.parametrize(
    "rest",
    [
        pytest.param("echo hi\n", id="never set"),
        pytest.param("echo hi\nset -euo pipefail\n", id="after a command"),
        pytest.param("set -eu\n", id="another spelling"),
        pytest.param("# set -euo pipefail\n", id="in a comment"),
        pytest.param("", id="nothing"),
    ],
)
def test_a_task_file_without_strict_mode_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], rest: str
) -> None:
    """A command before strict mode fails without ending the task."""
    assert opened(planted, f"#!/usr/bin/env bash\n{rest}") == 1
    assert f"lint:task-shell: mise-tasks/lint/x{UNOPENED}" in capfd.readouterr().err


def test_a_comment_between_the_two_lines_is_allowed(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A file says what it is for before its first command."""
    source = "#!/usr/bin/env bash\n# why\n\nset -euo pipefail\necho hi\n"
    assert (opened(planted, source), capfd.readouterr()) == (
        0,
        ("task-shell: every task body fits 15 lines\n", ""),
    )


def test_a_file_stanzas_name_is_held_to_its_opening_once(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The opening is the file's, not the task's: two names, one finding."""
    planted.write("scripts/x", "echo hi\n")
    planted.write(
        "mise.toml",
        '[tasks."lint:x"]\nfile = "scripts/x"\n[tasks."lint:y"]\nfile = "scripts/x"\n',
    )
    assert planted.task("lint:task-shell") == 1
    assert capfd.readouterr().err.count(f"lint:task-shell: scripts/x{UNOPENED}") == 1


def test_a_long_task_file_is_red_though_a_debt_file_lists_it(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """#3097: a task file has a ceiling and no list that excuses it."""
    planted.write("mise.toml", config(planted.root, lint_a=16))
    planted.write("security/task-shell-debt.txt", "mise.toml\tlint:a\t16\t# #1\n")
    assert planted.task("lint:task-shell") == 1
    assert capfd.readouterr() == (
        "",
        (
            "lint:task-shell: mise.toml: task 'lint:a' holds a body of 16 lines, over"
            " the 15-line ceiling — move the logic out (CONTRIBUTING.md)\n"
            "lint:task-shell: 1 finding(s) — task shell lives in a file that opens"
            " strict and holds at most 15 lines, no task runs `mise run`"
            " unanswered or sets a variable it loses there, and no comment"
            " opens as a directive\n"
        ),
    )


def test_no_mise_config_skips_clean(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tree tracking no mise config skips the task by name."""
    assert (planted.task("lint:task-shell"), capfd.readouterr()) == (
        0,
        ("lint:task-shell: no mise config or task file tracked, skipped\n", ""),
    )


def test_untracked_config_is_not_read(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked files only: an untracked long body leaves the tree skipped."""
    planted.write("mise.toml", config(planted.root, lint_a=16), tracked=False)
    assert (planted.task("lint:task-shell"), capfd.readouterr()) == (
        0,
        ("lint:task-shell: no mise config or task file tracked, skipped\n", ""),
    )


def test_every_task_of_a_config_is_read_past_one_with_nothing(
    tasks_state: Tasks,
) -> None:
    """A task with no file, a file that is gone, and shell in a `run` end nothing."""
    config(tasks_state.root, lint_d=3)
    tasks_state.cfg.write_text(
        '[tasks."lint:a"]\ndepends = ["x"]\n'
        '[tasks."lint:b"]\nfile = "gone"\n[tasks."lint:c"]\nrun = "echo"\n'
        '[tasks."lint:d"]\nfile = "mise-tasks/lint/d"\n',
    )
    tasks, _ = mise_config.task_files([str(tasks_state.cfg)])
    bodies, findings = task_shell.task_bodies(tasks)
    assert [b.name for b in bodies] == ["lint:d"]
    assert findings == [
        f"{tasks_state.cfg}: task 'lint:b': {tasks_state.root / 'gone'} is not a file",
        (
            f"{tasks_state.cfg}: task 'lint:c' carries shell in `run` — move it to an"
            " executable file and name it with `file =` (a `run` may only list task"
            " references, #2189)"
        ),
    ]


def test_every_config_and_task_file_is_read(tmp_path: Path) -> None:
    """Two configs' bodies and findings, and an undeclared task file."""
    one, two = tmp_path / "one", tmp_path / "two"
    for root in (one, two):
        root.mkdir()
        (root / "mise.toml").write_text(
            config(root, lint_a=1) + '[tasks."lint:x"]\nrun = "echo"\n'
        )
    undeclared = one / "mise-tasks" / "fix" / "b"
    undeclared.parent.mkdir()
    undeclared.write_text(OPENING)
    other = tmp_path / "README"
    other.write_text("")
    # A `.toml` is a config, never a task file, wherever it sits.
    toml = one / "mise-tasks" / "fix" / "c.toml"
    toml.write_text("")
    files = [str(one / "mise.toml"), str(two / "mise.toml"), str(other)]
    tasks, _ = mise_config.task_files([*files, str(toml), str(undeclared)])
    bodies, findings = task_shell.task_bodies(tasks)
    assert [(b.config, b.name, b.file) for b in bodies] == [
        (str(one / "mise.toml"), "lint:a", one / "mise-tasks" / "lint" / "a"),
        (str(two / "mise.toml"), "lint:a", two / "mise-tasks" / "lint" / "a"),
        (str(undeclared), "fix:b", undeclared),
    ]
    assert [f.split(":")[0] for f in findings] == [
        str(one / "mise.toml"),
        str(two / "mise.toml"),
    ]


def test_a_task_file_that_does_not_read_is_not_its_configs_refusal(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The body's own refusal ends the command; the config is not refused."""
    tasks_state.enter(monkeypatch, config(tasks_state.root, lint_a=3))
    (tasks_state.root / "mise-tasks" / "lint" / "a").write_bytes(
        OPENING.encode() + b"\xff\n"
    )
    tasks, _ = mise_config.task_files([str(tasks_state.cfg)])
    with pytest.raises(decoded.UndecodableError) as refused:
        task_shell.task_bodies(tasks)
    assert str(refused.value) == f"not UTF-8: byte {len(OPENING)} cannot be decoded"


# A task never executes `mise run` (#764), held by lint:task-shell over
# the task files (#2189).
#
# A nested mise races the parallel lint fan-out and cannot resolve its
# own lockfile (#82). What the table adds is both directions of every
# branch: an echoed remedy MAY say "run mise run fix:x" to a human, and
# lint:audit-scheduled greps the workflows for that exact string, so a
# check that cannot tell text from a command would red the belt for
# documenting its own rule.
def nested(body: str) -> list[str]:
    """Run the nested-mise check over one planted task file.

    Returns:
        The findings, which the row then reads or asserts empty.

    """
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        path = root / "mise-tasks" / "lint" / "probe"
        path.parent.mkdir(parents=True)
        path.write_text(OPENING + body)
        cfg = root / "mise.toml"
        cfg.write_text('[tasks."lint:probe"]\nfile = "mise-tasks/lint/probe"\n')
        tasks, _ = mise_config.task_files([str(cfg)])
        bodies, _ = task_shell.task_bodies(tasks)
        scripts, _ = task_shell.parsed(bodies)
        return [f.removeprefix(f"{path}") for f in task_shell.nested(scripts)]


def test_a_planted_invocation_reds_naming_the_task_and_line() -> None:
    """The finding has to be actionable: which task, which line."""
    found = nested('echo "one"\nmise run fix:probe\n')
    # The file opens with two lines, so the body's second is line 4.
    assert found == [
        (
            ":4: lint:probe: the task executes `mise run` — a nested mise races the "
            "parallel lint fan-out and cannot resolve its own lockfile, which made "
            "`mise run ci` unrunnable locally (#82). Share the step as a script "
            "both tasks invoke, or compose with `depends = [...]`; if dispatching "
            "by name is the job, answer for it with a `# nested-mise: <why>` "
            "comment on or above the line."
        )
    ]


def test_an_unplanted_body_is_green() -> None:
    """The other direction, so the row above is not vacuously true."""
    assert nested('echo "hello"\n') == []


def test_an_echoed_remedy_stays_green() -> None:
    """A message MAY tell a human to run the task. It may not run it."""
    assert nested('echo "  run mise run fix:probe" >&2\n') == []


def test_a_grep_pattern_stays_green() -> None:
    """lint:audit-scheduled greps the workflows for this exact string."""
    assert nested('grep -rEq "mise run audit:${t}" .github/workflows/\n') == []


def test_a_comment_inside_a_body_stays_green() -> None:
    """The belt states the rule in prose beside the code obeying it."""
    assert nested("# never obtained via `mise run fix:probe`\ntrue\n") == []


def test_an_unquoted_argument_is_not_a_command() -> None:
    """Position decides, not the presence of the words."""
    assert nested("echo mise run fix:probe\n") == []


def test_a_quoted_span_across_lines_stays_quoted() -> None:
    """The belt's awk programs run to fifty lines inside one `'…'`."""
    body = "awk '\nBEGIN { print \"x\" }\nmise run not-a-command\n' file\n"
    assert nested(body) == []


def test_an_assignment_prefix_is_still_a_command() -> None:
    """`CITATION_OUT=… mise run fix:citation` was the #764 site itself."""
    assert len(nested('OUT="${tmp}" mise run fix:probe > /dev/null\n')) == 1


def test_an_operator_leaves_command_position() -> None:
    """lint:tracks reached its fix half through `&&` inside a subshell."""
    assert len(nested('(cd "${tmp}" && mise run fix:probe) || true\n')) == 1


def test_a_command_substitution_is_a_command() -> None:
    """fix:input-forwarding read its API out of `$(mise run …)`."""
    assert len(nested("missing=$(mise run lint:probe 2>&1)\n")) == 1


def test_a_mise_run_in_a_quoted_substitution_is_seen() -> None:
    """Bash runs a `$(…)` between double quotes, as it does outside them."""
    [found] = nested('out="$(mise run x)"\n')
    assert found.startswith(":3: lint:probe: the task executes `mise run`")


def test_a_marker_above_the_line_excuses_it() -> None:
    """Where dispatching by name IS the job, the reason is written down."""
    body = '# nested-mise: dispatching by name is the job\nmise run "${t}"\n'
    assert nested(body) == []


def test_a_marker_may_end_a_block_of_comment_lines() -> None:
    """A reason long enough to be a reason takes more than one line."""
    body = (
        "# nested-mise: the names come from the caller's own config\n"
        "# and this task is collected by nothing, so the fan-out the\n"
        "# race needs never runs it.\n"
        'mise run "${t}"\n'
    )
    assert nested(body) == []


def test_a_trailing_marker_excuses_its_own_line() -> None:
    """On the line is as close as a marker can sit to what it excuses."""
    assert nested('mise run "${t}"  # nested-mise: dispatch is the job\n') == []


def test_a_marker_with_no_reason_is_not_a_marker() -> None:
    """An empty exemption is the seam the marker exists to prevent."""
    assert len(nested("# nested-mise:\nmise run fix:probe\n")) == 1


def test_code_between_the_marker_and_the_line_breaks_the_block() -> None:
    """A marker must answer for the invocation, not for its neighbour."""
    body = "# nested-mise: a reason\necho hi\nmise run fix:probe\n"
    assert len(nested(body)) == 1


# A command whose run sits two continuations down: unmarked it is red,
# so the marked row is not green for want of a command.
CONTINUED = (
    'if out=$(X="${tmp}" \\\n'
    '  Y="${belt}" \\\n'
    '  mise run "${task}" 2>&1); then\n'
    "  true\n"
    "fi\n"
)


def test_a_marker_above_a_continued_command_excuses_its_run() -> None:
    """The run sits two continuations down; the marker is above line one."""
    marker = "# nested-mise: running the assembled gate is the job\n"
    assert nested(marker + CONTINUED) == []
    [found] = nested(CONTINUED)
    assert found.startswith(":5: lint:probe: the task executes `mise run`")


def test_a_run_after_a_continuation_is_named_on_its_own_line() -> None:
    """Counted in the source, so a continuation above moves nothing."""
    found = nested("echo a \\\n  b\nmise run fix:probe\n")
    assert len(found) == 1
    assert found[0].startswith(":5:")


# The three places `conf.d` can be, none read before #3098.
@pytest.mark.parametrize(
    "config",
    [
        "mise/conf.d/x.toml",
        ".mise/conf.d/x.toml",
        ".config/mise/conf.d/x.toml",
        "sub/mise/conf.d/x.toml",
    ],
)
def test_the_task_reds_a_run_string_in_conf_d(
    planted: Planted, capfd: pytest.CaptureFixture[str], config: str
) -> None:
    """Shell in a `run` there is red, naming the file and the task."""
    planted.write(config, '[tasks."lint:x"]\nrun = "echo x"\n')
    assert planted.task("lint:task-shell") == 1
    assert (
        f"lint:task-shell: {config}: task 'lint:x' carries shell in `run`"
        in capfd.readouterr().err
    )


def test_a_vendored_config_is_not_read(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A config below vendor/ is another repository's."""
    planted.write("vendor/x/mise.toml", '[tasks."lint:x"]\nrun = "echo x"\n')
    assert (planted.task("lint:task-shell"), capfd.readouterr()) == (
        0,
        ("lint:task-shell: no mise config or task file tracked, skipped\n", ""),
    )


# The Done-when rows of #2189, through the task's own words in a planted
# repository: a `run` string, and `mise run test` in a task file with
# and without its marker.
def test_the_task_reds_a_run_string(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """`run = "echo x"` is red, naming the file and the task."""
    planted.write("mise.toml", '[tasks."lint:x"]\nrun = "echo x"\n')
    assert planted.task("lint:task-shell") == 1
    assert (
        "lint:task-shell: mise.toml: task 'lint:x' carries shell in `run`"
        in capfd.readouterr().err
    )


@pytest.mark.parametrize(
    ("marker", "red"),
    [
        pytest.param("", True, id="unanswered"),
        pytest.param(
            "# nested-mise: dispatching the suite is the job\n", False, id="marked"
        ),
    ],
)
def test_the_task_holds_a_nested_mise_run(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    *,
    marker: str,
    red: bool,
) -> None:
    """`mise run test` in a task file is refused unless a marker answers."""
    planted.write("mise-tasks/lint/probe", OPENING + marker + "mise run test\n")
    planted.write("mise.toml", '[tasks."lint:probe"]\nfile = "mise-tasks/lint/probe"\n')
    status = planted.task("lint:task-shell")
    _out, err = capfd.readouterr()
    if red:
        assert status == 1
        assert (
            "lint:task-shell: mise-tasks/lint/probe:3: lint:probe: the task executes"
            " `mise run`"
        ) in err
    else:
        assert status == 0, err


def runs(source: str) -> list[task_shell.MiseRun]:
    """Find what a script executes of mise.

    Returns:
        Each `mise run`.

    """
    return list(task_shell.mise_runs(shell_tree.read(source.encode(), "probe")))


@pytest.mark.parametrize(
    ("source", "found"),
    [
        pytest.param("mise run x", [(1, 1, False, [])], id="a run opening the text"),
        pytest.param("x mise run y", [], id="an argument"),
        pytest.param("mise install run", [], id="another subcommand"),
        pytest.param("mise", [], id="mise alone"),
        pytest.param("miser run x", [], id="another command"),
        pytest.param("mise run", [(1, 1, False, [])], id="no task"),
        pytest.param("mise run belt -- x", [(1, 1, True, [])], id="the belt"),
        pytest.param("\nmise run x", [(2, 2, False, [])], id="after a blank line"),
        pytest.param(
            "a; mise run x\n(mise run y)",
            [(1, 1, False, []), (2, 2, False, [])],
            id="after operators",
        ),
        pytest.param("! time mise run x", [(1, 1, False, [])], id="shell keywords"),
        pytest.param("exec mise run x", [(1, 1, False, [])], id="exec"),
        pytest.param("command mise run x", [(1, 1, False, [])], id="command"),
        pytest.param("nohup mise run x", [(1, 1, False, [])], id="nohup"),
        pytest.param(
            'A=1 exec env B=2=3 "C=x y" \\\n mise \\\n run x',
            [(2, 1, False, ["A", "B", "C"])],
            id="assigned and by env, continued",
        ),
    ],
)
def test_a_run_is_found_by_its_position(
    source: str, found: list[tuple[int, int, bool, list[str]]]
) -> None:
    """A run in command position: its lines, if it is the belt's, what is set."""
    assert runs(source) == found


MARKED = "# nested-mise: why"


@pytest.mark.parametrize(
    ("lines", "excused"),
    [
        pytest.param([MARKED, "mise run x"], True, id="marker on line one"),
        pytest.param(["mise run x", MARKED], False, id="marker below"),
        pytest.param([MARKED, "# more", "mise run x"], True, id="comment block"),
        pytest.param([MARKED, "#", "mise run x"], True, id="an empty comment"),
        pytest.param(["# a comment", "mise run x"], False, id="no marker"),
        pytest.param(["  " + MARKED, "mise run x"], True, id="indented marker"),
        pytest.param([MARKED, "", "mise run x"], False, id="blank line"),
        pytest.param([f"mise run x  {MARKED}"], True, id="trailing marker"),
        pytest.param(["mise run x  # nested-mise:"], False, id="no reason"),
        pytest.param(["A=1 \\", f"mise run x  {MARKED}"], True, id="on its own line"),
        pytest.param([MARKED, "A=1 \\", "mise run x"], True, id="continued"),
        pytest.param([MARKED, "A=1 \\", "  B=2 \\", "mise run x"], True, id="twice"),
        pytest.param([MARKED, "echo", "A=1 \\", "mise run x"], False, id="code above"),
        pytest.param([f"{MARKED} \\", "mise run x"], True, id="a comment's \\"),
        pytest.param([f"x {MARKED}", "mise run x"], False, id="code on line one"),
        pytest.param(
            ["true", f"x {MARKED}", "mise run x"], False, id="code before a marker"
        ),
        # The rows #1872 found: an escaped space and an escaped backslash
        # continue nothing, and a quoted marker is no comment.
        pytest.param([MARKED, "echo a \\ ", "mise run x"], False, id="escaped space"),
        pytest.param(
            [MARKED, "echo \\\\", "mise run x"], False, id="escaped backslash"
        ),
        pytest.param(
            ['echo "# nested-mise: x"; mise run x'], False, id="quoted marker"
        ),
        pytest.param(["x='", MARKED, "'", "mise run x"], False, id="marker in quotes"),
    ],
)
def test_a_marker_answers_from_the_comments_above_the_command(
    *, lines: list[str], excused: bool
) -> None:
    """The comment block directly above the command's first line."""
    script = shell_tree.read("\n".join(lines).encode(), "probe")
    [run] = task_shell.mise_runs(script)
    assert task_shell.excused(run, script.comments) is excused


# Through the check a caller runs: each is red, and was green before
# #1872 read continuations and markers as bash does.
@pytest.mark.parametrize(
    ("body", "line"),
    [
        pytest.param(f"{MARKED}\necho a \\ \nmise run x\n", 5, id="escaped space"),
        pytest.param(f"{MARKED}\necho \\\\\nmise run x\n", 5, id="backslash"),
        pytest.param('echo "# nested-mise: x"; mise run x\n', 3, id="quoted marker"),
    ],
)
def test_only_a_comment_above_the_command_answers(body: str, line: int) -> None:
    """A marker in quotes, or above another command, answers for nothing."""
    assert [f.split(" ", 1)[0] for f in nested(body)] == [f":{line}:"]


def test_an_excused_run_does_not_excuse_the_next() -> None:
    """Each run answers for itself."""
    found = nested(f"{MARKED}\nmise run a\nmise run b\n")
    assert [f.split(" ", 1)[0] for f in found] == [":5:"]


# A variable a task sets and loses at its `mise run` (#3609): the task mise
# starts there is given `[env]` afresh, so a name both set is `[env]`'s.
def setting(planted: Planted, header: str, body: str, config: str) -> int:
    """Run the lint over a task beside a root config.

    Returns:
        Its status.

    """
    planted.write("mise.toml", config)
    planted.write(
        "mise-tasks/test",
        f"#!/usr/bin/env bash\n{header}set -euo pipefail\n{body}",
    )
    return planted.task("lint:task-shell")


START = "mise run belt -- measured go test\n"
SETS_X = '[env]\nX = "0"\n'
X_IN_HEADER = '#MISE env={ X = "1" }\n'


@pytest.mark.parametrize(
    ("header", "body"),
    [
        pytest.param(X_IN_HEADER, START, id="its header"),
        pytest.param("", f"export X=a=b\n{START}", id="export"),
        pytest.param("", f"X=1\nexport A=2 X\n{START}", id="export by name"),
        pytest.param("", f"export X=1\nexport A=2\n{START}", id="export, then more"),
        pytest.param("", f"export A=${{B}} X=1\n{START}", id="export after another"),
        pytest.param("", f"X=1 {START}", id="in front"),
        pytest.param("", f"env X=1 {START}", id="in front, by env"),
        pytest.param("", f'X="${{A}} b" {START}', id="in front, quoted"),
        pytest.param("", f"X=${{A:-${{B}}}} {START}", id="in front, an expansion"),
        pytest.param("", f"X=$(cat a) {START}", id="in front, a substitution"),
        pytest.param("", f"A=$(X=1 {START.strip()})\n", id="in a substitution"),
        pytest.param("", f'A="$(X=1 {START.strip()})"\n', id="in a quoted one"),
        pytest.param("", f'export "X=1"\n{START}', id="export, quoted"),
    ],
)
def test_a_variable_a_task_sets_and_loses_is_red(
    planted: Planted, capfd: pytest.CaptureFixture[str], header: str, body: str
) -> None:
    """The variable and the config that sets it are named, and where it goes."""
    assert setting(planted, header, body, SETS_X) == 1
    assert capfd.readouterr() == (
        "",
        (
            "lint:task-shell: mise-tasks/test: test: the task sets X and starts"
            " `mise run`, which gives its task the X of [env] in mise.toml, so the"
            " task's own value is lost. Put it on the command: `mise run belt --"
            ' measured env X=<value> <command>` (CONTRIBUTING.md, "Coverage comes'
            ' from the one test run")\n'
            "lint:task-shell: 1 finding(s) — task shell lives in a file that opens"
            " strict and holds at most 15 lines, no task runs `mise run`"
            " unanswered or sets a variable it loses there, and no comment"
            " opens as a directive\n"
        ),
    )


@pytest.mark.parametrize(
    ("header", "body", "config"),
    [
        pytest.param(X_IN_HEADER, "go test\n", SETS_X, id="no mise run"),
        pytest.param("", "export X=1\necho mise run x\n", SETS_X, id="said, not run"),
        pytest.param(X_IN_HEADER, f"export X=1\n{START}", "", id="in no [env]"),
        pytest.param("", "mise run belt -- measured env X=1 go\n", SETS_X, id="on it"),
        pytest.param("", f"X=1 go vet\n{START}", SETS_X, id="another command's"),
        pytest.param(
            "",
            f"export A=1\nenv B=1 {START}",
            '[env]\nexport = "0"\nenv = "0"\n',
            id="a name the shell's own words have",
        ),
        pytest.param("", f"echo export X\n{START}", SETS_X, id="export as a word"),
        pytest.param("", f"export X${{A}}=1\n{START}", SETS_X, id="a built name"),
        pytest.param("", f"export A=1; X=1\n{START}", SETS_X, id="after an export"),
        pytest.param(
            '#MISE env={ _.file = "a" }\n',
            START,
            '[env]\n_.file = "b"\n',
            id="mise's directives",
        ),
    ],
)
def test_a_variable_that_is_not_lost_is_clean(
    planted: Planted,
    capfd: pytest.CaptureFixture[str],
    header: str,
    body: str,
    config: str,
) -> None:
    """Nothing is lost with no `mise run`, no such name in `[env]`, or by `env`."""
    assert (setting(planted, header, body, config), capfd.readouterr()) == (
        0,
        ("task-shell: every task body fits 15 lines\n", ""),
    )


def test_every_config_that_sets_a_lost_variable_is_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each variable is a finding, in every task; a config that sets none is not."""
    planted.write("mise.go.toml", '[env]\nX = "0"\nY = "0"\n')
    planted.write("mise.rust.toml", "")
    header = '#MISE env={ Y = "1", X = "1" }\n'
    assert setting(planted, header, START, SETS_X) == 1
    err = capfd.readouterr().err
    assert [line.split(", so the")[0] for line in err.splitlines()[:-1]] == [
        (
            f"lint:task-shell: mise-tasks/test: test: the task sets {name} and starts"
            f" `mise run`, which gives its task the {name} of [env] in {configs}"
        )
        for name, configs in (("X", "mise.go.toml, mise.toml"), ("Y", "mise.go.toml"))
    ]


def test_each_task_that_loses_a_variable_is_named(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every task file is read, past one that starts no `mise run`."""
    opening = f"#!/usr/bin/env bash\n{X_IN_HEADER}set -euo pipefail\n"
    for name, body in (("a", "go test\n"), ("b", START), ("c", START)):
        planted.write(f"mise-tasks/{name}", opening + body)
    planted.write("mise.toml", SETS_X)
    assert planted.task("lint:task-shell") == 1
    lines = capfd.readouterr().err.splitlines()
    assert [line.split(" and starts")[0] for line in lines[:-1]] == [
        "lint:task-shell: mise-tasks/b: b: the task sets X",
        "lint:task-shell: mise-tasks/c: c: the task sets X",
    ]


def test_a_stanzas_own_env_is_the_tasks(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A stanza that names its file sets its variables: mise reads no header there."""
    planted.write("scripts/x", f"#!/usr/bin/env bash\nset -euo pipefail\n{START}")
    stanza = '[tasks."x"]\nfile = "scripts/x"\nenv = { X = "1" }\n'
    planted.write("mise.toml", SETS_X + stanza)
    assert planted.task("lint:task-shell") == 1
    assert (
        "lint:task-shell: scripts/x: x: the task sets X and" in capfd.readouterr().err
    )


def test_an_env_that_is_no_table_is_refused_beside_the_rest(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The config that does not read is named once, and another's `[env]` is read."""
    planted.write("a/mise.toml", "env = 1\n")
    planted.write("scripts/x", f"#!/usr/bin/env bash\nset -euo pipefail\nX=1 {START}")
    planted.write("mise.toml", f'{SETS_X}[tasks."x"]\nfile = "scripts/x"\n')
    assert planted.task("lint:task-shell") == 1
    refusal, finding, tally = capfd.readouterr().err.splitlines()
    assert refusal.startswith("lint:task-shell: a/mise.toml: env is not ")
    assert finding.startswith("lint:task-shell: scripts/x: x: the task sets X and")
    assert tally.startswith("lint:task-shell: 2 finding(s) — ")


def test_a_variable_an_included_file_sets_is_lost_too(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Mise merges an included `[env]`: the belt's, and one of the tree's own."""
    planted.write("own.toml", '[env]\nX = "0"\n_.file = "a"\n')
    include = (
        'include = ["git::https://github.com/monumental-archive/.github.git'
        '//mise/include/base.toml?ref=0", "own.toml"]\n'
    )
    header = '#MISE env={ PROPTEST_TIMEOUT = "9", X = "1", _.file = "b" }\n'
    assert setting(planted, header, START, include + SETS_X) == 1
    err = capfd.readouterr().err
    assert [line.split(", so the")[0] for line in err.splitlines()[:-1]] == [
        (
            f"lint:task-shell: mise-tasks/test: test: the task sets {name} and starts"
            f" `mise run`, which gives its task the {name} of [env] in {files}"
        )
        for name, files in (
            ("PROPTEST_TIMEOUT", "mise/include/base.toml (included by mise.toml)"),
            ("X", "mise.toml, own.toml (included by mise.toml)"),
        )
    ]


def test_an_include_that_does_not_read_is_refused_beside_the_rest(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The config is named once, and another's `[env]` is still read."""
    planted.write("a/mise.toml", 'include = ["oci::x"]\n')
    assert setting(planted, X_IN_HEADER, START, SETS_X) == 1
    refusal, finding, tally = capfd.readouterr().err.splitlines()
    assert refusal == (
        "lint:task-shell: a/mise.toml: includes oci::x, which is no file of the belt's"
    )
    assert finding.startswith("lint:task-shell: mise-tasks/test: test: the task sets X")
    assert tally.startswith("lint:task-shell: 2 finding(s) — ")


def test_a_task_file_shfmt_cannot_parse_is_red_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Said once in shfmt's words, however many tasks run it; the rest is read."""
    planted.write("scripts/x", OPENING + "if\n")
    stanzas = "".join(f'[tasks."{n}"]\nfile = "scripts/x"\n' for n in ("x", "y"))
    planted.write("mise.toml", stanzas)
    planted.write("mise-tasks/z", OPENING + "mise run x\n")
    assert planted.task("lint:task-shell") == 1
    refusal, finding, tally = capfd.readouterr().err.splitlines()
    assert refusal == (
        "lint:task-shell: scripts/x: 3:1: `if` must be followed by a statement list"
    )
    assert finding.startswith("lint:task-shell: mise-tasks/z:3: z: the task executes")
    assert tally.startswith("lint:task-shell: 2 finding(s) — ")


def test_a_task_file_that_is_no_file_is_passed_over() -> None:
    """Deleted and not staged, and a submodule (#3704)."""
    with trees.standing(
        {"mise-tasks/a": None, "mise.toml": ""}, submodules=["mise-tasks/b"]
    ):
        said = ended("lint:task-shell", lambda: task_shell.main([]))
    assert said == (0, "task-shell: every task body fits 15 lines\n", "")


# A line mise takes for a directive (#3969), by how it opens: each opening
# measured on mise 2026.12.22, which warned of an invalid usage spec.
STRAY = (
    ": mise reads this line as a directive, by how it opens, and warns where it is"
    " none. Wrap the comment so that no line opens with that word; a directive is"
    " written `#MISE <key>=<value>` or `#USAGE <declaration>`\n"
)


@pytest.mark.parametrize(
    "line",
    [
        "# MISE names it",
        "# [MISE] names it",
        "#[MISE] names it",
        "//MISE names it",
        "#  MISE names it",
        "# MISERY names it",
        "#MISE_TASK names it",
        "# USAGE names it",
        "# [USAGE] names it",
        "::MISE names it",
        "--MISE names it",
        "#USAGE",
        "#[USAGE] flag '-f'",
        "#\tMISE names it",
        "#MISE names it",
        "#MISE",
        "# MISE hide=true",
        "#MISE  hide=true",
        "#MISE [env]",
        "#MISE # a=1",
        "#MISE hide=",
    ],
)
def test_a_comment_mise_reads_as_a_directive_is_red_by_line(
    planted: Planted, capfd: pytest.CaptureFixture[str], line: str
) -> None:
    """The file and the line are named, whether or not the header still reads."""
    source = f"#!/usr/bin/env bash\n#MISE quiet=true\n# It is what\n{line}\n"
    assert opened(planted, f"{source}set -euo pipefail\n") == 1
    err = capfd.readouterr().err
    assert err.count(f"lint:task-shell: mise-tasks/lint/x:4{STRAY}") == 1
    assert err.count(STRAY) == 1


@pytest.mark.parametrize(
    "lines",
    [
        pytest.param('#MISE description="a MISE b"', id="a string"),
        pytest.param('#MISE env={ X = "1" }\n#MISE hide=true', id="two"),
        pytest.param('#MISE tools."a:b".version="1"', id="a dotted key"),
        pytest.param('#MISE "depends"=[\n#MISE   "x",\n#MISE ]', id="several lines"),
        pytest.param("#USAGE flag '-f'", id="a declaration"),
        pytest.param("#USAGE names it", id="a declaration mise is to judge"),
        pytest.param("# The MISE_TASK_DIR\n# `MISE_TASK_DIR`", id="not at the start"),
        pytest.param("# [MISE names it\n## MISE\n # MISE", id="what mise passes over"),
    ],
)
def test_a_directive_as_the_canon_writes_it_is_clean(
    planted: Planted, capfd: pytest.CaptureFixture[str], lines: str
) -> None:
    """And so is a comment that holds the word anywhere else."""
    source = f"#!/usr/bin/env bash\n{lines}\nset -euo pipefail\n"
    assert (opened(planted, source), capfd.readouterr()) == (
        0,
        ("task-shell: every task body fits 15 lines\n", ""),
    )


@pytest.mark.parametrize(
    ("lines", "found"),
    [
        pytest.param(["#MISE a=[", "#MISE   1,", "true"], [1, 2], id="never closed"),
        pytest.param(["#MISE a=[", "# x", "#MISE ]"], [1, 3], id="broken off"),
        pytest.param(["#MISE a=", "#MISE b=1", "# MISE"], [1, 3], id="no value"),
        pytest.param(["#MISE a=[", "#MISE ]", "#MISE ]"], [3], id="closed twice"),
        pytest.param(["true", "//MISE", "", "# MISE"], [2, 4], id="each line"),
        pytest.param(["#MISE a=[ # why", "#MISE ]"], [], id="a comment in a value"),
        pytest.param(["#USAGE a", "# USAGE"], [2], id="after a declaration"),
    ],
)
def test_each_misread_line_is_found(lines: list[str], found: list[int]) -> None:
    """A value's own lines are the directive's, and no line after it is."""
    assert task_shell.misread("\n".join(lines)) == found


def test_a_header_that_stops_reading_hides_no_stray_comment(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The header's refusal is said, and the line of every file."""
    planted.write("mise-tasks/a", OPENING + "# MISE names it\n")
    planted.write("mise-tasks/b", OPENING + "#MISE_TASK_DIR\n")
    assert planted.task("lint:task-shell") == 1
    refusal, one, two, tally = capfd.readouterr().err.splitlines(keepends=True)
    assert refusal.startswith("lint:task-shell: mise-tasks/a: ")
    assert one == f"lint:task-shell: mise-tasks/a:3{STRAY}"
    assert two == f"lint:task-shell: mise-tasks/b:3{STRAY}"
    assert tally.startswith("lint:task-shell: 3 finding(s) — ")


def test_a_stanzas_file_is_searched_for_a_stray_comment_once(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Mise reads its lines too, though it takes no header there."""
    planted.write("scripts/x", OPENING + "#MISE names it\n")
    stanzas = "".join(f'[tasks."{n}"]\nfile = "scripts/x"\n' for n in ("x", "y"))
    planted.write("mise.toml", stanzas)
    assert planted.task("lint:task-shell") == 1
    found, tally = capfd.readouterr().err.splitlines(keepends=True)
    assert found == f"lint:task-shell: scripts/x:3{STRAY}"
    assert tally.startswith("lint:task-shell: 1 finding(s) — ")


def test_a_config_in_a_task_directory_is_no_task_file(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Mise reads tasks from a `.toml` there, and no line of it as a directive."""
    planted.write("mise-tasks/more.toml", "# MISE names it\n")
    assert (planted.task("lint:task-shell"), capfd.readouterr()) == (
        0,
        ("task-shell: every task body fits 15 lines\n", ""),
    )
