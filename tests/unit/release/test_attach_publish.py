"""Run `belt/release/attach_publish.py` against a stub `gh` (#1386).

`attach-release.yml`'s "Attach and publish" step is now one call to the
helper. These rows call its `main` in this process (#1698), from a
working directory holding `dist/`, with a stub `gh` first on PATH that
records every call and answers from the row's fixtures: the release's
draft state, the published `checksums.txt` and, when the release has
one, its evidence manifest; the subcommand a row names fails. Every
refusal row asserts the step's message, and `diff`'s own output is
read from the file descriptors the rows capture.

The rehearsal row runs the real recorder, `belt record-draft`'s, in
process, so the record it writes is the one a kept draft carries.
"""

from __future__ import annotations

import json
import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher
from belt.release import attach_publish

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

# The status the failing gh stub exits with.
GH_FAILED = 4

COMMAND = "attach-publish"
TAG = "v1.2.3"
REPO = "example/project"
# Answers by subcommand; every call is logged one per line, its
# arguments NUL-separated. The subcommand STUB_FAIL names fails, as a
# refused call does, with GH_FAILED.
STUB_GH = """#!/usr/bin/env bash
printf '%s\\0' "$@" >> "${GH_LOG}"
echo >> "${GH_LOG}"
[[ "$1 $2" != "${STUB_FAIL-}" ]] || exit 4
case "$1 $2" in
  "release view")
    case " $* " in
      *" isDraft,body "*)
        [[ -z ${STUB_UNREADABLE-} ]] || exit 1
        echo "{\\"isDraft\\":${STUB_DRAFT},\\"body\\":\\"\\"}"
        ;;
      *" isDraft "*) echo "${STUB_DRAFT}" ;;
      *" body "*) echo "" ;;
    esac
    ;;
  "release download")
    case " $* " in
      *" checksums.txt "*) cp "${STUB_FIXTURES}/checksums.txt" "${@: -1}" ;;
      *" evidence-manifest.json "*)
        [[ -f ${STUB_FIXTURES}/evidence-manifest.json ]] || {
          echo "release asset not found" >&2
          exit 1
        }
        cp "${STUB_FIXTURES}/evidence-manifest.json" "${@: -1}"
        ;;
    esac
    ;;
  "release edit")
    for ((i = 1; i <= $#; i++)); do
      if [[ ${!i} == --notes-file ]]; then
        j=$((i + 1))
        cat -- "${!j}" > "${GH_LOG}.notes"
      fi
    done
    ;;
esac
"""
REBUILT = (
    "aaaa  tool-1.2.3-linux.tar.gz\n"
    "bbbb  sbom.spdx.json\n"
    "cccc  attestations.intoto.jsonl\n"
)
# The step's one read of the release's state.
VIEW = ["release", "view", TAG, "--repo", REPO, "--json", "isDraft", "--jq", ".isDraft"]
TYPED = {
    "schema": 5,
    "entries": [
        {"name": "tool-1.2.3-linux.tar.gz", "type": "build-subject"},
        {"name": "sbom.spdx.json", "type": "sbom"},
        {"name": "attestations.intoto.jsonl", "type": "attestation-bundle"},
    ],
}


def subcommands(calls: list[list[str]]) -> list[str]:
    """Name each call by its first two arguments.

    Returns:
        `release view`, `release upload`, and so on, in order.

    """
    return [" ".join(call[:2]) for call in calls]


