"""`belt canon-bump` on a planted tree, against a stand-in forge (#3461)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import canon_bump, launcher, lock_follow
from belt.release import forge

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support

CANON = "monumental-archive/.github"
OLD, NEW = "a" * 40, "b" * 40
GIT = f"git::https://github.com/{CANON}.git//mise"


def pins(sha: str, tag: str) -> dict[str, str]:
    """Write a tree's files, every canon pin in them at one release.

    Returns:
        Each file's text by its path.

    """
    uses = f"    uses: {CANON}/.github/workflows"
    return {
        ".github/workflows/ci.yml": (
            f"{uses}/ci.yml@{sha} # {tag}\n"
            f"{uses}/publish.yml@{sha} # {tag} # a note\n"
            f"  # uses: {CANON}/x@{OLD} # v1.0.0\n"
            f"    uses: actions/checkout@{OLD} # v1.0.0\n"
        ),
        "lefthook.yml": (
            f"  - git_url: https://github.com/{CANON}\n    ref: {tag}\n"
            "  - git_url: https://github.com/other/hooks\n    ref: v1.0.0\n"
        ),
        "renovate.json": (
            f'{{"extends": ["github>{CANON}#{tag}", "github>o/r#v1.0.0"]}}\n'
        ),
        "mise.toml": (
            f'include = ["{GIT}/include/base.toml?ref={sha}"] # {tag}\n'
            "[task_config]\n"
            "includes = [\n"
            '  "mise-tasks",\n'
            f'  "{GIT}/tasks?ref={sha}", # {tag}\n'
            f'  "git::https://github.com/o/r.git//t?ref={OLD}", # v1.0.0\n'
            "]\n"
        ),
        "mise.rust.toml": f'include = ["{GIT}/include/rust.toml?ref={sha}"]\n',
        "vendor/mise.toml": f'include = ["{GIT}/include/base.toml?ref={OLD}"]\n',
        "vendor/ci.yml": f"{uses}/ci.yml@{OLD} # v1.0.0\n",
        "README.md": f"{uses}/ci.yml@{OLD} # v1.0.0\n",
    }


@pytest.fixture
def bump(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Callable[[dict[str, str]], dict[str, str]]:
    """Stand in a repository whose canon's newest release is NEW, v2.0.0.

    Returns:
        What plants a tree's files, runs the command on them, and gives
        back their text.

    """
    for name, value in env(tmp_path / "home").items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(tmp_path)
    as_task("canon-bump")
    subprocess.run(["git", "init", "-q"], check=True)
    answers = {
        f"repos/{CANON}/releases/latest": "v2.0.0",
        f"repos/{CANON}/commits/v2.0.0": NEW,
    }

    def api(what: str, endpoint: str, *args: str) -> str:
        assert what in {
            f"read the newest release of {CANON}",
            "read the commit v2.0.0 names",
        }
        assert args == ("--jq", ".sha" if "commits" in endpoint else ".tag_name")
        return answers[endpoint]

    monkeypatch.setattr(forge, "api", api)
    monkeypatch.setattr(lock_follow, "relock", lambda: ["mise.lock"])

    def run(files: dict[str, str]) -> dict[str, str]:
        for name, text in files.items():
            path = Path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        subprocess.run(["git", "add", "-A"], check=True)
        assert launcher.launch(["canon-bump"]) == 0
        return {name: Path(name).read_text() for name in files}

    return run


def test_every_canon_pin_of_a_tree_is_moved_to_the_newest_release(
    bump: Callable[[dict[str, str]], dict[str, str]],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Sha and tag on every surface; another's pin, prose and vendor/ left alone."""
    assert bump(pins(OLD, "v1.0.0")) == pins(NEW, "v2.0.0")
    assert sorted(capfd.readouterr().out.splitlines()) == [
        f".github/workflows/ci.yml: {CANON} is v2.0.0",
        f"lefthook.yml: {CANON} is v2.0.0",
        "mise.lock: locked",
        f"mise.rust.toml: {CANON} is v2.0.0",
        f"mise.toml: {CANON} is v2.0.0",
        f"renovate.json: {CANON} is v2.0.0",
    ]


def test_a_tree_already_there_changes_nothing(
    bump: Callable[[dict[str, str]], dict[str, str]],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No file is written, and the locks are still brought up to date."""
    there = pins(NEW, "v2.0.0")
    assert bump(there) == there
    assert capfd.readouterr().out == "mise.lock: locked\n"


def test_a_file_that_is_not_utf_8_keeps_its_bytes(
    bump: Callable[[dict[str, str]], dict[str, str]],
) -> None:
    """The pin moves, and the byte beside it is written back as it was."""
    line = f"    uses: {CANON}/x.yml@%s # %s\n"
    Path("a.yml").write_bytes(b"# \xff\n" + (line % (OLD, "v1.0.0")).encode())
    bump({})
    assert Path("a.yml").read_bytes() == b"# \xff\n" + (line % (NEW, "v2.0.0")).encode()


def test_a_release_with_a_suffix_is_replaced_whole() -> None:
    """`v1.0.0-rc.1` leaves nothing of itself behind."""
    text = f'"github>{CANON}#v1.0.0-rc.1"'
    assert canon_bump.moved(text, CANON, "v2.0.0", NEW) == f'"github>{CANON}#v2.0.0"'


def test_a_repository_whose_name_ends_in_the_canons_is_left() -> None:
    """Its include is another tree's, and the canon's commit is not in it."""
    text = f'include = ["git::https://github.com/not{CANON}.git//mise?ref={OLD}"]\n'
    assert canon_bump.moved(text, CANON, "v2.0.0", NEW) == text


@pytest.mark.parametrize("quote", ['"', "'"])
def test_a_quoted_pin_is_moved(quote: str) -> None:
    """The form lint:canon-pins and Renovate read as one too."""
    text = f"  - uses: {quote}{CANON}/x.yml@%s{quote} # %s\n"
    moved = canon_bump.moved(text % (OLD, "v1.0.0"), CANON, "v2.0.0", NEW)
    assert moved == text % (NEW, "v2.0.0")
