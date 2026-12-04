"""Table tests for audit:canon-pins, `belt canon-lag` (#2191).

Each row calls `main` in this process with `canon_lag.run` replaced by
`Forge`, a stand-in for GitHub: it answers the canon's tag listing and
each commit read from what the row lays out, and records every call.
The row's tree is a real git tree of the files it plants, so the
references are read from tracked files as on the runner. The canon is
`acme/.github` (a dot, so an unescaped pattern would over-match).

Every row asserts the command's own words.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from belt import canon_lag, identity
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

TASK = "audit:canon-pins"
CANON = "acme/.github"
SHA = "0" * 40
TAGS = ["v1.0.0", "v1.1.0", "v1.2.0"]
LATEST = TAGS[-1]
HOUR = 3600
DAY = 24 * HOUR
USAGE = 2


def references(version: str = LATEST) -> dict[str, str]:
    """Lay out a tree holding one reference on each surface.

    Returns:
        Its files: a workflow pin, a lefthook ref, a Renovate preset.

    """
    return {
        ".github/workflows/ci.yml": (
            "jobs:\n  gate:\n"
            f"    uses: {CANON}/.github/workflows/ci.yml@{SHA} # {version}\n"
        ),
        "lefthook.yml": (
            f"remotes:\n  - git_url: https://github.com/{CANON}\n    ref: {version}\n"
        ),
        "renovate.json": f'{{"extends": ["github>{CANON}#{version}"]}}\n',
    }


def commit(seconds_ago: int) -> str:
    """Write the commit object GitHub answers, committed `seconds_ago` before now.

    Returns:
        Its JSON.

    """
    when = datetime.fromtimestamp(time.time() - seconds_ago, UTC)
    committer: dict[str, object] = {"date": when.strftime("%Y-%m-%dT%H:%M:%SZ")}
    inner: dict[str, object] = {"committer": committer}
    body: dict[str, object] = {"commit": inner}
    return json.dumps(body)


class Forge:
    """GitHub, as one row lays it out."""

    def __init__(self) -> None:
        """Start with the canon's three tags and no commit readable."""
        self.tags = "".join(f"{SHA}\trefs/tags/{t}\n" for t in TAGS)
        self.tags_status = 0
        self.commits: dict[str, str] = {}
        self.calls: list[list[str]] = []

    def __call__(
        self, argv: Sequence[str], env: Mapping[str, str] | None = None
    ) -> canon_lag.Done:
        """Answer one call.

        Returns:
            What GitHub would give.

        """
        assert env is None, env
        self.calls.append(list(argv))
        if argv[:2] == ["git", "ls-remote"]:
            return canon_lag.Done(self.tags_status, self.tags)
        tag = argv[2].removeprefix(f"repos/{CANON}/commits/")
        if tag in self.commits:
            return canon_lag.Done(0, self.commits[tag])
        return canon_lag.Done(1, "")

    def dated(self, tag: str, seconds_ago: int) -> None:
        """Commit `tag` `seconds_ago` before now."""
        self.commits[tag] = commit(seconds_ago)


class Tree:
    """A row's tree, and how it runs the command in it."""

    def __init__(
        self,
        forge: Forge,
        root: Path,
        track: support.Track,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Hold the forge and the tree the command runs in."""
        self.forge = forge
        self.root = root
        self.track = track
        self.capfd = capfd

    def plant(self, files: dict[str, str]) -> None:
        """Write and track the row's files."""
        for rel, text in files.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text(text, encoding="utf-8")

    def run(self, argv: Sequence[str] = ()) -> tuple[int, str, str]:
        """Run `belt canon-lag` in the tree.

        Returns:
            Its status, stdout and stderr.

        """
        self.track(self.root)
        status = canon_lag.main(list(argv))
        out, err = self.capfd.readouterr()
        return status, out, err


@fixture
def tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    track: support.Track,
    as_task: Callable[[str], None],
) -> Tree:
    """Give each row a canon identity, a tree and a stand-in forge.

    Returns:
        The row's tree.

    """
    as_task(TASK)
    canon = tmp_path / "canon"
    (canon / "security").mkdir(parents=True)
    (canon / "security" / "identity.toml").write_text(
        'owner = "acme"\nrepo = ".github"\n', encoding="utf-8"
    )
    root = tmp_path / "tree"
    root.mkdir()
    monkeypatch.setenv("ORG_CANON_DIR", str(canon))
    monkeypatch.chdir(root)
    forge = Forge()
    monkeypatch.setattr(canon_lag, "run", forge)
    return Tree(forge, root, track, capfd)


