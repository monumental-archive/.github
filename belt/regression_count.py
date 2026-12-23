"""Sort a repository's `fix` commits by whether a test came with them.

Over a window of the current branch's history, every commit whose
subject is typed `fix` (conventional: `fix:`, `fix(scope):`, `fix!:`)
lands in exactly one class:

- **test added**: the diff adds or changes a test (the table below).
- **no test**: it changes code and no test.
- **not a code fix**: docs, lockfiles, data, or pins only; and the
  scopes Renovate types its commits with (`fix(deps)`, `fix(canon)`).
- **unclassifiable**: an empty diff, or a path this table cannot place
  and nothing it can. Listed with the reason, never dropped.

It prints the four lists and the ratio test added / (test added + no
test), and with `--summary` (by default `GITHUB_STEP_SUMMARY`, when the
runner names one) writes the report the weekly audit leg puts in the
job summary: the ratio over the window and the "no test" fixes since
`--recent`. A report, not a gate (#1335): every outcome exits 0. Only
a usage or git error exits non-zero, because a ratio read from a
repository this could not read is not a measurement: git's is a
refusal in its own words, status 2, written by the launcher (#2706),
whatever its reason, a directory that is no repository included. What
git says is read from its status, never from its words (#2803).

A merge commit is classified on its diff against its first parent, the
change it brought to the branch; it is counted only if its own subject
is fix-typed, the same rule as any other commit.

Names no repository, path or organisation: what counts as a test, as
code and as data is the table here and nothing else.
"""

import argparse
import dataclasses
import itertools
import os
import pathlib
import re
import subprocess
import sys
from typing import TYPE_CHECKING

from belt import findings, typed_std

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

FIX_SUBJECT = re.compile(r"^fix(?:\((?P<scope>[^)]*)\))?!?: ")

# The scopes Renovate's commits carry in the org's presets. A dependency
# or pin update typed so that it ships is not a bug fix.
RENOVATE_SCOPES = frozenset({"deps", "canon"})

# What counts as a test, by language (#1335). A path is a test if its
# basename matches one of TEST_NAMES, or any directory on it is one of
# TEST_DIRS. A `.rs` file is a test too where the diff ADDS a line
# carrying one of RUST_TEST_ATTRS, because Rust keeps unit tests inside
# the file they test.
#
# `fixtures` is not in TEST_DIRS (#1447). `testdata` is reserved by Go's
# toolchain and `tests` is a convention about tests; `fixtures` alone
# says only that files are stored there, and a fixtures directory under
# either is a test by that directory.
TEST_NAMES: tuple[re.Pattern[str], ...] = (
    re.compile(r"^test_.*\.py$"),  # Python, unittest/pytest
    re.compile(r"^.*_test\.go$"),  # Go
    re.compile(r"^[^.].*\.test\.[^.]+$"),  # JS/TS: `x.test.ts`
    re.compile(r"^[^.].*\.spec\.[^.]+$"),  # JS/TS: `x.spec.ts`
)
TEST_DIRS = frozenset({"tests", "testdata"})
RUST_TEST_ATTRS = re.compile(r"^\+\s*#\[(?:test|pg_test|tokio::test)\b")

# Code: a change here is a change in behaviour. TOML and YAML are code
# because tasks and workflow steps are written in them; a change to one
# that only moves a pin is caught by the pin rule below, not here.
CODE_SUFFIXES = frozenset({
    ".awk",
    ".bash",
    ".c",
    ".cc",
    ".cjs",
    ".cpp",
    ".cs",
    ".css",
    ".cue",
    ".go",
    ".h",
    ".hpp",
    ".java",
    ".jq",
    ".js",
    ".jsx",
    ".kt",
    ".lua",
    ".mjs",
    ".mts",
    ".cts",
    ".nix",
    ".php",
    ".pl",
    ".ps1",
    ".py",
    ".rb",
    ".rego",
    ".rs",
    ".sed",
    ".sh",
    ".sql",
    ".swift",
    ".tf",
    ".toml",
    ".ts",
    ".tsx",
    ".yaml",
    ".yml",
    ".zsh",
    ".control",
    ".html",
})
CODE_NAMES = frozenset({"Dockerfile", "Containerfile", "Makefile", "justfile"})

