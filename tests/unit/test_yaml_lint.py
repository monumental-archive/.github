"""lint:yaml's own check, the files it leaves alone, and fix:yaml.

The rows call belt/yaml_lint.py's and belt/yaml_fix.py's `main` in this
process, in a tree they track:

- lint:yaml, with the belt's real yamllint, names only the YAML a human
  wrote: not what `mise lock` writes (the recorded `aube-lock.yaml` of a
  small npm tool, #3280) nor a `pnpm-lock.yaml` (#718), at the root and
  in a subdirectory;
- a file that yamllint takes and that does not open with its document
  start is a finding (#3464), and yamllint's own finding is said beside
  it;
- in a tree that does not track the file that pins yamllint, lint:yaml is
  refused, naming it;
- fix:yaml moves the header below the document start, to the byte, and
  leaves every other file, at 0 (#2496); its skip and its usage error.

lint:yaml's branches beside these are tests/unit/test_tool_commands.py's.
This file runs under the belt's tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING, Protocol

import pytest

from belt import launcher, yaml_fix, yaml_lint
from tests.support import mise_npm, trees
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The environment file yamllint is pinned in, which every row's tree has.
PYPI = "mise.pypi.toml"
HEADER = "# What this file is.\n#\n# And why.\n"
BODY = "# The one key.\na: 1 # one\n\nb: |\n  ---\n  # not a comment\n...\n"
COMMENT_FIRST = f"{HEADER}---\n{BODY}"
START_FIRST = f"---\n{HEADER}{BODY}"


class Ran(Protocol):
    """A task's command, run in a tree that tracks some files."""

    def __call__(self, task: str, files: dict[str, str]) -> int:
        """Run the command; its status."""
        ...


@pytest.fixture
def ran(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    track: support.Track,
    as_task: Callable[[str], None],
) -> Ran:
    """Give a row its task's command, run in the tree at `tmp_path`.

    Returns:
        The runner: the task and the files to plant, in; the command's
        status as the launcher ends it, out.

    """
    (tmp_path / PYPI).touch()

    def run(task: str, files: dict[str, str]) -> int:
        as_task(task)
        for rel, text in files.items():
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / rel).write_text(text)
        track(tmp_path)
        monkeypatch.chdir(tmp_path)
        command = {"lint:yaml": yaml_lint, "fix:yaml": yaml_fix}[task]
        return launcher.ended(lambda: command.main([]))

    return run


def test_a_tree_without_the_pypi_file_is_refused_naming_it(
    tmp_path: Path, ran: Ran, capfd: pytest.CaptureFixture[str]
) -> None:
    """Whatever PATH holds, and yamllint never started (#3589)."""
    (tmp_path / PYPI).unlink()
    status = ran("lint:yaml", {"a.yml": START_FIRST})
    assert (status, capfd.readouterr()) == (
        1,
        (
            "",
            (
                "lint:yaml: yamllint is of the pypi environment, which this tree"
                " lacks\n"
                f"  {support.lacks('pypi')}\n"
            ),
        ),
    )


def test_only_the_yaml_a_human_wrote_is_named(
    tmp_path: Path, ran: Ran, capfd: pytest.CaptureFixture[str]
) -> None:
    """The hand-written files' flow mappings are red; no lockfile is read."""
    support.tool("yamllint")
    mise_npm.plant(tmp_path)
    mise_npm.plant(tmp_path / "sub")
    flow = "---\na: {b: 1}\n...\n"
    status = ran(
        "lint:yaml",
        {
            "bad.yaml": flow,
            "my-pnpm-lock.yaml": flow,
            "pnpm-lock.yaml": "a: {b: 1}\n",
            "sub/pnpm-lock.yaml": "a: {b: 1}\n",
        },
    )
    out, err = capfd.readouterr()
    assert (status, err) == (1, ""), out
    named = [line for line in out.splitlines() if line and not line.startswith(" ")]
    assert named == ["bad.yaml", "my-pnpm-lock.yaml"], out
    assert out.count("(braces)") == 2, out


def test_a_file_whose_first_line_is_a_comment_is_a_finding(
    ran: Ran, capfd: pytest.CaptureFixture[str]
) -> None:
    """The file yamllint takes is red by name, and the one beside it is not."""
    support.tool("yamllint")
    status = ran("lint:yaml", {"a.yml": COMMENT_FIRST, "b.yml": START_FIRST})
    assert (status, capfd.readouterr()) == (
        1,
        ("", "lint:yaml: a.yml: the first line is not `---` — run fix:yaml\n"),
    )


