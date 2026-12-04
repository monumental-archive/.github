"""`belt audit-drafts` against a stubbed forge, in process (#597, #604, #2191).

Each row calls `main` with a stub `gh` first on PATH standing in for
GitHub: the org's repository listing, each repository's release
listing, and the visibility probe the walk creates and deletes. The
stub can be blind (it never lists the probe), refuse the probe, refuse
its delete, or refuse a listing, so every branch where the walk must
not believe what it reads is a row, each asserting its message. Nothing
here touches a real release.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import audit_drafts
from belt.testing.typed_pytest import fixture

if TYPE_CHECKING:
    from pathlib import Path

    from tests import support

TASK = "audit:drafts"
OWNER = "example"
PROBE_REPO = "example/canon"
# The forge. Its state is files under ${STATE}: repos.json (the org
# listing's one page; absent refuses it), releases/<repo>.json (a
# repository's one page; absent refuses it), and the switches blind,
# probe-refused and delete-refused. The probe is kept in probe while it
# lives, and listed as a draft of the probe repository unless blind.
GH_STUB = """#!/usr/bin/env bash
set -uo pipefail
[[ ${1:-} == api ]] || { echo "gh stub: refusing '$*'" >&2; exit 1; }
shift
endpoint="" method=GET tag=""
while (($#)); do
  case $1 in
    -X) method=$2; shift ;;
    -f) [[ $2 != tag_name=* ]] || tag=${2#tag_name=}; shift ;;
    -F | --jq) shift ;;
    -*) ;;
    *) endpoint=$1 ;;
  esac
  shift