class AttachAndPublish:
    """Each row: the release as published, and what the step did."""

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
        dist = self.work / "dist"
        dist.mkdir(parents=True)
        (dist / "checksums.txt").write_text(REBUILT)
        for line in REBUILT.splitlines():
            (dist / line.split()[1]).write_text(line)

    def enter(
        self,
        monkeypatch: pytest.MonkeyPatch,
        draft: str,
        *,
        published: str = REBUILT,
        manifest: dict[str, object] | list[object] | None = None,
        dry_run: str = "false",
    ) -> None:
        """Set the step's world for a release in the given state."""
        (self.fixtures / "checksums.txt").write_text(published)
        if manifest is not None:
            (self.fixtures / "evidence-manifest.json").write_text(json.dumps(manifest))
        log = self.tmp / "gh-log"
        env = self.make_env(
            PATH=f"{self.bindir}{os.pathsep}{os.environ['PATH']}",
            HOME=str(self.tmp),
            GH_LOG=str(log),
            STUB_DRAFT=draft,
            STUB_FIXTURES=str(self.fixtures),
            TAG=TAG,
            DRY_RUN=dry_run,
            GITHUB_REPOSITORY=REPO,
            GITHUB_SERVER_URL="https://github.com",
            GITHUB_RUN_ID="42",
            # A workflow step's: the writer names the command (#1934).
            MISE_TASK_NAME="",
        )
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.chdir(self.work)
        monkeypatch.setattr(sys, "argv", [COMMAND])

    def calls(self) -> list[list[str]]:
        """Read every `gh` call's arguments, in order.

        Returns:
            One list of arguments per call.

        """
        log = self.tmp / "gh-log"
        lines = log.read_text().splitlines() if log.is_file() else []
        return [line.split("\0")[:-1] for line in lines]


@pytest.fixture
def attach_and_publish(tmp_path: Path, env: support.Env) -> AttachAndPublish:
    """Give each row its own AttachAndPublish.

    Returns:
        The row's AttachAndPublish.

    """
    return AttachAndPublish(tmp_path, env=env)


