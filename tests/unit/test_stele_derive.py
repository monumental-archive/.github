"""What the org hands `stele derive`, belt/stele_derive.py (#3218).

The two argument lists, spelled out, and the pathspec read by the belt's
real stele: a record that lost a line is a major there, whatever the
commit that lost it was typed. A row that asks for the
version's arguments stands in a tree of its own: they follow the working
tree, and the canon's holds burns of its own (#3402). That each command
hands the lists on is tests/unit/release/test_derive_arguments.py's.
"""

import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import stele_derive
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

URL = "https://github.com/monumental-archive/under-test"


def test_version_args_carry_the_record_pathspec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every compatibility record votes, by the one pathspec."""
    monkeypatch.chdir(tmp_path)
    assert stele_derive.version_args() == [
        "--compat-record",
        ":(glob)**/*.snapshot.*",
    ]


def test_version_args_carry_the_burned_tags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1948: the tree's record, whole and as written, after the records."""
    (tmp_path / ".burned-tags").write_text("v1.2.0\nv1.10.0\n")
    monkeypatch.chdir(tmp_path)
    assert stele_derive.version_args() == [
        "--compat-record",
        ":(glob)**/*.snapshot.*",
        "--unpublished",
        "v1.2.0,v1.10.0",
    ]


def test_an_empty_record_of_burned_tags_adds_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No line, no argument."""
    (tmp_path / ".burned-tags").write_text("")
    monkeypatch.chdir(tmp_path)
    assert stele_derive.version_args() == ["--compat-record", ":(glob)**/*.snapshot.*"]


def test_notes_args_carry_the_convention() -> None:
    """The groups, the order, the breaking heading and the links' prefixes."""
    assert stele_derive.notes_args("monumental-archive/under-test") == [
        "--groups",
        (
            "feat=Added,fix=Fixed,perf=Performance,refactor=Changed"
            ",docs=Documentation,build=Build,fix(deps)=Dependencies"
            ",fix(canon)=Dependencies,revert=Reverted"
        ),
        "--group-order",
        (
            "Breaking,Added,Changed,Fixed,Performance,Documentation"
            ",Build,Dependencies,Reverted"
        ),
        "--breaking-group",
        "Breaking",
        "--compare-url",
        f"{URL}/compare/",
        "--release-url",
        f"{URL}/releases/tag/",
        "--pull-url",
        f"{URL}/pull/",
    ]


@pytest.mark.parametrize(
    ("name", "bump"),
    [
        pytest.param("core.snapshot.jsonl", "major", id="a record at the root"),
        pytest.param("a/b/schema.snapshot.sql", "major", id="a record below it"),
        pytest.param("core.jsonl", "patch", id="no record"),
    ],
)
def test_stele_reads_a_record_s_lost_line_as_a_major(
    name: str,
    bump: str,
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A `fix` rewrites a line the last release recorded.

    The arguments are read in the tree the stele that takes them runs in.
    """
    tree = tmp_path / "tree"
    (tree / name).parent.mkdir(parents=True)
    monkeypatch.chdir(tree)

    def ran(*argv: str) -> str:
        return subprocess.run(
            argv,
            env=env(tmp_path),
            stdout=subprocess.PIPE,
            text=True,
            check=True,
        ).stdout

    ran("git", "init", "-q")
    (tree / name).write_text("a\nb\n")
    ran("git", "add", name)
    ran("git", "commit", "-q", "-m", "feat: initial")
    ran("git", "tag", "-a", "v1.0.0", "-m", "v1.0.0")
    (tree / name).write_text("a\nc\n")
    ran("git", "commit", "-q", "-a", "-m", "fix: a line")
    stele = support.tool("stele")
    said = ran(
        stele, "derive", "version", "--git-dir", ".", *stele_derive.version_args()
    )
    assert f"bump={bump}" in said.splitlines()
