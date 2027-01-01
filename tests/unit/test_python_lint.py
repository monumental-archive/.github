"""lint:python runs both of its checks and is red once (#2500).

The command holds two checks, `ruff check` and `ruff format --check`,
and neither needs the other's result. A red from the first once ended
the task before the second ran, so a file with a lint finding and a
formatting difference showed its second finding only after the first
was mended.

The rows call belt/python_lint.py's `main` in this process with the
belt's real ruff at the delivered config, in a tree tracking the files
they name. The first holds both findings, and asserts both of the task's
messages. Others are a ruff config with no Python beside it, naming a
selector ruff has renamed or a rule by its code (#2851): ruff's rules for
its own config see only a file they are handed.

Where the command applies is `inputs`' to say (#3638), and has a row for
each tree that decides it: Python, a `ruff.toml` or a `[tool.ruff]` table
applies, and a `pyproject.toml` that is another tool's alone does not. A
skip and a run are each shown through `main` too, ruff recorded and not
started. The table of every other branch is
tests/unit/test_tool_commands.py's; this file runs under the belt's
tools (`mise run test`, or `mise x --`).
"""

from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, python_lint
from belt.skipped import Skip

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# An unused import for `ruff check`, and `x=1` for the formatter.
PLANTED = '"""A planted module."""\n\nimport os\n\nx=1\n'
CHECK = (
    "lint:python: findings above — run fix:python for ruff's safe fixes;"
    " the rest by hand\n"
)
FORMAT = "lint:python: formatting differs from the org's — run fix:python\n"
UNJUDGED = (
    "lint:python: ruff {} exited 2: it could not judge every file, and says why above\n"
)
CLEAN = '"""A clean module."""\n'
# A project file uv reads, with nothing of ruff's in it.
PROJECT = '[project]\nname = "validator"\nversion = "0.0.0"\n'
RUFF = PROJECT + "\n[tool.ruff]\nline-length = 88\n"
NOT_TOML = "a = [\n"
NOT_READ = "lint:python: pyproject.toml: Invalid value (at end of document)\n"
SKIP = Skip("no Python or ruff config tracked")


@pytest.fixture
def planted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, track: support.Track
) -> Callable[[dict[str, str]], None]:
    """Give a row its tree: these files tracked, and the row inside it.

    Returns:
        The planter: each file's text, by its name.

    """

    def plant(files: dict[str, str]) -> None:
        for name, text in files.items():
            (tmp_path / name).parent.mkdir(exist_ok=True)
            (tmp_path / name).write_text(text)
        track(tmp_path)
        monkeypatch.chdir(tmp_path)

    return plant


@pytest.fixture
def linted(
    planted: Callable[[dict[str, str]], None], as_task: Callable[[str], None]
) -> Callable[[dict[str, str]], int]:
    """Give a row the command, run in a tree tracking its files.

    Returns:
        The runner: each file's text by its name in; the command's status
        as the launcher ends it, out.

    """

    def run(files: dict[str, str]) -> int:
        as_task("lint:python")
        planted(files)
        return launcher.ended(lambda: python_lint.main([]))

    return run


def test_a_check_finding_does_not_hide_a_format_finding(
    linted: Callable[[dict[str, str]], int], capfd: pytest.CaptureFixture[str]
) -> None:
    """A file red under both checks gets both messages and exit 1."""
    status = linted({"planted.py": PLANTED})
    out, err = capfd.readouterr()
    assert status == 1
    assert "unused-import" in out
    assert "1 file would be reformatted" in out
    assert err == CHECK + FORMAT


