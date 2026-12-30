"""Table tests for belt/canon_lag.py, audit:org-pins' judgment (#2191).

Each row calls one function in this process. `canon_lag.run` is
replaced by `Forge`, a stand-in for GitHub that answers the canon's tag
listing and each commit read from what the row lays out, and records
every call. A row reading references plants a real git tree, so they
are read from tracked files as on the runner. The canon is
`acme/.github` (a dot, so an unescaped pattern would over-match).
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from belt import canon_lag, decoded, pinned
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence
    from pathlib import Path

CANON = "acme/.github"
SHA = "0" * 40
TAGS = ["v1.0.0", "v1.1.0", "v1.2.0"]
LATEST = TAGS[-1]
HOUR = 3600
DAY = 24 * HOUR
ENV = {"PATH": "/nowhere"}


def commit_at(date: str) -> bytes:
    """Write the commit object GitHub answers, committed at `date`.

    Returns:
        Its JSON.

    """
    return json.dumps({"commit": {"committer": {"date": date}}}).encode()


def commit(seconds_ago: int) -> bytes:
    """Write the commit object GitHub answers, committed `seconds_ago` before now.

    Returns:
        Its JSON.

    """
    when = datetime.fromtimestamp(time.time() - seconds_ago, UTC)
    return commit_at(when.strftime("%Y-%m-%dT%H:%M:%SZ"))


class Forge:
    """GitHub, as one row lays it out."""

    def __init__(self) -> None:
        """Start with the canon's three tags and no commit readable."""
        self.tags = "".join(f"{SHA}\trefs/tags/{t}\n" for t in TAGS).encode()
        self.tags_status = 0
        self.commits: dict[str, bytes] = {}
        self.calls: list[tuple[list[str], Mapping[str, str] | None]] = []

    def __call__(
        self, argv: Sequence[str], env: Mapping[str, str] | None = None
    ) -> canon_lag.Done:
        """Answer one call.

        Returns:
            What GitHub would give.

        """
        self.calls.append((list(argv), env))
        if argv[:2] == ["git", "ls-remote"]:
            return canon_lag.Done(self.tags_status, self.tags)
        tag = argv[2].removeprefix(f"repos/{CANON}/commits/")
        if tag in self.commits:
            return canon_lag.Done(0, self.commits[tag])
        return canon_lag.Done(1, b"")

    def dated(self, tag: str, seconds_ago: int) -> None:
        """Commit `tag` `seconds_ago` before now."""
        self.commits[tag] = commit(seconds_ago)


@pytest.fixture
def forge(monkeypatch: pytest.MonkeyPatch) -> Forge:
    """Put the stand-in for GitHub in place of `run`.

    Returns:
        The row's forge.

    """
    stand_in = Forge()
    monkeypatch.setattr(canon_lag, "run", stand_in)
    return stand_in


# The tags.


def test_tags_are_listed_with_the_env_given(forge: Forge) -> None:
    """The listing names the canon and carries the caller's environment."""
    assert canon_lag.canon_tags(CANON, ENV) == TAGS
    assert forge.calls == [
        (
            ["git", "ls-remote", "--tags", f"https://github.com/{CANON}", "v[0-9]*"],
            ENV,
        )
    ]


def test_tags_sort_as_versions(forge: Forge) -> None:
    """v1.10.0 is newer than v1.9.0; an annotated tag's peel is no tag."""
    forge.tags = (
        f"{SHA}\trefs/tags/v1.10.0\n{SHA}\trefs/tags/v1.10.0^{{}}\n"
        f"{SHA}\trefs/tags/v1.9.0\n{SHA}\trefs/tags/release\n"
    ).encode()
    assert canon_lag.canon_tags(CANON) == ["v1.9.0", "v1.10.0"]


def test_no_tags_is_an_empty_list(forge: Forge) -> None:
    """A canon that has never released lists nothing."""
    forge.tags = b""
    assert canon_lag.canon_tags(CANON) == []


