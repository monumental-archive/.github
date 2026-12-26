"""Table tests for `belt commits`, the commit canon (#55, #576, #2191).

committed's own default type list omits `build`, `ci` and `revert`. The
release notes map `build` and `revert`, and `ci` is a type the release
engine's silent rule names, so a config that leaves the list unstated
rejects at the gate exactly the commits the release machinery expects:
a correct `ci:` commit went red in two repositories in one session. The
list is stated in the delivered mise/committed.toml. The gate row runs
over those three and every type of GROUPS in belt/release/notes.py, the
one statement of what the notes map, so a type added there and not here
goes red by name.

Every row calls the command's `main` in this process, ended as the
launcher ends it, and committed runs for real on the composed config:
one message file (`message`, commits:check, the file
ORG_COMMIT_MSG_FILE names and refused when it names none), and the
branch rows (lint:commits) in
a scratch repository with an origin/main: no origin/main, a pull
request's synthetic merge commit, a plain branch, and the merge queue's
squash subjects, the entry's own from the base its event file names,
a bot's not judged (#2454), a git that cannot answer, and no committed.
The scope rows compose ORG_COMMIT_SCOPES beside the canon's own scopes,
and one that is not a scope is refused by name.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import commits, decoded, launcher
from belt.release import notes
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

TASK = "lint:commits"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does; tests/conftest.py clears the rest."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


# The types the org writes that committed's own default list omits.
OMITTED_BY_DEFAULT = ("build", "ci", "revert")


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


def check(subject: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    """Run `belt commits message` on a one-line commit message.

    Returns:
        The command's status.

    """
    message = tmp_path / "COMMIT_EDITMSG"
    message.write_text(subject + "\n")
    monkeypatch.setenv("ORG_COMMIT_MSG_FILE", str(message))
    return launcher.ended(lambda: commits.main(["message"]))


def git(repo: Path, *args: str, env: support.Env) -> str:
    """Run git in a scratch repository with no user config.

    Returns:
        Its stdout, stripped.

    """
    return subprocess.run(
        ["git", "-C", str(repo), *args],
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


def commit(
    repo: Path, message: str, *, env: support.Env, author: str | None = None
) -> str:
    """Make an empty commit, by `author` when one is given.

    Returns:
        Its sha.

    """
    by = [f"--author={author}"] if author else []
    git(repo, "commit", "-q", "--allow-empty", *by, "-m", message, env=env)
    return git(repo, "rev-parse", "HEAD", env=env)


def queued_onto(base: str, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the row as a merge group whose event file names `base`."""
    queued: dict[str, str] = {
        "base_sha": base,
        "head_sha": "0" * 40,
        "head_ref": f"refs/heads/gh-readonly-queue/main/pr-7-{base}",
    }
    event: dict[str, object] = {"merge_group": queued}
    path = repo.parent / "event.json"
    path.write_text(json.dumps(event))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "merge_group")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))


@pytest.fixture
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


@pytest.fixture
def _pull_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the row as a pull request's run."""
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")


