"""lint:tsconfig-dials on the canon's own scaffold stub (#699, #2191).

The scaffold a new repository copies must pass the org's own floor:
one row judges it, and the command's rows plant it as the config at
the level (and, with one option tsc does not know, as the config tsc
refuses). The command's other decisions are
tests/unit/test_tsconfig_dials.py's.
"""

from typing import TYPE_CHECKING

import pytest

from belt import decoded
from tests.repo import support as repo_support
from tests.support import shared as support
from tests.support.tsconfig_dials import TASK, command, judged, passed

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.fixture(scope="module")
def scaffold() -> str:
    """Read the scaffold's tsconfig.json, the config every repository copies.

    Returns:
        Its text.

    """
    return (repo_support.CANON / "scaffold" / "tsconfig.json").read_text()


@pytest.fixture
def planted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
    track: support.Track,
) -> Callable[[dict[str, str]], None]:
    """Stand each row in a tracked tree of its files, as the task does.

    Returns:
        A function that plants and tracks `files`, then steps in.

    """

    def plant(files: dict[str, str]) -> None:
        as_task(TASK)
        for name, text in files.items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(text)
        track(tmp_path)
        monkeypatch.chdir(tmp_path)

    return plant


def test_the_scaffold_stub_passes_its_own_check(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A scaffold that fails the org's gate is worse than none."""
    stub = decoded.load_json(
        (repo_support.CANON / "scaffold" / "tsconfig.json").read_bytes()
    )
    status = judged(stub)
    err = capfd.readouterr().err
    assert status == 0, err


def test_tsc_missing_is_a_finding(
    capfd: pytest.CaptureFixture[str],
    planted: Callable[[dict[str, str]], None],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    scaffold: str,
) -> None:
    """Named, before any config is read."""
    planted({"tsconfig.json": scaffold})
    monkeypatch.setenv("PATH", support.git_only(tmp_path / "nothing"))
    status = command()
    out, err = capfd.readouterr()
    lacks = support.lacks(TASK, "typescript")
    said = f"{TASK}: tsc missing from the belt\n  {lacks}\n"
    assert (status, out, err) == (1, "", said)


def test_every_project_at_the_level_passes(
    capfd: pytest.CaptureFixture[str],
    planted: Callable[[dict[str, str]], None],
    scaffold: str,
) -> None:
    """One line per project, nothing on stderr."""
    planted({"tsconfig.json": scaffold, "apps/a/tsconfig.json": scaffold})
    status = command()
    out, err = capfd.readouterr()
    nested = passed().replace("tsconfig.json", "apps/a/tsconfig.json")
    assert (status, err) == (0, "")
    assert sorted(out.splitlines(keepends=True)) == sorted([passed(), nested])


def test_a_refused_project_does_not_stop_the_others(
    capfd: pytest.CaptureFixture[str],
    planted: Callable[[dict[str, str]], None],
    scaffold: str,
) -> None:
    """The refusal, the other's pass, then the count: red."""
    # A config tsc refuses: the scaffold's, with one option tsc does not know.
    unknown = scaffold.replace(
        '"compilerOptions": {', '"compilerOptions": {\n    "nonsense": true,', 1
    )
    planted({"tsconfig.json": scaffold, "apps/a/tsconfig.json": unknown})
    status = command()
    out, err = capfd.readouterr()
    lines = err.splitlines()
    assert status == 1
    assert out == passed()
    assert lines[0] == f"{TASK}: apps/a/tsconfig.json does not resolve"
    assert "error TS5023: Unknown compiler option 'nonsense'" in lines[1]
    said = f"{TASK}: 2 config(s) checked, at least one below the org's level"
    assert lines[-1] == said
