"""`belt audit-drafts` against a stubbed forge, in process (#597, #604, #2191).

Each row calls `main` with a stub `gh` first on PATH standing in for
GitHub: the org's repository listing, each repository's release
listing, and the visibility probe the walk creates and deletes. The
stub can be blind (it never lists the probe), refuse the probe, refuse
its delete, or refuse a listing, so every branch where the walk must
not believe what it reads is a row, each asserting its message. Each
row stands in a tree it makes that tracks security/identity.toml, the
canon-only guard's question (#2706), and one row a tree that does not.
Nothing here touches a real release.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from belt import audit_drafts, findings, launcher
from belt.release import forge
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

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
        """Install the stub over an org of one clean repository: the canon.

        The walk runs in a tree tracking the canon's identity declaration.
        """
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.tmp = tmp_path
        self.tree = tmp_path / "tree"
        (self.tree / "security").mkdir(parents=True)
        (self.tree / "security" / "identity.toml").write_text("")
        self.state = tmp_path / "state"
        (self.state / "releases" / OWNER).mkdir(parents=True)
        self.stubs = tmp_path / "stubs"
        self.stubs.mkdir()
        gh = self.stubs / "gh"
        gh.write_text(GH_STUB)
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
        self.git("init", "-q")
        self.git("add", "security/identity.toml")
        monkeypatch.chdir(self.tree)
        self.org([{"name": "canon"}])
        self.releases("canon", [])

    def git(self, *args: str) -> None:
        """Run git in the row's tree."""
        subprocess.run(["git", *args], cwd=self.tree, check=True)

    def no_gh(self) -> None:
        """Take gh off PATH, leaving git."""
        self.monkeypatch.setenv("PATH", support.git_only(self.tmp / "no-gh"))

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
        status = launcher.ended(lambda: audit_drafts.main([]))
        out, err = self.capfd.readouterr()
        return status, out, err

    def probe_left(self) -> bool:
        """Say whether the probe draft is still there.

        Returns:
            True when the walk left its probe behind.

        """
        return (self.state / "probe").exists()


@pytest.fixture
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
        '      "${ORG_PYTHON}" -I "${ORG_CANON_DIR}" record-draft\n'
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
        f"  gh api orgs/{OWNER}/repos --paginate --slurp exited 1\n"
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
    """One listing that errors is named; the walk is red."""
    walk.org([{"name": "canon"}, {"name": "edtf"}])
    status, out, err = walk.run()
    assert status == 1
    assert not out
    assert err.endswith(
        f"{TASK}: could not list edtf's releases — unreadable is never clean\n"
        f"  gh api repos/{OWNER}/edtf/releases --paginate --slurp exited 1\n"
    )


def test_an_unreadable_repository_does_not_hide_the_others(walk: Walk) -> None:
    """Every repository is judged: two unreadable and an old draft, all named.

    gh's own complaint about each failed listing reaches stderr too.
    """
    walk.org([{"name": "canon"}, {"name": "edtf"}, {"name": "stele"}, {"name": "x"}])
    walk.releases("canon", [draft("v1.24.0", dt.timedelta(days=3, hours=1))])
    walk.releases("x", [])
    status, out, err = walk.run()
    assert status == 1
    assert not out
    lines = [line for line in err.splitlines() if line != "HTTP 502"]
    assert lines[:5] == [
        f"{TASK}: could not list edtf's releases — unreadable is never clean",
        f"  gh api repos/{OWNER}/edtf/releases --paginate --slurp exited 1",
        f"{TASK}: could not list stele's releases — unreadable is never clean",
        f"  gh api repos/{OWNER}/stele/releases --paginate --slurp exited 1",
        f"{TASK}: 4 repo(s) walked, 1 draft(s) that explain nothing:",
    ], err
    assert lines[5] == "  canon@v1.24.0 — draft for 3d, no draft-record", err


