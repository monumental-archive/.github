"""The commit canon: committed, run on the org's rules (#576, #2191).

The ONE place committed is invoked. Two tasks run it: `lint:commits`
over the branch's range, and `commits:check` over one message file
(`message`: the file ORG_COMMIT_MSG_FILE names, refused when it names
none).

WHY COMPOSE AT ALL. mise/committed.toml is delivered, and `--config`
REPLACES a repo-local committed.toml rather than merging with it
(measured on 1.1.11). A repo's `allowed_scopes` is repo identity, the
.golangci.yml module-path class, so it cannot ride in the delivered
file, and it cannot sit in a repo-local committed.toml either: a
partial config there would silently become the WHOLE config for any
bare `committed`. It is declared instead as ORG_COMMIT_SCOPES in the
repo's mise.toml [env], the FUZZ_TOOLCHAIN pattern, and composed here
onto the rules of the tree this package is in. A repo that restricts no
scopes sets nothing and loses nothing. A token that is not a bare
lowercase scope fails the task: spliced in, a stray quote or bracket
would corrupt the TOML, and committed would report a parse error rather
than the scope the repo meant to enforce.

THE RANGE. With no origin/main there is nothing to diverge from, and the
lint skips; a git that cannot answer is no such answer, and ends the
lint in its own words (`tracked.GitUnanswerableError`). On a
pull_request event CI sits on GitHub's synthetic merge commit, so the
range ends at its second parent, the pull request's own head. In the
merge queue (#1117) the range is the entry's own, `<base>..HEAD`, where
the base is the merge group's `base_sha`, read by queue-head's `group()`
and held to the checkout (#2454): the base is the entry ahead, so the
entries queued ahead are judged in their own runs, never again in this
one. The range holds the squash commit GitHub mints, whose subject is
the PR title and whose body is the PR description verbatim: each SUBJECT
is held to the canon alone, since that is the commit that lands, and the
body was never this lint's to judge. A person's title is first judged by
ci.yml's squash-message step, on the pull request; a bot's is judged
nowhere (#576, #2235). The squash-message step tells a bot by the
event's user type; here there is only the commit, so a commit whose
author email ends in BOT_EMAIL, GitHub's own suffix for an App's
commits, is not judged, and the closing line counts it. That removes
nothing a person's pull request is held to: `lint:commits` on the pull
request walks every branch commit whatever its author.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path

from belt import decoded, findings, queue_head, tool_run, tracked
from belt.skipped import skipped
from belt.tree import MISE

RULES = MISE / "committed.toml"
MAIN = "refs/remotes/origin/main"
SCOPE = re.compile(r"[a-z0-9][a-z0-9-]*")
# A merge commit's `rev-list --parents` line: itself and two parents.
MERGE = 3
# The author email GitHub gives an App's commits: `<id>+<slug>[bot]@...`.
BOT_EMAIL = "[bot]@users.noreply.github.com"


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str | None


def composed(rules: str, scopes: str | None) -> str:
    """Compose the delivered rules with the repository's scope list.

    Returns:
        The config committed is given: the rules, then, when `scopes` is
        set and not empty, an `allowed_scopes` list of each comma-separated
        token, trimmed, blanks dropped.

    Raises:
        findings.RefusedError: A token is not a bare lowercase scope.

    """
    if not scopes:
        return rules
    lines = [
        "",
        "# Composed from ORG_COMMIT_SCOPES; declared in this repo's mise.toml.",
        "allowed_scopes = [",
    ]
    for token in scopes.split(","):
        scope = token.strip()
        if not scope:
            continue
        if not SCOPE.fullmatch(scope):
            raise findings.RefusedError(
                f'ORG_COMMIT_SCOPES holds "{scope}", which is not a scope',
                [
                    (
                        "expected a comma-separated list of lowercase names,"
                        ' e.g. "derive,emit"'
                    )
                ],
            )
        lines.append(f'  "{scope}",')
    lines.append("]")
    return rules + "\n".join(lines) + "\n"


def git(*args: str, answers: tuple[int, ...] = (0,)) -> tuple[int, str]:
    """Ask git one question in the working directory.

    Returns:
        Its status, one of `answers`, and what it printed, a byte that is
        not UTF-8 kept as `os.fsdecode` keeps it.

    Raises:
        tracked.GitUnanswerableError: git exited with any other status.

    """
    done = subprocess.run(["git", *args], capture_output=True)
    if done.returncode not in answers:
        raise tracked.GitUnanswerableError(
            f"git could not read the commits to judge (exit {done.returncode}):"
            f" {os.fsdecode(done.stderr).strip()}"
        )
    return done.returncode, os.fsdecode(done.stdout)


def run(config: Path, *args: str, stdin: bytes | None = None) -> int:
    """Run committed on the composed config.

    Returns:
        committed's status, as belt/tool_run.py reads it.

    """
    return tool_run.run(["committed", "--config", str(config), *args], stdin=stdin)


def queued(config: Path) -> int:
    """Hold the queue entry's own squash subjects to the canon.

    Returns:
        0 when every subject a person authored holds; else 1.

    Raises:
        findings.RefusedError: the queue entry's base is unknown, said
            plain: this is the lint's finding, not the step's annotation.

    """
    try:
        base = queue_head.commit(queue_head.group().base, "base")
    except findings.RefusedError as err:
        raise findings.RefusedError(str(err)) from err
    _, log = git("log", "--format=%ae%x00%s", f"{base}..HEAD")
    # One line per commit; a subject holds no newline and no NUL.
    authored = [line.split("\0") for line in log.split("\n") if line]
    subjects = [subject for email, subject in authored if not email.endswith(BOT_EMAIL)]
    refused = [
        subject
        for subject in subjects
        if run(config, "--commit-file", "-", stdin=os.fsencode(subject)) != 0
    ]
    if refused:
        return 1
    print(
        f"lint:commits: {len(subjects)} queued squash subject(s) hold the canon,"
        f" {len(authored) - len(subjects)} bot-authored not judged"
    )
    return 0


def branch(config: Path) -> int:
    """Hold the branch's commits, or the queue's squash subjects, to the canon.

    Returns:
        0 when every commit holds or there is no origin/main; else 1, or
        committed's own status over a branch range.

    """
    # show-ref's 1 is a ref that is not there; every other red is git's own.
    absent, _ = git("show-ref", "--verify", "--quiet", MAIN, answers=(0, 1))
    if absent:
        return skipped("no origin/main")
    if os.environ.get("GITHUB_EVENT_NAME") == "merge_group":
        return queued(config)
    _, parents = git("rev-list", "--parents", "-n", "1", "HEAD")
    tip = "HEAD^2" if len(parents.split()) >= MERGE else "HEAD"
    return run(config, f"origin/main..{tip}")


def message_file() -> str:
    """Name the message file ORG_COMMIT_MSG_FILE gives commits:check.

    Returns:
        Its path.

    Raises:
        findings.RefusedError: the variable is unset, or names no file.

    """
    named = os.environ.get("ORG_COMMIT_MSG_FILE")
    if named is None or not Path(named).is_file():
        raise findings.RefusedError("set ORG_COMMIT_MSG_FILE to a commit-message file")
    return named


def main(argv: list[str]) -> int:
    """Run committed on the org's rules and this repository's scopes.

    Returns:
        The task's exit status.

    """
    parser = argparse.ArgumentParser(
        prog="belt commits",
        description="Hold commits to the org's commit canon (committed)",
    )
    modes = parser.add_subparsers(dest="mode")
    modes.add_parser("message", help="check the one message ORG_COMMIT_MSG_FILE names")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    message = message_file() if args.mode == "message" else None
    config = composed(
        decoded.load_text(RULES.read_bytes()), os.environ.get("ORG_COMMIT_SCOPES")
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "committed.toml"  # pragma: no mutate -- a name nothing reads
        path.write_text(config)
        if message is None:
            return branch(path)
        return run(path, "--commit-file", message)
