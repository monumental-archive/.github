"""Table tests for `belt task-names`, the plan job's check (#3546).

Each row is a repository with tasks of its own, held to the names of the
belt's real task files.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from belt import identity, launcher, mise_config, task_names

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

HEAD = "::error::plan: a task of this repository takes a belt task's name:"
FIX = (
    "  rename the task; a table may set `mise_env` alone, on a task whose file"
    " says `# gate: repository-toolchain`"
)
FILE = "#!/usr/bin/env bash\nset -euo pipefail\n"


@pytest.fixture
def tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_task: Callable[[str], None]
) -> Path:
    """Stand in an empty repository, as the plan job of its gate does.

    Returns:
        Its root.

    """
    as_task("plan")
    monkeypatch.setenv("GITHUB_REPOSITORY", "octo/consumer")
    root = tmp_path / "tree"
    root.mkdir()
    monkeypatch.chdir(root)
    return root


@pytest.fixture
def ended(tree: Path, track: support.Track) -> Callable[[dict[str, str]], int]:
    """Give a row the check, run on the files it names.

    Returns:
        A function that plants the files and returns the status.

    """

    def run(files: dict[str, str]) -> int:
        for name, text in files.items():
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_text(text)
        track(tree)
        return launcher.ended(lambda: task_names.main([]))

    return run


def test_a_repository_of_its_own_names_passes(
    ended: Callable[[dict[str, str]], int], capfd: pytest.CaptureFixture[str]
) -> None:
    """Its files and tables, and a belt task given one more environment."""
    files = {
        "mise-tasks/test": FILE,
        "mise-tasks/lint/docs": FILE,
        "mise.toml": '[tasks."lint:own"]\nrun = "true"\n',
        "mise.rust.toml": '[tasks."lint:rust"]\nmise_env = "python,rust"\n',
    }
    assert ended(files) == 0
    count = len(mise_config.belt_tasks())
    said = f"task-names: none of the belt's {count} task names is taken\n"
    assert capfd.readouterr() == (said, "")


@pytest.mark.parametrize(
    ("files", "taken"),
    [
        (
            {"mise-tasks/lint/dco": FILE},
            ["  mise-tasks/lint/dco: takes the name of mise/tasks/lint/dco, lint:dco"],
        ),
        (
            {"mise-tasks/lint/dco/_default": FILE},
            [
                (
                    "  mise-tasks/lint/dco/_default: takes the name of"
                    " mise/tasks/lint/dco, lint:dco"
                )
            ],
        ),
        (
            {"mise.toml": '[tasks."lint:dco"]\nmise_env = "rust"\n'},
            [
                (
                    '  mise.toml: [tasks."lint:dco"] gives mise_env to {dco},'
                    " which runs none of this repository's tools"
                )
            ],
        ),
        (
            {"mise-tasks/ci": FILE},
            ["  mise-tasks/ci: takes the name of mise/tasks/ci/_default, ci"],
        ),
        (
            {"mise.toml": '[tasks."lint:dco"]\nrun = "true"\n'},
            ['  mise.toml: [tasks."lint:dco"] sets run on the task of {dco}'],
        ),
        (
            {"mise.toml": '[tasks]\n"lint:dco" = "true"\n'},
            ['  mise.toml: [tasks."lint:dco"] sets run on the task of {dco}'],
        ),
        (
            {
                "mise-tasks/lint/dco": FILE,
                "mise.linux.toml": (
                    '[tasks."lint:dco"]\nmise_env = "rust"\nfile = "x"\nenv = {}\n'
                ),
            },
            [
                "  mise-tasks/lint/dco: takes the name of {dco}, lint:dco",
                (
                    '  mise.linux.toml: [tasks."lint:dco"] sets env, file on the'
                    " task of {dco}"
                ),
            ],
        ),
    ],
    ids=[
        "a file",
        "a group's default",
        "an environment",
        "a leg",
        "a table",
        "a string",
        "both",
    ],
)
def test_a_belt_tasks_name_is_refused(
    files: dict[str, str],
    taken: list[str],
    ended: Callable[[dict[str, str]], int],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each finding names the repository's file and the belt's."""
    assert ended(files) == 1
    out, err = capfd.readouterr()
    said = [line.replace("{dco}", "mise/tasks/lint/dco") for line in taken]
    assert (out, err.splitlines()) == ("", [HEAD, *said, FIX])


def test_a_name_taken_through_a_link_is_refused(
    tree: Path,
    ended: Callable[[dict[str, str]], int],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Git lists the link alone, and mise follows it."""
    (tree / "mise-tasks").mkdir()
    (tree / "mise-tasks" / "lint").symlink_to("../other")
    assert ended({"other/dco": FILE}) == 1
    out, err = capfd.readouterr()
    said = "  mise-tasks/lint/dco: takes the name of mise/tasks/lint/dco, lint:dco"
    assert (out, err.splitlines()) == ("", [HEAD, said, FIX])


def test_the_canons_tasks_are_the_belts(
    ended: Callable[[dict[str, str]], int],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """By the run's repository, never by a file a pull request could add."""
    monkeypatch.setenv("GITHUB_REPOSITORY", identity.repository())
    assert ended({"mise-tasks/lint/dco": FILE}) == 0
    said = "task-names: the canon's tasks are the belt's own\n"
    assert capfd.readouterr() == (said, "")
