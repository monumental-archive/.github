"""Table tests for lint:vendored, one row per branch, each on its message.

#1160: the belt skips vendor/ on purpose and nothing asked what was
there. `belt vendored` (belt/vendored.py) is the check; every row plants
a real git tree, because `git ls-files` is what the command reads, calls
its `main` in this process, and asserts every line it prints as well as
the status: a red scored on exit status alone can pass for the wrong
reason. The two rows that run lint:vendored's own file are
tests/repo/test_vendored.py's.
"""

from typing import TYPE_CHECKING

import pytest

from belt import vendored
from tests.support import shared as support
from tests.support.vendored import (
    ARCHIVE,
    COMMIT,
    MANIFEST,
    PINNED,
    REFERENCE,
    REPOSITORY,
    SKILL,
    TASK,
    Tree,
    manifest,
    red,
    sha,
    skill_tree,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


@pytest.fixture
def tree(tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch) -> Tree:
    """Stand each row in its own git tree.

    Returns:
        The row's tree.

    """
    monkeypatch.chdir(tmp_path)
    return Tree(tmp_path, track)


def lint(capfd: pytest.CaptureFixture[str]) -> tuple[int, list[str], list[str]]:
    """Run the command in this process over the working directory.

    Returns:
        Its status, then its stdout and stderr lines.

    """
    status = vendored.main([])
    out, err = capfd.readouterr()
    return status, out.splitlines(), err.splitlines()


SKIPPED = [f"{TASK}: no tracked file under a vendor/ directory, skipped"]


def test_no_vendor_directory_skips_clean(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    flushed: Callable[[], support.Flushed],
) -> None:
    """A linter that cannot skip cannot be universal."""
    tree.plant({"README.md": "ours\n"})
    said = flushed()
    assert lint(capfd) == (0, [], [])
    assert said.at == [said.getvalue()] == [f"{SKIPPED[0]}\n"]


def test_an_untracked_vendor_tree_skips_clean(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked files only: a vendor/ git does not hold is not ours to ask."""
    tree.plant({"README.md": "ours\n"})
    (tree.root / "vendor").mkdir()
    (tree.root / "vendor" / "stray.md").write_text("untracked\n")
    assert lint(capfd) == (0, SKIPPED, [])


def test_a_correct_tree_passes_and_counts(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two files listed and matching; the manifest is not counted."""
    tree.plant(skill_tree())
    assert lint(capfd) == (0, [f"{TASK}: 2 files verified against 1 manifests"], [])


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_a_manifest_that_pins_an_archive_is_verified(
    tree: Tree, capfd: pytest.CaptureFixture[str], scheme: str
) -> None:
    """An archive's address and sha256 stand where a repository's commit does."""
    source = {**ARCHIVE, "archive": f"{scheme}://example.org/suite/suite-1.0.tgz"}
    tree.plant(skill_tree({MANIFEST: manifest(PINNED, source)}))
    assert lint(capfd) == (0, [f"{TASK}: 2 files verified against 1 manifests"], [])


def test_an_unlisted_file_reds(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """Every file is covered, not only `.md` — the old check's gap."""
    tree.plant(skill_tree({"vendor/atlas/extra/run.sh": b"#!/bin/sh\n"}))
    assert lint(capfd) == (
        1,
        [],
        red(
            f"vendor/atlas/extra/run.sh is tracked but not listed in {MANIFEST}",
            verified=2,
        ),
    )


def test_a_listed_file_that_is_not_tracked_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Listed and not tracked: the manifest describes a tree that is not here."""
    tree.plant(skill_tree({"vendor/atlas/references/lint.md": None}))
    assert lint(capfd) == (
        1,
        [],
        red(
            "vendor/atlas/references/lint.md is listed in "
            f"{MANIFEST} but not tracked under it"
        ),
    )


def test_a_tracked_file_absent_from_the_working_tree_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked, then deleted: there are no bytes to hash."""
    tree.plant(skill_tree())
    (tree.root / "vendor/atlas/SKILL.md").unlink()
    assert lint(capfd) == (
        1,
        [],
        red("vendor/atlas/SKILL.md is tracked but absent from the working tree"),
    )


def test_a_drifted_file_reds(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """Edited in place: the bytes are no longer the pinned commit's."""
    tree.plant(skill_tree({"vendor/atlas/SKILL.md": b"# edited\n"}))
    assert lint(capfd) == (
        1,
        [],
        red(
            f"vendor/atlas/SKILL.md does not match its sha256 in {MANIFEST} "
            "(edited in place, or re-fetched without updating the manifest)"
        ),
    )


@pytest.mark.parametrize(
    "commit",
    [
        pytest.param(COMMIT[:7], id="short-sha"),
        pytest.param("master", id="branch"),
        pytest.param("", id="empty"),
        pytest.param(COMMIT.upper(), id="uppercase"),
    ],
)
def test_a_commit_that_moves_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str], commit: str
) -> None:
    """Anything but 40 lowercase hex can come to name another commit."""
    tree.plant(
        skill_tree({MANIFEST: manifest(PINNED, {**REPOSITORY, "commit": commit})})
    )
    assert lint(capfd) == (
        1,
        [],
        red(
            f"{MANIFEST} pins commit '{commit}' — a full 40-character commit "
            "SHA is required; a branch, a tag or a short SHA moves",
            verified=2,
        ),
    )


@pytest.mark.parametrize(
    ("key", "value", "why"),
    [
        pytest.param(
            "archive",
            value,
            "an http or https address is required",
            id=f"archive-{name}",
        )
        for name, value in (
            ("another-scheme", "ftp://example.org/suite.tgz"),
            ("no-host", "https:///suite.tgz"),
            ("scheme-alone", "https://"),
            ("space", "https://example.org/a suite.tgz"),
            ("path", "suite.tgz"),
            ("empty", ""),
        )
    ]
    + [
        pytest.param(
            "sha256",
            value,
            "the archive's own sha256 is required, 64 lowercase hex characters",
            id=f"sha256-{name}",
        )
        for name, value in (
            ("a-commit", COMMIT),
            ("uppercase", "5E" * 32),
            ("empty", ""),
        )
    ],
)
def test_an_archive_key_not_of_its_form_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str], key: str, value: str, why: str
) -> None:
    """The address is http or https, and the hash is a whole sha256."""
    tree.plant(skill_tree({MANIFEST: manifest(PINNED, {**ARCHIVE, key: value})}))
    assert lint(capfd) == (
        1,
        [],
        red(f"{MANIFEST} pins {key} '{value}' — {why}", verified=2),
    )


