"""`belt mutants`, the body of audit:mutants (#1336, #2191).

Every row calls the command in process against legs that only say
they ran: a planted belt's `mise/mutants-<language>.sh` for a shell
leg, and each in-process leg's `main` replaced (`mutants_go`,
`mutants_python`, `mutants_typescript`). MUTANTS_LEG selects one leg;
unset, every leg runs; a red leg is named, by language, after every
leg ran.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest

from belt import mutants, mutants_go, mutants_python, mutants_typescript
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "audit:mutants"

# The legs the belt still runs as shell, each by its delivered file.
SHELL = ("rust",)
# The legs the package runs in process, each by its module's `main`.
IN_PROCESS = {
    "go": mutants_go,
    "python": mutants_python,
    "typescript": mutants_typescript,
}

# A shell leg's stand-in: says it ran, red when the row plants one.
STUB_SHELL_LEG = """\
echo "ran {lang}"
[[ " ${{PLANT_RED:-}} " != *" {lang} "* ]]
"""


def stub(lang: str) -> Callable[[list[str]], int]:
    """Make an in-process leg's stand-in.

    Returns:
        A `main` that says it ran, red when PLANT_RED names `lang`.

    """

    def main(argv: list[str]) -> int:
        assert argv == []
        print(f"ran {lang}", flush=True)
        return 1 if lang in os.environ.get("PLANT_RED", "").split() else 0

    return main


@fixture
def planted(
    tmp_path: Path, belt: support.Belt, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Plant a belt of stub legs and state it as the task's environment.

    Returns:
        The planted belt directory (ORG_BELT_DIR).

    """
    stubs = {f"mutants-{lang}.sh": STUB_SHELL_LEG.format(lang=lang) for lang in SHELL}
    mise = belt(tmp_path / "canon", stubs=stubs)
    for lang, module in IN_PROCESS.items():
        monkeypatch.setattr(module, "main", stub(lang))
    monkeypatch.setenv("ORG_BELT_DIR", str(mise))
    monkeypatch.setenv("MISE_TASK_NAME", TASK)
    monkeypatch.delenv("MUTANTS_LEG", raising=False)
    monkeypatch.delenv("PLANT_RED", raising=False)
    monkeypatch.delenv("ORG_FINDINGS", raising=False)
    monkeypatch.delenv("RUNNER_TEMP", raising=False)
    return mise


def test_every_leg_is_shell_or_in_process() -> None:
    """The table is the stubs': Rust shell, the rest in process."""
    assert sorted(mutants.LEGS) == sorted((*SHELL, *IN_PROCESS))
    for lang in SHELL:
        assert (support.MISE / f"mutants-{lang}.sh").is_file()


@pytest.mark.usefixtures("planted")
def test_unset_runs_every_leg(capfd: pytest.CaptureFixture[str]) -> None:
    """Locally, `mise run audit:mutants` runs every adopted leg."""
    assert mutants.main([]) == 0
    said = capfd.readouterr()
    assert said.out.splitlines() == [f"ran {lang}" for lang in mutants.LEGS]
    assert not said.err


@pytest.mark.usefixtures("planted")
@pytest.mark.parametrize("lang", mutants.LEGS)
def test_named_leg_runs_alone(
    lang: str, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A language's job runs only its own leg, shell or command."""
    monkeypatch.setenv("MUTANTS_LEG", lang)
    assert mutants.main([]) == 0
    assert capfd.readouterr().out.splitlines() == [f"ran {lang}"]


@pytest.mark.usefixtures("planted")
@pytest.mark.parametrize("lang", mutants.LEGS)
def test_red_leg_is_named(
    lang: str, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A red leg reds the task, by language, shell or command."""
    monkeypatch.setenv("MUTANTS_LEG", lang)
    monkeypatch.setenv("PLANT_RED", lang)
    assert mutants.main([]) == 1
    assert capfd.readouterr().err.splitlines() == [f"{TASK}: red leg(s): {lang}"]


@pytest.mark.usefixtures("planted")
def test_a_red_leg_hides_no_other(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every leg runs after a red one, and every red one is named."""
    monkeypatch.setenv("PLANT_RED", "go rust")
    assert mutants.main([]) == 1
    said = capfd.readouterr()
    assert said.out.splitlines() == [f"ran {lang}" for lang in mutants.LEGS]
    assert said.err.splitlines() == [f"{TASK}: red leg(s): go rust"]


@pytest.mark.usefixtures("planted")
def test_unknown_leg_is_red_by_name(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A typo never runs nothing and passes."""
    monkeypatch.setenv("MUTANTS_LEG", "cobol")
    assert mutants.main([]) == 1
    said = capfd.readouterr()
    assert not said.out
    assert said.err.splitlines() == [
        (
            f"{TASK}: MUTANTS_LEG='cobol' names no leg"
            " (mise/mutants-<language>.sh or belt mutants-<language>)"
        ),
    ]


@pytest.mark.usefixtures("planted")
def test_an_unstated_belt_is_red_by_name(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No belt stated runs no leg, and says the variable is unset."""
    monkeypatch.delenv("ORG_BELT_DIR")
    assert mutants.main([]) == 1
    said = capfd.readouterr()
    assert not said.out
    assert said.err.splitlines() == [f"{TASK}: ORG_BELT_DIR: unset — no belt"]


def test_an_argument_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    """The command takes none: MUTANTS_LEG is the one selector."""
    with pytest.raises(SystemExit) as stopped:
        mutants.main(["go"])
    assert stopped.value.code == support.USAGE
    assert "unrecognized arguments: go" in capsys.readouterr().err
