"""Table tests for lint:vendored, one row per branch, each on its message.

#1160: the belt skips vendor/ on purpose and nothing asked what was
there. `belt vendored` (belt/vendored.py) is the check; every row plants
a real git tree, because `git ls-files` is what the command reads, calls
its `main` in this process, and asserts every line it prints as well as
the status: a red scored on exit status alone can pass for the wrong
reason. Two rows run lint:vendored's own file.
"""

import hashlib
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import vendored
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:vendored"
COMMIT = "90dacfc6c25f151fc3d48fdba150c677e9dddf1d"
SKILL = b"# upstream skill\n"
REFERENCE = b"# upstream reference\n"
MANIFEST = "vendor/atlas/PINNED.toml"
HINT = (
    "  vendored text is verified, never linted: re-fetch at a full commit "
    "and update PINNED.toml in the same change"
)


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


def same[T](got: T, want: T, msg: str = "") -> None:
    """Assert two values equal, `want` typed by `got` (mypy.ini: no Any)."""
    assert got == want, msg or None


def sha(data: bytes) -> str:
    """Hash bytes the way the manifest records them.

    Returns:
        The lowercase hex sha256.

    """
    return hashlib.sha256(data).hexdigest()


def manifest(
    files: dict[str, bytes],
    commit: str = COMMIT,
    drop: str = "",
) -> str:
    """Render a PINNED.toml in the private repository's existing format.

    Returns:
        The manifest text, with an [omitted] table that must not matter.

    """
    head = {
        "repo": "https://github.com/ariga/atlas",
        "commit": commit,
        "upstream_path": "skills/atlas",
        "retrieved": "2026-11-13",
    }
    lines = ["# Pinned upstream copy - do NOT edit these files by hand."]
    lines += [f'{k} = "{v}"' for k, v in head.items() if k != drop]
    lines += ["", "[files]"]
    lines += [f'"{p}" = "{sha(b)}"' for p, b in files.items()]
    lines += ["", "[omitted]", '"references/cloud.md" = "not taken"']
    return "\n".join(lines) + "\n"


PINNED = {"SKILL.md": SKILL, "references/lint.md": REFERENCE}


def skill_tree(
    overrides: dict[str, bytes | str | None] | None = None,
) -> dict[str, bytes | str]:
    """Build a correct one-manifest tree, then apply `overrides`.

    A path mapped to None is removed.

    Returns:
        The tree's files, by path.

    """
    files: dict[str, bytes | str] = {
        "README.md": "ours\n",
        MANIFEST: manifest(PINNED),
        "vendor/atlas/SKILL.md": SKILL,
        "vendor/atlas/references/lint.md": REFERENCE,
    }
    for path, body in (overrides or {}).items():
        if body is None:
            files.pop(path)
        else:
            files[path] = body
    return files


class Tree:
    """A planted git tree the lint reads."""

    def __init__(self, root: Path, track: support.Track) -> None:
        """Hold the tree and its tracker."""
        self.root = root
        self.track = track

    def plant(self, files: dict[str, bytes | str]) -> None:
        """Write each file and track the tree."""
        for rel, body in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(body, str):
                path.write_text(body)
            else:
                path.write_bytes(body)
        self.track(self.root)


@fixture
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


def red(*messages: str, verified: int = 1, manifests: int = 1) -> list[str]:
    """Render a red run's stderr: each finding, then the summary.

    Returns:
        The lines, in order.

    """
    summary = (
        f"{TASK}: {verified} files verified against {manifests} manifests, "
        f"{len(messages)} problems above"
    )
    return [*(f"{TASK}: {m}" for m in messages), summary, HINT]


SKIPPED = [f"{TASK}: no tracked file under a vendor/ directory, skipped"]


