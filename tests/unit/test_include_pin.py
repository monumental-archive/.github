"""Table tests for `belt include-pin`, the plan job's check (#3459).

Each row is a repository with tracked mise configs, and the commit the
gate stub pins as the argument, which the plan job reads from the canon
tree the run resolved.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from belt import identity, include_pin, launcher

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

CANON = "octo/canon"
SHA = "a" * 40
MOVED = "b" * 40
AT = f"git::https://github.com/{CANON}.git//mise"
TOOLS = f'include = ["{AT}/include/base.toml?ref={SHA}"]\n'
TASKS = f'[task_config]\nincludes = ["{AT}/tasks?ref={SHA}", "mise-tasks"]\n'
HEAD = (
    "::error::plan: the belt this repository includes is not the one its gate"
    f" pins, {SHA}:"
)
FIX = "  set each `?ref=` to the gate stub's commit, then `mise lock`"


@pytest.fixture
def ended(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Callable[[dict[str, str]], int]:
    """Give a row the check, run in a repository of the files it names.

    Returns:
        A function that plants the files and returns the status.

    """
    as_task("plan")
    canon = tmp_path / "canon"
    (canon / "security").mkdir(parents=True)
    (canon / "security" / "identity.toml").write_text(
        'owner = "octo"\nrepo = "canon"\n'
    )
    monkeypatch.setattr(identity, "ROOT", canon)
    monkeypatch.setenv("GITHUB_REPOSITORY", "octo/consumer")
    tree = tmp_path / "tree"
    tree.mkdir()
    monkeypatch.chdir(tree)

    def run(files: dict[str, str]) -> int:
        for name, text in files.items():
            (tree / name).write_text(text)
        track(tree)
        return launcher.ended(lambda: include_pin.main([SHA]))

    return run


def test_a_belt_at_the_stubs_commit_passes(
    ended: Callable[[dict[str, str]], int], capfd: pytest.CaptureFixture[str]
) -> None:
    """Tools and tasks, and an environment's tools beside them."""
    rust = f'include = ["{AT}/include/rust.toml?ref={SHA}"]\n'
    assert ended({"mise.toml": TOOLS + TASKS, "mise.rust.toml": rust}) == 0
    assert capfd.readouterr() == (
        f"include-pin: 3 entries at {SHA}, the gate stub's commit\n",
        "",
    )


@pytest.mark.parametrize(
    ("files", "wrong"),
    [
        (
            {"mise.toml": TOOLS + TASKS.replace(SHA, MOVED)},
            [f"  mise.toml: mise/tasks at {MOVED}"],
        ),
        (
            {"mise.toml": TOOLS.replace(f"?ref={SHA}", "") + TASKS},
            ["  mise.toml: mise/include/base.toml at no commit"],
        ),
        (
            {
                "mise.toml": TOOLS + TASKS,
                "mise.rust.toml": f'include = ["{AT}/include/rust.toml?ref={MOVED}"]\n',
            },
            [f"  mise.rust.toml: mise/include/rust.toml at {MOVED}"],
        ),
        ({"mise.toml": TOOLS}, ["  no mise config includes mise/tasks"]),
        (
            {},
            [
                "  no mise config includes mise/include/base.toml",
                "  no mise config includes mise/tasks",
            ],
        ),
        (
            {"mise.toml": TOOLS + TASKS.replace(CANON, "octo/fork")},
            ["  no mise config includes mise/tasks"],
        ),
    ],
    ids=["moved", "no commit", "an environment's", "no tasks", "no config", "a fork's"],
)
def test_another_belt_is_refused(
    files: dict[str, str],
    wrong: list[str],
    ended: Callable[[dict[str, str]], int],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each entry that is not the stub's, and each the gate cannot do without."""
    assert ended(files) == 1
    out, err = capfd.readouterr()
    assert (out, err.splitlines()) == ("", [HEAD, *wrong, FIX])


def test_the_canon_is_its_own_belt(
    ended: Callable[[dict[str, str]], int],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """By the run's repository, never by a file a pull request could add."""
    monkeypatch.setenv("GITHUB_REPOSITORY", CANON)
    assert ended({"mise.toml": 'include = ["mise/include/base.toml"]\n'}) == 0
    said = "include-pin: the canon includes the belt from its own tree\n"
    assert capfd.readouterr() == (said, "")
