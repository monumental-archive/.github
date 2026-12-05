"""The commit canon: committed, run on the org's rules (#576, #2191).

The ONE place committed is invoked. Two tasks run it: `lint:commits`
over the branch's range, and `commits:check` over one message file
(`--commit-file`).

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

THE RANGE. With no origin/main there is nothing to diverge from, and
the lint skips. On a pull_request event CI sits on GitHub's synthetic
merge commit, so the range ends at its second parent, the pull
request's own head. In the merge queue (#1117) the range is the
entry's own, `<base>..HEAD`, where the base is the merge group's
`base_sha`, read by queue-head's `group()` and held to the checkout
(#2454): the base is the entry ahead, so the entries queued ahead are
judged in their own runs, never again in this one. The range holds the
squash commit GitHub mints, whose subject is the PR title and whose
body is the PR description verbatim: each SUBJECT is held to the canon
alone, since that is the commit that lands, and the body was never this
lint's to judge. A person's title is first judged by ci.yml's
squash-message step, on the pull request; a bot's is judged nowhere
(#576, #2235). The squash-message step tells a bot by the event's user
type; here there is only the commit, so a commit whose author email
ends in BOT_EMAIL, GitHub's own suffix for an App's commits, is not
judged, and the closing line counts it. That removes nothing a person's
pull request is held to: `lint:commits` on the pull request walks every
branch commit whatever its author.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import tempfile
from pathlib import Path

from belt import findings, queue_head, typed_std
from belt.tree import MISE

RULES = MISE / "committed.toml"
SCOPE = re.compile(r"[a-z0-9][a-z0-9-]*")
# A merge commit's `rev-list --parents` line: itself and two parents.
MERGE = 3
# The author email GitHub gives an App's commits: `<id>+<slug>[bot]@...`.
BOT_EMAIL = "[bot]@users.noreply.github.com"


class NotAScopeError(ValueError):
    """ORG_COMMIT_SCOPES holds a token that is not a scope."""


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    commit_file: str | None


def composed(rules: str, scopes: str | None) -> str:
    """Compose the delivered rules with the repository's scope list.

    Returns:
        The config committed is given: the rules, then, when `scopes` is
        set and not empty, an `allowed_scopes` list of each comma-separated
        token, trimmed, blanks dropped.

    Raises:
        NotAScopeError: A token is not a bare lowercase scope.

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
            raise NotAScopeError(scope)
        lines.append(f'  "{scope}",')
    lines.append("]")
    return rules + "\n".join(lines) + "\n"


def git(*args: str) -> subprocess.CompletedProcess[str]:
    """Run one git command in the working directory and capture it.

    Returns:
        The completed process.

    """
    return subprocess.run(
        [typed_std.on_path("git"), *args],
        capture_output=True,
        text=True,
        check=False,  # pragma: no mutate -- a None or absent check is False too
    )


def run(config: Path, *args: str, message: str | None = None) -> int:
    """Run committed on the composed config.

    Returns:
        committed's status.

    """
    return subprocess.run(
        [typed_std.on_path("committed"), "--config", str(config), *args],
        input=message,
        text=True,
        check=False,  # pragma: no mutate -- a None or absent check is False too
    ).returncode


def queued(config: Path) -> int:
    """Hold the queue entry's own squash subjects to the canon.

    Returns:
        0 when every subject a person authored holds; else 1.

    """
    try:
        base = queue_head.commit(queue_head.group().base, "base")
    except queue_head.StepError as err:
        findings.finding("", str(err))
        return 1
    shas = git("rev-list", f"{base}..HEAD").stdout.split()
    bots = [
        sha
        for sha in shas
        if git("log", "-1", "--format=%ae", sha).stdout.strip().endswith(BOT_EMAIL)
    ]
    subjects = [
        git("log", "-1", "--format=%s", sha).stdout for sha in shas if sha not in bots
    ]
    refused = [
        subject
        for subject in subjects
        if run(config, "--commit-file", "-", message=subject) != 0
    ]
    if refused:
        return 1
    print(
        f"lint:commits: {len(subjects)} queued squash subject(s) hold the canon,"
        f" {len(bots)} bot-authored not judged"
    )
    return 0


def branch(config: Path) -> int:
    """Hold the branch's commits, or the queue's squash subjects, to the canon.

    Returns:
        0 when every commit holds or there is no origin/main; else 1, or
        committed's own status over a branch range.

    """
    if git("rev-parse", "--verify", "origin/main").returncode != 0:
        print("lint:commits: no origin/main, skipped")
        return 0
    if os.environ.get("GITHUB_EVENT_NAME") == "merge_group":
        return queued(config)
    parents = git("rev-list", "--parents", "-n", "1", "HEAD").stdout.split()
    tip = "HEAD^2" if len(parents) >= MERGE else "HEAD"
    return run(config, f"origin/main..{tip}")


def main(argv: list[str]) -> int:
    """Run committed on the org's rules and this repository's scopes.

    Returns:
        The task's exit status.

    """
    parser = argparse.ArgumentParser(
        prog="belt commits",
        description="Hold commits to the org's commit canon (committed)",
    )
    parser.add_argument(
        "--commit-file",
        help="check this one message; without it, the branch's range",
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    try:
        config = composed(
            RULES.read_text(
                encoding="utf-8",  # pragma: no mutate -- UTF-8 mode; codecs case-blind
            ),
            os.environ.get("ORG_COMMIT_SCOPES"),
        )
    except NotAScopeError as err:
        findings.finding(
            "",
            f'ORG_COMMIT_SCOPES holds "{err}", which is not a scope',
            ['expected a comma-separated list of lowercase names, e.g. "derive,emit"'],
        )
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "committed.toml"  # pragma: no mutate -- a name nothing reads
        path.write_text(
            config,
            encoding="utf-8",  # pragma: no mutate -- UTF-8 mode; codecs case-blind
        )
        if args.commit_file is not None:
            return run(path, "--commit-file", args.commit_file)
        return branch(path)
