"""`belt prepare-release`'s rows that lay out no tree (#772, #2191, #2706).

The runner's inputs, each named when it is missing; the help; and a
plan stele could not have written, refused by the reader that meets
it. The rows that run the command in a releasable repository, with the
real stele and cargo, are tests/repo/release/test_prepare_release.py's.
"""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded, launcher
from belt.release import prepare_release

if TYPE_CHECKING:
    from pathlib import Path

COMMAND = "prepare-release"


# The step's inputs are the runner's, in the order they are read.
INPUTS = ("GITHUB_REPOSITORY", "RUNNER_TEMP", "GITHUB_OUTPUT")


@pytest.mark.parametrize("first", INPUTS)
def test_the_first_runner_input_not_set_is_the_one_named(
    first: str, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """An input and every later one unset: it is named, and nothing runs."""
    for name in INPUTS:
        monkeypatch.setenv(name, "set")
    for name in INPUTS[INPUTS.index(first) :]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("ORG_FINDINGS", "")
    monkeypatch.setattr(sys, "argv", [COMMAND])
    status = launcher.ended(lambda: prepare_release.main([]))
    assert (status, *capfd.readouterr()) == (
        1,
        "",
        f"{COMMAND}: {first} must be set\n",
    )


def test_the_help_says_what_the_command_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, then the description, read from argv."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        prepare_release.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt prepare-release [-h]",
        "",
        "Derive the release plan and write the tree it describes",
    ]


def derived(_repo: str, _plan: Path, _locks: tuple[str, ...]) -> int:
    """Stand in for stele's derivation of a plan already on disk.

    Returns:
        0, stele's status for a plan derived.

    """
    return 0


# A plan stele could not have written is refused by the reader that
# meets it, naming the part that is wrong.
@pytest.mark.parametrize(
    ("document", "refusal"),
    [
        (b"[]", "the release plan is not an object"),
        (b'{"release": true, "version": 1}', "the plan's version is not a string"),
        (
            b'{"release": true, "version": "1.0.0", "base": 1}',
            "the plan's base is not a string",
        ),
        (
            b'{"release": true, "version": "1.0.0", "commit": "x"}',
            "the plan's commit is not an object",
        ),
        (
            b'{"release": true, "version": "1.0.0", "commit": {"additions": "x"}}',
            "commit.additions is not a list",
        ),
        (
            b'{"release": true, "version": "1.0.0", "commit": {"additions": [1]}}',
            "an addition is not a string",
        ),
    ],
)
def test_a_plan_of_the_wrong_shape_is_refused_by_name(
    document: bytes,
    refusal: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each part the step reads is checked as it is read."""
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    plan = tmp_path / "release-plan.json"
    plan.write_bytes(document)
    monkeypatch.setattr(prepare_release, "derive", derived)
    with pytest.raises(decoded.UndecodableError) as refused:
        prepare_release.prepare("o/r", plan, tmp_path / "outputs")
    assert str(refused.value) == refusal
