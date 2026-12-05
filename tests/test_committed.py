"""Table tests for `belt commits`, the commit canon (#55, #576, #2191).

committed's own default type list omits `build`, `ci` and `revert`, and
the release notes group all three, so a config that leaves the list
unstated rejects at the gate exactly the commits the release machinery
expects: a correct `ci:` commit went red in two repositories in one
session. The list is stated in the delivered mise/committed.toml. The
types are read from GROUPS in belt/release/notes.py, the one statement
of what the notes map, so a type added there and not here goes red by
name.

Every row calls the command's `main` in this process, and committed
runs for real on the composed config: one message file
(`--commit-file`, commits:check), and the branch rows (lint:commits) in
a scratch repository with an origin/main: no origin/main, a pull
request's synthetic merge commit, a plain branch, and the merge queue's
squash subjects. The scope rows compose ORG_COMMIT_SCOPES, and one that
is not a scope is refused by name.
"""

from __future__ import annotations

import re
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import commits
from belt.release import notes
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

GIT = support.tool("git")
TASK = "lint:commits"


@fixture
def _task(as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch) -> None:
    """Run every row as the task does, with no scopes and no event."""
    as_task(TASK)
    monkeypatch.delenv("ORG_COMMIT_SCOPES", raising=False)
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)


pytestmark = pytest.mark.usefixtures("_task")


def mapped_types() -> list[str]:
    """Read the commit types the release notes convention maps.

    Returns:
        Each type once, scope dropped, in the order the convention
        states them.

    """
    types: list[str] = []
    for pair in notes.GROUPS.split(","):
        kind = re.sub(r"\(.*\)", "", pair.split("=")[0])
        if kind and kind not in types:
            types.append(kind)
    return types


def check(subject: str, tmp_path: Path) -> int:
    """Run `belt commits --commit-file` on a one-line commit message.

    Returns:
        The command's status.

    """
    message = tmp_path / "COMMIT_EDITMSG"
    message.write_text(subject + "\n", encoding="utf-8")
    return commits.main(["--commit-file", str(message)])


def git(repo: Path, *args: str, env: support.Env) -> str:
    """Run git in a scratch repository with no user config.

    Returns:
        Its stdout, stripped.

    """
    return subprocess.run(
        [GIT, "-C", str(repo), *args],
        env=env(
            str(repo.parent / "home"),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="t",
            GIT_AUTHOR_EMAIL="t@example.invalid",
            GIT_COMMITTER_NAME="t",
            GIT_COMMITTER_EMAIL="t@example.invalid",
        ),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def commit(repo: Path, message: str, *, env: support.Env) -> str:
    """Make an empty commit.

    Returns:
        Its sha.

    """
    git(repo, "commit", "-q", "--allow-empty", "-m", message, env=env)
    return git(repo, "rev-parse", "HEAD", env=env)


@fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: support.Env) -> Path:
    """Give a row a repository whose origin/main is its first commit.

    Returns:
        The repository, the working directory.

    """
    (tmp_path / "home").mkdir()
    tree = tmp_path / "repo"
    tree.mkdir()
    git(tree, "init", "-q", "-b", "main", env=env)
    base = commit(tree, "chore: start", env=env)
    git(tree, "update-ref", "refs/remotes/origin/main", base, env=env)
    monkeypatch.chdir(tree)
    return tree


# A type the notes group is a type the gate passes (#55).
def test_the_convention_maps_the_three_the_default_omits() -> None:
    """The reader finds build, ci and revert, so the rows below run."""
    assert {"build", "ci", "revert"} <= set(mapped_types())