@pytest.mark.parametrize(
    ("source", "repository", "archive"),
    [
        pytest.param({**REPOSITORY, **ARCHIVE}, "repo", "archive", id="both-whole"),
        pytest.param(
            {**REPOSITORY, "sha256": ARCHIVE["sha256"]},
            "repo",
            "sha256",
            id="a-commit-and-a-sha256",
        ),
        pytest.param(
            {**ARCHIVE, "commit": COMMIT}, "commit", "archive", id="an-archive-commit"
        ),
        pytest.param(
            {**REPOSITORY, "archive": ""}, "repo", "archive", id="an-empty-archive"
        ),
    ],
)
def test_a_manifest_of_both_forms_is_red(
    tree: Tree,
    capfd: pytest.CaptureFixture[str],
    source: dict[str, str],
    repository: str,
    archive: str,
) -> None:
    """One finding, naming a key of each form; no key is called missing."""
    tree.plant(skill_tree({MANIFEST: manifest(PINNED, source)}))
    assert lint(capfd) == (
        1,
        [],
        red(
            f"{MANIFEST} states both '{repository}' and '{archive}' — its source "
            "is an upstream commit or an archive, never both",
            verified=2,
        ),
    )


def test_an_archive_without_its_sha256_is_red(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """An address alone pins nothing: what it serves can change."""
    tree.plant(skill_tree({MANIFEST: manifest(PINNED, ARCHIVE, drop="sha256")}))
    assert lint(capfd) == (
        1,
        [],
        red(f"{MANIFEST} is missing required key 'sha256'", verified=2),
    )


# Each form's keys; an archive's sha256 has a row of its own above.
KEYS = [
    pytest.param(REPOSITORY, "repo", id="repo"),
    pytest.param(REPOSITORY, "commit", id="commit"),
    pytest.param(REPOSITORY, "upstream_path", id="repository-upstream_path"),
    pytest.param(ARCHIVE, "archive", id="archive"),
    pytest.param(ARCHIVE, "upstream_path", id="archive-upstream_path"),
]


@pytest.mark.parametrize(("source", "key"), KEYS)
def test_a_missing_key_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str], source: dict[str, str], key: str
) -> None:
    """Every key of the form a manifest takes is required."""
    tree.plant(skill_tree({MANIFEST: manifest(PINNED, source, drop=key)}))
    assert lint(capfd) == (
        1,
        [],
        red(f"{MANIFEST} is missing required key '{key}'", verified=2),
    )


