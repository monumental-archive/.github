"""`belt mutants`, the body of audit:mutants (#1336, #2191).

Every row calls the command in process against legs that only say
they ran: each leg's `main` replaced in its own module. MUTANTS_LEG
selects one leg; unset, every leg runs; a red leg is named, by
language, after every leg ran. A leg that refuses has its refusals
written, counts red, and hides no later leg (#2706); a git that cannot
answer is no refusal, and ends the walk.
"""

from __future__ import annotations

import os
import subprocess
from typing import TYPE_CHECKING

import pytest

from belt import (
    findings,
    launcher,
    mutants,
    mutants_go,
    mutants_python,
    mutants_rust,
    mutants_typescript,
    pytest_env,
    tracked,
)
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "audit:mutants"

# The legs, each by its module's `main`.
MODULES = {
    "go": mutants_go,
    "python": mutants_python,
    "rust": mutants_rust,
    "typescript": mutants_typescript,
}


def stub(lang: str) -> Callable[[list[str]], int]:
    """Make a leg's stand-in.

    Returns:
        A `main` that says it ran, red when PLANT_RED names `lang`.

    """

    def main(argv: list[str]) -> int:
        assert argv == []
        print(f"ran {lang}", flush=True)
        return 1 if lang in os.environ.get("PLANT_RED", "").split() else 0

    return main


@pytest.fixture
def planted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace every leg with its stand-in, and name the task."""
    for lang, module in MODULES.items():
        monkeypatch.setattr(module, "main", stub(lang))
    monkeypatch.setenv("MISE_TASK_NAME", TASK)
    monkeypatch.delenv("MUTANTS_LEG", raising=False)
    monkeypatch.delenv("PLANT_RED", raising=False)
    monkeypatch.delenv("ORG_FINDINGS", raising=False)
    monkeypatch.delenv("RUNNER_TEMP", raising=False)


def test_every_leg_is_its_module() -> None:
    """The table is the stubs': each leg's command module, in process."""
    assert mutants.LEGS == MODULES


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
    """A language's job runs only its own leg."""
    monkeypatch.setenv("MUTANTS_LEG", lang)
    assert mutants.main([]) == 0
    assert capfd.readouterr().out.splitlines() == [f"ran {lang}"]


@pytest.mark.usefixtures("planted")
@pytest.mark.parametrize("lang", mutants.LEGS)
def test_red_leg_is_named(
    lang: str, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A red leg reds the task, by language."""
    monkeypatch.setenv("MUTANTS_LEG", lang)
    monkeypatch.setenv("PLANT_RED", lang)
    assert mutants.main([]) == 1
    assert capfd.readouterr().err.splitlines() == [f"{TASK}: red leg(s): {lang}"]


def test_a_python_leg_with_a_survivor_is_named_red(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The real Python leg, mutmut stood in: its survivor, then the red leg.

    The leg's own status names it, which the launcher's 0-after-a-finding
    could not (#2698).
    """
    survived = "pkg.chain.x_total__mutmut_1"

    def stood_in(_venv: str, *args: str) -> subprocess.CompletedProcess[str]:
        out = f"    {survived}: survived\n"
        return subprocess.CompletedProcess(["mutmut", *args], 0, out, "")

    monkeypatch.setattr(mutants_python, "mutmut", stood_in)
    monkeypatch.setattr(pytest_env, "python", lambda _label: "/planted/python")
    monkeypatch.setenv("MISE_TASK_NAME", TASK)
    monkeypatch.setenv("MUTANTS_LEG", "python")
    monkeypatch.delenv("ORG_FINDINGS", raising=False)
    monkeypatch.delenv("RUNNER_TEMP", raising=False)
    monkeypatch.chdir(support.chain_tree(tmp_path / "repo", support.CHAIN_TESTS, track))
    assert launcher.ended(lambda: mutants.main([])) == 1
    assert capfd.readouterr().err == (
        f"{TASK}: pkg.chain.total: 1 mutant(s) survived\n"
        f"  {survived}\n"
        f"{TASK}: red leg(s): python\n"
    )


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
        (f"{TASK}: MUTANTS_LEG='cobol' names no leg (belt mutants-<language>)"),
    ]


def test_an_argument_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    """The command takes none: MUTANTS_LEG is the one selector."""
    with pytest.raises(SystemExit) as stopped:
        mutants.main(["go"])
    assert stopped.value.code == support.USAGE
    assert "unrecognized arguments: go" in capsys.readouterr().err


def test_help_names_the_command_and_what_it_does(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`belt mutants -h` is the task's own usage."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        mutants.main(["--help"])
    out, err = capsys.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt mutants [-h]",
        "",
        "Run audit:mutants' legs; MUTANTS_LEG selects one",
    ]


def refusing(monkeypatch: pytest.MonkeyPatch, lang: str, raised: BaseException) -> None:
    """Make one leg say it ran, then raise."""

    def main(argv: list[str]) -> int:
        assert argv == []
        print(f"ran {lang}", flush=True)
        raise raised

    monkeypatch.setattr(MODULES[lang], "main", main)


@pytest.mark.usefixtures("planted")
def test_a_refusing_leg_is_written_and_hides_no_other(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each refusal of a group is written, the leg is red, the next leg runs."""
    refusals = ExceptionGroup(
        "python",
        [
            findings.RefusedError("first", subject="python"),
            findings.RefusedError("second", subject="python"),
        ],
    )
    refusing(monkeypatch, "python", refusals)
    assert mutants.main([]) == 1
    said = capfd.readouterr()
    assert said.out.splitlines() == [f"ran {lang}" for lang in mutants.LEGS]
    assert said.err.splitlines() == [
        f"{TASK}: python: first",
        f"{TASK}: python: second",
        f"{TASK}: red leg(s): python",
    ]


@pytest.mark.usefixtures("planted")
def test_a_single_refusal_is_one_finding(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A refusal raised alone is written as one, and the leg is red."""
    refusing(monkeypatch, "typescript", findings.RefusedError("no", subject="ts"))
    assert mutants.main([]) == 1
    assert capfd.readouterr().err.splitlines() == [
        f"{TASK}: ts: no",
        f"{TASK}: red leg(s): typescript",
    ]


@pytest.mark.usefixtures("planted")
def test_a_git_that_cannot_answer_ends_the_walk(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No leg runs after a git that cannot answer (#2013): it is no refusal."""
    unanswered = tracked.GitUnanswerableError("fatal: not a git repository")
    refusing(monkeypatch, "go", unanswered)
    with pytest.raises(tracked.GitUnanswerableError) as raised:
        mutants.main([])
    assert raised.value is unanswered
    assert capfd.readouterr().out.splitlines() == ["ran go"]