@pytest.mark.parametrize("kind", mapped_types())
def test_every_mapped_type_passes_the_gate(
    kind: str, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each mapped type, as a whole subject, is accepted by committed."""
    status = check(f"{kind}: carry the thing", tmp_path)
    out, err = capfd.readouterr()
    assert f"Disallowed type `{kind}`" not in out + err
    assert status == 0, out + err


def test_an_unmapped_type_is_still_refused(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The list is a list: a type nobody maps stays red, by name."""
    status = check("bogus: carry the thing", tmp_path)
    out, err = capfd.readouterr()
    assert status == 1
    assert "error Disallowed type `bogus` used" in out + err


# ORG_COMMIT_SCOPES, composed onto the delivered rules.
def test_no_scopes_composes_the_rules_alone() -> None:
    """A repository that restricts no scopes gets the rules unchanged."""
    assert commits.composed("style = 1\n", "") == "style = 1\n"


def test_scopes_are_trimmed_and_blanks_dropped() -> None:
    """Each comma-separated token is one quoted entry; blanks are none."""
    assert commits.composed("style = 1\n", " derive, ,emit-x ,") == (
        "style = 1\n"
        "\n"
        "# Composed from ORG_COMMIT_SCOPES; declared in this repo's mise.toml.\n"
        "allowed_scopes = [\n"
        '  "derive",\n'
        '  "emit-x",\n'
        "]\n"
    )


@pytest.mark.parametrize(
    ("subject", "status"),
    [("feat(derive): carry the thing", 0), ("feat(emit): carry the thing", 1)],
)
def test_a_declared_scope_list_is_enforced(
    subject: str,
    status: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A scope the repository declared passes; any other is refused."""
    monkeypatch.setenv("ORG_COMMIT_SCOPES", "derive,verify")
    assert check(subject, tmp_path) == status
    out, err = capfd.readouterr()
    assert ("Disallowed scope `emit`" in out + err) == bool(status), out + err


@pytest.mark.parametrize("token", ['emit"', "Emit", "-emit", "a]b"])
def test_a_token_that_is_not_a_scope_is_refused(
    token: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A stray quote, bracket or capital fails the task, never the TOML."""
    monkeypatch.setenv("ORG_COMMIT_SCOPES", f"derive,{token}")
    assert check("feat(derive): carry the thing", tmp_path) == 1
    out, err = capfd.readouterr()
    assert not out
    assert err == (
        f'{TASK}: ORG_COMMIT_SCOPES holds "{token}", which is not a scope\n'
        '  expected a comma-separated list of lowercase names, e.g. "derive,emit"\n'
    )


# lint:commits: the branch's range.
def test_no_origin_main_skips(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """With nothing to diverge from, the lint skips by name."""
    (tmp_path / "home").mkdir()
    tree = tmp_path / "repo"
    tree.mkdir()
    git(tree, "init", "-q", "-b", "main", env=env)
    commit(tree, "bogus: carry the thing", env=env)
    monkeypatch.chdir(tree)
    assert commits.main([]) == 0
    assert capfd.readouterr() == ("lint:commits: no origin/main, skipped\n", "")


@pytest.mark.parametrize(
    ("subject", "status"),
    [("feat: carry the thing", 0), ("bogus: carry the thing", 1)],
)
def test_a_branch_is_its_own_commits(
    subject: str,
    status: int,
    repo: Path,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """On a plain branch the range is origin/main..HEAD."""
    commit(repo, subject, env=env)
    assert commits.main([]) == status
    out, err = capfd.readouterr()
    assert ("Disallowed type `bogus`" in out + err) == bool(status), out + err


@pytest.mark.parametrize(
    ("subject", "status"),
    [("feat: carry the thing", 0), ("bogus: carry the thing", 1)],
)
def test_a_pull_request_merge_is_judged_by_its_second_parent(
    subject: str,
    status: int,
    repo: Path,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """GitHub's synthetic merge is not the PR's: its head is HEAD^2."""
    base = git(repo, "rev-parse", "HEAD", env=env)
    git(repo, "checkout", "-q", "-b", "pr", env=env)
    commit(repo, subject, env=env)
    git(repo, "checkout", "-q", "--detach", base, env=env)
    git(repo, "merge", "-q", "--no-ff", "-m", "Merge pr into main", "pr", env=env)
    assert commits.main([]) == status
    out, err = capfd.readouterr()
    assert "Merge pr" not in out + err
    assert ("Disallowed type `bogus`" in out + err) == bool(status), out + err


def test_the_queue_holds_each_squash_subject_alone(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A squash body is the PR description, never this lint's to judge."""
    monkeypatch.setenv("GITHUB_EVENT_NAME", "merge_group")
    commit(repo, "feat: carry the thing (#7)\n\nNot A Conventional Body.", env=env)
    commit(repo, "fix: mend the thing (#8)\n\n" + "x " * 60, env=env)
    assert commits.main([]) == 0
    assert capfd.readouterr() == (
        "lint:commits: 2 queued squash subject(s) hold the canon\n",
        "",
    )


def test_a_queued_subject_off_the_canon_is_red(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One subject off the canon reds the queue, every subject checked."""
    monkeypatch.setenv("GITHUB_EVENT_NAME", "merge_group")
    commit(repo, "bogus: carry the thing (#7)", env=env)
    commit(repo, "feat: carry the thing (#8)", env=env)
    assert commits.main([]) == 1
    out, err = capfd.readouterr()
    assert "Disallowed type `bogus`" in out + err
    assert "hold the canon" not in out + err


def test_a_path_named_origin_main_is_no_origin_main(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A file at origin/main is not the ref: the lint still skips (#1872)."""
    (tmp_path / "home").mkdir()
    tree = tmp_path / "repo"
    (tree / "origin").mkdir(parents=True)
    git(tree, "init", "-q", "-b", "main", env=env)
    commit(tree, "bogus: carry the thing", env=env)
    (tree / "origin" / "main").write_text("", encoding="utf-8")
    monkeypatch.chdir(tree)
    assert commits.main([]) == 0
    assert capfd.readouterr() == ("lint:commits: no origin/main, skipped\n", "")


def test_help_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """Its prog, its description, and its one option (#1872)."""
    with pytest.raises(SystemExit) as ended:
        commits.main(["--help"])
    assert ended.value.code == 0
    said = " ".join(capfd.readouterr().out.split())
    assert said == (
        "usage: belt commits [-h] [--commit-file COMMIT_FILE]"
        " Hold commits to the org's commit canon (committed)"
        " options: -h, --help show this help message and exit"
        " --commit-file COMMIT_FILE"
        " check this one message; without it, the branch's range"
    ), said