# Not code: prose, lockfiles, data, images, ignore lists.
DATA_SUFFIXES = frozenset({
    ".md",
    ".markdown",
    ".rst",
    ".adoc",
    ".txt",
    ".cff",
    ".bib",
    ".lock",
    ".sum",
    ".json",
    ".jsonc",
    ".csv",
    ".tsv",
    ".svg",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".ico",
    ".webp",
    ".pdf",
    ".xml",
})
DATA_NAMES = frozenset({
    "LICENSE",
    "LICENCE",
    "COPYING",
    "NOTICE",
    "AUTHORS",
    "CODEOWNERS",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    ".gitignore",
    ".gitattributes",
    ".dockerignore",
    ".lycheeignore",
    ".editorconfig",
    ".mailmap",
})

# The tokens a pin is made of. A file whose removed lines and added
# lines are the same once these are blanked out moved a pin and did
# nothing else, whatever language it is in.
PIN_TOKENS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b[0-9a-f]{7,128}\b"), "<hash>"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}(?:T[0-9:.]+Z?)?\b"), "<date>"),
    (re.compile(r"\bv?\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.-]+)?\b"), "<ver>"),
)

# The status when git could not read the repository: nothing measured.
UNREAD = 2
# The status git answers a question "no" with.
NO = 1

TEST_ADDED = "test added"
NO_TEST = "no test"
NOT_CODE = "not a code fix"
UNCLASSIFIABLE = "unclassifiable"
CLASSES = (TEST_ADDED, NO_TEST, NOT_CODE, UNCLASSIFIABLE)


@dataclasses.dataclass(frozen=True)
class Commit:
    """One fix-typed commit and the class it landed in."""

    sha: str
    date: str
    subject: str
    verdict: str
    reason: str


@dataclasses.dataclass(frozen=True)
class Change:
    """One path in a commit's diff against its first parent."""

    status: str  # git's A/M/D/T
    path: str


class GitError(findings.RefusedError):
    """git exited non-zero: a refusal in its words, holding its status."""

    def __init__(
        self, args: tuple[str, ...], done: subprocess.CompletedProcess[str]
    ) -> None:
        """Say what git was asked and what it said; nothing was measured."""
        super().__init__(f"git {' '.join(args)}: {done.stderr.strip()}", status=UNREAD)
        self.returncode = done.returncode


def git(repo: pathlib.Path, *args: str) -> str:
    """Run git in `repo`.

    Returns:
        git's standard output.

    Raises:
        GitError: git exited non-zero.

    """
    done = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        errors="replace",
    )
    if done.returncode != 0:
        raise GitError(args, done)
    return done.stdout


def asked(repo: pathlib.Path, *args: str) -> str | None:
    """Ask git a question it answers "no" to with status 1.

    Returns:
        git's standard output; None when the answer is no.

    Raises:
        GitError: git exited with any other status than 0.

    """
    try:
        return git(repo, *args)
    except GitError as refused:
        if refused.returncode != NO:
            raise
        return None


def unborn(repo: pathlib.Path) -> bool:
    """Ask whether the current branch has no commits yet.

    A detached HEAD is on no branch: it names a commit itself.

    Returns:
        True when HEAD names a branch and no ref by that name exists.

    """
    branch = asked(repo, "symbolic-ref", "-q", "HEAD")
    if branch is None:
        return False
    return asked(repo, "show-ref", "--verify", "--quiet", branch.strip()) is None


def is_test_path(path: str) -> bool:
    """Decide whether the language table names `path` as a test.

    Returns:
        True for a test by basename or by a directory on its path.

    """
    parts = path.split("/")
    if any(part in TEST_DIRS for part in parts[:-1]):
        return True
    return any(pattern.match(parts[-1]) for pattern in TEST_NAMES)


def is_data(path: str) -> bool:
    """Decide whether the table names `path` as data.

    Returns:
        True for a data name or suffix.

    """
    place = pathlib.PurePosixPath(path)
    return place.name in DATA_NAMES or place.suffix in DATA_SUFFIXES


def is_code(path: str) -> bool:
    """Decide whether the table names `path` as code.

    Returns:
        True for a code name or suffix.

    """
    place = pathlib.PurePosixPath(path)
    return place.name in CODE_NAMES or place.suffix in CODE_SUFFIXES


def normalise_pin_line(line: str) -> str:
    """Blank out every hash, date and version on a diff line.

    Returns:
        The line with each pin token replaced by its placeholder.

    """
    for pattern, token in PIN_TOKENS:
        line = pattern.sub(token, line)
    return line.strip()


