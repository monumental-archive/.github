"""Table tests for the commands that hand one tool their files (#2706).

Twelve tasks only run a tool over the tracked files of their kind
(B item 2): fix:actions and lint:action-pins (pinact), fix:markdown
and lint:markdown (rumdl), fix:python and lint:python (ruff),
fix:toml (taplo), lint:hadolint, lint:machete, lint:typos, lint:yaml
(yamllint) and lint:editorconfig (editorconfig-checker). Each became a
belt command that reads its files in process and starts its tool
through `belt.tool_run.over`. A row per branch, the same for each, in
a tree it tracks, calling the command's `main` in this process as the
launcher ends it:

- a tree with none of its files is the task's own skip line, 0, and
  the tool never started;
- the tool is handed exactly the tracked files of the kind, with the
  task's arguments and the delivered config, and never an untracked
  file or a vendored one; a clean run prints the task's closing line;
- a red tool's own status is the command's (not xargs', #2706), or
  the task's refusal where the task wrote one, and no closing line;
- `--help` is the usage and the rule, for the commands HELP names.

The tool is recorded, not run: what it does with the files is its own,
and the rows that run the real tool are in each command's own file.
"""

import os
from typing import TYPE_CHECKING, NamedTuple, Protocol

import pytest

from belt import (
    action_pins,
    actions_fix,
    editorconfig,
    hadolint,
    launcher,
    machete,
    markdown_fix,
    markdown_lint,
    python_fix,
    python_lint,
    toml_fix,
    tool_run,
    typos,
    yaml_lint,
)
from belt.tree import MISE

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from tests.support import shared as support

PINACT = ["pinact", "run", "--config", str(MISE / "pinact.yaml")]
RUMDL = ["rumdl", "check", "--config", str(MISE / "rumdl.toml")]
RUFF = str(MISE / "ruff.toml")
WORKFLOWS = [".github/workflows/w.yml", "x/action.yml"]
MARKDOWN = ["a.md", "b.markdown"]
PYTHON = ["a.py", "b.pyi", "x/ruff.toml"]
YAML = ["a.yml", "b.yaml"]
FIX_MARKDOWN = (
    "findings above — run fix:markdown for the fixable ones; the rest by hand"
)
FIX_PYTHON = "findings above — run fix:python for ruff's safe fixes; the rest by hand"
FORMAT = "formatting differs from the org's — run fix:python"


class Row(NamedTuple):
    """One command: what it is handed, and what it says."""

    main: Callable[[list[str]], int]
    prog: str
    files: list[str]  # tracked, beside one file of another kind
    untracked: str  # a file of the kind, never tracked
    calls: list[list[str]]  # each command the tool is started with
    handed: list[str]  # the files each is handed
    skip: str  # stdout with none of its files tracked
    ok: str  # stdout after a clean run