# A type the org writes is a type the gate passes (#55).
@pytest.mark.parametrize("kind", dict.fromkeys((*OMITTED_BY_DEFAULT, *mapped_types())))
def test_every_type_the_org_writes_passes_the_gate(
    kind: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each type, as a whole subject, is accepted by committed."""
    status = check(f"{kind}: carry the thing", tmp_path, monkeypatch)
    out, err = capfd.readouterr()
    assert f"Disallowed type `{kind}`" not in out + err
    assert status == 0, out + err


def test_an_unmapped_type_is_still_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The list is a list: a type nobody maps stays red, by name."""
    status = check("bogus: carry the thing", tmp_path, monkeypatch)
    out, err = capfd.readouterr()
    assert status == 1
    assert "error Disallowed type `bogus` used" in out + err


# ORG_COMMIT_SCOPES, composed onto the delivered rules.
def test_no_scopes_composes_the_rules_alone() -> None:
    """A repository that restricts no scopes gets the rules unchanged."""
    assert commits.composed("style = 1\n", "") == "style = 1\n"


def test_a_list_of_blanks_composes_the_rules_alone() -> None:
    """A list that declares none restricts none, the canon's included."""
    assert commits.composed("style = 1\n", " , ,") == "style = 1\n"


def test_scopes_are_trimmed_and_blanks_dropped() -> None:
    """Each comma-separated token is one quoted entry; blanks are none."""
    assert commits.composed("style = 1\n", " derive, ,emit-x ,") == (
        "style = 1\n"
        "\n"
        "# Composed from ORG_COMMIT_SCOPES; declared in this repo's mise.toml.\n"
        "allowed_scopes = [\n"
        '  "deps",\n'
        '  "canon",\n'
        '  "derive",\n'
        '  "emit-x",\n'
        "]\n"
    )


def allowed(scopes: str) -> object:
    """Read the scopes the composed config allows.

    Returns:
        Its `allowed_scopes`, as committed's TOML reader finds them.

    """
    config = commits.composed("", scopes)
    return decoded.load_toml(config.encode())["allowed_scopes"]


def test_the_canons_scopes_are_allowed_beside_the_declared_ones() -> None:
    """A repository lists its own parts, and the canon's come first (#3292)."""
    assert allowed("core,cli") == ["deps", "canon", "core", "cli"]


def test_a_list_that_names_a_canon_scope_states_it_once() -> None:
    """A list may still name one: it is the canon's entry, not a second."""
    assert allowed("deps,core") == ["deps", "canon", "core"]


@pytest.mark.parametrize(
    ("subject", "status"),
    [
        ("fix(deps): update a thing to 1", 0),
        ("chore(canon): update canon to v1.0.0", 0),
        ("fix(other): do a thing", 1),
    ],
)
def test_a_canon_scope_passes_a_list_that_leaves_it_out(
    subject: str,
    status: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Renovate's commits pass committed; an undeclared scope does not."""
    monkeypatch.setenv("ORG_COMMIT_SCOPES", "core,cli")
    assert check(subject, tmp_path, monkeypatch) == status
    out, err = capfd.readouterr()
    assert ("Disallowed scope `other`" in out + err) == bool(status), out + err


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
    assert check(subject, tmp_path, monkeypatch) == status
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
    assert check("feat(derive): carry the thing", tmp_path, monkeypatch) == 1
    out, err = capfd.readouterr()
    assert not out
    assert err == (
        f'{TASK}: ORG_COMMIT_SCOPES holds "{token}", which is not a scope\n'
        '  expected a comma-separated list of lowercase names, e.g. "derive,emit"\n'
    )


# commits:check: the message ORG_COMMIT_MSG_FILE names, or a refusal.
@pytest.mark.parametrize("named", [None, "", "absent", "a-directory"])
def test_no_message_file_is_refused_before_the_rules(
    named: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Unset, empty, or naming no file: refused by name, committed never run.

    The scopes are not read first: a bad token beside it is not said.
    """
    (tmp_path / "a-directory").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ORG_COMMIT_SCOPES", "Not A Scope")
    if named is not None:
        monkeypatch.setenv("ORG_COMMIT_MSG_FILE", named)
    assert launcher.ended(lambda: commits.main(["message"])) == 1
    assert capfd.readouterr() == (
        "",
        f"{TASK}: set ORG_COMMIT_MSG_FILE to a commit-message file\n",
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
    assert launcher.ended(lambda: commits.main([])) == 0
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
    assert launcher.ended(lambda: commits.main([])) == status
    out, err = capfd.readouterr()
    assert ("Disallowed type `bogus`" in out + err) == bool(status), out + err


@pytest.mark.usefixtures("_pull_request")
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
    assert launcher.ended(lambda: commits.main([])) == status
    out, err = capfd.readouterr()
    assert "Merge pr" not in out + err
    assert ("Disallowed type `bogus`" in out + err) == bool(status), out + err


def test_a_branch_that_merged_main_in_is_judged(
    repo: Path, env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """With no event, a two-parent HEAD is the developer's own (#3156)."""
    git(repo, "checkout", "-q", "-b", "topic", env=env)
    bad = commit(repo, "bogus: carry the thing", env=env)
    git(repo, "checkout", "-q", "main", env=env)
    moved = commit(repo, "chore: moved main", env=env)
    git(repo, "update-ref", "refs/remotes/origin/main", moved, env=env)
    git(repo, "checkout", "-q", "topic", env=env)
    git(repo, "merge", "-q", "-m", "chore: merge main", "origin/main", env=env)
    assert launcher.ended(lambda: commits.main([])) == 1
    out, err = capfd.readouterr()
    assert f"{bad[:7]}: error Disallowed type `bogus`" in out + err


def test_the_queue_holds_each_squash_subject_alone(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A squash body is the PR description, never this lint's to judge."""
    queued_onto(git(repo, "rev-parse", "HEAD", env=env), repo, monkeypatch)
    commit(repo, "feat: carry the thing (#7)\n\nNot A Conventional Body.", env=env)
    commit(repo, "fix: mend the thing (#8)\n\n" + "x " * 60, env=env)
    assert launcher.ended(lambda: commits.main([])) == 0
    assert capfd.readouterr() == (
        (
            "lint:commits: 2 queued squash subject(s) hold the canon,"
            " 0 bot-authored not judged\n"
        ),
        "",
    )


def test_a_queued_subject_off_the_canon_is_red(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The entry's own subject, by a person, off the canon reds the queue."""
    queued_onto(git(repo, "rev-parse", "HEAD", env=env), repo, monkeypatch)
    commit(repo, "bogus: carry the thing (#7)", env=env)
    assert launcher.ended(lambda: commits.main([])) == 1
    out, err = capfd.readouterr()
    assert "Disallowed type `bogus`" in out + err
    assert "hold the canon" not in out + err


# monumental-archive#542: Renovate's squash subject, 86 columns.
BOT = "renovate[bot] <29139614+renovate[bot]@users.noreply.github.com>"
BOT_SUBJECT = (
    "chore(deps): update ghcr.io/monumental-archive/monumental-archive-db"
    " to ac040ab (#542)"
)


def test_the_queue_does_not_judge_a_bot_authored_subject(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A bot's subject merges at any length, in the queue too (#2454)."""
    assert len(BOT_SUBJECT) == 86
    queued_onto(git(repo, "rev-parse", "HEAD", env=env), repo, monkeypatch)
    commit(repo, BOT_SUBJECT, env=env, author=BOT)
    assert launcher.ended(lambda: commits.main([])) == 0
    assert capfd.readouterr() == (
        (
            "lint:commits: 0 queued squash subject(s) hold the canon,"
            " 1 bot-authored not judged\n"
        ),
        "",
    )


def test_each_queued_commit_is_judged_by_its_own_author(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A bot's commit at the tip does not pass a person's below it."""
    queued_onto(git(repo, "rev-parse", "HEAD", env=env), repo, monkeypatch)
    commit(repo, "bogus: carry the thing (#7)", env=env)
    commit(repo, BOT_SUBJECT, env=env, author=BOT)
    assert launcher.ended(lambda: commits.main([])) == 1
    out, err = capfd.readouterr()
    assert "Disallowed type `bogus`" in out + err
    assert "hold the canon" not in out + err


def test_a_bot_below_a_person_is_counted_apart(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A person's commit at the tip does not judge the bot's below it."""
    queued_onto(git(repo, "rev-parse", "HEAD", env=env), repo, monkeypatch)
    commit(repo, BOT_SUBJECT, env=env, author=BOT)
    commit(repo, "feat: carry the thing (#8)", env=env)
    assert launcher.ended(lambda: commits.main([])) == 0
    assert capfd.readouterr() == (
        (
            "lint:commits: 1 queued squash subject(s) hold the canon,"
            " 1 bot-authored not judged\n"
        ),
        "",
    )


def test_a_queue_entry_is_judged_on_its_own_commit(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The entry ahead is the base, judged in its own run (#2454)."""
    ahead = commit(repo, "bogus: carry the thing (#7)", env=env)
    queued_onto(ahead, repo, monkeypatch)
    commit(repo, "feat: carry the thing (#8)", env=env)
    assert launcher.ended(lambda: commits.main([])) == 0
    assert capfd.readouterr() == (
        (
            "lint:commits: 1 queued squash subject(s) hold the canon,"
            " 0 bot-authored not judged\n"
        ),
        "",
    )


def test_a_base_missing_from_the_checkout_is_red(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A base the checkout does not hold is red, as queue-head says it."""
    absent = "0" * 40
    queued_onto(absent, repo, monkeypatch)
    commit(repo, "feat: carry the thing (#8)", env=env)
    assert launcher.ended(lambda: commits.main([])) == 1
    assert capfd.readouterr() == (
        "",
        (
            f"{TASK}: the merge group's base commit '{absent}' is not in the"
            " checkout, so the group is unverified\n"
        ),
    )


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
    (tree / "origin" / "main").write_text("")
    monkeypatch.chdir(tree)
    assert launcher.ended(lambda: commits.main([])) == 0
    assert capfd.readouterr() == ("lint:commits: no origin/main, skipped\n", "")


def test_a_git_that_cannot_answer_is_never_the_skip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No repository is not `no origin/main`: red, in git's own words."""
    monkeypatch.chdir(tmp_path)
    assert launcher.ended(lambda: commits.main([])) == 1
    out, err = capfd.readouterr()
    assert not out
    assert err.startswith(
        f"{TASK}: git could not say whether refs/remotes/origin/main exists"
        " (exit 128): fatal: not a git repository"
    ), err


def test_an_origin_main_that_holds_no_id_is_never_the_skip(
    repo: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A ref file cut short is there: git's words, not `no origin/main`."""
    (repo / ".git" / "refs" / "remotes" / "origin" / "main").write_text("")
    assert launcher.ended(lambda: commits.main([])) == 1
    assert capfd.readouterr().err.startswith(
        f"{TASK}: git could not say whether refs/remotes/origin/main exists"
        " (exit 1): error: failed to look up reference"
    )


def test_an_origin_main_naming_no_object_is_red_in_committeds_words(
    repo: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The ref is there, so the range is committed's to read, and to refuse."""
    (repo / ".git" / "refs" / "remotes" / "origin" / "main").write_text(
        f"{'01' * 20}\n"
    )
    assert launcher.ended(lambda: commits.main([])) != 0
    out, err = capfd.readouterr()
    assert "skipped" not in out
    assert "object not found" in out + err


def test_a_head_with_no_commit_is_red_in_committeds_words(
    repo: Path, env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """An origin/main and an unborn HEAD: the range is committed's to refuse."""
    git(repo, "checkout", "-q", "--orphan", "new", env=env)
    assert launcher.ended(lambda: commits.main([])) != 0
    out, err = capfd.readouterr()
    assert "revspec 'HEAD' not found" in out + err


def test_a_queue_git_cannot_walk_is_red_in_its_words(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The base is there and HEAD has no commit: never no subjects, all held."""
    queued_onto(git(repo, "rev-parse", "HEAD", env=env), repo, monkeypatch)
    git(repo, "checkout", "-q", "--orphan", "new", env=env)
    assert launcher.ended(lambda: commits.main([])) == 1
    out, err = capfd.readouterr()
    assert not out
    assert err.startswith(
        f"{TASK}: git could not list the queued commits (exit 128): fatal: "
    ), err


def test_no_committed_is_refused_by_name(
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One line naming the tool, and the shell's 127; no traceback."""
    assert repo == Path.cwd()
    (tmp_path / "bin").mkdir()
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    assert launcher.ended(lambda: commits.main([])) == 127
    assert capfd.readouterr() == (
        "",
        f"{TASK}: committed: No such file or directory\n",
    )