def is_pin_only(patch: str) -> bool:
    """Decide whether a patch's lines differ only in pins.

    The patch is read by position, as git prints it: everything before
    the first `@@` is the header, and after it a line is a hunk header
    (`@@`), removed text (`-`), added text (`+`) or neither. A removed
    or added line that itself starts `--` or `++` (an SQL, Lua or
    Haskell comment) is text, never a header (#2582).

    Returns:
        True when the removed and added lines are the same multiset
        once hashes, dates and versions are blanked; False for a patch
        that only adds or only removes, or that has no hunk.

    """
    removed: list[str] = []
    added: list[str] = []
    lines = patch.splitlines()
    for line in itertools.dropwhile(lambda line: not line.startswith("@@"), lines):
        if line.startswith("-"):
            removed.append(normalise_pin_line(line[1:]))
        elif line.startswith("+"):
            added.append(normalise_pin_line(line[1:]))
    return bool(removed) and sorted(removed) == sorted(added)


def empty_tree(repo: pathlib.Path) -> str:
    """Name the empty tree, the base a root commit is diffed against.

    Returns:
        Its id in this repository's object format.

    """
    return git(repo, "hash-object", "-t", "tree", os.devnull).strip()


def changes(repo: pathlib.Path, base: str, sha: str) -> list[Change]:
    """List every path `sha` changed against `base`.

    Returns:
        One Change per path; a rename is a delete and an add.

    """
    out = git(repo, "diff-tree", "-r", "-z", "--name-status", base, sha)
    fields = [f for f in out.split("\0") if f]
    return [Change(fields[i][0], fields[i + 1]) for i in range(0, len(fields) - 1, 2)]


def patch_of(repo: pathlib.Path, base: str, sha: str, path: str) -> str:
    """Diff one path between `base` and `sha`.

    Returns:
        The patch.

    """
    return git(repo, "diff-tree", "-p", base, sha, f":(literal){path}")


def judge_paths(
    repo: pathlib.Path, base: str, sha: str, changed: Sequence[Change]
) -> tuple[str, str]:
    """Classify a commit with no test path by what else it changed.

    Returns:
        (class, reason): test added for a Rust test attribute, no test
        for any code that is not a pin, unclassifiable for paths no
        rule places, and not a code fix for the rest.

    """
    code: list[str] = []
    unknown: list[str] = []
    for change in changed:
        if is_test_path(change.path) or is_data(change.path):
            continue  # neither code nor a test added: a test here is deleted
        if not is_code(change.path):
            unknown.append(change.path)
            continue
        patch = patch_of(repo, base, sha, change.path)
        if change.path.endswith(".rs") and any(
            RUST_TEST_ATTRS.match(line) for line in patch.splitlines()
        ):
            return TEST_ADDED, f"{change.path} (test attribute)"
        if change.status != "M" or not is_pin_only(patch):
            code.append(change.path)
    if code:
        return NO_TEST, ", ".join(code)
    if unknown:
        return UNCLASSIFIABLE, "no rule places " + ", ".join(unknown)
    return NOT_CODE, "docs, lockfiles, data or pins only"


def classify(
    repo: pathlib.Path, sha: str, base: str, scope: str | None
) -> tuple[str, str]:
    """Classify one fix-typed commit by its scope and its diff.

    Returns:
        (class, reason): the class it landed in and the paths or rule
        that put it there.

    """
    if scope in RENOVATE_SCOPES:
        return NOT_CODE, f"Renovate scope fix({scope})"
    changed = changes(repo, base, sha)
    if not changed:
        return UNCLASSIFIABLE, "empty diff"
    tests = [c.path for c in changed if c.status != "D" and is_test_path(c.path)]
    if tests:
        return TEST_ADDED, ", ".join(tests)
    return judge_paths(repo, base, sha, changed)


def fix_commits(
    repo: pathlib.Path, rev: str, since: str | None, until: str | None
) -> Iterator[tuple[str, str, str, str, str | None]]:
    """Walk the window for fix-typed commits, newest first.

    Yields:
        (sha, first parent or the empty tree, date, subject, scope).

    """
    if rev == "HEAD" and unborn(repo):
        return  # a branch with no commits yet has no fixes to count
    args = ["log", "-z", "--format=%H%x1f%P%x1f%cs%x1f%s"]
    if since:
        args.append(f"--since={since}")
    if until:
        args.append(f"--until={until}")
    records = git(repo, *args, rev, "--").split("\0")
    for sha, parents, date, subject in (r.split("\x1f", 3) for r in records if r):
        match = FIX_SUBJECT.match(subject)
        if match is None:
            continue
        base = parents.split(" ")[0] or empty_tree(repo)
        yield sha, base, date, subject, typed_std.group(match, "scope")


