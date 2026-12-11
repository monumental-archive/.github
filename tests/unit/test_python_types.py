"""lint:python-types' command and its two readers, in this process (#1604, #2706).

The command: no Python tracked is the task's skip, before mypy is
asked; a mypy missing or not the belt's pin, and two files that would
be one module, are refusals raised for the launcher to write; its help
and the pin's reading. The seams a file holds (#1697) and the import
roots, each by its reader. The rows that plant a belt and run a stub or
the real mypy are tests/repo/test_python_types.py's.
"""

import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, python_roots, python_types, python_types_seams
from belt.tree import MISE
from tests import support

if TYPE_CHECKING:
    from pathlib import Path

# The task that runs the command, whose name its findings carry (#1934).
TASK = "lint:python-types"
# What the seam guard says of every type-ignore comment, coded or bare.
IGNORED = "`# type: ignore` hides a finding; type the code instead"


def test_no_python_tracked_is_the_task_s_skip(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A tree with no .py or .pyi, a vendored one aside: skipped, mypy never asked."""
    (tmp_path / "README.md").write_text("x\n")
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor" / "lib.py").write_text("X = 1\n")
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MISE_TASK_NAME", TASK)
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "bin"))
    assert python_types.main([]) == 0
    assert capfd.readouterr() == (f"{TASK}: no Python tracked, skipped\n", "")


def test_no_mypy_raises_the_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No mypy on PATH: the refusal, with the remedy, for the launcher."""
    monkeypatch.setenv("MISE_TASK_NAME", TASK)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(findings.RefusedError) as refused:
        python_types.pinned_mypy(MISE)
    got = refused.value
    assert (str(got), got.detail, got.subject, got.status, got.task) == (
        (
            "Python tracked but mypy is missing — the belt pins pipx:mypy;"
            " run: mise install"
        ),
        (),
        "",
        1,
        TASK,
    )


def test_two_files_that_are_one_module_raise_two_refusals() -> None:
    """The clash and its remedy, one group of two, in the order written."""
    with pytest.RaisesGroup(findings.RefusedError, findings.RefusedError) as raised:
        python_types.import_roots(["a/helper.py", "b/helper.py"], MISE)
    said = [
        (str(each), each.detail, each.status)
        for each in raised.value.exceptions
        if isinstance(each, findings.RefusedError)
    ]
    assert said == [
        (
            (
                "these tracked files would be one module,"
                " so an import of that name reaches only one of them:"
            ),
            ("helper: a/helper, b/helper",),
            1,
        ),
        ("rename one of each pair above so every module name is one file's", (), 1),
    ]


def seams(text: str, tmp_path: Path) -> list[tuple[int, str]]:
    """Name the seams in one planted `a.py`, in process (#1697).

    Returns:
        Its (line, reason) pairs.

    """
    (tmp_path / "a.py").write_text(text)
    return python_types_seams.findings(tmp_path / "a.py")


# The seams and the roots, called in the test process (#1697).
@pytest.mark.parametrize(
    ("text", "found"),
    [
        pytest.param("# type: ignore\nX: int = 1\n", [(1, IGNORED)], id="bare"),
        pytest.param("f(1)  # type: ignore[arg-type]\n", [(1, IGNORED)], id="coded"),
        pytest.param(
            "# mypy: ignore-errors\nX: int = 1\n",
            [(1, "an inline `# mypy:` comment sets options for its file")],
            id="inline config",
        ),
        pytest.param(
            "import typing\n\n\n@typing.no_type_check\ndef f(x):\n    return x\n",
            [(4, "`no_type_check` skips type checking")],
            id="no_type_check",
        ),
        pytest.param(
            "from typing import no_type_check\n\n\n@no_type_check\ndef f(x):\n"
            "    return x\n",
            [
                (1, "`no_type_check` skips type checking"),
                (4, "`no_type_check` skips type checking"),
            ],
            id="no_type_check imported and bare",
        ),
        pytest.param(
            'S = "# type: ignore  # mypy: ignore-errors  no_type_check"\n',
            [],
            id="in a string",
        ),
        pytest.param("X = (\n", [(0, "cannot be read: TokenError")], id="unreadable"),
    ],
)
def test_each_seam_is_named(
    text: str, found: list[tuple[int, str]], tmp_path: Path
) -> None:
    """Each seam's line and reason; a marker in a string is none."""
    assert found == seams(text, tmp_path)


def test_the_roots_are_derived() -> None:
    """Each file's root, then the belt's, joined for MYPYPATH."""
    assert (["a", str(MISE)], []) == python_roots.roots(
        ["top.py", "a/helper.py"], str(MISE)
    )


def test_two_files_that_are_one_module_are_a_clash() -> None:
    """Two roots each holding helper.py: a clash, by module name."""
    _found, clashes = python_roots.roots(["a/helper.py", "b/helper.py"], str(MISE))
    assert clashes == ["helper: a/helper, b/helper"]


def test_the_help_says_what_the_command_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help, from the argv it is handed: the usage, then the one line."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        python_types.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt python-types [-h]",
        "",
        "Type-check the tracked Python with mypy at its strictest",
    ]


@pytest.mark.parametrize(
    ("config", "where"),
    [
        pytest.param("", "[tools] is not an object", id="no tools"),
        pytest.param(
            "[tools]\n", '[tools] "pipx:mypy" is not a string', id="no mypy pin"
        ),
    ],
)
def test_a_belt_config_with_no_mypy_pin_is_refused_by_where(
    tmp_path: Path, config: str, where: str
) -> None:
    """The pin is read from the belt's config.toml, by its place."""
    (tmp_path / "config.toml").write_text(config)
    with pytest.raises(decoded.UndecodableError) as refused:
        python_types.pinned(tmp_path)
    assert str(refused.value) == where