def test_unlistable_tags_are_none(forge: Forge) -> None:
    """A tag listing git cannot make is not an empty one."""
    forge.tags_status = 128
    assert canon_lag.canon_tags(CANON) is None


# The references.


def plant(
    tree: Path, files: dict[str, str], track: support.Track
) -> list[tuple[str, str]]:
    """Write and track the row's files, then read their references.

    Returns:
        The references, as `references` gives them.

    """
    for rel, text in files.items():
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text(text)
    track(tree)
    return canon_lag.references(CANON, tree)


def called(*uses: str) -> str:
    """Write a workflow with one job for each `uses` line given.

    Returns:
        Its text.

    """
    return "jobs:\n" + "".join(f"  j{i}:\n    {u}\n" for i, u in enumerate(uses))


def test_every_surface_is_read(tmp_path: Path, track: support.Track) -> None:
    """A pin, a lefthook ref and a preset, file by file in git's order."""
    files = {
        ".github/workflows/ci.yml": (
            f"jobs:\n  gate:\n    uses: {CANON}/.github/workflows/ci.yml@{SHA}"
            " # v1.1.0\n"
        ),
        "lefthook.yml": (
            f"remotes:\n  - git_url: https://github.com/{CANON}\n    ref: v1.0.0\n"
        ),
        "renovate.json": f'{{"extends": ["github>{CANON}#v1.2.0"]}}\n',
    }
    assert plant(tmp_path, files, track) == [
        (".github/workflows/ci.yml", "v1.1.0"),
        ("lefthook.yml", "v1.0.0"),
        ("renovate.json", "v1.2.0"),
    ]


def test_every_spelling_of_a_pin_is_counted(
    tmp_path: Path, track: support.Track
) -> None:
    """Plain, two spaces, a quoted key and no blank: each with its version (#3482)."""
    text = called(
        f"uses: {CANON}/x@{SHA} # v1.0.0",
        f"uses: {CANON}/x@{SHA}  # v1.0.1",
        f'"uses": {CANON}/x@{SHA} # v1.0.2',
        f"uses: {CANON}/x@{SHA} #v1.0.3",
    )
    assert plant(tmp_path, {"a.yml": text}, track) == [
        ("a.yml", "v1.0.0"),
        ("a.yml", "v1.0.1"),
        ("a.yml", "v1.0.2"),
        ("a.yml", "v1.0.3"),
    ]