def measure(
    repo: pathlib.Path,
    rev: str = "HEAD",
    since: str | None = None,
    until: str | None = None,
) -> list[Commit]:
    """Classify every fix-typed commit in the window.

    Returns:
        The commits, newest first.

    """
    return [
        Commit(sha, date, subject, *classify(repo, sha, base, scope))
        for sha, base, date, subject, scope in fix_commits(repo, rev, since, until)
    ]


def ratio_text(commits: Sequence[Commit]) -> str:
    """State test added / (test added + no test).

    Returns:
        `N of M (P%)`, or `no fixes` when nothing is in either class.

    """
    added = sum(1 for c in commits if c.verdict == TEST_ADDED)
    without = sum(1 for c in commits if c.verdict == NO_TEST)
    if added + without == 0:
        return "no fixes"
    percent = 100 * added / (added + without)
    return f"{added} of {added + without} ({percent:.1f}%)"


def text_report(commits: Sequence[Commit], window: str) -> str:
    """Render the four lists and the ratio for a log.

    Returns:
        The report text.

    """
    out: list[str] = []
    for name in CLASSES:
        members = [c for c in commits if c.verdict == name]
        out.append(f"== {name}: {len(members)}")
        out.extend(
            f"  {c.sha[:12]} {c.date} {c.subject}  [{c.reason}]" for c in members
        )
    out.append(
        f"regression-count: {window}: test added / (test added + no test)"
        f" = {ratio_text(commits)}"
    )
    return "\n".join(out) + "\n"


def summary_report(
    commits: Sequence[Commit],
    recent: Sequence[Commit],
    window: str,
    recent_window: str,
) -> str:
    """Render the job summary: the ratio and the recent fixes to look at.

    Returns:
        Markdown: the window's ratio, then the recent "no test" and
        unclassifiable fixes by commit and subject.

    """
    out = [
        "## Regression tests",
        "",
        f"Fixes with a test, {window}: **{ratio_text(commits)}**.",
        "",
    ]
    for name in (NO_TEST, UNCLASSIFIABLE):
        members = [c for c in recent if c.verdict == name]
        out.extend((
            f"`fix` commits classed **{name}**, {recent_window}: {len(members)}",
            "",
        ))
        out.extend(f"- `{c.sha[:12]}` {c.date} {c.subject}" for c in members)
        if members:
            out.append("")
    return "\n".join(out) + "\n"


class Args(argparse.Namespace):
    """The command line, each option typed as parsed."""

    repo: pathlib.Path
    rev: str
    since: str | None
    until: str | None
    recent: str | None
    summary: pathlib.Path | None


def main(argv: list[str]) -> int:
    """Classify, print, and optionally write the job summary.

    Returns:
        0 for every measurement, whatever the ratio.

    Raises:
        findings.RefusedError: the clone is shallow, or git could not
            read the repository; status UNREAD.

    """
    parser = argparse.ArgumentParser(
        prog="belt regression-count", description=__doc__.splitlines()[0]
    )
    parser.add_argument(
        "--repo",
        type=pathlib.Path,  # pragma: no mutate -- git is handed str(repo), the same text from a Path as from the string argparse would leave
        default=pathlib.Path(),
    )
    parser.add_argument("--rev", default="HEAD", help="the branch tip to walk")
    parser.add_argument("--since", help="window start, any git date")
    parser.add_argument("--until", help="window end, any git date")
    parser.add_argument("--recent", help="the summary lists fixes since this")
    parser.add_argument(
        "--summary",
        type=pathlib.Path,
        default=os.environ.get("GITHUB_STEP_SUMMARY") or None,
        help="append markdown here (default: $GITHUB_STEP_SUMMARY)",
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if git(args.repo, "rev-parse", "--is-shallow-repository").strip() == "true":
        raise findings.RefusedError(
            "the clone is shallow, so the window is cut"
            " short and the ratio would be a guess; fetch full history",
            status=UNREAD,
        )
    window = f"since {args.since}" if args.since else "all history"
    commits = measure(args.repo, args.rev, args.since, args.until)
    recent = (
        measure(args.repo, args.rev, args.recent, args.until)
        if args.recent
        else commits
    )
    sys.stdout.write(text_report(commits, window))
    if args.summary:
        recent_window = f"since {args.recent}" if args.recent else window
        with args.summary.open("a") as handle:
            handle.write(summary_report(commits, recent, window, recent_window))
    return 0
