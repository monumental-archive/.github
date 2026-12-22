"""Run `belt/levels_publish.py`: level.yml's publish step (#1934, #2191).

Each row calls the command's `main` in this process, from a working
directory holding `levels/` with one rendered cell. The push is real:
git's `url.<base>.insteadOf` sends the exact URL the command builds,
token and all, to a bare repository in the row's scratch, so a row that
finds the cells there has proved the URL too, and the refspec: every
row's git pushes nothing by default (`push.default=nothing`).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import launcher, levels_publish
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

COMMAND = "levels-publish"
REPO = "org/repo"
URL = f"https://x-access-token:{support.FAKE_CREDENTIAL}@github.com/{REPO}.git"
CELL = "build.json"


class LevelsPublish:
    """A workspace with rendered cells, and a bare remote the URL reaches."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Make the workspace, the cells and the remote."""
        self.make_env = env
        self.tmp = tmp_path
        self.work = tmp_path / "work"
        (self.work / "levels").mkdir(parents=True)
        (self.work / "levels" / CELL).write_text('{"level": 3}\n')
        self.remote = tmp_path / "remote.git"

    def enter(self, monkeypatch: pytest.MonkeyPatch, *, remote: bool = True) -> None:
        """Set the step's world: its inputs, the URL's rewrite, the cwd.

        `remote` False leaves the URL reaching nothing.
        """
        if remote:
            subprocess.run(
                ["git", "init", "-q", "--bare", str(self.remote)],
                check=True,
                env=self.make_env(self.tmp / "home"),
            )
        env = self.make_env(
            self.tmp / "home",
            GH_TOKEN=support.FAKE_CREDENTIAL,
            GITHUB_REPOSITORY=REPO,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_COUNT="2",
            GIT_CONFIG_KEY_0=f"url.{self.remote.as_uri()}.insteadOf",
            GIT_CONFIG_VALUE_0=URL,
            # A runner's git may push nothing by default: the refspec is
            # the command's own.
            GIT_CONFIG_KEY_1="push.default",
            GIT_CONFIG_VALUE_1="nothing",
            # A workflow step's: the writer names the command (#1934).
            MISE_TASK_NAME="",
            ORG_FINDINGS="",
        )
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        # The runner names no identity, so the bot's the step configures
        # is the one that commits; the harness's would override it.
        for role in ("AUTHOR", "COMMITTER"):
            for part in ("NAME", "EMAIL"):
                monkeypatch.delenv(f"GIT_{role}_{part}")
        monkeypatch.chdir(self.work)
        monkeypatch.setattr(sys, "argv", [COMMAND])

    def published(self, *args: str) -> str:
        """Read the remote's levels branch.

        Returns:
            git's answer for the arguments, against `levels`.

        """
        return subprocess.run(
            ["git", "-C", str(self.remote), *args],
            check=True,
            capture_output=True,
            text=True,
            env=self.make_env(self.tmp / "home"),
        ).stdout


@pytest.fixture
def levels(tmp_path: Path, env: support.Env) -> LevelsPublish:
    """Give each row its own LevelsPublish.

    Returns:
        The row's LevelsPublish.

    """
    return LevelsPublish(tmp_path, env=env)


def test_the_cells_are_pushed_to_the_levels_branch(
    levels: LevelsPublish,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Nothing to investigate: committed by the bot, force-pushed, green."""
    levels.enter(monkeypatch)
    status = levels_publish.main(["--investigate", "0"])
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "")
    assert levels.published("ls-tree", "--name-only", "levels") == f"{CELL}\n"
    assert levels.published("log", "-1", "--format=%an <%ae>%n%B", "levels") == (
        f"{levels_publish.BOT_NAME} <{levels_publish.BOT_EMAIL}>\n"
        "chore: publish measured levels\n\n"
        f"Rendered by stele level in {REPO}; this repository judges itself.\n\n"
    )


def test_a_published_branch_is_replaced(
    levels: LevelsPublish,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each run publishes one commit of its own, over whatever was there."""
    levels.enter(monkeypatch)
    assert levels_publish.main(["--investigate", "0"]) == 0
    shutil.rmtree(levels.work / "levels" / ".git")
    (levels.work / "levels" / CELL).write_text('{"level": 2}\n')
    status = levels_publish.main(["--investigate", "0"])
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "")
    assert levels.published("rev-list", "--count", "levels") == "1\n"
    assert levels.published("show", f"levels:{CELL}") == '{"level": 2}\n'


def test_a_regression_is_refused_after_the_push(
    levels: LevelsPublish,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Exit 4 before: the good cells still publish, then one finding."""
    levels.enter(monkeypatch)
    status = levels_publish.main(["--investigate", "4"])
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == (
        "::error::levels-publish: a cell that was judged before cannot be"
        " judged now — investigate; good reports were not overwritten\n"
    )
    assert levels.published("ls-tree", "--name-only", "levels") == f"{CELL}\n"


def test_a_failed_push_ends_with_gits_status(
    levels: LevelsPublish,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """No remote to reach: git's own error and status, and no finding."""
    levels.enter(monkeypatch, remote=False)
    with pytest.raises(SystemExit) as ended:
        levels_publish.main(["--investigate", "4"])
    _, err = capfd.readouterr()
    assert ended.value.code == support.GIT_FATAL
    assert "does not appear to be a git repository" in err
    assert "::error::" not in err


@pytest.mark.parametrize(
    "missing",
    [("GH_TOKEN",), ("GITHUB_REPOSITORY",), ("GH_TOKEN", "GITHUB_REPOSITORY")],
    ids=["token", "repository", "both"],
)
@pytest.mark.parametrize("value", [None, ""], ids=["unset", "empty"])
def test_a_missing_input_publishes_nothing(
    missing: tuple[str, ...],
    value: str | None,
    levels: LevelsPublish,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An input unset or empty is refused before git runs, the token first."""
    levels.enter(monkeypatch)
    for name in missing:
        if value is None:
            monkeypatch.delenv(name)
        else:
            monkeypatch.setenv(name, value)
    status = launcher.ended(lambda: levels_publish.main(["--investigate", "0"]))
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err == f"::error::levels-publish: {missing[0]} must be set\n"
    assert not (levels.work / "levels" / ".git").exists()


def test_an_investigate_that_is_not_steles_is_a_usage_error(
    levels: LevelsPublish,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Only 0 and 4 reach this step; anything else is argparse's refusal."""
    levels.enter(monkeypatch)
    with pytest.raises(SystemExit) as ended:
        levels_publish.main(["--investigate", "1"])
    _, err = capfd.readouterr()
    assert ended.value.code == support.USAGE
    assert "argument --investigate: invalid choice: '1'" in err
    assert not (levels.work / "levels" / ".git").exists()


def test_no_investigate_is_a_usage_error(
    levels: LevelsPublish,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The step always hands stele's status: without it, nothing runs."""
    levels.enter(monkeypatch)
    with pytest.raises(SystemExit) as ended:
        levels_publish.main([])
    _, err = capfd.readouterr()
    assert ended.value.code == support.USAGE
    assert err.endswith(
        "levels-publish: error: the following arguments are required: --investigate\n"
    )
    assert not (levels.work / "levels" / ".git").exists()


def test_the_help_is_argparses(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--help` names the command, what it does and its one option."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        levels_publish.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: levels-publish [-h] --investigate {0,4}\n\n"
            "Publish the measured levels to the levels branch\n\n"
            "options:\n"
            "  -h, --help           show this help message and exit\n"
            "  --investigate {0,4}  stele level's status: 4 is a cell that can no"
            " longer be judged\n"
        ),
        "",
    )