def red(said: str, *detail: str) -> str:
    """Render one finding as the writer prints it.

    Returns:
        Its lines.

    """
    return "".join([f"{TASK}: {said}\n", *(f"  {line}\n" for line in detail)])


MEASURED = (
    "Outside the post-release grace — Renovate should have bumped",
    "these within one bot cycle. Check the Renovate dashboard and",
    "default.json's first-party rules before bumping by hand",
    "(#133, #290, #310).",
)
UNKNOWN = (
    "Unknown staleness is not fresh (fail closed), but it is not",
    "'over 24h' either — fix the read (GH_TOKEN present? API up?)",
    "and re-run before concluding anything about Renovate (#349 f11).",
)
STALE = " .github/workflows/ci.yml:v1.1.0 lefthook.yml:v1.1.0 renovate.json:v1.1.0"


def window(hours: int, stale: str = STALE) -> str:
    """Render the post-release window's four lines.

    Returns:
        Its text.

    """
    return (
        f"{TASK}: post-release window — canon at {LATEST}, references stale"
        f" for {hours}h:{stale}\n"
        "  the lag is structural (#227): a commit cannot contain its own\n"
        "  release SHA, and Renovate's chore(canon) bump closes it in one\n"
        "  bot cycle. Red only past the 24h grace (#290, #310).\n"
    )


# The clean tree, the skips and what is counted.


def test_every_reference_at_the_latest_tag_is_one_line(tree: Tree) -> None:
    """Three surfaces, all current: no age is read."""
    tree.plant(references())
    assert tree.run() == (0, f"{TASK}: 3 canon references, all at {LATEST}\n", "")
    assert [argv[1] for argv in tree.forge.calls] == ["ls-remote"]


def test_tags_sort_as_versions(tree: Tree) -> None:
    """v1.10.0 is newer than v1.9.0; an annotated tag's peel is no tag."""
    tree.forge.tags = (
        f"{SHA}\trefs/tags/v1.10.0\n{SHA}\trefs/tags/v1.10.0^{{}}\n"
        f"{SHA}\trefs/tags/v1.9.0\n{SHA}\trefs/tags/release\n"
    )
    tree.plant(references("v1.10.0"))
    assert tree.run() == (0, f"{TASK}: 3 canon references, all at v1.10.0\n", "")


def test_no_tags_is_skipped(tree: Tree) -> None:
    """A canon that has never released has nothing to be behind."""
    tree.forge.tags = ""
    tree.plant(references())
    assert tree.run() == (0, f"{TASK}: canon has no tags, skipped\n", "")


def test_unlistable_tags_are_red(tree: Tree) -> None:
    """A tag listing git cannot make is not an empty one."""
    tree.forge.tags_status = 128
    tree.plant(references())
    assert tree.run() == (
        1,
        "",
        red(f"could not list the tags of https://github.com/{CANON}"),
    )


def test_no_reference_is_skipped(tree: Tree) -> None:
    """A tree that names no canon has nothing to compare."""
    tree.plant({"ci.yml": "uses: other/.github/x.yml@v1 # v1.0.0\n"})
    assert tree.run() == (0, f"{TASK}: no canon references, skipped\n", "")


def test_an_unset_identity_is_red(tree: Tree, monkeypatch: pytest.MonkeyPatch) -> None:
    """No belt, no canon to compare against: the identity's own words."""
    monkeypatch.delenv("ORG_CANON_DIR")
    assert tree.run() == (1, "", red(identity.NO_BELT))
    assert not tree.forge.calls