def test_identical_published_release_converges(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#316, #586: a resume converges on the build subjects alone."""
    resigned = REBUILT.replace("cccc", "dddd")  # a fresh signature
    attach_and_publish.enter(monkeypatch, "false", published=resigned, manifest=TYPED)
    status = launcher.ended(lambda: attach_publish.main([]))
    out, err = capfd.readouterr()
    calls = attach_and_publish.calls()
    assert status == 0, out + err
    assert out == (
        f"::notice::{TAG} already published; build subjects verified"
        " identical, converging\n"
    )
    assert not err
    download = ["release", "download", TAG, "--repo", REPO, "--pattern"]
    assert calls == [
        VIEW,
        [*download, "checksums.txt", "--output", "published-checksums.txt"],
        [*download, "evidence-manifest.json", "--output", "published-manifest.json"],
    ]


def test_untyped_release_with_identical_checksums_converges(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A schema-1 release converges on its whole set, uploading nothing (#330)."""
    attach_and_publish.enter(monkeypatch, "false", manifest={"schema": 1})
    status = launcher.ended(lambda: attach_publish.main([]))
    out, err = capfd.readouterr()
    calls = attach_and_publish.calls()
    assert status == 0, out + err
    assert "converging" in out
    assert "release upload" not in subcommands(calls)


def test_checksums_differ_without_typing(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No manifest: any differing asset refuses the resume."""
    resigned = REBUILT.replace("cccc", "dddd")
    attach_and_publish.enter(monkeypatch, "false", published=resigned)
    status = launcher.ended(lambda: attach_publish.main([]))
    out, err = capfd.readouterr()
    calls = attach_and_publish.calls()
    assert status == 1, out + err
    assert "-dddd  attestations.intoto.jsonl" in out
    assert "+cccc  attestations.intoto.jsonl" in out
    # The absent manifest's download says nothing: its stderr is dropped.
    assert err == (
        f"::error::attach-publish: {TAG} is published and immutable but"
        f" the rebuilt assets"
        " differ from the published set — this is not a resume\n"
    )
    assert "release upload" not in subcommands(calls)


def test_typed_build_subjects_differ(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """stele#156: a differing build subject refuses, by name."""
    rebuilt_other = REBUILT.replace("aaaa", "ffff")
    attach_and_publish.enter(
        monkeypatch, "false", published=rebuilt_other, manifest=TYPED
    )
    status = launcher.ended(lambda: attach_publish.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err == (
        f"::error::attach-publish: {TAG} is published and immutable but these"
        f" build subjects"
        " differ from the published bytes: tool-1.2.3-linux.tar.gz — this is"
        " not a resume\n"
    )


def test_typed_build_subject_missing_from_the_release(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A build subject the published list lacks is a difference."""
    partial = "bbbb  sbom.spdx.json\ncccc  attestations.intoto.jsonl\n"
    attach_and_publish.enter(monkeypatch, "false", published=partial, manifest=TYPED)
    status = launcher.ended(lambda: attach_publish.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert "differ from the published bytes: tool-1.2.3" in err


def test_manifest_that_is_not_json(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A manifest that cannot be read refuses rather than guessing."""
    (attach_and_publish.fixtures / "evidence-manifest.json").write_text("{")
    attach_and_publish.enter(monkeypatch, "false")
    status = launcher.ended(lambda: attach_publish.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err.startswith(
        "::error::attach-publish: published-manifest.json is not JSON:"
    ), err


def test_manifest_whose_entries_are_not_a_list(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`{"entries": true}` refuses by name (#1556's shrunk example).

    It died with a TypeError before: the entries were iterated
    whatever they were.
    """
    (attach_and_publish.fixtures / "evidence-manifest.json").write_text(
        '{"entries": true}'
    )
    attach_and_publish.enter(monkeypatch, "false")
    status = launcher.ended(lambda: attach_publish.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err == (
        "::error::attach-publish: published-manifest.json is not an evidence"
        " manifest:"
        " its entries are not a list\n"
    )


def test_draft_uploads_and_publishes(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A draft takes every asset but a dotfile, then is published."""
    (attach_and_publish.work / "dist" / ".DS_Store").write_text("")
    attach_and_publish.enter(monkeypatch, "true")
    status = launcher.ended(lambda: attach_publish.main([]))
    out, err = capfd.readouterr()
    calls = attach_and_publish.calls()
    assert status == 0, out + err
    assert out == f"::notice::published {TAG}\n"
    assert subcommands(calls) == ["release view", "release upload", "release edit"]
    assert calls[0] == VIEW
    assert calls[1] == [
        "release",
        "upload",
        TAG,
        "dist/attestations.intoto.jsonl",
        "dist/checksums.txt",
        "dist/sbom.spdx.json",
        "dist/tool-1.2.3-linux.tar.gz",
        "--clobber",
        "--repo",
        REPO,
    ]
    assert calls[2] == ["release", "edit", TAG, "--draft=false", "--repo", REPO]


def test_rehearsal_stays_a_draft_and_records_it(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#597: a rehearsal uploads, keeps the draft, and says why."""
    attach_and_publish.enter(monkeypatch, "true", dry_run="true")
    status = launcher.ended(lambda: attach_publish.main([]))
    out, err = capfd.readouterr()
    calls = attach_and_publish.calls()
    assert status == 0, out + err
    assert out.endswith(
        f"::warning::rehearsal: {TAG} left as a draft, nothing published\n"
    ), out
    edits = [call for call in calls if call[:2] == ["release", "edit"]]
    assert len(edits) == 1, calls
    assert "--draft=false" not in edits[0]
    assert "--notes-file" in edits[0]
    notes = (attach_and_publish.tmp / "gh-log.notes").read_text()
    assert "rehearsal" in notes
    assert "https://github.com/example/project/actions/runs/42" in notes


@pytest.mark.parametrize(
    ("name", "made"),
    [
        ("TAG", []),
        ("GITHUB_REPOSITORY", []),
        ("GITHUB_SERVER_URL", ["release view", "release upload"]),
        ("GITHUB_RUN_ID", ["release view", "release upload"]),
    ],
)
def test_an_input_not_set_is_refused(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    made: list[str],
) -> None:
    """A rehearsal names the input, and claims no draft (#2909)."""
    attach_and_publish.enter(monkeypatch, "true", dry_run="true")
    monkeypatch.delenv(name)
    assert launcher.ended(lambda: attach_publish.main([])) == 1
    assert capfd.readouterr() == ("", f"{COMMAND}: {name} must be set\n")
    assert subcommands(attach_and_publish.calls()) == made


def test_no_dry_run_stated_publishes_nothing(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unset or blank, DRY_RUN is refused, never read as a release (#2909)."""
    attach_and_publish.enter(monkeypatch, "true", dry_run="")
    assert launcher.ended(lambda: attach_publish.main([])) == 1
    assert capfd.readouterr() == ("", f"{COMMAND}: DRY_RUN must be set\n")
    monkeypatch.delenv("DRY_RUN")
    assert launcher.ended(lambda: attach_publish.main([])) == 1
    assert capfd.readouterr() == ("", f"{COMMAND}: DRY_RUN must be set\n")
    assert attach_and_publish.calls() == []


# Each `gh` call a run makes, by the draft state that reaches it: the
# subcommand, and how many calls the run has made when it fails.
FAILING: list[tuple[str, str, int]] = [
    ("true", "release view", 1),
    ("false", "release download", 2),
    ("true", "release upload", 2),
    ("true", "release edit", 3),
]


@pytest.mark.parametrize("failing", FAILING, ids=[f for _, f, _ in FAILING])
def test_a_failing_gh_fails_the_step(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    failing: tuple[str, str, int],
) -> None:
    """A call gh refuses stops the step there, with gh's status."""
    draft, subcommand, calls = failing
    attach_and_publish.enter(monkeypatch, draft)
    monkeypatch.setenv("STUB_FAIL", subcommand)
    assert launcher.ended(lambda: attach_publish.main([])) == GH_FAILED
    assert capfd.readouterr() == ("", "")
    made = subcommands(attach_and_publish.calls())
    assert (len(made), made[-1]) == (calls, subcommand)


def test_a_rehearsal_whose_record_fails_fails_the_step(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The recorder's status is the step's, and no warning claims the draft."""
    attach_and_publish.enter(monkeypatch, "true", dry_run="true")
    monkeypatch.setenv("STUB_UNREADABLE", "1")
    status = launcher.ended(lambda: attach_publish.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert not out
    assert (
        err == f"attach-publish: no release at {REPO}@{TAG}, or it could not be read\n"
    )


def test_a_manifest_that_is_not_an_object(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A JSON array types nothing: refused by name."""
    attach_and_publish.enter(monkeypatch, "false", manifest=[])
    status = launcher.ended(lambda: attach_publish.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err == (
        "::error::attach-publish: published-manifest.json is not a JSON object\n"
    )


def test_every_differing_build_subject_is_named(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two subjects differ: both are named, in the manifest's order."""
    published = REBUILT.replace("aaaa", "ffff").replace("bbbb", "eeee")
    attach_and_publish.enter(
        monkeypatch,
        "false",
        published=published,
        manifest={
            "entries": [
                {"name": "tool-1.2.3-linux.tar.gz", "type": "build-subject"},
                {"name": "sbom.spdx.json", "type": "build-subject"},
            ]
        },
    )
    status = launcher.ended(lambda: attach_publish.main([]))
    out, err = capfd.readouterr()
    assert status == 1, out + err
    assert err == (
        f"::error::attach-publish: {TAG} is published and immutable but these"
        " build subjects differ from the published bytes:"
        " tool-1.2.3-linux.tar.gz sbom.spdx.json — this is not a resume\n"
    )


def test_a_name_that_is_not_a_string_is_read_as_jq_prints_it(
    attach_and_publish: AttachAndPublish,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`jq -r` prints the number 7 as `7`, the asset the list names."""
    listed = REBUILT + "dddd  7\n"
    (attach_and_publish.work / "dist" / "checksums.txt").write_text(listed)
    attach_and_publish.enter(
        monkeypatch,
        "false",
        published=listed,
        manifest={"entries": [{"name": 7, "type": "build-subject"}]},
    )
    status = launcher.ended(lambda: attach_publish.main([]))
    out, err = capfd.readouterr()
    assert status == 0, out + err
    assert "converging" in out


def test_an_asset_is_its_lines_second_field(tmp_path: Path) -> None:
    """As the step's `awk` read it: `$2`, and every line naming it."""
    listed = tmp_path / "checksums.txt"
    listed.write_text("aaaa  tool extra\nbbbb  other\n\ncccc  tool\n")
    assert attach_publish.digests(listed, "tool") == ["aaaa", "cccc"]


def test_the_help_names_the_command(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` names the command and what it does."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        attach_publish.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt attach-publish [-h]\n\n"
            "Attach and publish, or converge on a published release\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )


def test_a_manifest_that_is_not_an_object_raises_the_refusal(tmp_path: Path) -> None:
    """The reader raises the one refusal: its words, annotated, and 1."""
    manifest = tmp_path / "published-manifest.json"
    manifest.write_text("[]")
    with pytest.raises(findings.RefusedError) as refused:
        attach_publish.build_subjects(manifest)
    assert (
        str(refused.value),
        refused.value.subject,
        refused.value.status,
        refused.value.annotate,
    ) == (f"{manifest} is not a JSON object", "", 1, True)