def test_no_vendor_directory_skips_clean(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A linter that cannot skip cannot be universal."""
    tree.plant({"README.md": "ours\n"})
    same(lint(capfd), (0, SKIPPED, []))


def test_an_untracked_vendor_tree_skips_clean(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked files only: a vendor/ git does not hold is not ours to ask."""
    tree.plant({"README.md": "ours\n"})
    (tree.root / "vendor").mkdir()
    (tree.root / "vendor" / "stray.md").write_text("untracked\n")
    same(lint(capfd), (0, SKIPPED, []))


def test_a_correct_tree_passes_and_counts(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two files listed and matching; the manifest is not counted."""
    tree.plant(skill_tree())
    same(lint(capfd), (0, [f"{TASK}: 2 files verified against 1 manifests"], []))


def test_an_unlisted_file_reds(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """Every file is covered, not only `.md` — the old check's gap."""
    tree.plant(skill_tree({"vendor/atlas/extra/run.sh": b"#!/bin/sh\n"}))
    same(
        lint(capfd),
        (
            1,
            [],
            red(
                f"vendor/atlas/extra/run.sh is tracked but not listed in {MANIFEST}",
                verified=2,
            ),
        ),
    )


def test_a_listed_file_that_is_not_tracked_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Listed and not tracked: the manifest describes a tree that is not here."""
    tree.plant(skill_tree({"vendor/atlas/references/lint.md": None}))
    same(
        lint(capfd),
        (
            1,
            [],
            red(
                "vendor/atlas/references/lint.md is listed in "
                f"{MANIFEST} but not tracked under it"
            ),
        ),
    )


def test_a_tracked_file_absent_from_the_working_tree_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked, then deleted: there are no bytes to hash."""
    tree.plant(skill_tree())
    (tree.root / "vendor/atlas/SKILL.md").unlink()
    same(
        lint(capfd),
        (
            1,
            [],
            red("vendor/atlas/SKILL.md is tracked but absent from the working tree"),
        ),
    )


def test_a_drifted_file_reds(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """Edited in place: the bytes are no longer the pinned commit's."""
    tree.plant(skill_tree({"vendor/atlas/SKILL.md": b"# edited\n"}))
    same(
        lint(capfd),
        (
            1,
            [],
            red(
                f"vendor/atlas/SKILL.md does not match its sha256 in {MANIFEST} "
                "(edited in place, or re-fetched without updating the manifest)"
            ),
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
    tree.plant(skill_tree({MANIFEST: manifest(PINNED, commit=commit)}))
    same(
        lint(capfd),
        (
            1,
            [],
            red(
                f"{MANIFEST} pins commit '{commit}' — a full 40-character commit "
                "SHA is required; a branch, a tag or a short SHA moves",
                verified=2,
            ),
        ),
    )


@pytest.mark.parametrize("key", ["repo", "commit", "upstream_path"])
def test_a_missing_key_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str], key: str
) -> None:
    """repo, commit and upstream_path are each required."""
    tree.plant(skill_tree({MANIFEST: manifest(PINNED, drop=key)}))
    same(
        lint(capfd),
        (1, [], red(f"{MANIFEST} is missing required key '{key}'", verified=2)),
    )


def test_an_empty_head_reds_on_every_key_in_order(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Empty values are missing; each key is its own red, repo first."""
    text = 'repo = ""\nupstream_path = ""\n'
    tree.plant({MANIFEST: text})
    same(
        lint(capfd),
        (
            1,
            [],
            red(
                f"{MANIFEST} is missing required key 'repo'",
                f"{MANIFEST} is missing required key 'upstream_path'",
                f"{MANIFEST} is missing required key 'commit'",
                verified=0,
            ),
        ),
    )


def test_a_missing_manifest_reds(tree: Tree, capfd: pytest.CaptureFixture[str]) -> None:
    """A vendored file with nothing covering it is pinned to nothing."""
    tree.plant(skill_tree({MANIFEST: None}))
    gone = "has no PINNED.toml in its directory or any ancestor under vendor/"
    why = "vendored text must be pinned to an upstream commit"
    same(
        lint(capfd),
        (
            1,
            [],
            red(
                f"vendor/atlas/SKILL.md {gone} — {why}",
                f"vendor/atlas/references/lint.md {gone} — {why}",
                verified=0,
                manifests=0,
            ),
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
    same(
        lint(capfd),
        (
            1,
            [],
            red(
                f'{MANIFEST} lists "SKILL.md", which is not a "<path>" = '
                '"<sha256>" entry (64 lowercase hex characters)'
            ),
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
    same(
        lint(capfd),
        (1, [], red(f"{MANIFEST} cannot be read: {fault}", verified=0)),
    )


def test_a_manifest_absent_from_the_working_tree_reds(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked, then deleted: the manifest cannot be opened."""
    tree.plant(skill_tree())
    (tree.root / MANIFEST).unlink()
    status, out, err = lint(capfd)
    same((status, out, err[1:]), (1, [], red("", verified=0)[1:]))
    assert err[0].startswith(f"{TASK}: {MANIFEST} cannot be read: "), err


@pytest.mark.parametrize("key", ["repo", "commit", "upstream_path"])
def test_a_key_that_is_not_a_string_is_missing(
    tree: Tree, capfd: pytest.CaptureFixture[str], key: str
) -> None:
    """A number where a string belongs is no value at all."""
    text = manifest(PINNED, drop=key).replace("[files]", f"{key} = 1\n[files]")
    tree.plant(skill_tree({MANIFEST: text}))
    same(
        lint(capfd),
        (1, [], red(f"{MANIFEST} is missing required key '{key}'", verified=2)),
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
    same(lint(capfd), (0, [f"{TASK}: 1 files verified against 1 manifests"], []))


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
    same(lint(capfd), (0, [f"{TASK}: 5 files verified against 2 manifests"], []))


def test_a_nested_vendor_directory_is_bounded_by_its_own_root(
    tree: Tree, capfd: pytest.CaptureFixture[str]
) -> None:
    """A manifest above vendor/ is outside it and covers nothing inside."""
    tree.plant({
        "web/PINNED.toml": manifest({"vendor/lib.js": SKILL}),
        "web/vendor/lib.js": SKILL,
    })
    same(
        lint(capfd),
        (
            1,
            [],
            red(
                "web/vendor/lib.js has no PINNED.toml in its directory or any "
                "ancestor under web/vendor/ — vendored text must be pinned to "
                "an upstream commit",
                verified=0,
                manifests=0,
            ),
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
    same(lint(capfd), (0, [f"{TASK}: 1 files verified against 1 manifests"], []))


def test_help_names_the_command_and_what_it_checks(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        vendored.main(["--help"])
    out, err = capfd.readouterr()
    same((ended.value.code, err), (0, ""))
    same(
        out.splitlines()[:3],
        [
            "usage: belt vendored [-h]",
            "",
            "Every tracked file under vendor/ matches its PINNED.toml",
        ],
    )


def test_vendored_takes_no_argument(capfd: pytest.CaptureFixture[str]) -> None:
    """An argument: argparse's usage error."""
    with pytest.raises(SystemExit) as raised:
        vendored.main(["vendor"])
    same(raised.value.code, support.USAGE)
    _, err = capfd.readouterr()
    assert "unrecognized arguments: vendor" in err, err


TASK_ROWS = [
    pytest.param(
        (skill_tree(), 0, [f"{TASK}: 2 files verified against 1 manifests"], []),
        id="pass",
    ),
    pytest.param(
        (
            skill_tree({"vendor/atlas/SKILL.md": b"# edited\n"}),
            vendored.EXIT_RED,
            [],
            red(
                f"vendor/atlas/SKILL.md does not match its sha256 in {MANIFEST} "
                "(edited in place, or re-fetched without updating the manifest)"
            ),
        ),
        id="red",
    ),
]


@pytest.mark.parametrize("row", TASK_ROWS)
def test_the_task_file_runs_the_lint(
    tree: Tree,
    env: support.Env,
    task_run: support.TaskRunner,
    row: tuple[dict[str, bytes | str], int, list[str], list[str]],
) -> None:
    """lint:vendored's own file starts the belt and keeps its status."""
    files, status, out, err = row
    tree.plant(files)
    as_mise = task_run(TASK)
    done = subprocess.run(
        as_mise.argv,
        cwd=tree.root,
        env=env(ORG_PYTHON=sys.executable, ORG_FINDINGS="") | as_mise.env,
        capture_output=True,
        text=True,
    )
    same(done.returncode, status, done.stderr)
    same((done.stdout.splitlines(), done.stderr.splitlines()), (out, err))