def test_an_argument_is_refused(tree: Tree) -> None:
    """The command takes none."""
    with pytest.raises(SystemExit) as raised:
        tree.run(["x"])
    assert raised.value.code == USAGE


@pytest.mark.parametrize(
    ("files", "count"),
    [
        pytest.param(
            {"a.yml": f"  # uses: {CANON}/x.yml@{SHA} # v1.0.0\n"},
            0,
            id="a commented uses is no reference",
        ),
        pytest.param(
            {"a.yml": f"  uses: acme/Xgithub/x.yml@{SHA} # v1.0.0\n"},
            0,
            id="the dot is literal",
        ),
        pytest.param(
            {"a.yml": f"  ref: {LATEST}\n"},
            0,
            id="a ref in a file not naming the canon is no reference",
        ),
        pytest.param(
            {"vendor/a.yml": f"  uses: {CANON}/x.yml@{SHA} # {LATEST}\n"},
            0,
            id="vendor is aside",
        ),
        pytest.param(
            {"a/renovate.json": f'["github>{CANON}#{LATEST}"]\n'},
            1,
            id="a nested renovate config counts",
        ),
        pytest.param(
            {"renovate.json5": f'["github>{CANON}#{LATEST}"]\n'},
            0,
            id="only renovate.json is a renovate config",
        ),
        pytest.param(
            {"a.yaml": f"uses: {CANON}/x@{SHA} # {LATEST} # {LATEST}\n"},
            2,
            id="every version comment on a pin line counts",
        ),
    ],
)
def test_what_counts_as_a_reference(
    tree: Tree, files: dict[str, str], count: int
) -> None:
    """Only the patterns' references are counted."""
    tree.plant(files)
    said = (
        f"{TASK}: {count} canon references, all at {LATEST}\n"
        if count
        else f"{TASK}: no canon references, skipped\n"
    )
    assert tree.run() == (0, said, "")


# The grace.


def test_inside_the_grace_is_the_window(tree: Tree) -> None:
    """The clock starts at the EARLIEST newer tag, not the latest."""
    tree.plant(references("v1.1.0"))
    tree.forge.dated("v1.2.0", 3 * HOUR)
    assert tree.run() == (0, window(3), "")
    assert tree.forge.calls[1] == ["gh", "api", f"repos/{CANON}/commits/v1.2.0"]


def test_the_oldest_distinct_version_is_reported(tree: Tree) -> None:
    """Each distinct stale version is measured once; the oldest age is said."""
    tree.plant({
        "a.yml": f"uses: {CANON}/x@{SHA} # v1.0.0\n",
        "b.yml": f"uses: {CANON}/x@{SHA} # v1.0.0\n",
        "c.yml": f"uses: {CANON}/x@{SHA} # v1.1.0\n",
    })
    tree.forge.dated("v1.1.0", 5 * HOUR)
    tree.forge.dated("v1.2.0", 2 * HOUR)
    stale = " a.yml:v1.0.0 b.yml:v1.0.0 c.yml:v1.1.0"
    assert tree.run() == (0, window(5, stale), "")
    assert len(tree.forge.calls) == 1 + 2


def test_past_the_grace_is_measured_red(tree: Tree) -> None:
    """A newer tag a day old: Renovate has not caught it."""
    tree.plant(references("v1.1.0"))
    tree.forge.dated("v1.2.0", DAY + HOUR)
    assert tree.run() == (
        1,
        "",
        red(
            f"references behind canon {LATEST}, MEASURED over the 24h grace"
            f" (oldest 25h):{STALE}",
            *MEASURED,
        ),
    )


def test_exactly_the_grace_is_red(tree: Tree) -> None:
    """24h itself is past the grace."""
    tree.plant(references("v1.1.0"))
    tree.forge.dated("v1.2.0", DAY)
    status, _, err = tree.run()
    assert status == 1
    assert "MEASURED over the 24h grace (oldest 24h)" in err