ROWS = {
    "fix:actions": Row(
        actions_fix.main,
        "actions-fix",
        WORKFLOWS,
        ".github/workflows/new.yml",
        [PINACT],
        WORKFLOWS,
        "fix:actions: no workflows or actions, skipped\n",
        "",
    ),
    "lint:action-pins": Row(
        action_pins.main,
        "action-pins",
        WORKFLOWS,
        ".github/workflows/new.yml",
        [[*PINACT, "--fix=false", "--no-api"]],
        WORKFLOWS,
        "lint:action-pins: no workflows or actions, skipped\n",
        "lint:action-pins: ok\n",
    ),
    "fix:markdown": Row(
        markdown_fix.main,
        "markdown-fix",
        MARKDOWN,
        "new.md",
        [[*RUMDL, "--fix", "--fail-on", "never"]],
        MARKDOWN,
        "fix:markdown: no markdown tracked, skipped\n",
        "",
    ),
    "lint:markdown": Row(
        markdown_lint.main,
        "markdown-lint",
        MARKDOWN,
        "new.md",
        [RUMDL],
        MARKDOWN,
        "lint:markdown: no markdown tracked, skipped\n",
        "",
    ),
    "fix:python": Row(
        python_fix.main,
        "python-fix",
        PYTHON,
        "new.py",
        [
            ["ruff", "check", "--config", RUFF, "--fix", "--exit-zero"],
            ["ruff", "format", "--config", RUFF],
        ],
        PYTHON,
        "fix:python: no Python or ruff config tracked, skipped\n",
        "",
    ),
    "lint:python": Row(
        python_lint.main,
        "python-lint",
        PYTHON,
        "new.py",
        [
            ["ruff", "check", "--config", RUFF],
            ["ruff", "format", "--config", RUFF, "--check"],
        ],
        PYTHON,
        "lint:python: no Python or ruff config tracked, skipped\n",
        "",
    ),
    "fix:toml": Row(
        toml_fix.main,
        "toml-fix",
        ["a.toml", "vendor/b.toml"],
        "new.toml",
        [["taplo", "fmt", "--config", str(MISE / "taplo-org.toml")]],
        ["a.toml"],
        "fix:toml: no TOML tracked, skipped\n",
        "",
    ),
    "lint:hadolint": Row(
        hadolint.main,
        "hadolint",
        ["Dockerfile", "web/Dockerfile.dev"],
        "new.Dockerfile",
        [
            [
                "hadolint",
                "--failure-threshold",
                "style",
                "--disable-ignore-pragma",
                "--no-color",
            ]
        ],
        ["Dockerfile", "web/Dockerfile.dev"],
        "lint:hadolint: no Dockerfile tracked, skipped\n",
        "lint:hadolint: 2 Dockerfile(s) clean at style threshold\n",
    ),
    "lint:machete": Row(
        machete.main,
        "machete",
        ["Cargo.toml", "fuzz/Cargo.toml"],
        "scratch/Cargo.toml",
        [["cargo-machete"]],
        ["Cargo.toml", "fuzz/Cargo.toml"],
        "lint:machete: no Cargo.toml tracked, skipped\n",
        "lint:machete: no unused dependencies\n",
    ),
    "lint:yaml": Row(
        yaml_lint.main,
        "yaml-lint",
        [*YAML, "vendor/c.yml"],
        "new.yml",
        [["yamllint", "-c", str(MISE / "yamllint.yaml"), "--strict"]],
        YAML,
        "lint:yaml: no hand-written YAML tracked, skipped\n",
        "",
    ),
}
# Every tracked file is the kind: the skip is an empty tree, and the
# other kind's file is handed too.
EVERY = {
    "lint:typos": Row(
        typos.main,
        "typos",
        ["a.txt"],
        "new.txt",
        [["typos", "--force-exclude", "-c", str(MISE / "typos.toml")]],
        ["a.txt", "other.txt"],
        "lint:typos: empty tree, skipped\n",
        "",
    ),
    "lint:editorconfig": Row(
        editorconfig.main,
        "editorconfig",
        [".editorconfig", "vendor/b.txt"],
        "new.txt",
        [["editorconfig-checker", "--disable-indent-size"]],
        [".editorconfig", "other.txt"],
        "lint:editorconfig: empty tree, skipped\n",
        "lint:editorconfig: 2 file(s) checked\n",
    ),
}
COMMANDS = ROWS | EVERY
# What `--help` says each command does.
HELP = {
    "fix:markdown": "fix:markdown: rumdl writes its fixes to the tracked markdown.",
    "lint:markdown": (
        "lint:markdown: rumdl's full rule set over the tracked markdown."
    ),
    "fix:toml": "fix:toml: taplo rewrites the tracked TOML to the org's format.",
    "lint:yaml": (
        "lint:yaml: yamllint's full rule inventory over the hand-written YAML."
    ),
    "lint:typos": "lint:typos: spell-check every tracked file's contents and name.",
    "lint:editorconfig": (
        "lint:editorconfig: whole-file hygiene against the tracked .editorconfig."
    ),
}

type Calls = list[tuple[list[str], list[str]]]


class Record(Protocol):
    """The tool's stand-in: the statuses its calls end with, in turn."""

    def __call__(self, *statuses: int) -> Calls:
        """Record each call made, ending it with the next status."""
        ...


class Ran(Protocol):
    """A task's command, run in a tree that tracks some files."""

    def __call__(
        self, task: str, files: list[str], untracked: tuple[str, ...] = ()
    ) -> int:
        """Run the command; its status."""
        ...


@pytest.fixture
def record(monkeypatch: pytest.MonkeyPatch) -> Record:
    """Give a row the stand-in for the tool: `tool_run.over`, recorded.

    Returns:
        The recorder: the statuses each call ends with, in turn, in; each
        call's command and files, as they are made, out.

    """

    def recorded(*statuses: int) -> Calls:
        calls = []

        def over(
            command: list[str], files: list[str], env: Mapping[str, str] = os.environ
        ) -> int:
            assert env is os.environ
            calls.append((command, files))
            return statuses[len(calls) - 1]

        monkeypatch.setattr(tool_run, "over", over)
        return calls

    return recorded