def test_an_empty_head_reds_on_every_key_in_order(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Empty values are missing; each key is its own red, repo first."""
    text = 'repo = ""\nupstream_path = ""\n'
    tree.plant({MANIFEST: text})
    assert lint(capfd) == (
        1,
        [],
        red(
            f"{MANIFEST} is missing required key 'repo'",
            f"{MANIFEST} is missing required key 'upstream_path'",
            f"{MANIFEST} is missing required key 'commit'",
            verified=0,
        ),
    )


def test_a_missing_manifest_reds(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A vendored file with nothing covering it is pinned to nothing."""
    tree.plant(skill_tree({MANIFEST: None}))
    gone = "has no PINNED.toml in its directory or any ancestor under vendor/"
    why = "vendored text must be pinned to an upstream commit or archive"
    assert lint(capfd) == (
        1,
        [],
        red(
            f"vendor/atlas/SKILL.md {gone} — {why}",
            f"vendor/atlas/references/lint.md {gone} — {why}",
            verified=0,
            manifests=0,
        ),
    )


def test_a_files_value_that_is_not_a_sha256_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A [files] value that is not a sha256 is never silently skipped."""
    bad = manifest(PINNED).replace(
        f'"SKILL.md" = "{sha(SKILL)}"', '"SKILL.md" = "not-a-sha"'
    )
    tree.plant(skill_tree({MANIFEST: bad}))
    assert lint(capfd) == (
        1,
        [],
        red(
            f'{MANIFEST} lists "SKILL.md", which is not a "<path>" = '
            '"<sha256>" entry (64 lowercase hex characters)'
        ),
    )


REFUSED = [
    pytest.param(
        manifest(PINNED).replace("[files]\n", "[files]\nnot toml here\n"),
        "Expected '=' after a key in a key/value pair (at line 8, column 5)",
        id="not-toml",
    ),
    pytest.param(
        manifest(PINNED).replace(
            "[files]\n", f'[files]\n"SKILL.md" = "{sha(SKILL)}"\n'
        ),
        "Cannot overwrite a value (at line 9, column 80)",
        id="listed-twice",
    ),
    pytest.param(
        manifest(PINNED).replace("[files]\n", "files = 1\n[omit]\n"),
        "[files] is not an object",
        id="files-not-a-table",
    ),
    pytest.param(
        b"repo = '\xff'\n",
        "not UTF-8: byte 8 cannot be decoded",
        id="not-utf-8",
    ),
]


@pytest.mark.parametrize(("text", "fault"), REFUSED)
def test_a_manifest_decoded_refuses_reds_with_its_fault(
    tree: Tree, capfd: pytest.CaptureFixture[str], text: str | bytes, fault: str
) -> None:
    """The one TOML reader's refusal, named by the manifest; nothing verified."""
    tree.plant(skill_tree({MANIFEST: text}))
    assert lint(capfd) == (
        1,
        [],
        red(f"{MANIFEST} cannot be read: {fault}", verified=0),
    )


def test_a_manifest_absent_from_the_working_tree_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked, then deleted: the manifest cannot be opened."""
    tree.plant(skill_tree())
    (tree.root / MANIFEST).unlink()
    status, out, err = lint(capfd)
    assert (status, out, err[1:]) == (1, [], red("", verified=0)[1:])
    assert err[0].startswith(f"{TASK}: {MANIFEST} cannot be read: "), err


@pytest.mark.parametrize(
    ("source", "key"), [*KEYS, pytest.param(ARCHIVE, "sha256", id="sha256")]
)
def test_a_key_that_is_not_a_string_is_missing(
    tree: Tree, capfd: pytest.CaptureFixture[str], source: dict[str, str], key: str
) -> None:
    """A number where a string belongs is no value at all."""
    text = manifest(PINNED, source, drop=key).replace("[files]", f"{key} = 1\n[files]")
    tree.plant(skill_tree({MANIFEST: text}))
    assert lint(capfd) == (
        1,
        [],
        red(f"{MANIFEST} is missing required key '{key}'", verified=2),
    )


def test_a_manifest_without_a_trailing_newline_reads_its_last_line(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The last line counts whether or not a newline ends it."""
    text = (
        f'repo = "r"\ncommit = "{COMMIT}"\nupstream_path = "p"\n'
        f'[files]\n"SKILL.md" = "{sha(SKILL)}"'
    )
    tree.plant({MANIFEST: text, "vendor/atlas/SKILL.md": SKILL})
    assert lint(capfd) == (0, [f"{TASK}: 1 files verified against 1 manifests"], [])


def test_the_nearest_manifest_covers_and_an_ancestor_one_reaches_down(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """An ancestor's manifest covers a subtree that has none of its own."""
    nested = {"a/SKILL.md": SKILL, "a/deep/ref.md": REFERENCE}
    tree.plant(
        skill_tree({
            MANIFEST: manifest({**PINNED, **nested}),
            "vendor/atlas/a/SKILL.md": SKILL,
            "vendor/atlas/a/deep/ref.md": REFERENCE,
            # A second tree with its own manifest: its files are its
            # own, and the outer manifest must not be asked about them.
            "vendor/atlas/b/PINNED.toml": manifest({"x.md": SKILL}),
            "vendor/atlas/b/x.md": SKILL,
        })
    )
    assert lint(capfd) == (0, [f"{TASK}: 5 files verified against 2 manifests"], [])


def test_a_nested_vendor_directory_is_bounded_by_its_own_root(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A manifest above vendor/ is outside it and covers nothing inside."""
    tree.plant({
        "web/PINNED.toml": manifest({"vendor/lib.js": SKILL}),
        "web/vendor/lib.js": SKILL,
    })
    assert lint(capfd) == (
        1,
        [],
        red(
            "web/vendor/lib.js has no PINNED.toml in its directory or any "
            "ancestor under web/vendor/ — vendored text must be pinned to "
            "an upstream commit or archive",
            verified=0,
            manifests=0,
        ),
    )


def test_a_vendor_directory_inside_one_is_covered_from_the_outer_root(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """The first vendor/ is the root: its manifest reaches a vendor/ below it."""
    tree.plant({
        "vendor/PINNED.toml": manifest({"lib/vendor/x.md": SKILL}),
        "vendor/lib/vendor/x.md": SKILL,
    })
    assert lint(capfd) == (0, [f"{TASK}: 1 files verified against 1 manifests"], [])


def test_vendored_takes_no_argument(capfd: pytest.CaptureFixture[str]) -> None:
    """An argument: argparse's usage error."""
    with pytest.raises(SystemExit) as raised:
        vendored.main(["vendor"])
    assert raised.value.code == support.USAGE
    _, err = capfd.readouterr()
    assert "unrecognized arguments: vendor" in err, err