def test_a_failed_age_is_unknown_never_over_24h(tree: Tree) -> None:
    """#349 f11: the message asserts only a measurement that happened."""
    tree.plant(references("v1.1.0"))
    assert tree.run() == (
        1,
        "",
        red(
            "staleness age UNKNOWN — the lookup failed, no duration was measured:"
            f" v1.1.0(age lookup failed: repos/{CANON}/commits/v1.2.0)",
            *UNKNOWN,
        ),
    )


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param("not json", id="not JSON"),
        pytest.param('{"commit": {}}', id="no committer"),
        pytest.param(
            '{"commit": {"committer": {"date": "yesterday"}}}', id="no ISO date"
        ),
        pytest.param(commit(-HOUR), id="a date in the future"),
    ],
)
def test_an_unreadable_age_is_unknown(tree: Tree, answer: str) -> None:
    """An answer that gives no age is a lookup that failed."""
    tree.plant(references("v1.1.0"))
    tree.forge.commits["v1.2.0"] = answer
    status, _, err = tree.run()
    assert status == 1
    assert err.startswith(f"{TASK}: staleness age UNKNOWN"), err


def test_a_version_with_no_successor_is_unknown(tree: Tree) -> None:
    """A reference to a version the canon never tagged has no clock."""
    tree.plant({"a.yml": f"uses: {CANON}/x@{SHA} # v0.9.0\n"})
    assert tree.run() == (
        1,
        "",
        red(
            "staleness age UNKNOWN — the lookup failed, no duration was measured:"
            " v0.9.0(no successor tag resolved)",
            *UNKNOWN,
        ),
    )
    assert [argv[1] for argv in tree.forge.calls] == ["ls-remote"]


def test_measured_and_unknown_are_both_said(tree: Tree) -> None:
    """Two different reds, each with its own evidence."""
    tree.plant({
        "a.yml": f"uses: {CANON}/x@{SHA} # v1.0.0\n",
        "b.yml": f"uses: {CANON}/x@{SHA} # v1.1.0\n",
    })
    tree.forge.dated("v1.1.0", 2 * DAY)
    assert tree.run() == (
        1,
        "",
        red(
            f"references behind canon {LATEST}, MEASURED over the 24h grace"
            " (oldest 48h): a.yml:v1.0.0 b.yml:v1.1.0",
            *MEASURED,
        )
        + red(
            "staleness age UNKNOWN — the lookup failed, no duration was measured:"
            f" v1.1.0(age lookup failed: repos/{CANON}/commits/v1.2.0)",
            *UNKNOWN,
        ),
    )


def test_inside_the_grace_but_unknown_is_red(tree: Tree) -> None:
    """A fresh measured version does not quiet an unmeasured one."""
    tree.plant({
        "a.yml": f"uses: {CANON}/x@{SHA} # v1.0.0\n",
        "b.yml": f"uses: {CANON}/x@{SHA} # v1.1.0\n",
    })
    tree.forge.dated("v1.1.0", HOUR)
    assert tree.run() == (
        1,
        "",
        red(
            "staleness age UNKNOWN — the lookup failed, no duration was measured:"
            f" v1.1.0(age lookup failed: repos/{CANON}/commits/v1.2.0)",
            *UNKNOWN,
        ),
    )


def test_run_gives_the_status_and_output(tmp_path: Path) -> None:
    """A call's stdout is captured, its stderr left to the task, PATH from `env`."""
    tool = tmp_path / "tool"
    tool.write_text(
        '#!/bin/sh\necho "$1 $X"\necho said >&2\nexit 3\n', encoding="utf-8"
    )
    tool.chmod(0o755)
    env = support.environment(PATH=str(tmp_path), X="from-env")
    assert canon_lag.run(["tool", "arg"], env) == canon_lag.Done(3, "arg from-env\n")


def test_run_without_env_is_the_process_s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No `env`: the tool is found on, and run with, the process's own."""
    tool = tmp_path / "tool"
    tool.write_text('#!/bin/sh\necho "$X"\n', encoding="utf-8")
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{support.environment()['PATH']}")
    monkeypatch.setenv("X", "from-process")
    assert canon_lag.run(["tool"]) == canon_lag.Done(0, "from-process\n")
