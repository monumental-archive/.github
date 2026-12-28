"""`belt burn-records` against a stubbed forge, in process (#1948).

THE LISTING IS REAL. tests/testdata/release's `stele-releases-v0.32.0.json`
is `gh api repos/monumental-archive/stele/releases --paginate`, recorded
2026-12-27 with a token GitHub serves drafts to, each release kept to the
four fields read. It holds four burns: v0.28.0, still pending with
v0.28.1 published above it, and three a maintainer completed. What it
lacks (a rehearsal, a draft with no marker, a prerelease, two burns in a
row) each row that needs it writes by hand, through `release`.

A stub `gh` first on PATH answers the listing and keeps each edit's
notes, so a row asserts what was written, and that nothing else was.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher
from belt.release import burn_records, record_draft
from tests.support import shared as support

if TYPE_CHECKING:
    from tests.support import standins

COMMAND = "burn-records"
REPO = "o/r"
CAPTURE = (
    Path(__file__).resolve().parents[2]
    / "testdata"
    / "release"
    / "stele-releases-v0.32.0.json"
)
PENDING = (
    "- Fixed forward in: pending — no fix had been cut when this record was written"
)
BURNED = f"<!-- draft-record: burn -->\nwhy\n\n{PENDING}\n\n---\n\nnotes\n"
EDIT_REFUSED = 4
# The forge: every call's arguments go to ${STATE}/calls. The listing
# answers ${STATE}/listing.json as its one page, or is refused when there
# is none. `release view` answers a draft with no record. `release edit`
# keeps its notes in ${STATE}/posted-<tag>, or is refused when
# ${STATE}/edit-refused exists.
GH_STUB = """#!/usr/bin/env bash
set -uo pipefail
printf '%s\\n' "$*" >> "${STATE}/calls"
case "$1 $2" in
  "api repos/o/r/releases")
    [[ -f ${STATE}/listing.json ]] || { echo "HTTP 502" >&2; exit 1; }
    printf '[%s]' "$(cat "${STATE}/listing.json")"
    ;;
  "release view") echo '{"isDraft": true, "body": "notes"}' ;;
  "release edit")
    [[ ! -f ${STATE}/edit-refused ]] || { echo "HTTP 403" >&2; exit 4; }
    cat > "${STATE}/posted-$3"
    ;;
  *) echo "gh stub: refusing '$*'" >&2; exit 1 ;;
esac
"""


def release(
    tag: str, body: str | None = "", *, draft: bool = False, prerelease: bool = False
) -> dict[str, object]:
    """Write one release by hand, as the listing carries it.

    Returns:
        The release.

    """
    return {"tag_name": tag, "draft": draft, "prerelease": prerelease, "body": body}


def burn(tag: str) -> dict[str, object]:
    """Write one pending burn by hand.

    Returns:
        The draft.

    """
    return release(tag, BURNED, draft=True)


class Forge:
    """One row's forge, inputs and captured output."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        env: support.Env,
        store: standins.Store,
    ) -> None:
        """Install the stub over a forge whose listing is refused."""
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.state = tmp_path / "state"
        self.state.mkdir()
        self.outputs = tmp_path / "outputs"
        stubs = tmp_path / "stubs"
        store.plant(stubs / "gh", GH_STUB)
        home = tmp_path / "home"
        home.mkdir()
        for name, value in env(home).items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("MISE_INSTALLS_DIR", str(stubs))
        monkeypatch.setenv("STATE", str(self.state))
        monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.setenv("MISE_TASK_NAME", "")
        for name in ("REPO", "GITHUB_OUTPUT"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setattr(sys, "argv", [COMMAND])

    def lists(self, *releases: dict[str, object]) -> None:
        """Set the repository's releases."""
        (self.state / "listing.json").write_text(json.dumps(releases))

    def run(self, mode: str) -> tuple[int, str, str]:
        """Run one mode as the launcher does.

        Returns:
            The status, stdout and stderr.

        """
        status = launcher.ended(lambda: burn_records.main([mode]))
        out, err = self.capfd.readouterr()
        return status, out, err

    def posted(self) -> dict[str, str]:
        """Read back every edit.

        Returns:
            The notes each edited tag was given.

        """
        return {
            path.name.removeprefix("posted-"): path.read_bytes().decode()
            for path in self.state.glob("posted-*")
        }


@pytest.fixture
def forge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    store: standins.Store,
) -> Forge:
    """Give each row its own forge.

    Returns:
        The row's Forge.

    """
    return Forge(tmp_path, monkeypatch, capfd, env, store)


@pytest.fixture
def captured(forge: Forge) -> Forge:
    """Give a row a forge that lists stele's releases as recorded.

    Returns:
        The row's Forge.

    """
    (forge.state / "listing.json").write_bytes(CAPTURE.read_bytes())
    return forge