done
case "${method} ${endpoint}" in
  "POST repos/${PROBE_REPO}/releases")
    if [[ -f ${STATE}/probe-refused ]]; then
      printf 'HTTP/2.0 403 Forbidden\\r\\nx-github-request-id: ABCD\\r\\n\\r\\n'
      exit 1
    fi
    printf '%s' "${tag}" > "${STATE}/probe"
    printf 'HTTP/2.0 201 Created\\r\\n\\r\\n4242\\n'
    ;;
  "DELETE repos/${PROBE_REPO}/releases/4242")
    [[ ! -f ${STATE}/delete-refused ]] || exit 1
    rm -f "${STATE}/probe"
    ;;
  "GET orgs/${OWNER}/repos")
    [[ -f ${STATE}/repos.json ]] || { echo "HTTP 502" >&2; exit 1; }
    printf '[%s]' "$(cat "${STATE}/repos.json")"
    ;;
  GET\\ repos/*/releases)
    page=${STATE}/releases/${endpoint#repos/}
    page=${page%/releases}.json
    [[ -f ${page} ]] || { echo "HTTP 502" >&2; exit 1; }
    printf '[%s' "$(cat "${page}")"
    if [[ ${endpoint} == "repos/${PROBE_REPO}/releases" && -f ${STATE}/probe
      && ! -f ${STATE}/blind ]]; then
      printf ',[{"tag_name":"%s","draft":true,"created_at":"%s","body":"x"}]' \\
        "$(cat "${STATE}/probe")" "2026-01-01T00:00:00Z"
    fi
    printf ']'
    ;;
  *) echo "gh stub: refusing ${method} ${endpoint}" >&2; exit 1 ;;
esac
"""


def iso(ago: dt.timedelta) -> str:
    """Name a moment this long before now, as the forge writes it.

    Returns:
        The moment in ISO 8601, UTC, with a Z.

    """
    moment = dt.datetime.now(dt.UTC) - ago
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def draft(tag: str, ago: dt.timedelta, body: str | None = "") -> dict[str, object]:
    """Describe one draft release.

    Returns:
        The release as the listing carries it.

    """
    return {"tag_name": tag, "draft": True, "created_at": iso(ago), "body": body}


class Walk:
    """One row's org, forge and captured output."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        env: support.Env,
    ) -> None:
        """Install the stub over an org of one clean repository: the canon."""
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.state = tmp_path / "state"
        (self.state / "releases" / OWNER).mkdir(parents=True)
        self.stubs = tmp_path / "stubs"
        self.stubs.mkdir()
        gh = self.stubs / "gh"
        gh.write_text(GH_STUB, encoding="utf-8")
        gh.chmod(0o755)
        home = tmp_path / "home"
        home.mkdir()
        for name, value in env(home).items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("PATH", f"{self.stubs}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("STATE", str(self.state))
        monkeypatch.setenv("PROBE_REPO", PROBE_REPO)
        monkeypatch.setenv("OWNER", OWNER)
        monkeypatch.setenv("GITHUB_REPOSITORY", PROBE_REPO)
        monkeypatch.setenv("GITHUB_REPOSITORY_OWNER", OWNER)
        monkeypatch.setenv("MISE_TASK_NAME", TASK)
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.setattr(sys, "argv", ["audit-drafts"])
        monkeypatch.setattr(audit_drafts, "PAUSE", 0.0)
        self.org([{"name": "canon"}])
        self.releases("canon", [])

    def org(self, repos: list[dict[str, object]] | None) -> None:
        """Set the org listing; None refuses it."""
        page = self.state / "repos.json"
        if repos is None:
            page.unlink(missing_ok=True)
        else:
            page.write_text(json.dumps(repos))

    def releases(self, repo: str, listing: list[dict[str, object]] | None) -> None:
        """Set a repository's release listing; None refuses it."""
        page = self.state / "releases" / OWNER / f"{repo}.json"
        if listing is None:
            page.unlink(missing_ok=True)
        else:
            page.write_text(json.dumps(listing))

    def switch(self, name: str) -> None:
        """Turn one of the forge's faults on."""
        (self.state / name).write_text("")

    def run(self) -> tuple[int, str, str]:
        """Walk.

        Returns:
            The status, stdout and stderr.

        """
        status = audit_drafts.main([])
        out, err = self.capfd.readouterr()
        return status, out, err

    def probe_left(self) -> bool:
        """Say whether the probe draft is still there.

        Returns:
            True when the walk left its probe behind.

        """
        return (self.state / "probe").exists()


@fixture
def walk(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
) -> Walk:
    """Give each row its own org.

    Returns:
        The row's Walk.

    """
    return Walk(tmp_path, monkeypatch, capfd, env)


def test_a_clean_org_states_what_it_examined(walk: Walk) -> None:
    """Green names its population; recorded and young drafts are no finding."""
    walk.org([
        {"name": "canon"},
        {"name": "edtf", "archived": False, "fork": False},
        {"name": "old", "archived": True},
        {"name": "theirs", "fork": True},
    ])
    walk.releases(
        "edtf",
        [
            draft("v1.3.3", dt.timedelta(days=40), "<!-- draft-record: burn -->"),
            draft("v1.4.0", dt.timedelta(hours=2), None),
            {
                "tag_name": "v1.2.0",
                "draft": False,
                "created_at": iso(dt.timedelta(days=90)),
            },
        ],
    )
    status, out, err = walk.run()
    assert status == 0, err
    assert out == (
        f"{TASK}: visibility proven in {PROBE_REPO}, 2 repo(s) walked,"
        " 2 draft(s): 1 recorded, 1 in flight\n"
    )
    assert not walk.probe_left()


def test_an_old_draft_with_no_record_is_reported_never_deleted(walk: Walk) -> None:
    """The finding names each draft on its own line and how to record it.

    A list in the message would reach the log as one line of escaped
    newlines (#2326); each draft is a detail line (#597).
    """
    walk.releases(
        "canon",
        [
            draft("v1.24.0", dt.timedelta(days=3, hours=1), "notes only"),
            draft("v1.25.0", dt.timedelta(days=1, hours=1), None),
        ],
    )
    status, out, err = walk.run()
    assert status == 1
    assert not out
    assert err == (
        f"{TASK}: 1 repo(s) walked, 2 draft(s) that explain nothing:\n"
        "  canon@v1.24.0 — draft for 3d, no draft-record\n"
        "  canon@v1.25.0 — draft for 1d, no draft-record\n"
        "  a draft nobody can classify by looking is why this check exists (#597).\n"
        "  Record it — do not delete it: the draft is the only artifact of a\n"
        "  failed attempt other than run logs, which expire at 90 days.\n"
        f"    REPO={OWNER}/<repo> TAG=<vX.Y.Z> KIND=burn \\\n"
        "      RUN_URL=<the run that burned it> \\\n"
        '      "${ORG_PYTHON}" -I "${ORG_CANON_DIR}/belt" record-draft\n'
    )
    assert "\\n" not in err


def test_a_blind_token_refuses_to_report_a_count(walk: Walk) -> None:
    """A listing that drops the probe is filtered; nothing it says is believed."""
    walk.switch("blind")
    status, out, err = walk.run()
    assert status == 1
    assert not out
    assert err.startswith(f"{TASK}: this token cannot see draft releases.\n")
    assert f"  The probe draft {PROBE_REPO}@audit-visibility-probe-" in err
    assert "  nothing here to loosen.\n" in err
    assert "remove it by hand" not in err
    assert not walk.probe_left()


def test_a_blind_token_whose_probe_stays_says_both(walk: Walk) -> None:
    """Blindness is reported first, and the residue with it."""
    walk.switch("blind")
    walk.switch("delete-refused")
    status, _, err = walk.run()
    assert status == 1
    assert err.startswith(f"{TASK}: this token cannot see draft releases.\n")
    assert err.endswith(
        "  The probe draft could not be deleted either — remove it by hand:\n"
        f"    gh api -X DELETE repos/{PROBE_REPO}/releases/4242\n"
    )
    assert walk.probe_left()


def test_a_probe_that_will_not_delete_is_red(walk: Walk) -> None:
    """Seen but left behind: the residue is named, with how to remove it."""
    walk.switch("delete-refused")
    status, out, err = walk.run()
    assert status == 1
    assert not out
    assert err.startswith(f"{TASK}: could not delete the visibility probe\n")
    assert err.endswith(
        " (release id 4242).\n"
        "  It carries a draft-record marker, so it will not be reported as\n"
        "  unexplained residue — but residue is what it is. Delete it:\n"
        f"    gh api -X DELETE repos/{PROBE_REPO}/releases/4242\n"
    )


def test_a_probe_that_cannot_be_made_proves_nothing(walk: Walk) -> None:
    """The forge's refusal is named, then why no count follows."""
    walk.switch("probe-refused")
    status, out, err = walk.run()
    assert status == 1
    assert not out
    assert err == (
        f"{TASK}: could not create the visibility probe in {PROBE_REPO}\n"
        "  HTTP/2.0 403 Forbidden\n"
        "  x-github-request-id: ABCD\n"
        f"{TASK}: draft visibility is unproven, so no listing is believed and"
        " no count is reported. A number from a blind token is worse than no"
        " number.\n"
        "  The token needs Contents: read and write on the audited repositories\n"
        "  — read to see drafts at all, write to make the one that proves it.\n"
        "  slsa.yml carries the environment-scoped AUDIT_TOKEN for this.\n"
    )


def test_an_unreadable_org_is_no_population(walk: Walk) -> None:
    """The org listing errored: there is nothing to judge."""
    walk.org(None)
    status, _, err = walk.run()
    assert status == 1
    assert err.endswith(
        f"{TASK}: could not enumerate the org's repositories — no population,"
        " no audit\n"
    )


def test_an_org_of_nothing_walkable_is_a_broken_walk(walk: Walk) -> None:
    """Archived repositories and forks are not walked; none left is red."""
    walk.org([{"name": "old", "archived": True}, {"name": "theirs", "fork": True}])
    status, _, err = walk.run()
    assert status == 1
    assert err.endswith(
        f"{TASK}: the org listing named zero repositories — the walk is broken,"
        " not the org\n"
    )


def test_an_unreadable_repository_is_never_clean(walk: Walk) -> None:
    """One listing that errors stops the walk by name."""
    walk.org([{"name": "canon"}, {"name": "edtf"}])
    status, out, err = walk.run()
    assert status == 1
    assert not out
    assert err.endswith(
        f"{TASK}: could not list edtf's releases — unreadable is never clean\n"
    )


def test_a_release_the_walk_cannot_read_is_never_clean(walk: Walk) -> None:
    """A listing entry with no creation time is unreadable, not young."""
    walk.org([{"name": "canon"}, {"name": "edtf"}])
    walk.releases("edtf", [{"tag_name": "v1.0.0", "draft": True}])
    status, _, err = walk.run()
    assert status == 1
    assert err.endswith(
        f"{TASK}: could not list edtf's releases — unreadable is never clean\n"
    )


@pytest.mark.parametrize(
    ("unset", "message"),
    [
        (
            "GITHUB_REPOSITORY_OWNER",
            (
                "GITHUB_REPOSITORY_OWNER: audit:drafts walks an org the environment"
                " names (#579) — Actions sets it; a local run exports it\n"
            ),
        ),
        (
            "GITHUB_REPOSITORY",
            (
                "cannot name the repository this audit runs from, so there is"
                " nowhere to prove draft visibility. Refusing to judge unproven.\n"
                "  GITHUB_REPOSITORY: Actions sets it; a local run exports it\n"
            ),
        ),
    ],
    ids=["no-org", "no-probe-repository"],
)
def test_the_walk_needs_its_org_and_its_probe_repository(
    walk: Walk, monkeypatch: pytest.MonkeyPatch, unset: str, message: str
) -> None:
    """Neither is guessed: an unnamed input is a refusal before any call."""
    monkeypatch.delenv(unset)
    status, out, err = walk.run()
    assert status == 1
    assert not out
    assert err == f"{TASK}: {message}"
    assert not walk.probe_left()


def test_no_gh_is_a_refusal(walk: Walk, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the forge's client there is nothing to walk with."""
    monkeypatch.setenv("PATH", str(walk.state))
    status, _, err = walk.run()
    assert status == 1
    assert err == f"{TASK}: gh missing\n"