@pytest.fixture
def ran(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
) -> Ran:
    """Give a row its task's command, run in a tree it plants.

    Returns:
        The runner: the task, the files to track and the files to leave
        untracked, in; the command's status as the launcher ends it, out.

    """

    def run(task: str, files: list[str], untracked: tuple[str, ...] = ()) -> int:
        as_task(task)
        for rel in files:
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / rel).write_text("x\n")
        track(tmp_path)
        for rel in untracked:
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / rel).write_text("x\n")
        monkeypatch.chdir(tmp_path)
        return launcher.ended(lambda: COMMANDS[task].main([]))

    return run


@pytest.mark.parametrize("task", COMMANDS)
def test_none_of_its_files_is_the_task_s_skip(
    task: str, ran: Ran, record: Record, capfd: pytest.CaptureFixture[str]
) -> None:
    """The task's own line, 0, and the tool never started."""
    calls = record()
    status = ran(task, [] if task in EVERY else ["other.txt"])
    assert (status, calls, capfd.readouterr()) == (0, [], (COMMANDS[task].skip, ""))


@pytest.mark.parametrize("task", COMMANDS)
def test_the_tool_is_handed_the_tracked_files_of_its_kind(
    task: str, ran: Ran, record: Record, capfd: pytest.CaptureFixture[str]
) -> None:
    """Its arguments and config, the tracked files; then its closing line."""
    row = COMMANDS[task]
    calls = record(*(0 for _ in row.calls))
    assert ran(task, [*row.files, "other.txt"], (row.untracked,)) == 0
    assert calls == [(command, row.handed) for command in row.calls]
    assert capfd.readouterr() == (row.ok, "")


@pytest.mark.parametrize(
    "task", [t for t in COMMANDS if t not in {"lint:markdown", "lint:python"}]
)
def test_the_tool_s_red_is_the_command_s_status(
    task: str, ran: Ran, record: Record, capfd: pytest.CaptureFixture[str]
) -> None:
    """The tool's own status, not xargs', and no closing line (#2706).

    A fixer whose first pass is red starts no second: fix:python's
    formatter waits on its fixes.
    """
    calls = record(2)
    status = ran(task, COMMANDS[task].files)
    assert (status, len(calls), capfd.readouterr()) == (2, 1, ("", ""))


def test_a_red_rumdl_is_lint_markdown_s_refusal(
    ran: Ran, record: Record, capfd: pytest.CaptureFixture[str]
) -> None:
    """The report is rumdl's own; the task's one finding names the fixer."""
    record(2)
    assert (ran("lint:markdown", MARKDOWN), capfd.readouterr()) == (
        1,
        ("", f"lint:markdown: {FIX_MARKDOWN}\n"),
    )


@pytest.mark.parametrize(
    ("statuses", "said"),
    [
        ((1, 0), [FIX_PYTHON]),
        ((0, 1), [FORMAT]),
        ((1, 1), [FIX_PYTHON, FORMAT]),
    ],
    ids=["check", "format", "both"],
)
def test_each_red_ruff_check_is_said_and_lint_python_is_red_once(
    statuses: tuple[int, int],
    said: list[str],
    ran: Ran,
    record: Record,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Both checks run whatever the first found; one red, 1 (#2500)."""
    calls = record(*statuses)
    status = ran("lint:python", PYTHON)
    err = "".join(f"lint:python: {line}\n" for line in said)
    assert (status, len(calls), capfd.readouterr()) == (1, 2, ("", err))


def test_no_editorconfig_is_refused_before_the_checker(
    ran: Ran, record: Record, capfd: pytest.CaptureFixture[str]
) -> None:
    """Without it every check passes vacuously (#403): 1, the checker unstarted."""
    calls = record()
    refused = (
        "lint:editorconfig: no .editorconfig tracked — copy"
        " scaffold/.editorconfig (#403)\n"
        "  without it every editorconfig-checker check vacuously passes\n"
    )
    status = ran("lint:editorconfig", ["a.txt"])
    assert (status, calls, capfd.readouterr()) == (1, [], ("", refused))


@pytest.mark.parametrize("task", COMMANDS)
def test_an_argument_is_a_usage_error(
    task: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """The commands take none: argparse's 2, naming the command."""
    with pytest.raises(SystemExit) as ended:
        COMMANDS[task].main(["x"])
    assert ended.value.code == 2
    assert capfd.readouterr().err.startswith(f"usage: belt {COMMANDS[task].prog}")


@pytest.mark.parametrize("task", HELP)
def test_help_names_the_command_and_its_rule(
    task: str, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` is the usage and the rule, and no option of the command's."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        COMMANDS[task].main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr().out == (
        f"usage: belt {COMMANDS[task].prog} [-h]\n\n"
        f"{HELP[task]}\n\n"
        "options:\n  -h, --help  show this help message and exit\n"
    )
