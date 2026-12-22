"""Run `belt/release/repro_resolve.py` against a stub `gh` (#1386).

`repro-check.yml`'s "Read the latest release" step is now one call to
the helper. These rows call its `main` in this process (#1698), with a
stub `gh` first on PATH answering from the row's fixtures and logging
what it was asked, and read back what it wrote to `GITHUB_OUTPUT`.
Every refusal row asserts the step's message.
"""

from __future__ import annotations

import json
import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher
from belt.release import repro_resolve

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the helper by its command, as a run outside mise does (#1934).

    An in-process call reads argv, whatever task runs this suite; an
    empty ORG_FINDINGS records nothing (unset on a runner records to the
    job's file, #1976).
    """
    monkeypatch.setattr(sys, "argv", ["repro-resolve"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise")


def dumps(value: object) -> str:
    """Encode a planted document as JSON.

    Returns:
        The JSON text.

    """
    return json.dumps(value)


COMMAND = "repro-resolve"
STUB_GH = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "${STUB_LOG}"
case "$1 $2" in
  "release view") echo "${STUB_TAG}" ;;
  "release download")
    case " $* " in
      *" checksums.txt "*)
        [[ -f ${STUB_FIXTURES}/checksums.txt ]] || {
          echo "release asset not found" >&2
          exit 1
        }
        cp "${STUB_FIXTURES}/checksums.txt" "${@: -1}"
        ;;
      *" evidence-manifest.json "*)
        [[ -f ${STUB_FIXTURES}/evidence-manifest.json ]] || {
          echo "release asset not found" >&2
          exit 1
        }
        cp "${STUB_FIXTURES}/evidence-manifest.json" "${@: -1}"
        ;;
    esac
    ;;
esac
"""
CHECKSUMS = "aaaa  tool-1.2.3-linux.tar.gz\n"
TYPED = {"schema": 5, "entries": [{"name": "tool-1.2.3-linux.tar.gz"}]}
REPO = "example/project"
# The status a failing stub gh exits with, apart from any other.
GH_FAILED = 4
# What the step asks gh, in order, for a latest release v1.2.3.
CALLS = [
    f"release view --repo {REPO} --json tagName --jq .tagName",
    (
        f"release download v1.2.3 --repo {REPO} --pattern checksums.txt"
        " --output checksums.txt"
    ),
    (
        f"release download v1.2.3 --repo {REPO} --pattern evidence-manifest.json"
        " --output evidence-manifest.json"
    ),
]


class ReadTheLatestRelease:
    """Each row: the latest release, and what the step handed on."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Give each row a working directory, fixtures and a stub `gh`."""
        self.make_env = env
        self.tmp = tmp_path
        self.bindir = self.tmp / "bin"
        self.bindir.mkdir()
        gh = self.bindir / "gh"
        gh.write_text(STUB_GH)
        gh.chmod(0o755)
        self.fixtures = self.tmp / "published"
        self.fixtures.mkdir()
        self.work = self.tmp / "work"
        self.work.mkdir()

    def enter(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tag: str = "v1.2.3",
        *,
        checksums: str | None = CHECKSUMS,
        manifest: str | None = None,
    ) -> None:
        """Set the step's world against a latest release in the given state."""
        if checksums is not None:
            (self.fixtures / "checksums.txt").write_text(checksums)
        if manifest is not None:
            (self.fixtures / "evidence-manifest.json").write_text(manifest)
        output = self.tmp / "github-output"
        output.write_text("")
        env = self.make_env(
            PATH=f"{self.bindir}{os.pathsep}{os.environ['PATH']}",
            HOME=str(self.tmp),
            STUB_TAG=tag,
            STUB_FIXTURES=str(self.fixtures),
            STUB_LOG=str(self.tmp / "gh-calls"),
            GITHUB_REPOSITORY=REPO,
            GITHUB_OUTPUT=str(output),
        )
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.work)
        monkeypatch.setattr(sys, "argv", [COMMAND])

    def written(self) -> str:
        """Read what the run appended to `GITHUB_OUTPUT`.

        Returns:
            The appended lines, as one text.

        """
        return (self.tmp / "github-output").read_text()

    def calls(self) -> list[str]:
        """Read what the run asked gh, one call a line.

        Returns:
            Each call's arguments.

        """
        return (self.tmp / "gh-calls").read_text().splitlines()


@pytest.fixture
def read_the_latest_release(tmp_path: Path, env: support.Env) -> ReadTheLatestRelease:
    """Give each row its own ReadTheLatestRelease.

    Returns:
        The row's ReadTheLatestRelease.

    """
    return ReadTheLatestRelease(tmp_path, env=env)


def test_typed_release_hands_its_manifest_on(
    read_the_latest_release: ReadTheLatestRelease,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """stele#185: a typed manifest scopes the population.

    It is handed on as `$(cat ...)` read it: trailing newlines dropped,
    any other trailing blank kept.
    """
    manifest = json.dumps(TYPED, indent=2) + " \n\n"
    read_the_latest_release.enter(monkeypatch, manifest=manifest)
    status = launcher.ended(lambda: repro_resolve.main([]))
    out, err = capfd.readouterr()
    written = read_the_latest_release.written()
    assert status == 0, out + err
    assert read_the_latest_release.calls() == CALLS
    assert written == (
        f"checksums<<CHECKSUMS_EOF\n{CHECKSUMS}CHECKSUMS_EOF\n"
        f"manifest<<MANIFEST_EOF\n{json.dumps(TYPED, indent=2)} \nMANIFEST_EOF\n"
        "tag=v1.2.3\nversion=1.2.3\n"
    )
    assert out == (
        "::notice::v1.2.3 types its entries — the rebuilt class scopes the"
        " population\n::notice::proving v1.2.3 reproduces\n"
    )


def test_no_repository_is_refused(
    read_the_latest_release: ReadTheLatestRelease,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without GITHUB_REPOSITORY nothing is asked of the forge (#2909)."""
    read_the_latest_release.enter(monkeypatch)
    monkeypatch.delenv("GITHUB_REPOSITORY")
    assert launcher.ended(lambda: repro_resolve.main([])) == 1
    assert capfd.readouterr() == ("", f"{COMMAND}: GITHUB_REPOSITORY must be set\n")
    assert not (read_the_latest_release.tmp / "gh-calls").exists()


def test_no_outputs_file_is_refused(
    read_the_latest_release: ReadTheLatestRelease,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without GITHUB_OUTPUT the release is never said to be proven (#2909)."""
    read_the_latest_release.enter(monkeypatch)
    monkeypatch.delenv("GITHUB_OUTPUT")
    assert launcher.ended(lambda: repro_resolve.main([])) == 1
    out, err = capfd.readouterr()
    assert err == f"{COMMAND}: GITHUB_OUTPUT must be set\n"
    assert "proving" not in out


def test_schema_one_manifest_is_not_handed_on(
    read_the_latest_release: ReadTheLatestRelease,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An untyped manifest would seal CANNOT_JUDGE (exit 4): withheld."""
    read_the_latest_release.enter(monkeypatch, manifest=dumps({"schema": 1}))
    status = launcher.ended(lambda: repro_resolve.main([]))
    out, err = capfd.readouterr()
    written = read_the_latest_release.written()
    assert status == 0, out + err
    assert "manifest<<MANIFEST_EOF\n\nMANIFEST_EOF\n" in written
    assert (
        "::notice::v1.2.3 carries no per-class typing — judging every build"
        " subject it published\n"
    ) in out


# What the step's jq, `.entries[0].name // empty`, printed something for.
@pytest.mark.parametrize(
    ("entries", "typed"),
    [
        pytest.param([{"type": "x"}], False, id="no name"),
        pytest.param([{"name": None}], False, id="null"),
        pytest.param([{"name": False}], False, id="false"),
        pytest.param([{"name": ""}], False, id="empty"),
        pytest.param([], False, id="no entries"),
        pytest.param(None, False, id="null entries"),
        pytest.param(["tool"], False, id="not an object"),
        pytest.param([{"name": True}], True, id="true"),
        pytest.param([{"name": 0}], True, id="zero"),
        pytest.param([{"name": "a"}, {"type": "x"}], True, id="first decides"),
    ],
)
def test_the_first_entry_s_name_is_the_typing(
    *,
    read_the_latest_release: ReadTheLatestRelease,
    entries: object,
    typed: bool,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A name jq printed as nothing types nothing; any other does."""
    manifest = dumps({"entries": entries})
    read_the_latest_release.enter(monkeypatch, manifest=manifest)
    status = launcher.ended(lambda: repro_resolve.main([]))
    out, err = capfd.readouterr()
    written = read_the_latest_release.written()
    assert status == 0, out + err
    handed = manifest if typed else ""
    assert f"manifest<<MANIFEST_EOF\n{handed}\nMANIFEST_EOF\n" in written


def test_no_manifest_judges_the_whole_release(
    read_the_latest_release: ReadTheLatestRelease,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A release older than the manifest keeps the whole-set comparison.

    The manifest's download is best-effort: gh's complaint is dropped.
    """
    read_the_latest_release.enter(monkeypatch)
    status = launcher.ended(lambda: repro_resolve.main([]))
    out, err = capfd.readouterr()
    written = read_the_latest_release.written()
    assert status == 0, out + err
    assert read_the_latest_release.calls() == CALLS
    assert "manifest<<MANIFEST_EOF\n\nMANIFEST_EOF\n" in written
    assert "carries no per-class typing" in out
    assert not err


def test_latest_release_that_is_not_a_v_release(
    read_the_latest_release: ReadTheLatestRelease,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refused by name, nothing written."""
    read_the_latest_release.enter(monkeypatch, "nightly")
    status = launcher.ended(lambda: repro_resolve.main([]))
    out, err = capfd.readouterr()
    written = read_the_latest_release.written()
    assert status == 1, out + err
    assert err == (
        "::error::repro-resolve: latest release tag nightly is not a v* release\n"
    )
    assert not written


def test_empty_checksums(
    read_the_latest_release: ReadTheLatestRelease,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing to prove against is refused."""
    read_the_latest_release.enter(monkeypatch, checksums="")
    status = launcher.ended(lambda: repro_resolve.main([]))
    out, err = capfd.readouterr()
    written = read_the_latest_release.written()
    assert status == 1, out + err
    assert err == (
        "::error::repro-resolve: release v1.2.3 has no checksums.txt — nothing"
        " to prove against\n"
    )
    assert not written


def test_absent_checksums_fails_with_gh(
    read_the_latest_release: ReadTheLatestRelease,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A release with no checksums asset fails the download, as gh does."""
    read_the_latest_release.enter(monkeypatch, checksums=None)
    status = launcher.ended(lambda: repro_resolve.main([]))
    assert status == 1
    assert capfd.readouterr().err == "release asset not found\n"
    assert read_the_latest_release.calls() == CALLS[:2]
    assert not read_the_latest_release.written()


def test_a_failed_view_ends_with_gh_s_status(
    read_the_latest_release: ReadTheLatestRelease,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed `gh` said why; its status is the step's, and nothing follows."""
    read_the_latest_release.enter(monkeypatch)
    (read_the_latest_release.bindir / "gh").write_text(
        STUB_GH.replace("case", f'echo "HTTP 404" >&2; exit {GH_FAILED}\ncase', 1)
    )
    status = launcher.ended(lambda: repro_resolve.main([]))
    assert status == GH_FAILED
    assert capfd.readouterr() == ("", "HTTP 404\n")
    assert read_the_latest_release.calls() == CALLS[:1]
    assert not read_the_latest_release.written()


def test_manifest_that_is_not_json(
    read_the_latest_release: ReadTheLatestRelease,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A manifest that cannot be read refuses rather than guessing."""
    read_the_latest_release.enter(monkeypatch, manifest="{")
    status = launcher.ended(lambda: repro_resolve.main([]))
    out, err = capfd.readouterr()
    written = read_the_latest_release.written()
    assert status == 1, out + err
    assert err.startswith(
        "::error::repro-resolve: evidence-manifest.json is not JSON:"
    ), err
    assert not written


def test_manifest_that_is_not_an_object(
    read_the_latest_release: ReadTheLatestRelease,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A manifest that is JSON but not an object is refused by name."""
    read_the_latest_release.enter(monkeypatch, manifest=dumps([TYPED]))
    status = launcher.ended(lambda: repro_resolve.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err == (
        "::error::repro-resolve: evidence-manifest.json is not a JSON object\n"
    )
    assert not read_the_latest_release.written()


@pytest.mark.parametrize("entries", [True, {"": None}, "abc"])
def test_manifest_whose_entries_are_not_a_list(
    *,
    read_the_latest_release: ReadTheLatestRelease,
    entries: bool | dict[str, None] | str,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refused by name (#1556's shrunk examples), nothing written.

    `true` died with a TypeError and `{"": null}` with a KeyError.
    """
    read_the_latest_release.enter(monkeypatch, manifest=dumps({"entries": entries}))
    status = launcher.ended(lambda: repro_resolve.main([]))
    out, err = capfd.readouterr()
    written = read_the_latest_release.written()
    assert status == 1, out + err
    assert err == (
        "::error::repro-resolve: evidence-manifest.json is not an"
        " evidence manifest:"
        " its entries are not a list\n"
    )
    assert not written


def test_the_help_is_argparses(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--help` names the command and what it does, and takes no other."""
    monkeypatch.setattr(sys, "argv", ["belt"])
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        repro_resolve.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt repro-resolve [-h]\n\n"
            "Resolve the release and hand its facts to the next jobs\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )


def test_a_manifest_that_is_not_an_object_raises_the_refusal() -> None:
    """The reader raises the one refusal: its words, annotated, and 1."""
    with pytest.raises(findings.RefusedError) as refused:
        repro_resolve.types_its_entries(b"[]")
    assert (
        str(refused.value),
        refused.value.subject,
        refused.value.status,
        refused.value.annotate,
    ) == ("evidence-manifest.json is not a JSON object", "", 1, True)