def body_of(tag: str) -> str:
    """Read a release's notes from the capture.

    Returns:
        Its body.

    """
    listing = decoded.as_array(decoded.load_json(CAPTURE.read_bytes()), "the capture")
    found = [decoded.as_object(item, "a release") for item in listing]
    [body] = [item["body"] for item in found if item["tag_name"] == tag]
    return decoded.as_str(body, tag)


# Which tags burned.
def test_tags_names_every_burn_of_a_real_listing(captured: Forge) -> None:
    """The four burns, in the listing's order, from one read of it."""
    assert captured.run("tags") == (0, "v0.28.0,v0.17.0,v0.2.0,v0.1.0\n", "")
    assert (captured.state / "calls").read_text() == (
        "api repos/o/r/releases --paginate --slurp\n"
    )


def test_tags_states_the_step_output(captured: Forge) -> None:
    """The line joins the step's earlier ones."""
    captured.outputs.write_text("earlier=kept\n")
    captured.monkeypatch.setenv("GITHUB_OUTPUT", str(captured.outputs))
    assert captured.run("tags")[0] == 0
    assert captured.outputs.read_text() == (
        "earlier=kept\ntags=v0.28.0,v0.17.0,v0.2.0,v0.1.0\n"
    )


def test_what_is_no_burn_is_left_out(forge: Forge) -> None:
    """Hand-written: a rehearsal, two unmarked drafts and a published release.

    release-lab's v0.28.2 is the last shape: published, its marker kept.
    """
    forge.lists(
        release("v1.4.0", "<!-- draft-record: rehearsal -->\n", draft=True),
        release("v1.3.0", "in flight", draft=True),
        release("v1.2.0", None, draft=True),
        release("v1.1.0", BURNED),
    )
    forge.monkeypatch.setenv("GITHUB_OUTPUT", str(forge.outputs))
    assert forge.run("tags") == (0, "\n", "")
    assert forge.outputs.read_text() == "tags=\n"


@pytest.mark.parametrize("mode", ["tags", "fix-forward"])
def test_a_listing_that_fails_is_never_an_empty_answer(forge: Forge, mode: str) -> None:
    """Red by name, with nothing said or stated as a list."""
    forge.monkeypatch.setenv("GITHUB_OUTPUT", str(forge.outputs))
    status, out, err = forge.run(mode)
    assert (status, out) == (1, "")
    assert err == (
        f"HTTP 502\n{COMMAND}: gh api repos/o/r/releases --paginate --slurp exited 1\n"
    )
    assert not forge.outputs.exists()


@pytest.mark.parametrize(
    "item",
    [
        pytest.param({"draft": False, "prerelease": False}, id="no-tag"),
        pytest.param(
            {"tag_name": "v1.0.0", "draft": True, "body": 1}, id="a-body-not-text"
        ),
    ],
)
def test_a_release_of_the_wrong_shape_is_refused_naming_the_listing(
    forge: Forge, item: dict[str, object]
) -> None:
    """The reader's reason names what was read."""
    forge.lists(item)
    with pytest.raises(findings.RefusedError) as refused:
        burn_records.releases(REPO)
    assert str(refused.value) == "repos/o/r/releases is not a string"


def test_a_mode_must_be_named(forge: Forge) -> None:
    """With no mode there is nothing to do: a usage error, and no read."""
    with pytest.raises(SystemExit) as ended:
        burn_records.main([])
    assert ended.value.code == support.USAGE
    assert forge.capfd.readouterr() == (
        "",
        (
            "usage: belt burn-records [-h] {tags,fix-forward} ...\n"
            "belt burn-records: error: the following arguments are required: mode\n"
        ),
    )
    assert not (forge.state / "calls").exists()


def test_the_repository_named_wins_over_the_runs_own(captured: Forge) -> None:
    """REPO names another repository, as the recorder reads it."""
    captured.monkeypatch.setenv("GITHUB_REPOSITORY", "o/another")
    captured.monkeypatch.setenv("REPO", REPO)
    assert captured.run("tags")[0] == 0


def test_the_marker_the_recorder_writes_is_read_as_a_burn(forge: Forge) -> None:
    """The marker and the pending line have one writer; both readers hold to it."""
    forge.monkeypatch.setenv("TAG", "v1.0.0")
    forge.monkeypatch.setenv("KIND", "burn")
    assert launcher.ended(lambda: record_draft.main([])) == 0
    forge.capfd.readouterr()
    written = forge.posted()["v1.0.0"]
    forge.lists(release("v1.0.1"), release("v1.0.0", written, draft=True))
    assert forge.run("tags") == (0, "v1.0.0\n", "")
    assert forge.run("fix-forward")[0] == 0
    assert forge.posted()["v1.0.0"] == written.replace(
        PENDING, "- Fixed forward in: v1.0.1"
    )