def test_both_checks_are_said(ran: Ran, capfd: pytest.CaptureFixture[str]) -> None:
    """Yamllint's red does not hide a file's opening, nor the other way."""
    support.tool("yamllint")
    status = ran("lint:yaml", {"a.yml": "# Why.\n---\na: {b: 1}\n...\n"})
    out, err = capfd.readouterr()
    assert (status, err) == (
        1,
        "lint:yaml: a.yml: the first line is not `---` — run fix:yaml\n",
    )
    assert "(braces)" in out, out


def test_fix_moves_the_comment_block_below_the_document_start_and_changes_nothing_else(
    tmp_path: Path, ran: Ran, capfd: pytest.CaptureFixture[str]
) -> None:
    """The header's lines move whole; a `---` further down stays where it is."""
    files = {"a.yml": COMMENT_FIRST, "x/b.yaml": f"\n  # Why.\n\n---\n{BODY}"}
    said = "".join(
        f"fix:yaml: moved the header below `---` in {name}\n" for name in files
    )
    assert (ran("fix:yaml", files), capfd.readouterr()) == (0, (said, ""))
    assert (tmp_path / "a.yml").read_bytes() == START_FIRST.encode()
    moved = f"---\n\n  # Why.\n\n{BODY}"
    assert (tmp_path / "x/b.yaml").read_bytes() == moved.encode()


@pytest.mark.parametrize(
    ("name", "text"),
    [
        pytest.param("a.yml", START_FIRST, id="document start first"),
        pytest.param("a.yml", f"{HEADER}a: 1\n---\nb: 1\n", id="no document start"),
        pytest.param("a.yml", f"{HEADER}%YAML 1.2\n---\na: 1\n", id="a directive"),
        pytest.param("a.yml", f"{HEADER}--- # why\na: 1\n", id="more on the line"),
        pytest.param("vendor/a.yml", COMMENT_FIRST, id="vendored"),
        pytest.param("pnpm-lock.yaml", COMMENT_FIRST, id="pnpm's lockfile"),
        pytest.param("a.txt", COMMENT_FIRST, id="another kind"),
    ],
)
def test_fix_leaves_any_other_file(
    name: str, text: str, tmp_path: Path, ran: Ran, capfd: pytest.CaptureFixture[str]
) -> None:
    """Its bytes are kept and nothing is said, at 0 (#2496)."""
    assert ran("fix:yaml", {"other.yml": START_FIRST, name: text}) == 0
    assert capfd.readouterr() == ("", "")
    assert (tmp_path / name).read_bytes() == text.encode()


def test_fix_with_no_yaml_is_its_skip(
    ran: Ran, capfd: pytest.CaptureFixture[str]
) -> None:
    """The skip its lint gives, under its own name."""
    assert (ran("fix:yaml", {"a.txt": "x\n"}), capfd.readouterr()) == (
        0,
        ("fix:yaml: no hand-written YAML tracked, skipped\n", ""),
    )


def test_fix_takes_no_argument(capfd: pytest.CaptureFixture[str]) -> None:
    """Argparse's 2, naming the command."""
    with pytest.raises(SystemExit) as ended:
        yaml_fix.main(["x"])
    assert ended.value.code == 2
    assert capfd.readouterr().err == (
        "usage: belt yaml-fix [-h]\nbelt yaml-fix: error: unrecognized arguments: x\n"
    )


@pytest.mark.parametrize("command", [yaml_fix, yaml_lint])
def test_what_is_no_file_in_the_tree_is_passed_over(
    command: launcher.Command, capfd: pytest.CaptureFixture[str]
) -> None:
    """A YAML file deleted and not staged, and a submodule (#3704)."""
    with trees.standing(
        {"a.yml": None, "b.yml": START_FIRST, PYPI: ""}, submodules=["sub.yml"]
    ):
        assert launcher.ended(lambda: command.main([])) == 0
    assert capfd.readouterr() == ("", "")


def test_only_a_deleted_file_is_the_fixer_s_skip(
    as_task: Callable[[str], None], capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing is there to fix, and nothing is wrong (#3704)."""
    as_task("fix:yaml")
    with trees.standing({"a.yml": None}):
        assert yaml_fix.main([]) == 0
    assert capfd.readouterr() == (
        "fix:yaml: no hand-written YAML tracked, skipped\n",
        "",
    )
