"""Run `belt derive-release`, publish.yml's facts and VEX steps (#2191).

The row that reads the steps' `run:` from the workflow is
tests/repo/release/test_derive_release.py's.

WHAT RUNS. The helper's `main`, called in this process from a scratch
workspace with the step's inputs in its environment, with a stub
`stele` first on PATH that records its argv, one
argument per line and a blank line after, and prints what STUB_OUT
holds and exits STUB_STATUS. GITHUB_OUTPUT is a real file the helper
writes and the row reads back.
"""

import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from belt import findings
from belt.release import derive_release
from belt.tree import ROOT
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

# A failing stele's status, passed on as the step's.
STELE_FAILED = 3

STELE_STUB = """#!/usr/bin/env bash
{ printf '%s\\n' "$@"; echo; } >> "${STUB_LOG}"
printf '%b' "${STUB_OUT}"
exit "${STUB_STATUS}"
"""

FACTS_ENV = {
    "VERSION": "1.2.3",
    "IMAGE_TITLE": "Repo",
    "IMAGE_DESCRIPTION": "an image",
    "GITHUB_REPOSITORY": "org/repo",
    "GITHUB_SERVER_URL": "https://github.com",
}


def vex_env(basename: str) -> dict[str, str]:
    """Name the VEX step's inputs.

    Returns:
        The variables.

    """
    return {
        "VERSION": "1.2.3",
        "SBOM_BASENAME": basename,
        "SBOM_CREATED": "2026-11-22T00:00:00Z",
        "GITHUB_REPOSITORY": "org/.repo",
    }


@dataclass
class Stele:
    """The stub stele's world: its log, and the step's output file."""

    log: Path
    output: Path
    monkeypatch: pytest.MonkeyPatch

    def derive(self, mode: str, env: dict[str, str]) -> int:
        """Run one mode with the step's inputs in the environment.

        Returns:
            The helper's status.

        """
        for name, value in env.items():
            self.monkeypatch.setenv(name, value)
        return derive_release.main([mode])

    def says(self, out: str, status: int) -> None:
        """Make the stub print `out` (printf %b) and exit `status`."""
        self.monkeypatch.setenv("STUB_OUT", out)
        self.monkeypatch.setenv("STUB_STATUS", str(status))

    def calls(self) -> list[list[str]]:
        """Read each recorded call's argv.

        Returns:
            One list of arguments per call, in order.

        """
        text = self.log.read_text()
        return [c.split("\n") for c in text.split("\n\n") if c]


@pytest.fixture
def stele(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, store: standins.Store
) -> Stele:
    """Put the stub stele first on PATH and work in a scratch directory.

    The stub prints nothing and exits 0 until a row says otherwise.

    Returns:
        The stub's world.

    """
    stubs, work = tmp_path / "bin", tmp_path / "work"
    work.mkdir()
    store.plant(stubs / "stele", STELE_STUB)
    world = Stele(tmp_path / "stele.log", tmp_path / "github_output", monkeypatch)
    world.output.write_text("")
    world.says("", 0)
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STUB_LOG", str(world.log))
    monkeypatch.chdir(work)
    return world


def facts(world: Stele) -> int:
    """Run the facts mode with the step's inputs.

    Returns:
        The helper's status.

    """
    return world.derive("facts", {**FACTS_ENV, "GITHUB_OUTPUT": str(world.output)})


def test_the_facts_are_derived_and_split(
    capfd: pytest.CaptureFixture[str], stele: Stele
) -> None:
    """Stele's facts and epoch are outputs; its other lines print."""
    stele.says("facts=a=b\\nlicence: MIT\\nepoch=1\\nauthor: org\\n", 0)
    assert facts(stele) == 0
    assert capfd.readouterr().out == "licence: MIT\nauthor: org\n"
    assert stele.output.read_text() == "facts=a=b\nepoch=1\n"
    assert stele.calls() == [
        [
            "derive",
            "facts",
            "--archetype",
            "versioned",
            "--version",
            "1.2.3",
            "--repo",
            "org/repo",
            "--server-url",
            "https://github.com",
            "--git-dir",
            ".",
            "--title",
            "Repo",
            "--description",
            "an image",
        ]
    ]


def test_a_blank_title_and_description_are_steles_to_default(stele: Stele) -> None:
    """The caller's image inputs default to blank: passed on, not refused."""
    env = {**FACTS_ENV, "IMAGE_TITLE": "", "IMAGE_DESCRIPTION": ""}
    assert stele.derive("facts", {**env, "GITHUB_OUTPUT": str(stele.output)}) == 0
    assert "\n--title\n\n--description\n\n" in stele.log.read_text()