def test_a_release_the_walk_cannot_read_is_never_clean(walk: Walk) -> None:
    """A listing entry with no creation time is unreadable, not young.

    The finding carries the reader's reason (#1676).
    """
    walk.org([{"name": "canon"}, {"name": "edtf"}])
    walk.releases("edtf", [{"tag_name": "v1.0.0", "draft": True}])
    status, _, err = walk.run()
    assert status == 1
    assert err.endswith(
        f"{TASK}: could not list edtf's releases — unreadable is never clean\n"
        f"  repos/{OWNER}/edtf/releases is not a string\n"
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


def test_every_missing_input_is_named_in_one_run(
    walk: Walk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No gh, no org and no probe repository: three refusals, one red."""
    walk.no_gh()
    monkeypatch.delenv("GITHUB_REPOSITORY_OWNER")
    monkeypatch.delenv("GITHUB_REPOSITORY")
    status, out, err = walk.run()
    assert status == 1
    assert not out
    assert err == (
        f"{TASK}: gh missing\n"
        f"{TASK}: GITHUB_REPOSITORY_OWNER: audit:drafts walks an org the"
        " environment names (#579) — Actions sets it; a local run exports it\n"
        f"{TASK}: cannot name the repository this audit runs from, so there is"
        " nowhere to prove draft visibility. Refusing to judge unproven.\n"
        "  GITHUB_REPOSITORY: Actions sets it; a local run exports it\n"
    )


@pytest.mark.usefixtures("walk")
def test_the_missing_inputs_are_one_group_named_for_the_walk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An input set to nothing is as missing as one not set."""
    monkeypatch.setenv("GITHUB_REPOSITORY_OWNER", "")
    monkeypatch.setenv("GITHUB_REPOSITORY", "")
    with pytest.RaisesGroup(findings.RefusedError, findings.RefusedError) as refused:
        audit_drafts.main([])
    assert refused.value.message == "the walk's inputs"


def test_no_gh_is_a_refusal(walk: Walk) -> None:
    """Without the forge's client there is nothing to walk with."""
    walk.no_gh()
    status, _, err = walk.run()
    assert status == 1
    assert err == f"{TASK}: gh missing\n"


# The readers, the probe and the walk one by one, in process (#1872).
ENDPOINT = "repos/example/canon/releases"


class Forge:
    """A stand-in for `forge.gh`: the calls it saw, one fixed answer."""

    def __init__(self, status: int, stdout: bytes) -> None:
        """Answer every call with this status and output."""
        self.status = status
        self.stdout = stdout
        self.calls: list[tuple[str, ...]] = []

    def gh(
        self, *args: str, capture: bool = True, stdin: bytes | None = None
    ) -> subprocess.CompletedProcess[bytes]:
        """Record the call; answer it.

        Returns:
            The fixed answer.

        """
        del capture, stdin
        self.calls.append(args)
        return subprocess.CompletedProcess(list(args), self.status, self.stdout, b"")


def answer(monkeypatch: pytest.MonkeyPatch, status: int, stdout: bytes) -> Forge:
    """Stand a Forge in for `forge.gh`.

    Returns:
        The stand-in.

    """
    stand_in = Forge(status, stdout)
    monkeypatch.setattr(forge, "gh", stand_in.gh)
    return stand_in


def test_a_listing_is_read_whole_every_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """One paginated, slurped call; every page's objects, in order."""
    stand_in = answer(monkeypatch, 0, b'[[{"a": 1}], [{"b": 2}, {"c": 3}]]')
    got = audit_drafts.listed(ENDPOINT)
    assert got == [{"a": 1}, {"b": 2}, {"c": 3}]
    assert stand_in.calls == [("api", ENDPOINT, "--paginate", "--slurp")]


@pytest.mark.parametrize(
    ("status", "stdout", "cause"),
    [
        pytest.param(
            1,
            b"",
            f"gh api {ENDPOINT} --paginate --slurp exited 1",
            id="the call failed",
        ),
        pytest.param(0, b"{}", f"{ENDPOINT} is not a list", id="not a list"),
        pytest.param(0, b"[1]", f"{ENDPOINT} is not a list", id="a page not a list"),
        pytest.param(0, b"[[1]]", f"{ENDPOINT} is not an object", id="an item"),
    ],
)
def test_an_unreadable_listing_is_blind_naming_it(
    monkeypatch: pytest.MonkeyPatch, status: int, stdout: bytes, cause: str
) -> None:
    """A reader's refusal names the endpoint in its own words."""
    answer(monkeypatch, status, stdout)
    with pytest.raises(findings.RefusedError) as blind:
        audit_drafts.listed(ENDPOINT)
    assert (str(blind.value), blind.value.status) == (cause, 1)


@pytest.mark.parametrize(
    "item",
    [
        pytest.param({"tag_name": "v1", "draft": True}, id="no creation time"),
        pytest.param(
            {"draft": True, "created_at": "2026-01-01T00:00:00Z"}, id="no tag"
        ),
        pytest.param(
            {"tag_name": "v1", "created_at": "2026-01-01T00:00:00Z", "body": 1},
            id="a body not text",
        ),
    ],
)
def test_a_release_of_the_wrong_shape_is_blind_naming_the_endpoint(
    monkeypatch: pytest.MonkeyPatch, item: dict[str, object]
) -> None:
    """The reader's reason names the listing."""

    def listed(_endpoint: str) -> list[dict[str, object]]:
        return [item]

    monkeypatch.setattr(audit_drafts, "listed", listed)
    with pytest.raises(findings.RefusedError) as blind:
        audit_drafts.releases("example/canon")
    assert str(blind.value) == f"{ENDPOINT} is not a string"


def test_a_creation_time_that_is_no_time_is_refused_in_its_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A string that ISO 8601 cannot read is the refusal, in the parser's words."""

    def listed(_endpoint: str) -> list[dict[str, object]]:
        return [{"tag_name": "v1", "draft": True, "created_at": "yesterday"}]

    monkeypatch.setattr(audit_drafts, "listed", listed)
    with pytest.raises(findings.RefusedError) as blind:
        audit_drafts.releases("example/canon")
    assert (str(blind.value), blind.value.subject, blind.value.status) == (
        "Invalid isoformat string: 'yesterday'",
        "",
        1,
    )


def test_the_probe_asks_for_a_marked_draft_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The create call, every argument: a draft, its name, its marked body."""
    calls: list[tuple[str, ...]] = []

    def api(what: str, *args: str, stdin: bytes | None = None) -> str:
        del stdin
        calls.append((what, *args))
        return "4242"

    def releases(_repo: str) -> list[audit_drafts.Release]:
        tag = calls[0][5].removeprefix("tag_name=")
        return [audit_drafts.Release(tag=tag, draft=True, created=0, recorded=True)]

    monkeypatch.setattr(forge, "api", api)

    def quietly(*_args: str) -> bool:
        return True

    monkeypatch.setattr(forge, "quietly", quietly)
    monkeypatch.setattr(audit_drafts, "releases", releases)
    audit_drafts.probe(PROBE_REPO, "20260102030405")
    tag = f"audit-visibility-probe-20260102030405-{os.getpid()}"
    assert calls == [
        (
            f"create the visibility probe in {PROBE_REPO}",
            f"repos/{PROBE_REPO}/releases",
            "-X",
            "POST",
            "-f",
            f"tag_name={tag}",
            "-f",
            "name=audit:drafts visibility probe",
            "-f",
            f"body={audit_drafts.PROBE_BODY}",
            "-F",
            "draft=true",
            "--jq",
            ".id",
        )
    ]


@pytest.mark.parametrize(
    ("fault", "said"),
    [
        pytest.param("blind", "this token cannot see draft releases.", id="not seen"),
        pytest.param(
            "delete-refused", "could not delete the visibility probe", id="not deleted"
        ),
    ],
)
def test_a_failed_probe_is_refused_in_its_words(
    walk: Walk, fault: str, said: str
) -> None:
    """Each way the probe fails raises a refusal carrying its finding (#2690)."""
    walk.switch(fault)
    with pytest.raises(findings.RefusedError) as blind:
        audit_drafts.probe(PROBE_REPO, "s")
    assert (str(blind.value), blind.value.status) == (said, 1)


def test_a_probe_that_cannot_be_made_is_two_refusals_in_order(walk: Walk) -> None:
    """The forge's refusal, then that visibility is unproven: one group."""
    walk.switch("probe-refused")
    with pytest.RaisesGroup(forge.RefusedError, findings.RefusedError) as refused:
        audit_drafts.probe(PROBE_REPO, "s")
    assert refused.value.message == "the visibility probe"
    said = [
        (type(each), str(each), each.status)
        for each in refused.value.exceptions
        if isinstance(each, findings.RefusedError)
    ]
    assert said == [
        (
            forge.RefusedError,
            f"could not create the visibility probe in {PROBE_REPO}",
            1,
        ),
        (
            findings.RefusedError,
            (
                "draft visibility is unproven, so no listing is believed and no"
                " count is reported. A number from a blind token is worse than no"
                " number."
            ),
            1,
        ),
    ]


def test_a_blind_token_says_all_of_it(walk: Walk) -> None:
    """The whole finding a filtered listing earns, word for word."""
    walk.switch("blind")
    assert launcher.ended(lambda: audit_drafts.probe(PROBE_REPO, "s")) == 1
    _out, err = walk.capfd.readouterr()
    tag = f"audit-visibility-probe-s-{os.getpid()}"
    assert err.splitlines() == [
        f"{TASK}: this token cannot see draft releases.",
        f"  The probe draft {PROBE_REPO}@{tag} was created and GitHub's own",
        "  release listing did not return it — the listing is being filtered, and",
        "  an empty listing from a filtered token is indistinguishable from a",
        "  clean org (#604). Refusing to report a count nobody could trust.",
        "  Fix the token grant (Contents: read on every audited repository), not",
        "  this check: no permission bit is a proof of visibility, so there is",
        "  nothing here to loosen.",
    ]


@pytest.mark.parametrize(
    "listing",
    [
        pytest.param(
            [draft("v1.0.0", dt.timedelta(days=9), "notes")], id="another draft"
        ),
        pytest.param(None, id="a listing that errors"),
    ],
)
def test_only_the_probe_itself_is_a_sighting(
    walk: Walk, listing: list[dict[str, object]] | None
) -> None:
    """Another draft, or a listing that errors, never proves visibility.

    gh's own complaint about the failed listing goes to stderr first.
    """
    walk.switch("blind")
    walk.releases("canon", listing)
    assert launcher.ended(lambda: audit_drafts.probe(PROBE_REPO, "s")) == 1
    _out, err = walk.capfd.readouterr()
    blind = f"{TASK}: this token cannot see draft releases."
    assert blind in err.splitlines(), err


def test_a_blind_listing_is_asked_three_times_two_pauses_between(
    walk: Walk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read-after-write hygiene: a pause between attempts, none after the last."""
    pauses: list[float] = []
    monkeypatch.setattr(audit_drafts, "PAUSE", 0.5)
    monkeypatch.setattr(audit_drafts, "time", SimpleNamespace(sleep=pauses.append))
    walk.switch("blind")
    with pytest.raises(findings.RefusedError):
        audit_drafts.probe(PROBE_REPO, "s")
    assert pauses == [0.5, 0.5]


ENUMERATE = "could not enumerate the org's repositories — no population, no audit"


@pytest.mark.parametrize(
    ("repos", "said"),
    [
        pytest.param(
            None,
            (
                ENUMERATE,
                (f"gh api orgs/{OWNER}/repos --paginate --slurp exited 1",),
            ),
            id="unreadable",
        ),
        pytest.param(
            [],
            (
                (
                    "the org listing named zero repositories — the walk is broken,"
                    " not the org"
                ),
                (),
            ),
            id="empty",
        ),
        pytest.param(
            [{"fork": False}],
            (ENUMERATE, (f"{OWNER} is not a string",)),
            id="unnamed",
        ),
    ],
)
def test_a_population_it_cannot_take_names_the_org(
    walk: Walk,
    repos: list[dict[str, object]] | None,
    said: tuple[str, tuple[str, ...]],
) -> None:
    """Each refusal of the org listing raises, carrying why."""
    walk.org(repos)
    with pytest.raises(findings.RefusedError) as blind:
        audit_drafts.population(OWNER)
    assert (str(blind.value), blind.value.detail) == said


MOMENT = dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.UTC)


def at(moment: dt.datetime) -> str:
    """Write a moment as the forge writes it.

    Returns:
        ISO 8601, UTC, with a Z.

    """
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_the_probe_is_stamped_with_the_walk_moment(walk: Walk) -> None:
    """The probe's tag carries the moment to the second, then the pid."""
    walk.switch("blind")
    status = launcher.ended(lambda: audit_drafts.walk(OWNER, PROBE_REPO, MOMENT))
    _out, err = walk.capfd.readouterr()
    assert status == 1
    tag = f"audit-visibility-probe-20260102030405-{os.getpid()}"
    assert f"  The probe draft {PROBE_REPO}@{tag} was created" in err, err


def test_a_release_before_a_draft_does_not_end_the_repository(walk: Walk) -> None:
    """A published release listed first: the old draft after it is judged."""
    walk.releases(
        "canon",
        [
            {"tag_name": "v1.0.0", "draft": False, "created_at": at(MOMENT)},
            draft("v1.1.0", dt.timedelta(days=3, hours=1), "notes"),
        ],
    )
    status, _out, err = walk.run()
    assert status == 1
    assert "  canon@v1.1.0 — draft for 3d, no draft-record\n" in err, err


def test_each_draft_is_counted(walk: Walk) -> None:
    """Two recorded and two in flight are two of each, not one."""
    marked = "<!-- draft-record: burn -->"
    walk.releases(
        "canon",
        [
            draft("v1.0.0", dt.timedelta(days=40), marked),
            draft("v1.1.0", dt.timedelta(days=30), marked),
            draft("v1.2.0", dt.timedelta(hours=2)),
            draft("v1.3.0", dt.timedelta(hours=1)),
        ],
    )
    status, out, err = walk.run()
    assert status == 0, err
    assert out == (
        f"{TASK}: visibility proven in {PROBE_REPO}, 1 repo(s) walked,"
        " 4 draft(s): 2 recorded, 2 in flight\n"
    )


def test_a_draft_exactly_a_day_old_is_still_in_flight(walk: Walk) -> None:
    """The grace includes its last second."""
    walk.releases(
        "canon",
        [
            {
                "tag_name": "v1.0.0",
                "draft": True,
                "created_at": at(MOMENT - dt.timedelta(seconds=audit_drafts.GRACE)),
            }
        ],
    )
    status = audit_drafts.walk(OWNER, PROBE_REPO, MOMENT)
    out, err = walk.capfd.readouterr()
    assert status == 0, err
    assert out.endswith("1 draft(s): 0 recorded, 1 in flight\n"), out


@pytest.mark.usefixtures("walk")
def test_the_count_is_flushed_as_it_is_printed(
    flushed: Callable[[], support.Flushed],
) -> None:
    """The walk's one line reaches the log before anything after it."""
    out = flushed()
    assert audit_drafts.main([]) == 0
    assert out.at[-1:] == [out.getvalue()]
    assert out.getvalue().startswith(f"{TASK}: visibility proven in {PROBE_REPO}")


def test_the_help_names_the_command_and_what_it_does(
    walk: Walk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` is argparse's, for `belt audit-drafts`, the docstring's head."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        audit_drafts.main(["--help"])
    out, _err = walk.capfd.readouterr()
    assert ended.value.code == 0
    assert out == (
        "usage: belt audit-drafts [-h]\n\n"
        "Every draft release org-wide explains itself, or the walk says which.\n\n"
        "options:\n  -h, --help  show this help message and exit\n"
    )


@pytest.mark.usefixtures("walk")
def test_the_walk_is_timed_in_utc(monkeypatch: pytest.MonkeyPatch) -> None:
    """The command hands the walk an aware moment, in UTC."""
    moments: list[dt.datetime] = []

    def record(_owner: str, _repo: str, now: dt.datetime) -> int:
        moments.append(now)
        return 0

    monkeypatch.setattr(audit_drafts, "walk", record)
    assert audit_drafts.main([]) == 0
    assert [m.tzinfo for m in moments] == [dt.UTC]


def test_a_tree_that_is_not_the_canon_skips(walk: Walk) -> None:
    """No tracked identity declaration: the task's skip line, and 0."""
    walk.git("rm", "-q", "--cached", "security/identity.toml")
    status, out, err = walk.run()
    assert (status, out, err) == (
        0,
        "audit:drafts: no tracked security/identity.toml, not the canon, skipped\n",
        "",
    )
    assert not walk.probe_left()