def test_the_tree_defaults_to_the_working_directory(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No root: the tree the task runs in."""
    (tmp_path / "a.yml").write_text(called(f"uses: {CANON}/x@{SHA} # v1.0.0"))
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert canon_lag.references(CANON) == [("a.yml", "v1.0.0")]


@pytest.mark.parametrize(
    ("files", "found"),
    [
        pytest.param(
            {"a.yml": called(f"name: a # uses: {CANON}/x.yml@{SHA} # v1.0.0")},
            [],
            id="a commented uses is no reference",
        ),
        pytest.param(
            {"a.yml": called(f"uses: acme/Xgithub/x.yml@{SHA} # v1.0.0")},
            [],
            id="the dot is literal",
        ),
        pytest.param(
            {"a.yml": "  ref: v1.0.0\n"},
            [],
            id="a ref in a file not naming the canon is no reference",
        ),
        pytest.param(
            {"vendor/a.yml": called(f"uses: {CANON}/x.yml@{SHA} # v1.0.0")},
            [],
            id="vendor is aside",
        ),
        pytest.param(
            {"a/renovate.json": f'["github>{CANON}#v1.0.0"]\n'},
            [("a/renovate.json", "v1.0.0")],
            id="a nested renovate config counts",
        ),
        pytest.param(
            {"renovate.json5": f'["github>{CANON}#v1.0.0"]\n'},
            [],
            id="only renovate.json is a renovate config",
        ),
        pytest.param(
            {"a.yaml": called(f"uses: {CANON}/x@{SHA} # v1.0.0 # v1.1.0")},
            [("a.yaml", "v1.0.0")],
            id="a pin has one version, the one its comment opens with",
        ),
        pytest.param(
            {"a.yml": called(f"uses: {CANON}/x@{SHA} # v1.2")},
            [("a.yml", "v1.2")],
            id="a short version the lint refuses is still aged",
        ),
        pytest.param(
            {"a.yml": called(f"uses: {CANON}/x@{SHA}")},
            [],
            id="a pin with no version comment carries no version",
        ),
        pytest.param(
            {"a.yml": f"git_url: https://github.com/{CANON}\nref: main\n"},
            [],
            id="a branch ref is no version",
        ),
    ],
)
def test_what_counts_as_a_reference(
    tmp_path: Path,
    track: support.Track,
    files: dict[str, str],
    found: list[tuple[str, str]],
) -> None:
    """Only the patterns' references are read."""
    assert plant(tmp_path, files, track) == found


# The age.


def test_an_age_is_read_with_the_env_given(forge: Forge) -> None:
    """The commit the tag names, how long ago, in whole seconds."""
    forge.dated("v1.2.0", 3 * HOUR)
    seconds = canon_lag.age(CANON, "v1.2.0", ENV)
    assert seconds is not None
    assert 3 * HOUR <= seconds <= 3 * HOUR + 60
    assert forge.calls == [
        ([pinned.tool("gh"), "api", f"repos/{CANON}/commits/v1.2.0"], ENV)
    ]


class Clock:
    """The clock `age` reads, stopped at one second."""

    def __init__(self, now: float) -> None:
        """Stop the clock at `now`."""
        self.now = now

    def time(self) -> float:
        """Read the stopped clock.

        Returns:
            The second it stopped at.

        """
        return self.now


@pytest.fixture
def east(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run the row five hours east of UTC, the C library told of it."""
    monkeypatch.setenv("TZ", "Etc/GMT-5")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.usefixtures("east")
def test_a_date_is_read_as_utc_wherever_the_task_runs(forge: Forge) -> None:
    """GitHub's `Z` is UTC, not the machine's local time."""
    forge.dated("v1.2.0", HOUR)
    seconds = canon_lag.age(CANON, "v1.2.0")
    assert seconds is not None
    assert HOUR <= seconds <= HOUR + 60


def test_a_commit_this_second_is_zero_old(
    forge: Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No time at all since the commit is an age, zero, not a failed read."""
    forge.commits["v1.2.0"] = commit_at("2026-12-05T12:00:00Z")
    monkeypatch.setattr(canon_lag, "time", Clock(1796472000.0))
    assert canon_lag.age(CANON, "v1.2.0") == 0


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(None, id="the read fails"),
        pytest.param(commit(-HOUR), id="a date in the future"),
    ],
)
def test_no_age_is_none(forge: Forge, answer: bytes | None) -> None:
    """A read that fails, or a date ahead of the clock, is no age."""
    if answer is not None:
        forge.commits["v1.2.0"] = answer
    assert canon_lag.age(CANON, "v1.2.0") is None


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        pytest.param(
            b"not json", "Expecting value: line 1 column 1 (char 0)", id="not JSON"
        ),
        pytest.param(b"\xff{}", "not UTF-8: byte 0 cannot be decoded", id="not UTF-8"),
        pytest.param(b"[]", "the commit is not an object", id="not an object"),
        pytest.param(b"{}", "commit is not an object", id="no commit"),
        pytest.param(
            b'{"commit": {}}', "commit.committer is not an object", id="no committer"
        ),
        pytest.param(
            b'{"commit": {"committer": {"date": 0}}}',
            "commit.committer.date is not a string",
            id="a date not a string",
        ),
        pytest.param(
            b'{"commit": {"committer": {"date": "yesterday"}}}',
            "commit.committer.date: time data 'yesterday' does not match"
            " format '%Y-%m-%dT%H:%M:%SZ'",
            id="no ISO date",
        ),
    ],
)
def test_an_unreadable_age_is_refused_by_name(
    forge: Forge, answer: bytes, reason: str
) -> None:
    """An answer that does not read is refused with the reader's reason (#1676)."""
    forge.commits["v1.2.0"] = answer
    with pytest.raises(decoded.UndecodableError) as refused:
        canon_lag.age(CANON, "v1.2.0")
    assert str(refused.value) == reason


