"""Table tests for belt/codecov_yml.py, lint:codecov-yml's command (#1532).

Codecov is the badge feed and nothing else: the gate's coverage:check
is the one coverage threshold. The org turns Codecov's statuses off
once, in Codecov's organisation Global YAML, and a repository file
replaces that default. The lint is red by name on any tracked file at a
location Codecov reads: four names, at the root or under dev/ or
.github/ (codecov/umbrella libs/shared/shared/yaml/fetcher.py).

A row per branch, each in a tree it tracks, calling the command's
`main` in this process as the launcher ends it. Every red row asserts
the exact message (#650).
"""

from typing import TYPE_CHECKING

import pytest

from belt import codecov_yml, launcher

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

GREEN = "lint:codecov-yml: no Codecov config tracked; the org's Global YAML applies\n"
NAMES = ("codecov.yml", ".codecov.yml", "codecov.yaml", ".codecov.yaml")
DIRS = ("", "dev/", ".github/")
# edtf's file as it stood on main, 2026-11-18: quoted 'off' strings,
# which Codecov's validator rejects, so the statuses stayed on.
EDTF = "coverage:\n  status:\n    project: 'off'\n    patch: 'off'\n"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task("lint:codecov-yml")


pytestmark = pytest.mark.usefixtures("_task")


def lint(
    tree: Path,
    files: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
) -> int:
    """Plant and track the files, then lint the tree.

    Returns:
        The command's status, as the launcher ends it.

    """
    for rel, text in files.items():
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text(text)
    track(tree)
    monkeypatch.chdir(tree)
    return launcher.ended(lambda: codecov_yml.main([]))


def red(*paths: str) -> str:
    """Spell the finding naming each tracked config.

    Returns:
        The finding's lines.

    """
    return "".join([
        "lint:codecov-yml: tracked Codecov config overrides the org's Global YAML:\n",
        *(f"  {path}\n" for path in paths),
        "  the org turns Codecov's statuses off once, org-wide (#1532);\n",
        "  remove the file; docs/runbook.md's Codecov entry holds the rule\n",
    ])


@pytest.mark.parametrize(
    "files",
    [
        {"README.md": "x\n"},
        {"docs/codecov.yml": EDTF, ".github/workflows/codecov.yml": EDTF},
        {"codecov.json": EDTF},
    ],
    ids=["none", "deeper", "other-name"],
)
def test_no_config_codecov_reads_is_green(
    files: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """Codecov reads no deeper folder and no other name: the org default."""
    status = lint(tmp_path, files, monkeypatch, track)
    assert (status, capfd.readouterr()) == (0, (GREEN, ""))


@pytest.mark.parametrize("path", [f"{d}{n}" for d in DIRS for n in NAMES])
def test_every_location_codecov_reads_is_red(
    path: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """Each of the twelve locations reds alone, named."""
    status = lint(tmp_path, {path: EDTF}, monkeypatch, track)
    assert (status, capfd.readouterr()) == (1, ("", red(path)))


def test_every_hit_is_named(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """Several files are all listed, in git's order."""
    files = {"dev/.codecov.yaml": EDTF, "codecov.yml": EDTF}
    status = lint(tmp_path, files, monkeypatch, track)
    assert (status, capfd.readouterr()) == (
        1,
        ("", red("codecov.yml", "dev/.codecov.yaml")),
    )


def test_an_untracked_file_is_green(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
) -> None:
    """Tracked files only: an untracked config is not the tree's."""
    track(tmp_path)
    (tmp_path / "codecov.yml").write_text(EDTF)
    monkeypatch.chdir(tmp_path)
    status = launcher.ended(lambda: codecov_yml.main([]))
    assert (status, capfd.readouterr()) == (0, (GREEN, ""))


def test_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """Its prog and its description, the docstring's first line."""
    with pytest.raises(SystemExit) as ended:
        codecov_yml.main(["--help"])
    assert ended.value.code == 0
    assert " ".join(capfd.readouterr().out.split()) == (
        "usage: belt codecov-yml [-h]"
        " lint:codecov-yml: no repository tracks a Codecov config."
        " options: -h, --help show this help message and exit"
    )