@pytest.mark.parametrize("name", [*FACTS_ENV, "GITHUB_OUTPUT"])
def test_a_facts_input_not_set_is_refused(
    stele: Stele, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A name the mapping lacks is refused, and no output is written.

    The environment holds it: the mapping handed over is the one read.
    """
    given = {**FACTS_ENV, "GITHUB_OUTPUT": str(stele.output)}
    monkeypatch.setenv(name, given.pop(name))
    with pytest.raises(findings.RefusedError, match=f"^{name} must be set$"):
        derive_release.facts(given)
    assert not stele.output.read_text()


def test_a_failing_facts_derivation_writes_nothing(
    capfd: pytest.CaptureFixture[str], stele: Stele
) -> None:
    """Stele refuses the facts: its status, and no output or line."""
    stele.says("facts=partial\\n", STELE_FAILED)
    assert facts(stele) == STELE_FAILED
    assert not capfd.readouterr().out
    assert not stele.output.read_text()


def test_the_policy_and_the_release_view_are_named(stele: Stele) -> None:
    """No basename: the repository's name, its leading dot dropped."""
    assert stele.derive("vex", vex_env("")) == 0
    canon = str(ROOT)
    assert stele.calls() == [
        [
            "derive",
            "vex",
            "--policy",
            f"{canon}/slsa/policy.json",
            "--inventories",
            "dist",
            "--release-view",
            "dist/repo-1.2.3.spdx.json",
            "--vex",
            f"{canon}/security/vex",
            "--repo",
            "org/.repo",
            "--version",
            "1.2.3",
            "--released",
            "2026-11-22T00:00:00Z",
            "--out",
            "dist/repo-1.2.3.vex.openvex.json",
        ]
    ]


@pytest.mark.parametrize("basename", ["edtf", ".edtf"])
def test_a_basename_names_the_documents(stele: Stele, basename: str) -> None:
    """A declared basename is the documents' name, a leading dot dropped."""
    assert stele.derive("vex", vex_env(basename)) == 0
    (argv,) = stele.calls()
    assert "dist/edtf-1.2.3.spdx.json" in argv
    assert "dist/edtf-1.2.3.vex.openvex.json" in argv


def test_no_basename_stated_names_the_repository(stele: Stele) -> None:
    """SBOM_BASENAME is optional: not stated, the repository's name stands."""
    given = vex_env("")
    del given["SBOM_BASENAME"]
    assert derive_release.vex(given) == 0
    (argv,) = stele.calls()
    assert "dist/repo-1.2.3.spdx.json" in argv


@pytest.mark.parametrize("name", ["VERSION", "GITHUB_REPOSITORY", "SBOM_CREATED"])
def test_a_vex_input_not_set_is_refused(
    stele: Stele, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A name the mapping lacks is refused before stele runs.

    The environment holds it: the mapping handed over is the one read.
    """
    given = vex_env("")
    monkeypatch.setenv(name, given.pop(name))
    with pytest.raises(findings.RefusedError, match=f"^{name} must be set$"):
        derive_release.vex(given)
    assert not stele.log.exists()


@pytest.mark.parametrize("basename", ["", "edtf"])
def test_a_repository_of_another_shape_is_refused(stele: Stele, basename: str) -> None:
    """Before stele runs, whatever the documents are named by (#3723)."""
    with pytest.raises(
        findings.RefusedError, match=r"^'repo' is not a repository's owner/name$"
    ):
        derive_release.vex({**vex_env(basename), "GITHUB_REPOSITORY": "repo"})
    assert not stele.log.exists()


def test_an_undecided_advisory_fails_the_step(stele: Stele) -> None:
    """Stele refuses the VEX: its status is the step's."""
    stele.says("", STELE_FAILED)
    assert stele.derive("vex", vex_env("")) == STELE_FAILED
    assert len(stele.calls()) == 1


def test_an_unknown_mode_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """A mode other than facts or vex: argparse's usage error."""
    with pytest.raises(SystemExit) as stopped:
        derive_release.main(["sbom"])
    assert stopped.value.code == support.USAGE
    assert capfd.readouterr().err == (
        "usage: belt derive-release [-h] {facts,vex}\n"
        "belt derive-release: error: argument mode: invalid choice: 'sbom'"
        " (choose from 'facts', 'vex')\n"
    )


def test_the_vex_derivation_prints_as_stele_does(
    capfd: pytest.CaptureFixture[str], stele: Stele
) -> None:
    """Nothing of stele's output is the step's to read: it passes through."""
    stele.says("vex: 3 statements\\n", 0)
    assert stele.derive("vex", vex_env("")) == 0
    assert capfd.readouterr().out == "vex: 3 statements\n"


def test_only_a_named_output_with_a_value_is_one(
    capfd: pytest.CaptureFixture[str], stele: Stele
) -> None:
    """Another name's value is printed, and so is the name of one alone."""
    stele.says("licence=MIT\\nfacts\\nepoch=1\\n", 0)
    assert facts(stele) == 0
    assert capfd.readouterr().out == "licence=MIT\nfacts\n"
    assert stele.output.read_text() == "epoch=1\n"


def test_only_a_newline_ends_a_line_of_the_facts(
    capfd: pytest.CaptureFixture[str], stele: Stele
) -> None:
    """A U+0085 in a description is the description's, not a line's end (#3651)."""
    stele.says('facts={"d":"a\u0085b"}\\nlicence: a\u2028b\\n', 0)
    assert facts(stele) == 0
    assert stele.output.read_text() == 'facts={"d":"a\u0085b"}\n'
    assert capfd.readouterr().out == "licence: a\u2028b\n"


def test_facts_that_are_not_text_are_refused(stele: Stele) -> None:
    """Bytes that are not UTF-8 are the reader's refusal, and no output."""
    stele.says("facts=\\0377\\n", 0)
    with pytest.raises(findings.RefusedError, match="not UTF-8"):
        facts(stele)
    assert not stele.output.read_text()