# What completes a record.
def test_fix_forward_completes_the_pending_burn_of_a_real_listing(
    captured: Forge,
) -> None:
    """v0.28.0 alone, by the lowest version above it, in that line alone."""
    assert captured.run("fix-forward") == (
        0,
        "burn-records: o/r@v0.28.0 fixed forward in v0.28.1\n",
        "",
    )
    before = body_of("v0.28.0")
    assert before.count(PENDING) == 1
    assert captured.posted() == {
        "v0.28.0": before.replace(PENDING, "- Fixed forward in: v0.28.1")
    }
    assert (captured.state / "calls").read_text().splitlines()[1:] == [
        "release edit v0.28.0 --repo o/r --notes-file -"
    ]


def test_versions_are_compared_as_numbers(forge: Forge) -> None:
    """v1.10.0 is above v1.9.0, and above v1.9.10 too."""
    forge.lists(burn("v1.9.0"), release("v1.10.0"), release("v1.9.10"))
    assert forge.run("fix-forward")[0] == 0
    assert list(forge.posted()) == ["v1.9.0"]
    assert "- Fixed forward in: v1.9.10\n" in forge.posted()["v1.9.0"]


def test_two_burns_in_a_row_are_fixed_by_the_one_release(forge: Forge) -> None:
    """Neither burn is the other's fix."""
    forge.lists(release("v1.0.2"), burn("v1.0.1"), burn("v1.0.0"))
    assert forge.run("fix-forward")[0] == 0
    done = BURNED.replace(PENDING, "- Fixed forward in: v1.0.2")
    assert forge.posted() == {"v1.0.1": done, "v1.0.0": done}


@pytest.mark.parametrize(
    "others",
    [
        pytest.param([], id="nothing"),
        pytest.param([release("v0.9.0")], id="a-lower-version"),
        pytest.param([release("v1.0.0")], id="its-own-version"),
        pytest.param([release("v1.0.1", draft=True)], id="a-draft"),
        pytest.param([release("v1.0.1", prerelease=True)], id="a-prerelease"),
        pytest.param([release("nightly-2.0.0")], id="no-version"),
        pytest.param([release("v1.0.1-rc.1")], id="a-suffix"),
    ],
)
def test_a_burn_with_nothing_published_above_it_stays_pending(
    forge: Forge, others: list[dict[str, object]]
) -> None:
    """Said, and not edited."""
    forge.lists(*others, burn("v1.0.0"))
    assert forge.run("fix-forward") == (
        0,
        "burn-records: o/r@v1.0.0 stays pending, nothing published above it\n",
        "",
    )
    assert forge.posted() == {}


def test_a_burn_that_stays_pending_does_not_stop_the_next(forge: Forge) -> None:
    """Every record is judged, whatever the one before it came to."""
    done = release("v3.0.0", "<!-- draft-record: burn -->\ndone\n", draft=True)
    forge.lists(done, burn("v2.0.0"), release("v1.0.1"), burn("v1.0.0"))
    assert forge.run("fix-forward") == (
        0,
        (
            "burn-records: o/r@v2.0.0 stays pending, nothing published above it\n"
            "burn-records: o/r@v1.0.0 fixed forward in v1.0.1\n"
        ),
        "",
    )
    assert list(forge.posted()) == ["v1.0.0"]


def test_a_burned_tag_that_is_no_version_stays_pending(forge: Forge) -> None:
    """Nothing is above a tag with no number."""
    forge.lists(release("v1.0.0"), burn("nightly"))
    status, out, _ = forge.run("fix-forward")
    assert status == 0
    assert out.startswith("burn-records: o/r@nightly stays pending")
    assert forge.posted() == {}


def test_nothing_pending_edits_nothing(forge: Forge) -> None:
    """A record already completed, and a rehearsal that quotes the line."""
    done = BURNED.replace(PENDING, "- Fixed forward in: v1.0.1")
    rehearsal = f"<!-- draft-record: rehearsal -->\n{PENDING}\n"
    forge.lists(
        release("v1.0.2"),
        release("v1.0.1", rehearsal, draft=True),
        release("v1.0.0", done, draft=True),
    )
    assert forge.run("fix-forward") == (0, "", "")
    assert forge.posted() == {}


def test_only_the_records_own_line_changes(forge: Forge) -> None:
    """The notes below the record may say the same words, and keep their CRLF."""
    text = f"{BURNED}{PENDING}\r\nlast\r\n".replace(f"{PENDING}\n", f"{PENDING}\r\n")
    forge.lists(release("v1.0.1"), release("v1.0.0", text, draft=True))
    assert forge.run("fix-forward")[0] == 0
    assert forge.posted()["v1.0.0"] == text.replace(
        PENDING, "- Fixed forward in: v1.0.1", 1
    )


def test_a_refused_edit_fails_by_name(captured: Forge) -> None:
    """The forge's refusal is the command's status."""
    (captured.state / "edit-refused").write_text("")
    assert captured.run("fix-forward") == (
        EDIT_REFUSED,
        "",
        (f"HTTP 403\n{COMMAND}: could not complete the record of o/r@v0.28.0\n"),
    )