# The grace.


def test_inside_the_grace_is_not_past(forge: Forge) -> None:
    """The clock starts at the EARLIEST newer tag, not the latest."""
    forge.dated("v1.1.0", 30 * HOUR)
    forge.dated("v1.2.0", 3 * HOUR)
    measured = canon_lag.measure(CANON, TAGS, {"v1.1.0"}, ENV)
    assert (measured.oldest // HOUR, measured.past, measured.unmeasured) == (
        3,
        False,
        [],
    )
    assert forge.calls == [
        ([pinned.tool("gh"), "api", f"repos/{CANON}/commits/v1.2.0"], ENV)
    ]


def test_the_oldest_distinct_version_is_kept(forge: Forge) -> None:
    """Each distinct version is measured once, oldest first; the oldest age kept."""
    forge.dated("v1.1.0", 5 * HOUR)
    forge.dated("v1.2.0", 2 * HOUR)
    measured = canon_lag.measure(CANON, TAGS, {"v1.1.0", "v1.0.0"})
    assert (measured.oldest // HOUR, measured.past) == (5, False)
    assert [argv[2] for argv, _ in forge.calls] == [
        f"repos/{CANON}/commits/v1.1.0",
        f"repos/{CANON}/commits/v1.2.0",
    ]


def test_past_the_grace_is_past(forge: Forge) -> None:
    """A newer tag a day and an hour old."""
    forge.dated("v1.2.0", DAY + HOUR)
    measured = canon_lag.measure(CANON, TAGS, {"v1.1.0"})
    assert (measured.oldest // HOUR, measured.past) == (25, True)


def test_exactly_the_grace_is_past(forge: Forge) -> None:
    """24h itself is past the grace."""
    forge.dated("v1.2.0", DAY)
    assert canon_lag.measure(CANON, TAGS, {"v1.1.0"}).past


def test_a_failed_age_is_unmeasured_never_past(forge: Forge) -> None:
    """#349 f11: an age that was not read is said, never counted."""
    measured = canon_lag.measure(CANON, TAGS, {"v1.1.0"})
    assert (measured.oldest, measured.past, measured.unmeasured) == (
        0,
        False,
        [f"v1.1.0(age lookup failed: repos/{CANON}/commits/v1.2.0)"],
    )
    assert len(forge.calls) == 1


def test_an_unreadable_age_is_unmeasured_with_its_reason(forge: Forge) -> None:
    """The reader's reason is said with the version, never dropped (#1676)."""
    forge.commits["v1.2.0"] = b"[]"
    measured = canon_lag.measure(CANON, TAGS, {"v1.1.0"})
    assert (measured.oldest, measured.past, measured.unmeasured) == (
        0,
        False,
        [
            (
                f"v1.1.0(age lookup failed: repos/{CANON}/commits/v1.2.0:"
                " the commit is not an object)"
            )
        ],
    )


def test_a_version_with_no_successor_is_unmeasured(forge: Forge) -> None:
    """A version the canon never tagged has no clock, and nothing is read."""
    measured = canon_lag.measure(CANON, TAGS, {"v0.9.0"})
    assert measured.unmeasured == ["v0.9.0(no successor tag resolved)"]
    assert not forge.calls


def test_measured_and_unmeasured_are_both_kept(forge: Forge) -> None:
    """A fresh measured version does not quiet an unmeasured one."""
    forge.dated("v1.1.0", 2 * DAY)
    measured = canon_lag.measure(CANON, TAGS, {"v1.0.0", "v1.1.0"})
    assert (measured.oldest // HOUR, measured.past, measured.unmeasured) == (
        48,
        True,
        [f"v1.1.0(age lookup failed: repos/{CANON}/commits/v1.2.0)"],
    )


@pytest.mark.usefixtures("forge")
def test_unmeasured_versions_are_said_in_version_order() -> None:
    """v1.9.0 before v1.10.0: by number, not as text."""
    measured = canon_lag.measure(CANON, TAGS, {"v1.10.0", "v1.9.0"})
    assert measured.unmeasured == [
        "v1.9.0(no successor tag resolved)",
        "v1.10.0(no successor tag resolved)",
    ]


def test_a_version_after_one_with_no_successor_is_measured(forge: Forge) -> None:
    """An unmeasured version does not end the measuring."""
    forge.dated("v1.2.0", 2 * DAY)
    measured = canon_lag.measure(CANON, TAGS, {"v0.9.0", "v1.1.0"})
    assert (measured.oldest // HOUR, measured.past, measured.unmeasured) == (
        48,
        True,
        ["v0.9.0(no successor tag resolved)"],
    )


def test_a_version_after_a_failed_age_is_measured(forge: Forge) -> None:
    """A failed age does not end the measuring."""
    forge.dated("v1.2.0", 2 * DAY)
    measured = canon_lag.measure(CANON, TAGS, {"v1.0.0", "v1.1.0"})
    assert (measured.oldest // HOUR, measured.past, measured.unmeasured) == (
        48,
        True,
        [f"v1.0.0(age lookup failed: repos/{CANON}/commits/v1.1.0)"],
    )


def test_a_version_after_an_unreadable_age_is_measured(forge: Forge) -> None:
    """An age that does not read does not end the measuring (#1676)."""
    forge.commits["v1.1.0"] = b"[]"
    forge.dated("v1.2.0", 2 * DAY)
    measured = canon_lag.measure(CANON, TAGS, {"v1.0.0", "v1.1.0"})
    assert (measured.oldest // HOUR, measured.past, measured.unmeasured) == (
        48,
        True,
        [
            (
                f"v1.0.0(age lookup failed: repos/{CANON}/commits/v1.1.0:"
                " the commit is not an object)"
            )
        ],
    )


# The one start.


def test_run_gives_the_status_and_output(tmp_path: Path) -> None:
    """A call's stdout is captured, its stderr left to the task, PATH from `env`."""
    tool = tmp_path / "tool"
    tool.write_text('#!/bin/sh\necho "$1 $X"\necho said >&2\nexit 3\n')
    tool.chmod(0o755)
    env = support.environment(PATH=str(tmp_path), X="from-env")
    assert canon_lag.run(["tool", "arg"], env) == canon_lag.Done(3, b"arg from-env\n")


def test_run_without_env_is_the_process_s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No `env`: the tool is found on, and run with, the process's own."""
    tool = tmp_path / "tool"
    tool.write_text('#!/bin/sh\necho "$X"\n')
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{support.environment()['PATH']}")
    monkeypatch.setenv("X", "from-process")
    assert canon_lag.run(["tool"]) == canon_lag.Done(0, b"from-process\n")


def test_run_finds_the_tool_on_env_s_path_not_the_process_s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tool on both PATHs: the one `env` names runs."""
    for where in ("process", "env"):
        (tmp_path / where).mkdir()
        tool = tmp_path / where / "tool"
        tool.write_text(f"#!/bin/sh\necho {where}\n")
        tool.chmod(0o755)
    monkeypatch.setenv(
        "PATH", f"{tmp_path / 'process'}:{support.environment()['PATH']}"
    )
    env = support.environment(PATH=str(tmp_path / "env"))
    assert canon_lag.run(["tool"], env) == canon_lag.Done(0, b"env\n")


def test_a_tag_listing_that_is_not_utf8_is_refused(forge: Forge) -> None:
    """A listing git garbled is a refusal, never a traceback."""
    forge.tags = b"\xff"
    with pytest.raises(
        decoded.UndecodableError, match=r"^not UTF-8: byte 0 cannot be decoded$"
    ):
        canon_lag.canon_tags(CANON)