@pytest.mark.parametrize(
    ("selector", "finding"),
    [
        ("TCH", "renamed-rule: [*] Rule selector `TCH` redirects to `TC`"),
        ("F401", "rule-codes-in-selectors: [*] Rule code used instead of name"),
    ],
)
def test_a_ruff_config_is_linted_with_no_python_tracked(
    selector: str,
    finding: str,
    linted: Callable[[dict[str, str]], int],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A renamed or coded selector is red by ruff's own rule (#2851)."""
    status = linted({"ruff.toml": f'[lint]\nselect = ["{selector}"]\n'})
    out, err = capfd.readouterr()
    assert status == 1
    assert finding in out
    assert err == CHECK


@pytest.mark.parametrize(
    ("statuses", "err"),
    [
        pytest.param((2, 0), [UNJUDGED.format("check")], id="check"),
        pytest.param((0, 2), [UNJUDGED.format("format")], id="format"),
        pytest.param((2, 1), [UNJUDGED.format("check"), FORMAT], id="beside a finding"),
    ],
)
def test_a_ruff_that_did_not_judge_is_refused_by_its_status(
    statuses: tuple[int, int],
    err: list[str],
    linted: Callable[[dict[str, str]], int],
    record: support.Record,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Ruff's 2 is no finding, and the other check still runs (#3999)."""
    calls = record(*statuses)
    status = linted({"a.py": CLEAN})
    assert (status, len(calls), capfd.readouterr()) == (2, 2, ("", "".join(err)))


def test_each_red_check_raises_its_refusal(
    planted: Callable[[dict[str, str]], None],
) -> None:
    """A group of the two refusals, `ruff check`'s first."""
    planted({"planted.py": PLANTED})
    with pytest.RaisesGroup(
        pytest.RaisesExc(findings.RefusedError, match=r"^findings above — "),
        pytest.RaisesExc(findings.RefusedError, match=r"^formatting differs "),
        match=r"^lint:python is red$",
    ):
        python_lint.main([])


@pytest.mark.parametrize(
    ("files", "want"),
    [
        pytest.param({"pyproject.toml": PROJECT}, SKIP, id="another tool's"),
        pytest.param({"pyproject.toml": "tool = 5\n"}, SKIP, id="tool no table"),
        pytest.param({"pyproject.toml": "tool.ruff = 5\n"}, SKIP, id="ruff no table"),
        pytest.param({"pyproject.toml": RUFF}, ["pyproject.toml"], id="ruff table"),
        pytest.param(
            {"pyproject.toml": "[tool.ruff]\n"}, ["pyproject.toml"], id="empty table"
        ),
        pytest.param(
            {"a/pyproject.toml": PROJECT, "b/pyproject.toml": RUFF},
            ["a/pyproject.toml", "b/pyproject.toml"],
            id="one of two",
        ),
        pytest.param(
            {"pyproject.toml": PROJECT, "z.py": CLEAN},
            ["z.py", "pyproject.toml"],
            id="python",
        ),
        pytest.param(
            {"pyproject.toml": PROJECT, "z.pyi": CLEAN},
            ["z.pyi", "pyproject.toml"],
            id="stub",
        ),
        pytest.param(
            {"a/ruff.toml": "", "pyproject.toml": PROJECT},
            ["a/ruff.toml", "pyproject.toml"],
            id="ruff.toml",
        ),
        pytest.param(
            {".ruff.toml": "", "pyproject.toml": PROJECT},
            [".ruff.toml", "pyproject.toml"],
            id=".ruff.toml",
        ),
        pytest.param(
            {"pyproject.toml": NOT_TOML, "z.py": CLEAN},
            ["z.py", "pyproject.toml"],
            id="python, the project file ruff's to refuse",
        ),
        pytest.param(
            {"pyproject.toml": NOT_TOML, "ruff.toml": ""},
            ["pyproject.toml", "ruff.toml"],
            id="ruff.toml, the project file ruff's to refuse",
        ),
    ],
)
def test_ruff_applies_where_there_is_python_or_its_config(
    files: dict[str, str],
    want: list[str] | Skip,
    planted: Callable[[dict[str, str]], None],
) -> None:
    """Every file of both kinds, or the skip (#3638)."""
    planted(files)
    assert python_lint.inputs() == want


def test_another_tool_s_project_file_starts_no_ruff(
    linted: Callable[[dict[str, str]], int],
    record: support.Record,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A `pyproject.toml` alone with no `[tool.ruff]` is the skip (#3638)."""
    calls = record()
    assert (linted({"pyproject.toml": PROJECT}), calls) == (0, [])
    assert capfd.readouterr() == (
        "lint:python: no Python or ruff config tracked, skipped\n",
        "",
    )


@pytest.mark.parametrize(
    ("files", "handed"),
    [
        pytest.param({"pyproject.toml": RUFF}, ["pyproject.toml"], id="ruff table"),
        pytest.param(
            {"pyproject.toml": PROJECT, "z.py": CLEAN},
            ["z.py", "pyproject.toml"],
            id="python",
        ),
    ],
)
def test_both_starts_are_handed_every_file(
    files: dict[str, str],
    handed: list[str],
    linted: Callable[[dict[str, str]], int],
    record: support.Record,
) -> None:
    """The Python and every configuration file, where ruff applies (#3638)."""
    calls = record(0, 0)
    assert linted(files) == 0
    assert [given for _command, given in calls] == [handed, handed]


def test_a_project_file_beside_python_is_still_ruff_s_to_check(
    linted: Callable[[dict[str, str]], int], capfd: pytest.CaptureFixture[str]
) -> None:
    """`invalid-pyproject-toml` is red where the repository has Python."""
    status = linted({"pyproject.toml": "[project]\nname = 5\n", "z.py": CLEAN})
    out, err = capfd.readouterr()
    assert status == 1
    assert "invalid-pyproject-toml: Failed to parse pyproject.toml" in out
    assert err == CHECK


def test_a_lone_project_file_that_is_not_toml_is_refused(
    linted: Callable[[dict[str, str]], int], capfd: pytest.CaptureFixture[str]
) -> None:
    """Whether it configures ruff cannot be read: red by its name, no skip."""
    status = linted({"pyproject.toml": NOT_TOML})
    assert (status, capfd.readouterr()) == (1, ("", NOT_READ))
