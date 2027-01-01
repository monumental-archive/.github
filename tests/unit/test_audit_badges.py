"""audit:badges asks every issuer one way (#1621, #1633; in the package since #2191).

The walk is `belt audit-badges` (belt/audit_badges.py), called in
process in a tree the row makes and tracks (the canon's identity
declaration and its floors) against stub `gh` and `curl` on PATH, and
ended as the launcher ends a command: a missing input is the one
refusal (#2706), written by `launcher.ended`.
The stub org holds two repositories, `alpha` then `beta`, each wearing
one shield. The stub `curl` answers each question with a planted status
and body, keeps curl's own `-f` (a non-2xx answer is exit 22 and no
output) and `-w`, and logs the User-Agent of every request.

The defect that made the Scorecard rows: the scorecard read was
`curl -sf … | jq`, so a 404 (the API holds nothing for the repository)
left the pipeline non-zero and errexit ended the task one line above
the finding written for exactly that answer. Measured on canon audit run
44595395692: the last line was stele's workflow shield, then `ERROR task
failed`, no finding, and every repository after stele unchecked.

The rows: a 404 is the "shield over nothing" finding and the walk goes
on to `beta`; a 503 is a question unanswered; a 200 below its floor and
a 200 above it read as before, asked by the identified client. One row
holds the canon-only guard: a tree that tracks no identity declaration
skips.
"""

import base64
import datetime as dt
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from belt import (
    audit_badges,
    clock,
    decoded,
    findings,
    identity,
    launcher,
    pinned,
    tracked,
)
from tests.support import shared as support
from tests.support.answering import answering

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import standins

# The two legs that ask: the project's JSON, then its shield.
ASKS = 2

OWNER = "monumental-archive"
# The moment the belt's clock is stopped at, and every head is dated from.
NOW = dt.datetime(2026, 12, 5, 12, tzinfo=dt.UTC)
PROJECT = f"https://api.scorecard.dev/projects/github.com/{OWNER}"
UA = f"User-Agent: {OWNER}/.github audit:badges"
# The canon's identity declaration, as security/identity.toml states it:
# the owner and the five shield prefixes the walk reads.
IDENTITY = f"""owner = "{OWNER}"
repo = ".github"
shield-scorecard = "{PROJECT}"
shield-actions = "https://github.com/{OWNER}"
shield-ghcr = "https://img.shields.io/badge/ghcr.io-monumental--archive%2F"
shield-codecov = "https://codecov.io/gh/{OWNER}"
shield-codecov-api = "https://api.codecov.io/api/v2/github/{OWNER}/repos"
"""
UNREAD = "the issuer's answer could not be read: "
NOT_OBJECT = "the answer is not an object"

# The org's repository list and each README: the two markers around one
# shield, as fix:badges renders it, or the row's planted `readme.md`.
# The shield is the row's SHIELD with @REPO@ standing for the repository
# asked about. A row's `gh.answers` lines (`<path glob>\t<status>\t
# <output>`) answer first; anything else (.badge-states) is absent.
GH_STUB = """#!/usr/bin/env bash
printf '%s\\037' "$@" >> "${STUBS}/gh.argv"
printf '\\036' >> "${STUBS}/gh.argv"
if [[ -f ${STUBS}/gh.answers ]]; then
  while IFS=$'\\t' read -r path rc out; do
    if [[ $2 == ${path} ]]; then
      [[ -z ${out} ]] || printf '%s\\n' "${out}"
      exit "${rc}"
    fi
  done < "${STUBS}/gh.answers"
fi
case "$2" in
  orgs/*/repos) printf 'alpha\\nbeta\\n' ;;
  repos/*/readme)
    r="${2%/readme}"
    if [[ -f ${STUBS}/readme.md ]]; then
      sed "s|@REPO@|${r##*/}|g" "${STUBS}/readme.md" | base64 | tr -d '\\n'
      exit 0
    fi
    printf '<!-- badges:begin -->\\n[![s](%s)](x)\\n<!-- badges:end -->\\n' \\
      "${SHIELD//@REPO@/${r##*/}}" | base64 | tr -d '\\n'
    ;;
  repos/*/commits/*) printf 'abc1234\\t%s\\n' "${HEAD_AT}" ;;
  repos/*/contents/*) exit 1 ;;
  repos/*) echo main ;;
  *) exit 1 ;;
esac
"""

# curl as the task calls it: the URL is the last argument, `-f` fails a
# non-2xx answer with no output, `-w '\\n%{http_code}'` appends the code,
# and `-D <file>` writes the status line and the planted `<name>.headers`.
CURL_STUB = """#!/usr/bin/env bash
printf '%s\\037' "$@" >> "${STUBS}/curl.argv"
printf '\\036' >> "${STUBS}/curl.argv"
url="" fail="" write="" ua="" dump=""
while (($#)); do
  case "$1" in
    -f | -sf) fail=1 ;;
    -w) write=1 && shift ;;
    -H) ua="$2" && shift ;;
    -D) dump="$2" && shift ;;
    --retry | --retry-delay | --max-time) shift ;;
    -*) ;;
    *) url="$1" ;;
  esac
  shift
done
echo "${url} ${ua}" >> "${STUBS}/curl.log"
name="${url%\\?fresh=*}"
name="${name##*/}"
code=$(cat "${STUBS}/${name}.code")
if [[ -n ${dump} ]]; then
  printf 'HTTP/2 %s\\r\\n' "${code}" > "${dump}"
  [[ ! -f ${STUBS}/${name}.headers ]] || cat "${STUBS}/${name}.headers" >> "${dump}"
  printf '\\r\\n' >> "${dump}"
fi
if [[ -n ${fail} && ${code} -ge 400 ]]; then
  exit 22
fi
cat "${STUBS}/${name}.body"
[[ -z ${write} ]] || printf '\\n%s' "${code}"
"""


@dataclass(frozen=True)
class Done:
    """One run of the walk: its status and what it printed."""

    returncode: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class Tools:
    """The fixtures every planted run takes."""

    env: support.Env
    monkeypatch: pytest.MonkeyPatch
    capfd: pytest.CaptureFixture[str]
    store: standins.Store


@pytest.fixture
def tools(
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Tools:
    """Hand a planted run the fixtures it takes.

    Returns:
        The four, together.

    """
    return Tools(env, monkeypatch, capfd, store)


class Planted:
    """A planted canon and org, alpha then beta, each wearing one shield.

    The belt's clock is stopped at NOW, when each head was committed
    unless the row says how long before.
    """

    def __init__(
        self,
        tmp_path: Path,
        tools: Tools,
    ) -> None:
        """Plant the identity declaration, the floors and the stub tools."""
        self.monkeypatch = tools.monkeypatch
        self.capfd = tools.capfd
        tmp = tmp_path
        self.tree = tmp / "tree"
        (self.tree / "security").mkdir(parents=True)
        (self.tree / "security" / "identity.toml").write_text(IDENTITY)
        (self.tree / "security" / "scorecard-floors.txt").write_text(
            "alpha 5.0\nbeta 5.0\n"
        )
        self.make_env = tools.env
        self.env = self.make_env(
            tmp,
            GITHUB_REPOSITORY_OWNER=OWNER,
            STUBS=str(tmp / "stubs"),
            SHIELD=f"{PROJECT}/@REPO@/badge",
        )
        tracked = ["security/identity.toml", "security/scorecard-floors.txt"]
        for argv in (["init", "-q"], ["add", *tracked]):
            subprocess.run(["git", *argv], cwd=self.tree, env=self.env, check=True)
        self.stubs = tmp / "stubs"
        bindir = tmp / "bin"
        self.stubs.mkdir()
        for name, text in (("gh", GH_STUB), ("curl", CURL_STUB)):
            tools.store.plant(bindir / name, text)
        self.env["PATH"] = f"{bindir}:{self.env['PATH']}"
        self.monkeypatch.setattr(clock, "now", lambda: NOW)
        self.head(0)

    def head(self, seconds_ago: int) -> None:
        """Commit each repository's head `seconds_ago` before NOW."""
        self.env["HEAD_AT"] = str(int(NOW.timestamp()) - seconds_ago)

    def org(
        self, alpha: tuple[int, str], beta: tuple[int, str], suffix: str = ""
    ) -> None:
        """Plant what the issuer answers about each repository.

        A lone surrogate in a body is the byte it escapes.
        """
        for name, (code, text) in (("alpha", alpha), ("beta", beta)):
            stub = self.stubs / f"{name}{suffix}"
            stub.with_name(f"{stub.name}.code").write_text(str(code))
            stub.with_name(f"{stub.name}.body").write_text(
                text, errors="surrogateescape"
            )

    def run_audit(self) -> Done:
        """Run the walk in process, in the planted tree, as the task names it.

        Ended as the launcher ends it, so a refusal is its finding.

        Returns:
            Its status and what it printed.

        """
        self.enter()
        self.capfd.readouterr()
        status = launcher.ended(lambda: audit_badges.main([]))
        said = self.capfd.readouterr()
        return Done(status, said.out, said.err)

    def enter(self) -> None:
        """Stand in the planted tree with its environment, as the task runs."""
        self.monkeypatch.setattr(identity, "ROOT", self.tree)
        for name, value in self.env.items():
            self.monkeypatch.setenv(name, value)
        self.monkeypatch.setenv("MISE_TASK_NAME", "audit:badges")
        self.monkeypatch.setenv("ORG_FINDINGS", "")
        self.monkeypatch.chdir(self.tree)

    def calls(self, tool: str) -> list[list[str]]:
        """Read the arguments of each call the walk made to a stub tool.

        Returns:
            One argument list per call, in order.

        """
        text = (self.stubs / f"{tool}.argv").read_text()
        return [call.split("\x1f")[:-1] for call in text.split("\x1e")[:-1]]

    def headers(self, name: str, *lines: str) -> None:
        """Plant the response headers the issuer sends about one name."""
        text = "".join(f"{line}\r\n" for line in lines)
        (self.stubs / f"{name}.headers").write_text(text)

    def verdict(
        self, code: int, stdout: list[str], first_red: str = "", asks: int = 2
    ) -> None:
        """Run the audit; assert its exit, its notes and its first red line."""
        done = self.run_audit()
        assert done.returncode == code, done.stderr
        for line in stdout:
            assert line in done.stdout.splitlines()
        if first_red:
            assert done.stderr.splitlines()[0] == first_red
        # Asked through `ask`: each issuer was asked, and by the
        # identified client, never a bare curl.
        log = (self.stubs / "curl.log").read_text().splitlines()
        assert len(log) == asks
        for line in log:
            assert UA in line


@pytest.fixture
def planted_state(
    tmp_path: Path,
    tools: Tools,
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, tools)


class ScorecardRead(Planted):
    """The Scorecard leg (#1621)."""

    def asked_identified(self) -> None:
        """Assert every Scorecard request carried the identifying client."""
        log = (self.stubs / "curl.log").read_text().splitlines()
        got = [line.split(" ", 1)[0] for line in log]
        expected = [f"{PROJECT}/alpha", f"{PROJECT}/beta"]
        assert got == expected
        for line in log:
            assert UA in line


@pytest.fixture
def scorecard_read(
    tmp_path: Path,
    tools: Tools,
) -> ScorecardRead:
    """Give each row its own ScorecardRead.

    Returns:
        The row's ScorecardRead.

    """
    return ScorecardRead(tmp_path, tools)


def test_404_is_a_shield_over_nothing_and_the_walk_goes_on(
    scorecard_read: ScorecardRead,
) -> None:
    """No result for alpha: its finding is named and beta still read."""
    scorecard_read.org((404, ""), (200, '{"score": 5.1}'))
    done = scorecard_read.run_audit()
    assert done.returncode == 1, done.stderr
    assert "audit:badges: beta: scorecard 5.1 (floor 5.0)" in done.stdout
    assert done.stderr.splitlines()[0] == (
        "audit:badges: shield defects: alpha(scorecard: issuer returned"
        " no score — a shield over nothing)"
    )


def test_a_status_that_is_not_utf8_is_shown_escaped(
    scorecard_read: ScorecardRead,
) -> None:
    """The status curl writes out is read whatever its bytes: unanswered."""
    scorecard_read.org((503, "down"), (200, '{"score": 5.1}'))
    (scorecard_read.stubs / "alpha.code").write_bytes(b"\xff")
    done = scorecard_read.run_audit()
    assert done.returncode == 1, done.stderr
    assert done.stderr.splitlines()[0] == (
        "audit:badges: shield defects: alpha(scorecard: api.scorecard.dev,"
        " about alpha, did not answer — HTTP \\xff, a question unanswered,"
        " not an absence)"
    )


def test_503_is_a_question_unanswered(scorecard_read: ScorecardRead) -> None:
    """An outage is never reported as a missing score."""
    scorecard_read.org((503, "down"), (200, '{"score": 5.1}'))
    done = scorecard_read.run_audit()
    assert done.returncode == 1, done.stderr
    assert "audit:badges: beta: scorecard 5.1 (floor 5.0)" in done.stdout
    assert done.stderr.splitlines()[0] == (
        "audit:badges: shield defects: alpha(scorecard: api.scorecard.dev,"
        " about alpha, did not answer — HTTP 503, a question unanswered,"
        " not an absence)"
    )


def test_200_below_the_floor_is_a_regression(scorecard_read: ScorecardRead) -> None:
    """A score under its floor reds as before, asked identified."""
    scorecard_read.org((200, '{"score": 4.2}'), (200, '{"score": 5.1}'))
    done = scorecard_read.run_audit()
    assert done.returncode == 1, done.stderr
    assert done.stderr.splitlines()[0] == (
        "audit:badges: shield defects: alpha(scorecard: 4.2 below floor"
        " 5.0 — regression)"
    )
    scorecard_read.asked_identified()


def test_200_above_the_floor_reads_clean(scorecard_read: ScorecardRead) -> None:
    """Scores at or above their floors: green, asked identified."""
    scorecard_read.org((200, '{"score": 5.0}'), (200, '{"score": 5.1}'))
    done = scorecard_read.run_audit()
    assert done.returncode == 0, done.stderr
    expected = [
        "audit:badges: alpha: scorecard 5.0 (floor 5.0)",
        "audit:badges: beta: scorecard 5.1 (floor 5.0)",
        "audit:badges: 2 shield(s) checked, all agree with their issuers",
    ]
    assert done.stdout.splitlines() == expected
    scorecard_read.asked_identified()


DEFECTS = "audit:badges: shield defects: "
UNANSWERED = "did not answer — HTTP 503, a question unanswered, not an absence)"
PAGES = "https://pages.example"


def entry(repo: str, **fields: object) -> str:
    """Write the Best Practices entry for one repository, as the API serves it.

    Returns:
        The project JSON, its repo_url naming the repository.

    """
    bound = {"id": 1, "repo_url": f"https://github.com/{OWNER}/{repo}"}
    return json.dumps(bound | fields)


class BestPracticesRead(Planted):
    """The Best Practices badge leg, asked through `ask` (#1633)."""

    def __init__(
        self,
        tmp_path: Path,
        tools: Tools,
    ) -> None:
        """Wear the passing badge, whose id the stub reads as the repo."""
        super().__init__(tmp_path, tools)
        self.env["SHIELD"] = "https://www.bestpractices.dev/projects/@REPO@/badge"
        self.ok = (200, entry("beta", badge_percentage_0=100))


@pytest.fixture
def best_practices_read(
    tmp_path: Path,
    tools: Tools,
) -> BestPracticesRead:
    """Give each row its own BestPracticesRead.

    Returns:
        The row's BestPracticesRead.

    """
    return BestPracticesRead(tmp_path, tools)


def test_404_names_the_missing_project(best_practices_read: BestPracticesRead) -> None:
    """No entry: the finding the leg already words; beta still read."""
    best_practices_read.org((404, ""), best_practices_read.ok, ".json")
    best_practices_read.verdict(
        1,
        ["audit:badges: beta: bestpractices beta passing"],
        f"{DEFECTS}alpha(bestpractices: issuer returned nothing for project alpha)",
    )


def test_best_practices_read_503_is_a_question_unanswered(
    best_practices_read: BestPracticesRead,
) -> None:
    """An outage is never reported as a missing project."""
    best_practices_read.org((503, "down"), best_practices_read.ok, ".json")
    best_practices_read.verdict(
        1,
        ["audit:badges: beta: bestpractices beta passing"],
        f"{DEFECTS}alpha(bestpractices: bestpractices.dev, about project alpha,"
        f" {UNANSWERED}",
    )


def test_200_is_read_for_its_verdict(best_practices_read: BestPracticesRead) -> None:
    """Passing entries bound to their wearers read clean."""
    best_practices_read.org(
        (200, entry("alpha", badge_percentage_0=100)), best_practices_read.ok, ".json"
    )
    best_practices_read.verdict(
        0,
        [
            "audit:badges: alpha: bestpractices alpha passing",
            "audit:badges: beta: bestpractices beta passing",
        ],
    )


@pytest.mark.parametrize("shield", ["badge", "baseline"])
def test_the_entry_is_asked_past_the_shared_cache(
    best_practices_read: BestPracticesRead, shield: str
) -> None:
    """Each entry is asked at a key the cache never held (#2084).

    Red when planted: dropping `?${fresh}` from either leg's ask
    leaves the planted URL bare.
    """
    best_practices_read.env["SHIELD"] = (
        f"https://www.bestpractices.dev/projects/@REPO@/{shield}"
    )
    (best_practices_read.stubs / "curl.log").unlink(missing_ok=True)
    best_practices_read.org(best_practices_read.ok, best_practices_read.ok, ".json")
    best_practices_read.run_audit()
    log = (best_practices_read.stubs / "curl.log").read_text()
    asked = [line.split(" ", 1)[0] for line in log.splitlines()]
    assert len(asked) == ASKS
    for url in asked:
        assert re.search(
            r"^https://www\.bestpractices\.dev/projects/(alpha|beta)"
            r"\.json\?fresh=[0-9]+$",
            url,
        )


class BaselineRead(Planted):
    """The OSPS Baseline leg, asked through `ask` (#1633)."""

    def __init__(
        self,
        tmp_path: Path,
        tools: Tools,
    ) -> None:
        """Wear the Baseline shield on the same entry."""
        super().__init__(tmp_path, tools)
        self.env["SHIELD"] = "https://www.bestpractices.dev/projects/@REPO@/baseline"
        self.ok = (200, entry("beta", achieved_baseline_1_at="2026-01-01"))


@pytest.fixture
def baseline_read(
    tmp_path: Path,
    tools: Tools,
) -> BaselineRead:
    """Give each row its own BaselineRead.

    Returns:
        The row's BaselineRead.

    """
    return BaselineRead(tmp_path, tools)


def test_baseline_read_404_names_the_missing_project(
    baseline_read: BaselineRead,
) -> None:
    """No entry: the finding the leg already words; beta still read."""
    baseline_read.org((404, ""), baseline_read.ok, ".json")
    baseline_read.verdict(
        1,
        ["audit:badges: beta: OSPS Baseline level 1 achieved"],
        f"{DEFECTS}alpha(baseline: issuer returned nothing for project alpha)",
    )


def test_baseline_read_503_is_a_question_unanswered(
    baseline_read: BaselineRead,
) -> None:
    """An outage is never reported as a missing project."""
    baseline_read.org((503, "down"), baseline_read.ok, ".json")
    baseline_read.verdict(
        1,
        ["audit:badges: beta: OSPS Baseline level 1 achieved"],
        f"{DEFECTS}alpha(baseline: bestpractices.dev, about project alpha,"
        f" {UNANSWERED}",
    )


def test_200_is_read_for_its_level(baseline_read: BaselineRead) -> None:
    """Achieved levels read clean, each by its own number."""
    alpha = entry(
        "alpha", achieved_baseline_1_at="2026-01-01", achieved_baseline_2_at="x"
    )
    baseline_read.org((200, alpha), baseline_read.ok, ".json")
    baseline_read.verdict(
        0,
        [
            "audit:badges: alpha: OSPS Baseline level 2 achieved",
            "audit:badges: beta: OSPS Baseline level 1 achieved",
        ],
    )


class LevelShieldRead(Planted):
    """The level shield's published document, asked through `ask` (#1633)."""

    def __init__(
        self,
        tmp_path: Path,
        tools: Tools,
    ) -> None:
        """Wear a shields endpoint over a document named for the repo."""
        super().__init__(tmp_path, tools)
        self.env["SHIELD"] = (
            "https://img.shields.io/endpoint?url=https%3A%2F%2Fpages.example%2F@REPO@.json"
        )
        self.ok = (200, '{"schemaVersion": 1, "label": "slsa", "message": "L3"}')


@pytest.fixture
def level_shield_read(
    tmp_path: Path,
    tools: Tools,
) -> LevelShieldRead:
    """Give each row its own LevelShieldRead.

    Returns:
        The row's LevelShieldRead.

    """
    return LevelShieldRead(tmp_path, tools)


def test_404_is_a_shield_over_nothing(level_shield_read: LevelShieldRead) -> None:
    """No document: the finding the leg already words; beta still read."""
    level_shield_read.org((404, ""), level_shield_read.ok, ".json")
    level_shield_read.verdict(
        1,
        ["audit:badges: beta: level shield slsa L3 published and live"],
        f"{DEFECTS}alpha(level-shield: published judgment {PAGES}/alpha.json"
        " unreadable — the badge renders nothing)",
    )


def test_level_shield_read_503_is_a_question_unanswered(
    level_shield_read: LevelShieldRead,
) -> None:
    """An outage is never reported as an unpublished judgment."""
    level_shield_read.org((503, "down"), level_shield_read.ok, ".json")
    level_shield_read.verdict(
        1,
        ["audit:badges: beta: level shield slsa L3 published and live"],
        f"{DEFECTS}alpha(level-shield: {PAGES}/alpha.json {UNANSWERED}",
    )


def test_200_is_read_for_its_shield(level_shield_read: LevelShieldRead) -> None:
    """A live endpoint document reads clean, by its label and message."""
    level_shield_read.org(level_shield_read.ok, level_shield_read.ok, ".json")
    level_shield_read.verdict(
        0,
        [
            "audit:badges: alpha: level shield slsa L3 published and live",
            "audit:badges: beta: level shield slsa L3 published and live",
        ],
    )


STALE = ("age: 43302", "cache-control: public, max-age=600")
PAST = "answered from a cache 42702 seconds past its lifetime"
# release-lab's Scorecard answer in the first audit after #1649: a 200
# with a dated result, 45495 s past `max-age=600`.
AGED = ("age: 45495", "cache-control: max-age=600")
OLD = ("age: 700000", "cache-control: max-age=600")
WEEK = "answered from a cache 700000 seconds old, older than the audit's week"
NOT_ANSWERED = ", a question unanswered, not an absence)"
# Codecov's branch route, as it answered for .github's main (#1668).
COVERED = (
    '{"name": "main",'
    ' "head_commit": {"commitid": "abc1234", "totals": {"coverage": 90.5}}}'
)
CODECOV = f"https://codecov.io/gh/{OWNER}/@REPO@/graph/badge.svg"

# Each leg that asks an issuer: its shield, the suffix its question's
# last path component carries, how `unanswered` names the issuer for
# alpha, a 200 body it judges clean for a repository, and its note.
type Leg = tuple[str, str, str, str, Callable[[str], str], Callable[[str], str]]
LEGS: tuple[Leg, ...] = (
    (
        "scorecard",
        f"{PROJECT}/@REPO@/badge",
        "",
        "api.scorecard.dev, about alpha,",
        lambda _r: '{"score": 5.0}',
        lambda r: f"audit:badges: {r}: scorecard 5.0 (floor 5.0)",
    ),
    (
        "bestpractices",
        "https://www.bestpractices.dev/projects/@REPO@/badge",
        ".json",
        "bestpractices.dev, about project alpha,",
        lambda r: entry(r, badge_percentage_0=100),
        lambda r: f"audit:badges: {r}: bestpractices {r} passing",
    ),
    (
        "baseline",
        "https://www.bestpractices.dev/projects/@REPO@/baseline",
        ".json",
        "bestpractices.dev, about project alpha,",
        lambda r: entry(r, achieved_baseline_1_at="2026-01-01"),
        lambda r: f"audit:badges: {r}: OSPS Baseline level 1 achieved",
    ),
    (
        "level-shield",
        "https://img.shields.io/endpoint?url=https%3A%2F%2Fpages.example%2F@REPO@.json",
        ".json",
        f"{PAGES}/alpha.json",
        lambda _r: '{"schemaVersion": 1, "label": "slsa", "message": "L3"}',
        lambda r: f"audit:badges: {r}: level shield slsa L3 published and live",
    ),
    (
        "reuse",
        "https://api.reuse.software/badge/@REPO@",
        "",
        "api.reuse.software",
        lambda _r: '{"status": "compliant"}',
        lambda r: f"audit:badges: {r}: reuse compliant",
    ),
    (
        "doi",
        "https://zenodo.org/badge/DOI/10.5281/@REPO@.svg",
        "",
        "doi.org, about 10.5281/alpha,",
        lambda _r: "",
        lambda r: f"audit:badges: {r}: DOI resolves",
    ),
    (
        "crates",
        "https://img.shields.io/crates/v/@REPO@",
        "",
        "crates.io, about alpha,",
        lambda _r: "{}",
        lambda r: f"audit:badges: {r}: crate {r} exists",
    ),
    (
        "npm",
        "https://img.shields.io/npm/v/@REPO@",
        "",
        "the npm registry",
        lambda _r: "{}",
        lambda r: f"audit:badges: {r}: npm package exists",
    ),
    (
        "codecov",
        CODECOV,
        "",
        "Codecov, about alpha's main,",
        lambda _r: '{"branch": "main"}',
        lambda r: f"audit:badges: {r}: codecov holds 90.5% for {r} at abc1234",
    ),
)


class StaleAnswer(Planted):
    """What an answer's cache age costs depends on what it says (#1649).

    An absence has to be the issuer's current word, so a stale one is a
    question unanswered (Scorecard served stele a 404 with `age: 43302`
    against `max-age=600`). A presence is judged on its content whatever
    its cache age, up to the audit's own week.
    """

    def plant(
        self, suffix: str, body: Callable[[str], str], headers: tuple[str, ...]
    ) -> None:
        """Plant both repositories' answers, and Codecov's branch route."""
        self.org((200, body("alpha")), (200, body("beta")), suffix)
        for name in ("alpha", "beta"):
            self.headers(f"{name}{suffix}", *headers)
        (self.stubs / "main.code").write_text("200")
        (self.stubs / "main.body").write_text(COVERED)
        self.headers("main", *headers)


@pytest.fixture
def stale_answer(
    tmp_path: Path,
    tools: Tools,
) -> StaleAnswer:
    """Give each row its own StaleAnswer.

    Returns:
        The row's StaleAnswer.

    """
    return StaleAnswer(tmp_path, tools)


def test_a_stale_404_is_a_question_unanswered(stale_answer: StaleAnswer) -> None:
    """The measured stale 404 names the cache, never an absence."""
    stale_answer.org((404, ""), (200, '{"score": 5.1}'))
    stale_answer.headers("alpha", *STALE)
    stale_answer.verdict(
        1,
        ["audit:badges: beta: scorecard 5.1 (floor 5.0)"],
        f"{DEFECTS}alpha(scorecard: api.scorecard.dev, about alpha, did not"
        f" answer — HTTP 404, {PAST}{NOT_ANSWERED}",
    )


@pytest.mark.parametrize(
    ("alpha", "code", "said"),
    [
        ("5.0", 0, ""),
        ("4.2", 1, f"{DEFECTS}alpha(scorecard: 4.2 below floor 5.0 — regression)"),
    ],
)
def test_a_stale_200_is_judged_on_its_score(
    stale_answer: StaleAnswer, alpha: str, code: int, said: str
) -> None:
    """A dated result past `max-age` passes or fails on its score."""
    (stale_answer.stubs / "curl.log").unlink(missing_ok=True)
    stale_answer.org((200, f'{{"score": {alpha}}}'), (200, '{"score": 5.1}'))
    stale_answer.headers("alpha", *AGED)
    stale_answer.headers("beta", *AGED)
    beta = "audit:badges: beta: scorecard 5.1 (floor 5.0)"
    stale_answer.verdict(code, [beta], said)


@pytest.mark.parametrize(
    "lines", [OLD, ("age: 700000", "cache-control: max-age=31536000")]
)
def test_an_answer_older_than_the_week_is_unanswered(
    stale_answer: StaleAnswer, lines: tuple[str, str]
) -> None:
    """Past the audit's own period, whatever `max-age` says."""
    (stale_answer.stubs / "curl.log").unlink(missing_ok=True)
    stale_answer.org((200, '{"score": 5.0}'), (200, '{"score": 5.1}'))
    stale_answer.headers("alpha", *lines)
    stale_answer.verdict(
        1,
        ["audit:badges: beta: scorecard 5.1 (floor 5.0)"],
        f"{DEFECTS}alpha(scorecard: api.scorecard.dev, about alpha, did"
        f" not answer — HTTP 200, {WEEK}{NOT_ANSWERED}",
    )


def test_the_scorecard_note_names_its_result_date(stale_answer: StaleAnswer) -> None:
    """The result's own date is printed beside the score, not judged."""
    dated = '{"score": 5.0, "date": "2026-11-18T18:00:22Z"}'
    stale_answer.org((200, dated), (200, '{"score": 5.1}'))
    stale_answer.verdict(
        0,
        [
            "audit:badges: alpha: scorecard 5.0 (floor 5.0, result of 2026-11-18)",
            "audit:badges: beta: scorecard 5.1 (floor 5.0)",
        ],
    )


@pytest.mark.parametrize(
    "lines",
    [
        ("age: 100", "cache-control: max-age=600"),
        # s-maxage is the shared cache's lifetime and wins over max-age.
        ("age: 700", "cache-control: max-age=600, s-maxage=1000"),
        ("age: 43302",),
        ("cache-control: max-age=600",),
        (),
    ],
)
def test_fresh_or_headerless_answers_read_as_today(
    stale_answer: StaleAnswer, lines: tuple[str, str] | tuple[str] | tuple[()]
) -> None:
    """Within its lifetime, or with no claim either way: read as today."""
    absent = (
        f"{DEFECTS}alpha(scorecard: issuer returned no score — a shield over nothing)"
    )
    beta = "audit:badges: beta: scorecard 5.1 (floor 5.0)"
    (stale_answer.stubs / "curl.log").unlink(missing_ok=True)
    stale_answer.org((404, ""), (200, '{"score": 5.1}'))
    stale_answer.headers("alpha", *lines)
    stale_answer.headers("beta", *lines)
    stale_answer.verdict(1, [beta], absent)


@pytest.mark.parametrize(
    ("shield", "suffix", "body", "note"),
    [
        pytest.param(shield, suffix, body, note, id=leg)
        for leg, shield, suffix, _who, body, note in LEGS
    ],
)
def test_every_leg_judges_a_stale_presence(
    stale_answer: StaleAnswer,
    shield: str,
    suffix: str,
    body: Callable[[str], str],
    note: Callable[[str], str],
) -> None:
    """Each leg reads a 200 past `max-age` on its content."""
    (stale_answer.stubs / "curl.log").unlink(missing_ok=True)
    stale_answer.env["SHIELD"] = shield
    stale_answer.plant(suffix, body, AGED)
    asks = 2
    stale_answer.verdict(0, [note("alpha"), note("beta")], asks=asks)


@pytest.mark.parametrize("row", [pytest.param(row, id=str(row[0])) for row in LEGS])
def test_every_leg_reads_the_week_bound(
    row: Leg,
    stale_answer: StaleAnswer,
) -> None:
    """Each leg sends an answer older than the week to `unanswered`."""
    leg, shield, suffix, who, body, _note = row
    (stale_answer.stubs / "curl.log").unlink(missing_ok=True)
    stale_answer.env["SHIELD"] = shield
    stale_answer.plant(suffix, body, OLD)
    said = f"({leg}: {who} did not answer — HTTP 200, {WEEK}{NOT_ANSWERED}"
    beta = said.replace("alpha", "beta")
    stale_answer.verdict(1, [], f"{DEFECTS}alpha{said} beta{beta}")


def test_codecov_stale_empty_branch_is_unanswered(stale_answer: StaleAnswer) -> None:
    """No coverage in a stale branch answer is an absence: unanswered."""
    stale_answer.env["SHIELD"] = CODECOV
    stale_answer.plant("", lambda _r: "", ())
    (stale_answer.stubs / "main.body").write_text('{"name": "main"}')
    stale_answer.headers("main", *STALE)
    said = (
        "(codecov: Codecov, about alpha's main, did not answer"
        f" — HTTP 200, {PAST}{NOT_ANSWERED}"
    )
    beta = said.replace("alpha", "beta")
    stale_answer.verdict(1, [], f"{DEFECTS}alpha{said} beta{beta}")


def both(said: str) -> str:
    """Build the defects line naming alpha and then beta.

    Returns:
        The line, beta's entry the same as alpha's by name.

    """
    return f"{DEFECTS}alpha{said} beta{said.replace('alpha', 'beta')}"


class CodecovRead(Planted):
    """One question to Codecov, its branch route (#1668).

    The stub's GitHub says each repository's default branch is `main`
    at `abc1234`, committed at NOW unless a row says.
    """

    def __init__(
        self,
        tmp_path: Path,
        tools: Tools,
    ) -> None:
        """Wear the Codecov shield."""
        super().__init__(tmp_path, tools)
        self.env["SHIELD"] = CODECOV

    def branch(self, code: int, text: str) -> None:
        """Plant what Codecov's branch route answers for `main`."""
        (self.stubs / "main.code").write_text(str(code))
        (self.stubs / "main.body").write_text(text)

    def asked(self) -> list[str]:
        """Read the URLs the audit asked, in order.

        Returns:
            One URL per request.

        """
        log = (self.stubs / "curl.log").read_text().splitlines()
        return [line.split(" ", 1)[0] for line in log]


@pytest.fixture
def codecov_read(
    tmp_path: Path,
    tools: Tools,
) -> CodecovRead:
    """Give each row its own CodecovRead.

    Returns:
        The row's CodecovRead.

    """
    return CodecovRead(tmp_path, tools)


def test_the_detail_route_is_never_asked(codecov_read: CodecovRead) -> None:
    """A 404 on /repos/<name> is not asked about; the branch is judged."""
    codecov_read.org(
        (404, '{"detail": "Not found."}'), (404, '{"detail": "Not found."}')
    )
    codecov_read.branch(200, COVERED)
    codecov_read.verdict(
        0,
        [
            "audit:badges: alpha: codecov holds 90.5% for alpha at abc1234",
            "audit:badges: beta: codecov holds 90.5% for beta at abc1234",
        ],
    )
    api = f"https://api.codecov.io/api/v2/github/{OWNER}/repos"
    expected = [f"{api}/alpha/branches/main", f"{api}/beta/branches/main"]
    assert codecov_read.asked() == expected


def test_a_branch_answer_the_loader_refuses_is_red_by_its_reason(
    codecov_read: CodecovRead,
) -> None:
    """A 200 that is no JSON names the loader's reason (#1676)."""
    codecov_read.branch(200, "not json")
    codecov_read.verdict(
        1, [], both(f"(codecov: {UNREAD}Expecting value: line 1 column 1 (char 0))")
    )


def test_branch_route_404_is_no_record(codecov_read: CodecovRead) -> None:
    """Codecov knows neither the repository nor the branch."""
    codecov_read.branch(404, '{"detail": "Not found."}')
    codecov_read.verdict(1, [], both("(codecov: issuer has no record of alpha)"))


def test_no_coverage_is_a_shield_reading_unknown(codecov_read: CodecovRead) -> None:
    """The branch is known and its head has no report."""
    codecov_read.branch(200, '{"name": "main", "head_commit": {"commitid": "abc1234"}}')
    codecov_read.verdict(
        1,
        [],
        both(
            "(codecov: no coverage report for alpha's main — the shield reads"
            " unknown; the gate stub must pass codecov-token)"
        ),
    )


def test_a_head_behind_the_forge_after_an_hour_is_stale(
    codecov_read: CodecovRead,
) -> None:
    """Codecov's head is not GitHub's, and GitHub's is an hour and a second old."""
    codecov_read.branch(200, COVERED.replace("abc1234", "0ld0000"))
    codecov_read.head(audit_badges.IN_FLIGHT + 1)
    codecov_read.verdict(
        1,
        [],
        both(
            "(codecov: stale — Codecov last heard about 0ld0000, main is at"
            " abc1234; the upload job is not running)"
        ),
    )


def test_a_head_behind_the_forge_within_the_hour_is_in_flight(
    codecov_read: CodecovRead,
) -> None:
    """An upload still in flight: the figure Codecov holds is noted."""
    codecov_read.branch(200, COVERED.replace("abc1234", "0ld0000"))
    codecov_read.verdict(
        0,
        [
            "audit:badges: alpha: codecov holds 90.5% for alpha at 0ld0000",
            "audit:badges: beta: codecov holds 90.5% for beta at 0ld0000",
        ],
    )


def test_codecov_read_503_is_a_question_unanswered(codecov_read: CodecovRead) -> None:
    """An outage is never reported as a missing record."""
    codecov_read.branch(503, "down")
    codecov_read.verdict(
        1,
        [],
        both(
            "(codecov: Codecov, about alpha's main, did not answer — HTTP 503,"
            " a question unanswered, not an absence)"
        ),
    )


class GhRead(Planted):
    """The legs GitHub answers, and the walk's own refusals (#2191).

    Each row plants what `gh` answers (`gh.answers`), and the README
    when the default one-shield block is not the point.
    """

    def answer(self, *lines: tuple[str, int, str]) -> None:
        """Plant what gh answers, first match wins, as path glob, status, output."""
        text = "".join(f"{path}\t{rc}\t{out}\n" for path, rc, out in lines)
        (self.stubs / "gh.answers").write_text(text)

    def readme(self, text: str) -> None:
        """Plant each repository's README, @REPO@ standing for its name."""
        (self.stubs / "readme.md").write_text(text)

    def wear(self, shield: str) -> None:
        """Wear one shield, linked to `x`, in the rendered block."""
        self.env["SHIELD"] = shield

    def without_curl(self) -> None:
        """Put the walk on a PATH with no curl: the stub gh and what it runs."""
        bindir = self.stubs.parent / "no-curl"
        bindir.mkdir()
        (bindir / "gh").symlink_to(self.stubs.parent / "bin" / "gh")
        for name in ("bash", "sed", "base64", "tr", "date"):
            (bindir / name).symlink_to(support.tool(name))
        self.env["PATH"] = support.git_only(bindir)

    def judged(self, code: int, out: list[str], red: str = "") -> Done:
        """Run the walk; assert its status, its notes and its first red line.

        Returns:
            The run.

        """
        done = self.run_audit()
        assert done.returncode == code, done.stderr
        for line in out:
            assert line in done.stdout.splitlines()
        if red:
            assert done.stderr.splitlines()[0] == red
        return done


@pytest.fixture
def gh_read(
    tmp_path: Path,
    tools: Tools,
) -> GhRead:
    """Give each row its own GhRead.

    Returns:
        The row's GhRead.

    """
    return GhRead(tmp_path, tools)


SHIELDS = "https://img.shields.io"
WORKFLOW = f"https://github.com/{OWNER}/@REPO@/actions/workflows/ci.yml/badge.svg"
GHCR = f"{SHIELDS}/badge/ghcr.io-monumental--archive%2F@REPO@-blue"
RELEASE = f"{SHIELDS}/github/v/release/{OWNER}/@REPO@"
LICENCE = f"{SHIELDS}/badge/licence-MIT%20OR%20Apache--2.0-blue"
STATIC = f"{SHIELDS}/badge/fuzzed-yes-green"
FULL = "%E2%97%8F"
EMPTY = "%E2%97%8B"
DOTS = f"{FULL}%20{FULL}%20{EMPTY}%20{FULL}%20{EMPTY}"
FAIR = f"{SHIELDS}/badge/fair--software.eu-{DOTS}-green"
RUNS = "repos/*/actions/workflows/*/runs*"

type GhLeg = tuple[str, list[tuple[str, int, str]], str, int]

# Each leg GitHub answers: its shield, what gh answers, then the line
# alpha's branch prints (a note for status 0, the defect for 1).
GH_LEGS: dict[str, GhLeg] = {
    "workflow-green": (
        WORKFLOW,
        [(RUNS, 0, "success")],
        "audit:badges: alpha: workflow ci.yml green on main",
        0,
    ),
    "workflow-red": (
        WORKFLOW,
        [(RUNS, 0, "failure")],
        "(workflow-shield: ci.yml latest completed run on main is failure)",
        1,
    ),
    "workflow-no-runs": (
        WORKFLOW,
        [(RUNS, 0, "")],
        (
            "(workflow-shield: ci.yml has no completed runs on main — a status"
            " badge over nothing)"
        ),
        1,
    ),
    "workflow-no-branch": (
        WORKFLOW,
        [("repos/*/alpha", 1, ""), ("repos/*/beta", 1, "")],
        "(workflow-shield: could not read alpha's default branch)",
        1,
    ),
    "ghcr-exists": (
        GHCR,
        [("orgs/*/packages/container/*", 0, "{}")],
        "audit:badges: alpha: ghcr package alpha exists",
        0,
    ),
    "ghcr-missing": (
        GHCR,
        [],
        "(ghcr: package 'alpha' does not exist in the org registry)",
        1,
    ),
    "release-published": (
        RELEASE,
        [("repos/*/releases/latest", 0, "{}")],
        "audit:badges: alpha: a published release stands behind the release shield",
        0,
    ),
    "release-none": (
        RELEASE,
        [("repos/*/releases/latest", 1, "")],
        "(release: shield worn, no published release)",
        1,
    ),
    "release-elsewhere": (
        f"{SHIELDS}/github/v/release/someone/@REPO@?sort=semver",
        [],
        "(release: the shield names someone/alpha, not this repository)",
        1,
    ),
    "licence-agrees": (
        LICENCE,
        [("repos/*/contents/LICENSES/*", 0, "{}")],
        "audit:badges: alpha: licence shield agrees with LICENSES/",
        0,
    ),
    "licence-missing": (
        LICENCE,
        [("repos/*/contents/LICENSES/MIT.txt", 0, "{}")],
        (
            "(licence: shield names Apache-2.0, and the tree carries no LICENSES/"
            " text for it)"
        ),
        1,
    ),
    "licence-unnamed": (
        f"{SHIELDS}/badge/license-%28OR%29-blue",
        [],
        "(licence: the shield names no SPDX identifier)",
        1,
    ),
    "fair-agrees": (
        FAIR,
        [("repos/*/contents/CITATION.cff", 0, "{}")],
        "audit:badges: alpha: fair-software dots agree with the evidence",
        0,
    ),
    "fair-disagrees": (
        FAIR,
        [],
        (
            f"(fair-software: dots {FULL}%20{FULL}%20{EMPTY}%20{FULL}%20{EMPTY}"
            " disagree with the repo's own evidence"
            f" {FULL}%20{FULL}%20{EMPTY}%20{EMPTY}%20{EMPTY})"
        ),
        1,
    ),
    # The dots are everything between the label and the last `-`.
    "fair-dots-hyphenated": (
        f"{SHIELDS}/badge/fair--software.eu-A-B-green",
        [],
        (
            "(fair-software: dots A-B disagree with the repo's own evidence"
            f" {FULL}%20{FULL}%20{EMPTY}%20{EMPTY}%20{EMPTY})"
        ),
        1,
    ),
    "fair-label-twice": (
        f"{SHIELDS}/badge/fair--software.eu-A-fair--software.eu-B-green",
        [],
        (
            "(fair-software: dots A-fair--software.eu-B disagree with the repo's"
            f" own evidence {FULL}%20{FULL}%20{EMPTY}%20{EMPTY}%20{EMPTY})"
        ),
        1,
    ),
    # Operators are not identifiers, and an opening bracket is a space.
    "licence-operators": (
        f"{SHIELDS}/badge/licence-(MIT%20AND%20X%20WITH%20Y-blue",
        [],
        (
            "(licence: shield names MIT X Y, and the tree carries no LICENSES/"
            " text for it)"
        ),
        1,
    ),
    "static-stands": (
        STATIC,
        [("repos/*/contents/x", 0, "{}")],
        "audit:badges: alpha: static shield stands on x",
        0,
    ),
    "static-not-in-tree": (
        STATIC,
        [],
        f"(static shield links x, which is not in the tree: {STATIC})",
        1,
    ),
    "unrecognised": (
        "https://example.com/badge.svg",
        [],
        "(unrecognised shield — nobody is checking it: https://example.com/badge.svg)",
        1,
    ),
}


@pytest.mark.parametrize("row", list(GH_LEGS.values()), ids=list(GH_LEGS))
def test_every_gh_leg_says_its_branch(gh_read: GhRead, row: GhLeg) -> None:
    """Each leg GitHub answers: its note when clean, its defect when not."""
    shield, answers, said, code = row
    gh_read.wear(shield)
    gh_read.answer(*answers)
    if code == 0:
        gh_read.judged(0, [said, said.replace("alpha", "beta")])
    else:
        gh_read.judged(1, [], both(said))


@pytest.mark.parametrize(
    ("target", "said"),
    [
        (
            "",
            (
                "(static shield links to nothing — it must link the file in this"
                f" repository that enforces it: {STATIC})"
            ),
        ),
        (
            "https://elsewhere.example/x",
            (
                "(static shield links outside the repository — it must link the file"
                f" in this tree that enforces it: {STATIC})"
            ),
        ),
    ],
)
def test_a_static_shield_must_link_its_own_tree(
    gh_read: GhRead, target: str, said: str
) -> None:
    """The link is the claim's enforcer; nothing, or another host, is red."""
    gh_read.readme(f"<!-- badges:begin -->\n[![s]({STATIC})]({target})\n")
    gh_read.judged(1, [], both(said))


def test_a_static_link_drops_its_fragment_and_dot(gh_read: GhRead) -> None:
    """`./x#part` is the file `x`."""
    gh_read.readme(f"<!-- badges:begin -->\n[![s]({STATIC})](./x#part)\n")
    gh_read.answer(("repos/*/contents/x", 0, "{}"))
    gh_read.judged(0, ["audit:badges: alpha: static shield stands on x"])


def test_codecov_reads_the_branch_the_badge_names(gh_read: GhRead) -> None:
    """A badge naming a branch is asked about that branch, not the default."""
    gh_read.wear(f"https://codecov.io/gh/{OWNER}/@REPO@/branch/dev/graph/badge.svg")
    (gh_read.stubs / "dev.code").write_text("200")
    (gh_read.stubs / "dev.body").write_text(COVERED)
    gh_read.judged(0, ["audit:badges: alpha: codecov holds 90.5% for alpha at abc1234"])


@pytest.mark.parametrize(
    ("answers", "said"),
    [
        (
            [("repos/*/alpha", 1, ""), ("repos/*/beta", 1, "")],
            "(codecov: could not read alpha's default branch from GitHub)",
        ),
        (
            [("repos/*/commits/*", 1, "")],
            "(codecov: could not read alpha's main head from GitHub)",
        ),
    ],
)
def test_codecov_needs_the_forges_branch_and_head(
    gh_read: GhRead, answers: list[tuple[str, int, str]], said: str
) -> None:
    """What GitHub cannot say is named, never judged."""
    gh_read.wear(CODECOV)
    gh_read.answer(*answers)
    (gh_read.stubs / "main.code").write_text("200")
    (gh_read.stubs / "main.body").write_text(COVERED)
    gh_read.judged(1, [], both(said))


def test_declared_states_are_reported_by_name(gh_read: GhRead) -> None:
    """Pending and exemplary are named; any other line claims nothing."""
    states = "# a comment\nreuse pending\nfuzz exemplary\nother  maybe\n\n"
    encoded = base64.b64encode(states.encode()).decode()
    gh_read.answer(("repos/*/contents/.badge-states", 0, encoded))
    gh_read.org((200, '{"score": 5.0}'), (200, '{"score": 5.0}'))
    done = gh_read.judged(
        0,
        [
            "audit:badges: alpha: reuse pending a human step (declared)",
            "audit:badges: alpha: fuzz exemplary, no data by construction (declared)",
        ],
    )
    assert "other" not in done.stdout


@pytest.mark.parametrize(
    ("readme", "said"),
    [
        (
            "[![s](x)](y)\n",
            (
                "(badge block not machine-rendered — no badges:begin marker;"
                " presence-blindness is only closed where fix:badges owns the block)"
            ),
        ),
        (
            "<!-- badges:begin -->\n<!-- [![s](x)](y) -->\n<!--\n[![s](z)](y)\n-->\n",
            (
                "(badge block rendered no shields — the derivation always emits the"
                " SLSA row, so this block is truncated or unparsable)"
            ),
        ),
    ],
)
def test_a_block_that_is_not_the_render_is_red(
    gh_read: GhRead, readme: str, said: str
) -> None:
    """No marker, or nothing live inside it (comments cut, one line or many)."""
    gh_read.readme(readme)
    gh_read.judged(1, [], both(said))


def test_defects_and_zero_shields_are_both_said(gh_read: GhRead) -> None:
    """No block rendered anywhere: each repository named, then the walk (#2500).

    A red walk never says the shields agree.
    """
    gh_read.readme("no block\n")
    done = gh_read.judged(
        1,
        [],
        both(
            "(badge block not machine-rendered — no badges:begin marker;"
            " presence-blindness is only closed where fix:badges owns the block)"
        ),
    )
    assert (
        "audit:badges: walked the org and checked zero shields — the walk is"
        " broken, not the org"
    ) in done.stderr.splitlines()
    assert done.stdout == ""


def test_a_shield_after_a_closed_comment_is_live(gh_read: GhRead) -> None:
    """A comment that opens and closes on one line hides only itself."""
    gh_read.readme(
        "<!-- badges:begin -->\n<!--\nold\n--> [![s](https://example.com/a)](y)\n"
    )
    gh_read.judged(
        1,
        [],
        both("(unrecognised shield — nobody is checking it: https://example.com/a)"),
    )


def test_a_repository_with_no_readme_asserts_nothing(gh_read: GhRead) -> None:
    """Named, and a walk that then checked nothing is broken, not quiet."""
    gh_read.answer(("repos/*/readme", 1, ""))
    gh_read.judged(
        1,
        [
            "audit:badges: alpha: no README, nothing asserted",
            "audit:badges: beta: no README, nothing asserted",
        ],
        "audit:badges: walked the org and checked zero shields — the walk is"
        " broken, not the org",
    )


def test_an_org_listing_gh_cannot_give_ends_the_walk(gh_read: GhRead) -> None:
    """No population is a refusal with gh's status, and nothing judged."""
    gh_read.answer(("orgs/*/repos", 4, ""))
    done = gh_read.judged(1, [])
    assert (done.stdout, done.stderr.splitlines()) == (
        "",
        [
            (
                "audit:badges: could not enumerate the org's repositories — no"
                " population, no audit"
            ),
            f"  gh api orgs/{OWNER}/repos exited 4",
        ],
    )


@pytest.mark.parametrize(
    ("floors", "score", "said"),
    [
        (
            "beta 5.0\n",
            "5.0",
            (
                "(scorecard: no floor in security/scorecard-floors.txt"
                " — an unfloored badge is unwatched)"
            ),
        ),
        (
            "alpha\nbeta 5.0\n",
            "5.0",
            (
                "(scorecard: no floor in security/scorecard-floors.txt"
                " — an unfloored badge is unwatched)"
            ),
        ),
    ],
)
def test_a_scorecard_shield_with_no_floor_is_unwatched(
    gh_read: GhRead, floors: str, score: str, said: str
) -> None:
    """Only alpha is unfloored."""
    (gh_read.tree / "security/scorecard-floors.txt").write_text(floors)
    gh_read.org((200, f'{{"score": {score}}}'), (200, f'{{"score": {score}}}'))
    gh_read.judged(1, [], f"{DEFECTS}alpha{said}")


@pytest.mark.parametrize(
    ("body", "said"),
    [
        (
            '{"score": 5.3}',
            (
                "audit:badges: alpha: scorecard 5.3 well above floor 5.0 — ratchet:"
                " raise the floor"
            ),
        ),
        (
            '{"score": 5.3, "date": "2026-11-18T18:00:22Z"}',
            (
                "audit:badges: alpha: scorecard 5.3 well above floor 5.0 — ratchet:"
                " raise the floor (result of 2026-11-18)"
            ),
        ),
        # The day is everything before the first `T`.
        (
            '{"score": 5.3, "date": "2026-11-18T18:00T1"}',
            (
                "audit:badges: alpha: scorecard 5.3 well above floor 5.0 — ratchet:"
                " raise the floor (result of 2026-11-18)"
            ),
        ),
    ],
)
def test_a_score_well_above_its_floor_asks_for_the_ratchet(
    gh_read: GhRead, body: str, said: str
) -> None:
    """0.3 above the floor is a note to raise it, dated when the result is."""
    gh_read.org((200, body), (200, '{"score": 5.0}'))
    gh_read.judged(0, [said])


@pytest.mark.parametrize(
    ("fields", "said"),
    [
        ({"badge_percentage_0": 99}, "(bestpractices: passing percentage below 100)"),
        (
            {"badge_percentage_0": 100, "lost_baseline_2_at": "x"},
            "(bestpractices: issuer records a LOST baseline)",
        ),
    ],
)
def test_a_best_practices_entry_short_of_passing_is_red(
    gh_read: GhRead, fields: dict[str, object], said: str
) -> None:
    """Below 100, or a lost baseline."""
    gh_read.wear("https://www.bestpractices.dev/projects/@REPO@/badge")
    gh_read.org(
        (200, entry("alpha", **fields)), (200, entry("beta", **fields)), ".json"
    )
    gh_read.judged(1, [], both(said))


@pytest.mark.parametrize("shield", ["badge", "baseline"])
def test_an_entry_bound_to_another_repository_is_red(
    gh_read: GhRead, shield: str
) -> None:
    """The entry's repo_url must be the wearer's (#1197)."""
    gh_read.wear(f"https://www.bestpractices.dev/projects/@REPO@/{shield}")
    bound: dict[str, object] = {"id": 1, "repo_url": "https://github.com/x/y"}
    stranger = json.dumps(bound)
    gh_read.org((200, stranger), (200, stranger), ".json")
    leg = "bestpractices" if shield == "badge" else "baseline"
    gh_read.judged(
        1,
        [],
        f"{DEFECTS}alpha({leg}: project 1's repo_url is https://github.com/x/y,"
        f" not https://github.com/{OWNER}/alpha, the repository wearing it)"
        f" beta({leg}: project 1's repo_url is https://github.com/x/y,"
        f" not https://github.com/{OWNER}/beta, the repository wearing it)",
    )


@pytest.mark.parametrize(
    ("fields", "said"),
    [
        ({}, "(baseline: shield worn but the issuer records no achieved level)"),
        (
            {"achieved_baseline_1_at": "x", "lost_baseline_1_at": "y"},
            "(baseline: issuer records a LOST level)",
        ),
    ],
)
def test_a_baseline_entry_with_no_standing_level_is_red(
    gh_read: GhRead, fields: dict[str, object], said: str
) -> None:
    """None achieved, or one lost."""
    gh_read.wear("https://www.bestpractices.dev/projects/@REPO@/baseline")
    gh_read.org(
        (200, entry("alpha", **fields)), (200, entry("beta", **fields)), ".json"
    )
    gh_read.judged(1, [], both(said))


def test_the_highest_achieved_level_is_named(gh_read: GhRead) -> None:
    """Level 3 over the others."""
    gh_read.wear("https://www.bestpractices.dev/projects/@REPO@/baseline")
    three = {f"achieved_baseline_{n}_at": "x" for n in (1, 2, 3)}
    gh_read.org((200, entry("alpha", **three)), (200, entry("beta", **three)), ".json")
    gh_read.judged(0, ["audit:badges: alpha: OSPS Baseline level 3 achieved"])


@pytest.mark.parametrize(
    ("shield", "answer", "said"),
    [
        (
            "https://api.reuse.software/badge/@REPO@",
            (200, '{"status": "non-compliant"}'),
            "(reuse: status 'non-compliant' is not compliant)",
        ),
        (
            "https://api.reuse.software/badge/@REPO@",
            (404, ""),
            "(reuse: alpha is not registered at api.reuse.software)",
        ),
        (
            "https://api.reuse.software/badge/@REPO@",
            (200, "{}"),
            "(reuse: status 'none' is not compliant)",
        ),
        (
            "https://img.shields.io/endpoint?url=https%3A%2F%2Fpages.example%2F@REPO@.json",
            (200, '{"message": "L3"}'),
            f"(level-shield: {PAGES}/alpha.json is not a shields endpoint document)",
        ),
        (
            "https://img.shields.io/endpoint?url=https%3A%2F%2Fpages.example%2F@REPO@.json",
            (200, '{"schemaVersion": 1}'),
            f"(level-shield: {PAGES}/alpha.json is not a shields endpoint document)",
        ),
        (
            "https://img.shields.io/endpoint?url=https%3A%2F%2Fpages.example%2F@REPO@.json",
            (200, '{"schemaVersion": 2}'),
            f"(level-shield: {PAGES}/alpha.json is not a shields endpoint document)",
        ),
        (
            "https://zenodo.org/badge/DOI/10.5281/@REPO@.svg",
            (404, ""),
            "(doi: 10.5281/alpha does not resolve)",
        ),
        (
            "https://img.shields.io/crates/v/@REPO@",
            (404, ""),
            "(crates: alpha not on crates.io)",
        ),
        (
            "https://img.shields.io/npm/v/@REPO@",
            (404, ""),
            "(npm: package not on the registry)",
        ),
    ],
)
def test_an_issuer_saying_no_is_red_by_leg(
    gh_read: GhRead, shield: str, answer: tuple[int, str], said: str
) -> None:
    """The issuer's own no, worded by its leg."""
    suffix = ".json" if "pages.example" in shield else ""
    gh_read.wear(shield)
    gh_read.org(answer, answer, suffix)
    gh_read.judged(1, [], both(said))


LEVEL = "https://img.shields.io/endpoint?url=https%3A%2F%2Fpages.example%2F@REPO@.json"
NOT_JSON = "Expecting value: line 1 column 1 (char 0)"


@pytest.mark.parametrize(
    ("shield", "body", "said"),
    [
        (f"{PROJECT}/@REPO@/badge", "not json", f"scorecard: {UNREAD}{NOT_JSON}"),
        (f"{PROJECT}/@REPO@/badge", "[]", f"scorecard: {UNREAD}{NOT_OBJECT}"),
        (
            "https://api.reuse.software/badge/@REPO@",
            "not json",
            f"reuse: {UNREAD}{NOT_JSON}",
        ),
        (LEVEL, "not json", f"level-shield: {UNREAD}{NOT_JSON}"),
        (LEVEL, "\udcff", f"level-shield: {UNREAD}not UTF-8: byte 0 cannot be decoded"),
    ],
    ids=["scorecard", "scorecard list", "reuse", "level", "level not utf-8"],
)
def test_an_answer_the_loader_refuses_is_red_by_its_reason(
    gh_read: GhRead, shield: str, body: str, said: str
) -> None:
    """A 200 whose body is no JSON object names the loader's reason (#1676)."""
    suffix = ".json" if "pages.example" in shield else ""
    gh_read.wear(shield)
    gh_read.org((200, body), (200, body), suffix)
    gh_read.judged(1, [], both(f"({said})"))


def test_an_error_page_is_judged_by_its_status(gh_read: GhRead) -> None:
    """A 404 with an HTML body is an absence, never an unread answer."""
    gh_read.org((404, "<html>gone</html>"), (404, "<html>gone</html>"))
    gh_read.judged(
        1, [], both("(scorecard: issuer returned no score — a shield over nothing)")
    )


def test_a_tree_that_is_not_the_canon_skips(gh_read: GhRead) -> None:
    """No tracked identity declaration: the task's skip line, and 0."""
    subprocess.run(
        ["git", "rm", "-q", "--cached", "security/identity.toml"],
        cwd=gh_read.tree,
        env=gh_read.env,
        check=True,
    )
    done = gh_read.run_audit()
    assert (done.returncode, done.stdout, done.stderr) == (
        0,
        "audit:badges: no tracked security/identity.toml, not the canon, skipped\n",
        "",
    )


def test_a_missing_input_is_the_one_refusal(
    gh_read: GhRead, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each missing input is a refusal in a group, with its exact words."""
    monkeypatch.setattr(shutil, "which", support.answers_none)
    gh_read.enter()
    with pytest.RaisesGroup(findings.RefusedError) as refused:
        audit_badges.main([])
    said = [
        (str(each), each.subject, each.detail, each.status)
        for each in refused.value.exceptions
        if isinstance(each, findings.RefusedError)
    ]
    assert refused.value.message == "the walk's inputs"
    assert said == [("gh is not on PATH", "", (pinned.FIX,), 1)]


def test_untracked_floors_are_red_on_the_canon(gh_read: GhRead) -> None:
    """A canon-only audit reds on a missing input, never skips (#738).

    The walk is not started: the refusal is all it says.
    """
    subprocess.run(
        ["git", "rm", "-q", "--cached", "security/scorecard-floors.txt"],
        cwd=gh_read.tree,
        env=gh_read.env,
        check=True,
    )
    done = gh_read.judged(1, [])
    assert (done.stdout, done.stderr.splitlines()) == (
        "",
        [
            (
                "audit:badges: on the canon, and the input this leg reads is"
                " missing: security/scorecard-floors.txt"
            ),
            "  a canon-only audit reds on a missing input, never skips (#738).",
        ],
    )


def test_no_gh_is_red(gh_read: GhRead, monkeypatch: pytest.MonkeyPatch) -> None:
    """The walk asks GitHub; without gh it cannot, and is not started."""
    monkeypatch.setattr(shutil, "which", support.answers_none)
    done = gh_read.judged(1, [])
    assert (done.stdout, done.stderr) == (
        "",
        f"audit:badges: gh is not on PATH\n  {pinned.FIX}\n",
    )


def test_no_owner_is_red(gh_read: GhRead) -> None:
    """The org walked is the environment's to name (#579); none, no walk."""
    gh_read.env["GITHUB_REPOSITORY_OWNER"] = ""
    done = gh_read.judged(1, [])
    assert (done.stdout, done.stderr) == (
        "",
        (
            "audit:badges: GITHUB_REPOSITORY_OWNER: audit:badges walks an org"
            " the environment names (#579) — Actions sets it; a local run"
            " exports it\n"
        ),
    )


def test_every_missing_input_is_said(
    gh_read: GhRead, monkeypatch: pytest.MonkeyPatch
) -> None:
    """None of the walk's three inputs needs another, so all three are said."""
    subprocess.run(
        ["git", "rm", "-q", "--cached", "security/scorecard-floors.txt"],
        cwd=gh_read.tree,
        env=gh_read.env,
        check=True,
    )
    monkeypatch.setattr(shutil, "which", support.answers_none)
    del gh_read.env["GITHUB_REPOSITORY_OWNER"]
    monkeypatch.delenv("GITHUB_REPOSITORY_OWNER", raising=False)
    red = gh_read.judged(1, []).stderr.splitlines()
    assert [line for line in red if not line.startswith("  ")] == [
        (
            "audit:badges: on the canon, and the input this leg reads is"
            " missing: security/scorecard-floors.txt"
        ),
        "audit:badges: gh is not on PATH",
        (
            "audit:badges: GITHUB_REPOSITORY_OWNER: audit:badges walks an org"
            " the environment names (#579) — Actions sets it; a local run"
            " exports it"
        ),
    ]


def test_an_undeclared_shield_endpoint_is_refused(gh_read: GhRead) -> None:
    """The shield prefixes are identity; one missing ends the walk by name."""
    declaration = gh_read.tree / "security/identity.toml"
    declaration.unlink()
    declaration.write_text('owner = "o"\n')
    gh_read.judged(
        1,
        [],
        f"audit:badges: field 'shield-scorecard' missing from {declaration} —"
        " declare it; a task never defaults an identity (#579)",
    )


def test_a_curl_that_cannot_start_is_a_question_unanswered(gh_read: GhRead) -> None:
    """No curl answers nothing: HTTP none, never an absence."""
    gh_read.without_curl()
    gh_read.judged(
        1,
        [],
        both(
            "(scorecard: api.scorecard.dev, about alpha, did not answer — HTTP"
            " none, a question unanswered, not an absence)"
        ),
    )


def test_each_note_reaches_the_step_summary(gh_read: GhRead, tmp_path: Path) -> None:
    """A Monday summary carries every note."""
    summary = tmp_path / "summary.md"
    gh_read.env["GITHUB_STEP_SUMMARY"] = str(summary)
    gh_read.org((200, '{"score": 5.0}'), (200, '{"score": 5.0}'))
    gh_read.judged(0, [])
    assert summary.read_text() == (
        "- alpha: scorecard 5.0 (floor 5.0)\n- beta: scorecard 5.0 (floor 5.0)\n"
    )


def test_a_git_that_cannot_answer_ends_the_walk(
    gh_read: GhRead, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whether a file is tracked is git's to say, or the task ends (#2013).

    The guard's question is the first git is asked.
    """

    def unanswerable(path: str, _root: Path | None = None) -> bool:
        raise tracked.GitUnanswerableError(
            f"git could not say whether {path} is tracked (exit 128)"
        )

    monkeypatch.setattr(tracked, "has", unanswerable)
    gh_read.enter()
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not say whether security/identity\.toml is tracked",
    ):
        audit_badges.main([])
    assert gh_read.capfd.readouterr() == ("", "")


def test_an_unlinked_static_shield_links_nothing(gh_read: GhRead) -> None:
    """An image with no link around it names no enforcer."""
    gh_read.readme(f"<!-- badges:begin -->\n![s]({STATIC})\n")
    gh_read.judged(
        1,
        [],
        both(
            "(static shield links to nothing — it must link the file in this"
            f" repository that enforces it: {STATIC})"
        ),
    )


def test_content_that_is_not_base64_reads_as_none() -> None:
    """`base64 -d` printed nothing for it; neither does the reader."""
    assert not audit_badges.unbase64("abc")


@pytest.mark.parametrize(
    ("value", "text"),
    [(None, ""), (False, ""), (True, "true"), (0, "0"), (5.0, "5.0"), ("x", "x")],
)
def test_a_value_is_read_as_jq_prints_it(value: object, text: str) -> None:
    """`jq -r '.x // empty'`: null and false are empty, the rest printed."""
    assert audit_badges.scalar(value) == text


IN = "[![s](https://example.com/hidden)](y)"
OUT = "[![s](https://example.com/live)](y)"


@pytest.mark.parametrize(
    "readme",
    [
        f"<!-- {IN} --> {OUT}",
        f"<!-- {IN} --!> {OUT}",
        f"<!-->{IN}\n{OUT}",
        f"<!--->{IN}\n{OUT}",
    ],
    ids=["closed", "bang-closed", "abrupt", "abrupt-dash"],
)
def test_each_comment_end_hides_only_its_comment(readme: str) -> None:
    """html.parser's four ways a comment ends: inside hidden, after it live.

    The abrupt forms close at once, so the shield after them on the same
    line is live; the planted `IN` there is text, not inside a comment.
    """
    found = audit_badges.shields(readme)
    assert found[-1] == "https://example.com/live"
    if "<!-- " in readme:
        assert found == ["https://example.com/live"]


def test_an_unterminated_comment_hides_the_rest() -> None:
    """A comment that never closes runs to the end, as a browser reads it."""
    assert audit_badges.shields(f"{OUT}\n<!--\n{IN}\n") == ["https://example.com/live"]


def test_everything_but_a_comment_is_kept_as_written() -> None:
    """Tags, declarations, references and marked sections stay in the text."""
    kept = '<!DOCTYPE html><?pi x?><![CDATA[c]]><p a="1"><br/>&amp;&#38;</p>'
    assert audit_badges.uncommented(f"{kept}<!-- gone -->") == kept


def test_each_question_to_github_is_asked_as_written(gh_read: GhRead) -> None:
    """The org's listing, then each README and its declared states (#1872)."""
    gh_read.org((200, '{"score": 5.0}'), (200, '{"score": 5.0}'))
    gh_read.judged(0, [])
    expected = [["api", f"orgs/{OWNER}/repos", "--paginate", "--jq", ".[].name"]]
    for repo in ("alpha", "beta"):
        expected += [
            ["api", f"repos/{OWNER}/{repo}/readme", "--jq", ".content"],
            ["api", f"repos/{OWNER}/{repo}/contents/.badge-states", "--jq", ".content"],
        ]
    assert gh_read.calls("gh") == expected


def asked_about(gh_read: GhRead, repo: str) -> list[list[str]]:
    """Read the questions a leg put to GitHub about one repository.

    Returns:
        Each one's arguments, the README and the states left out.

    """
    common = {
        f"repos/{OWNER}/{repo}/readme",
        f"repos/{OWNER}/{repo}/contents/.badge-states",
    }
    return [
        call
        for call in gh_read.calls("gh")
        if f"/{repo}" in call[1] and call[1] not in common
    ]


def test_the_workflow_leg_asks_for_the_default_branch_then_its_runs(
    gh_read: GhRead,
) -> None:
    """The workflow is the last `/workflows/` segment, asked on main."""
    gh_read.wear(
        f"https://github.com/{OWNER}/@REPO@/actions/workflows/x/workflows/ci.yml"
        "/badge.svg"
    )
    gh_read.answer((RUNS, 0, "success"))
    gh_read.judged(0, ["audit:badges: alpha: workflow ci.yml green on main"])
    assert asked_about(gh_read, "alpha") == [
        ["api", f"repos/{OWNER}/alpha", "--jq", ".default_branch // empty"],
        [
            "api",
            (
                f"repos/{OWNER}/alpha/actions/workflows/ci.yml/runs"
                "?per_page=1&status=completed&branch=main"
            ),
            "--jq",
            ".workflow_runs[0].conclusion // empty",
        ],
    ]


def test_the_codecov_leg_asks_for_the_default_branch_then_its_head(
    gh_read: GhRead,
) -> None:
    """Both questions to GitHub, each with its own `--jq`."""
    gh_read.wear(CODECOV)
    (gh_read.stubs / "main.code").write_text("200")
    (gh_read.stubs / "main.body").write_text(COVERED)
    gh_read.judged(0, ["audit:badges: alpha: codecov holds 90.5% for alpha at abc1234"])
    assert asked_about(gh_read, "alpha") == [
        ["api", f"repos/{OWNER}/alpha", "--jq", ".default_branch // empty"],
        [
            "api",
            f"repos/{OWNER}/alpha/commits/main",
            "--jq",
            "[.sha, (.commit.committer.date | fromdate)] | @tsv",
        ],
    ]


def test_the_release_leg_asks_for_the_latest_release(gh_read: GhRead) -> None:
    """The repository the shield names ends at its first `?`."""
    gh_read.wear(f"{RELEASE}?sort=semver?x")
    gh_read.answer(("repos/*/releases/latest", 0, "{}"))
    gh_read.judged(
        0,
        ["audit:badges: alpha: a published release stands behind the release shield"],
    )
    assert asked_about(gh_read, "alpha") == [
        ["api", f"repos/{OWNER}/alpha/releases/latest"]
    ]


def test_the_ghcr_leg_reads_the_image_up_to_its_colour(gh_read: GhRead) -> None:
    """`--` is a hyphen, and the first `-blue` ends the name."""
    gh_read.wear(f"{SHIELDS}/badge/ghcr.io-monumental--archive%2Fmy--@REPO@-blue-blue")
    gh_read.answer(("orgs/*/packages/container/*", 0, "{}"))
    gh_read.judged(0, ["audit:badges: alpha: ghcr package my-alpha exists"])


def test_the_doi_leg_asks_for_the_head_only(gh_read: GhRead) -> None:
    """`-I`, then the name: whether doi.org knows it, not the landing page."""
    gh_read.wear("https://zenodo.org/badge/DOI/10.5281/@REPO@.svg")
    gh_read.org((200, ""), (200, ""))
    gh_read.judged(0, ["audit:badges: alpha: DOI resolves"])
    asked = [call[-2:] for call in gh_read.calls("curl")]
    assert asked == [
        ["-I", "https://doi.org/10.5281/alpha"],
        ["-I", "https://doi.org/10.5281/beta"],
    ]


@pytest.mark.parametrize(
    ("shield", "url"),
    [
        (f"{SHIELDS}/npm/v/@scope%2F@REPO@.svg", "https://registry.npmjs.org/@scope/"),
        (f"{SHIELDS}/crates/v/@REPO@.svg", "https://crates.io/api/v1/crates/"),
    ],
    ids=["npm", "crates"],
)
def test_a_registry_is_asked_for_the_package_the_shield_names(
    gh_read: GhRead, shield: str, url: str
) -> None:
    """The name without `.svg`; npm's `%2F` is the scope's slash."""
    gh_read.wear(shield)
    gh_read.org((200, "{}"), (200, "{}"))
    gh_read.judged(0, [])
    asked = [call[-1] for call in gh_read.calls("curl")]
    assert asked == [f"{url}alpha", f"{url}beta"]


def test_the_best_practices_entry_is_the_last_project_named(
    best_practices_read: BestPracticesRead,
) -> None:
    """A path naming `/projects/` twice is read from its last."""
    best_practices_read.env["SHIELD"] = (
        "https://www.bestpractices.dev/projects/x/projects/@REPO@/badge"
    )
    best_practices_read.org(
        (200, entry("alpha", badge_percentage_0=100)), best_practices_read.ok, ".json"
    )
    best_practices_read.verdict(
        0,
        [
            "audit:badges: alpha: bestpractices alpha passing",
            "audit:badges: beta: bestpractices beta passing",
        ],
    )


def test_the_fair_dots_count_registry_and_checklist_shields(gh_read: GhRead) -> None:
    """A registry shield fills dot 3 and a bestpractices shield dot 5."""
    dots = f"{FULL}%20{FULL}%20{FULL}%20{EMPTY}%20{FULL}"
    gh_read.readme(
        "<!-- badges:begin -->\n"
        f"[![c]({SHIELDS}/crates/v/@REPO@)](x)\n"
        "[![b](https://www.bestpractices.dev/projects/@REPO@/badge)](x)\n"
        f"[![f]({SHIELDS}/badge/fair--software.eu-{dots}-green)](x)\n"
    )
    gh_read.org((200, "{}"), (200, "{}"))
    gh_read.org(
        (200, entry("alpha", badge_percentage_0=100)),
        (200, entry("beta", badge_percentage_0=100)),
        ".json",
    )
    gh_read.judged(
        0, ["audit:badges: alpha: fair-software dots agree with the evidence"]
    )


@pytest.mark.parametrize(
    ("shield", "branch"),
    [
        (
            f"https://codecov.io/gh/{OWNER}/@REPO@/branch/dev/branch/x/graph/badge.svg",
            "dev",
        ),
    ],
)
def test_codecov_reads_the_first_branch_the_badge_names(
    gh_read: GhRead, shield: str, branch: str
) -> None:
    """`/branch/` twice: the first names the branch."""
    gh_read.wear(shield)
    (gh_read.stubs / f"{branch}.code").write_text("200")
    (gh_read.stubs / f"{branch}.body").write_text(COVERED)
    gh_read.judged(0, ["audit:badges: alpha: codecov holds 90.5% for alpha at abc1234"])


@pytest.mark.parametrize(
    ("head", "commit", "said"),
    [
        (
            "abc1234567\t1000000000",
            "0ld0000999",
            both(
                "(codecov: stale — Codecov last heard about 0ld0000, main is at"
                " abc1234; the upload job is not running)"
            ),
        ),
    ],
)
def test_a_stale_codecov_head_is_named_by_short_shas(
    gh_read: GhRead, head: str, commit: str, said: str
) -> None:
    """Seven characters of each sha, and GitHub's head read field by field."""
    gh_read.wear(CODECOV)
    gh_read.answer(("repos/*/commits/*", 0, head))
    (gh_read.stubs / "main.code").write_text("200")
    (gh_read.stubs / "main.body").write_text(COVERED.replace("abc1234", commit))
    gh_read.judged(1, [], said)


@pytest.mark.parametrize(
    ("head", "commit"),
    [
        ("abc1234567\t1000000000", "abc1234567"),
        # The sha is the first field and the time the last.
        ("abc1234\tx\t1000000000", "abc1234"),
    ],
)
def test_a_current_codecov_head_is_named_by_its_short_sha(
    gh_read: GhRead, head: str, commit: str
) -> None:
    """The note names seven characters of the commit Codecov holds."""
    gh_read.wear(CODECOV)
    gh_read.answer(("repos/*/commits/*", 0, head))
    (gh_read.stubs / "main.code").write_text("200")
    (gh_read.stubs / "main.body").write_text(COVERED.replace("abc1234", commit))
    gh_read.judged(0, ["audit:badges: alpha: codecov holds 90.5% for alpha at abc1234"])


def test_a_head_exactly_an_hour_old_is_still_in_flight(gh_read: GhRead) -> None:
    """The hour's grace includes its last second."""
    gh_read.wear(CODECOV)
    gh_read.head(audit_badges.IN_FLIGHT)
    (gh_read.stubs / "main.code").write_text("200")
    (gh_read.stubs / "main.body").write_text(COVERED.replace("abc1234", "0ld0000"))
    gh_read.judged(0, ["audit:badges: alpha: codecov holds 90.5% for alpha at 0ld0000"])


def test_only_whole_declared_lines_are_reported(gh_read: GhRead) -> None:
    """A declaration is a name and one state; a blank line ends nothing."""
    states = (
        "#reuse pending\nfuzz exemplary extra\na b pending\nx pending y\nlone\n\n"
        "last pending\n"
    )
    encoded = base64.b64encode(states.encode()).decode()
    gh_read.answer(("repos/*/contents/.badge-states", 0, encoded))
    gh_read.org((200, '{"score": 5.0}'), (200, '{"score": 5.0}'))
    done = gh_read.judged(0, [])
    declared = [line for line in done.stdout.splitlines() if "(declared)" in line]
    assert declared == [
        "audit:badges: alpha: last pending a human step (declared)",
        "audit:badges: beta: last pending a human step (declared)",
    ]


def test_the_defects_finding_says_how_to_clear_it(gh_read: GhRead) -> None:
    """Its one hint follows the defects line."""
    gh_read.org((404, ""), (200, '{"score": 5.0}'))
    done = gh_read.judged(1, [])
    assert done.stderr.splitlines()[1] == (
        "  every shield must agree with its source of truth; fix the fact, the"
        " floor, or the badge"
    )


def test_a_listing_that_is_no_text_is_refused(gh_read: GhRead) -> None:
    """No population is taken from bytes that are not UTF-8 (#3667)."""
    (gh_read.stubs / "gh.answers").write_bytes(b"orgs/*/repos\t0\ta\xff\n")
    gh_read.judged(
        1,
        [],
        "audit:badges: could not read the listing of the org's repositories:"
        " not UTF-8: byte 1 cannot be decoded",
    )


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ("", (None, None)),
        ("age: 5", (None, 5)),
        # Only the last block counts, whatever case its status line has.
        (
            "HTTP/1.1 200\nage: 900\ncache-control: max-age=600\nHTTP/2 200",
            (None, None),
        ),
        ("cache-control: no-store\nage: 5", (None, 5)),
        ("age: 600\ncache-control: max-age=600", (None, 600)),
        ("age: 601\ncache-control: max-age=600", (1, 601)),
    ],
)
def test_the_cache_age_is_read_from_the_last_block(
    headers: str, expected: tuple[int | None, int | None]
) -> None:
    """Stale only past the lifetime; no lifetime claimed is no staleness."""
    assert audit_badges.cache_age(headers) == expected


@pytest.mark.parametrize(
    "answer",
    [
        audit_badges.Answer(code="404", body=b"", stale=5),
        audit_badges.Answer(code="200", body=b"x", old=700000),
    ],
)
def test_a_stale_absence_or_an_old_answer_is_unanswered(
    answer: audit_badges.Answer,
) -> None:
    """Neither is the issuer's current word."""
    assert answer.heard(answer.body) == "unanswered"


def test_a_body_that_is_not_an_object_is_refused_by_name() -> None:
    """A JSON list is no document, and the refusal says so."""
    with pytest.raises(decoded.UndecodableError) as refused:
        audit_badges.Answer(code="200", body=b"[1]").json()
    assert str(refused.value) == "the answer is not an object"


@pytest.mark.parametrize(
    ("value", "truth"), [(None, "no"), (False, "no"), (True, "yes"), (0, "yes")]
)
def test_only_null_and_false_are_untrue(value: object, truth: str) -> None:
    """As jq reads them."""
    assert audit_badges.truthy(value) == (truth == "yes")


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1E2", 100.0),
        ("1e2", 100.0),
        ("x", 0.0),
        (" -2.5x", -2.5),
        ("\x1f0", 0.0),
        ("\u0663", 0.0),
        ("1\u0663", 1.0),
    ],
)
def test_a_number_is_read_as_awk_reads_it(text: str, value: float) -> None:
    """Its leading numeric part, exponent and sign included, else 0."""
    assert audit_badges.number(text) == value


@pytest.mark.parametrize(
    ("readme", "urls"),
    [
        ("![a b](https://x)", ["https://x"]),
        ("![a](x\n)", []),
        ("![a]( x)", ["![a]( x)"]),
    ],
    ids=["spaced-alt", "split-image", "no-url"],
)
def test_a_shield_is_read_on_its_own_line(readme: str, urls: list[str]) -> None:
    """An image never spans lines; one with no URL is kept whole."""
    assert audit_badges.shields(readme) == urls


@pytest.mark.parametrize(
    ("body", "target"),
    [
        ("[![s](u)](a b)", "a b"),
        ("[![s](u)](a\nb)", "a"),
        ("[![s](u)](a) [![s](u)](b)", "a"),
        ("](u)](a)", "a"),
        ("[![s](u)](a) x)", "a"),
        ("[![s](u)](a#b#c)", "a"),
    ],
    ids=["spaced", "unclosed", "first", "at-start", "first-bracket", "first-hash"],
)
def test_a_link_target_is_the_first_link_up_to_its_bracket(
    body: str, target: str
) -> None:
    """The first link around the shield, to its `)`, before any `#`."""
    assert audit_badges.link_target(body, "u") == target


def test_a_lost_third_level_is_lost() -> None:
    """Each of the three levels is read."""
    assert audit_badges.lost({"lost_baseline_3_at": "x"})


@pytest.mark.parametrize(("text", "said"), [(None, ""), ("", "")])
def test_no_content_reads_as_none(text: str | None, said: str) -> None:
    """Nothing to decode is nothing."""
    assert audit_badges.unbase64(text) == said


def test_undecodable_content_is_replaced() -> None:
    """Bytes that are not UTF-8 are replaced, never an error."""
    content = base64.b64encode(b"a\xff").decode()
    assert audit_badges.unbase64(content) == "a�"


# A stand-in curl for `ask` itself: it writes its arguments to $ASKED,
# the headers to its `-D` file, prints $OUT and exits $EXIT.
ASK_CURL = """#!/usr/bin/env bash
printf '%s\\037' "$@" > "${ASKED}"
while (($#)); do
  [[ $1 != -D ]] || dump=$2
  shift
done
printf '%b' "${HEADERS}" > "${dump}"
printf '%b' "${OUT}"
exit "${EXIT}"
"""
# gh, printing what the row plants.
ASK_GH = """#!/usr/bin/env bash
printf '%b' "$OUT"
"""


@dataclass(frozen=True)
class Asking:
    """A stand-in curl on PATH, and where it writes what it was asked."""

    asked: Path
    monkeypatch: pytest.MonkeyPatch

    def answer(self, out: str, headers: str = "", status: int = 0) -> None:
        """Plant what curl prints, the headers it dumps and its exit status."""
        self.monkeypatch.setenv("OUT", out)
        self.monkeypatch.setenv("HEADERS", headers)
        self.monkeypatch.setenv("EXIT", str(status))

    def args(self) -> list[str]:
        """Read the arguments curl was given.

        Returns:
            Each argument, in order.

        """
        return self.asked.read_text().split("\x1f")[:-1]


@pytest.fixture
def asking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: standins.Store
) -> Asking:
    """Put the stand-in curl first on PATH.

    Returns:
        The stand-in.

    """
    bindir = tmp_path / "bin"
    store.plant(bindir / "curl", ASK_CURL)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    monkeypatch.setenv("ASKED", str(tmp_path / "asked"))
    return Asking(tmp_path / "asked", monkeypatch)


def test_ask_identifies_retries_and_keeps_status_and_headers(asking: Asking) -> None:
    """One curl call; the code is the last line, the body all before it."""
    asking.answer("a\\xff\\nb\\n200", "HTTP/2 200\\r\\nx-junk: \\xff\\r\\n")
    answer = audit_badges.ask("agent", "-I", "https://x")
    assert answer == audit_badges.Answer(code="200", body=b"a\xff\nb")
    args = asking.args()
    dump = args[11]
    assert dump.endswith(".headers")
    assert args == [
        "-s",
        "--retry",
        "3",
        "--retry-all-errors",
        "--retry-delay",
        "2",
        "--max-time",
        "30",
        "-H",
        "User-Agent: agent",
        "-D",
        dump,
        "-w",
        "\n%{http_code}",
        "-I",
        "https://x",
    ]


def test_a_curl_that_fails_is_still_an_answer(asking: Asking) -> None:
    """A curl that fails answers its own `000`, never an exception."""
    asking.answer("\\n000", status=28)
    assert audit_badges.ask("agent", "https://x") == audit_badges.Answer(
        code="000", body=b""
    )


@pytest.mark.parametrize(("age", "old"), [("604800", None), ("604801", 604801)])
def test_an_answer_is_old_only_past_the_audit_week(
    asking: Asking, age: str, old: int | None
) -> None:
    """A week old exactly is still this audit's answer."""
    asking.answer("{}\\n200", f"HTTP/2 200\\r\\nage: {age}\\r\\n")
    assert audit_badges.ask("agent", "https://x").old == old


def test_no_curl_is_an_empty_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing came: no code and no body."""
    monkeypatch.setenv("PATH", support.git_only(tmp_path))
    assert audit_badges.ask("agent", "https://x") == audit_badges.Answer(
        code="", body=b""
    )


def test_what_gh_prints_is_refused_where_it_is_no_text(
    asking: Asking, store: standins.Store
) -> None:
    """The question is named, and the byte (#3667)."""
    store.plant(asking.asked.parent / "bin" / "gh", ASK_GH)
    asking.answer("a\\xff")
    with pytest.raises(decoded.UndecodableError) as caught:
        audit_badges.gh("api", "x")
    assert str(caught.value) == "gh api x: not UTF-8: byte 1 cannot be decoded"


def test_the_heads_time_is_its_last_field(gh_read: GhRead) -> None:
    """A head behind Codecov's by minutes is in flight, read from the last field."""
    minutes_ago = int(NOW.timestamp()) - 600
    gh_read.wear(CODECOV)
    gh_read.answer(("repos/*/commits/*", 0, f"abc1234\tx\t{minutes_ago}"))
    (gh_read.stubs / "main.code").write_text("200")
    (gh_read.stubs / "main.body").write_text(COVERED.replace("abc1234", "0ld0000"))
    gh_read.judged(0, ["audit:badges: alpha: codecov holds 90.5% for alpha at 0ld0000"])


def test_the_closing_line_is_flushed(
    gh_read: GhRead, flushed: Callable[[], support.Flushed]
) -> None:
    """The walk's last word is flushed with the rest."""
    gh_read.org((200, '{"score": 5.0}'), (200, '{"score": 5.0}'))
    gh_read.enter()
    out = flushed()
    assert audit_badges.main([]) == 0
    assert out.at[-1] == out.getvalue()
    assert out.getvalue().splitlines()[-1] == (
        "audit:badges: 2 shield(s) checked, all agree with their issuers"
    )


@pytest.mark.parametrize(
    ("header", "name"),
    [
        ("Age: {}", "Age"),
        ("Cache-Control: max-age={}", "Cache-Control"),
        ("Cache-Control: s-maxage={}, max-age=1", "Cache-Control"),
    ],
)
def test_a_number_too_long_to_read_is_refused(header: str, name: str) -> None:
    """5,000 digits: the header is named, in place of a ValueError (#3667)."""
    with pytest.raises(decoded.UndecodableError) as caught:
        audit_badges.cache_age(f"HTTP/2 200\r\n{header.format('9' * 5000)}\r\n")
    assert str(caught.value) == f"the {name} header states a number of 5000 digits"


def test_an_age_that_cannot_be_read_is_a_question_unanswered(gh_read: GhRead) -> None:
    """The walk goes on, and the finding says why the answer is not taken (#3667)."""
    gh_read.org((200, '{"score": 5.0}'), (200, '{"score": 5.0}'))
    (gh_read.stubs / "alpha.headers").write_text(f"Age: {'9' * 5000}\r\n")
    done = gh_read.run_audit()
    assert done.returncode == 1
    assert (
        "alpha(scorecard: api.scorecard.dev, about alpha, did not answer — HTTP 200,"
        " its cache age could not be read: the Age header states a number of 5000"
        " digits, a question unanswered, not an absence)"
    ) in done.stderr
    assert "beta: scorecard 5.0" in done.stdout


def test_a_repository_s_floor_is_its_first_line_s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A line that names no number is a floor of none, and is kept (#3667)."""
    path = tmp_path / "floors.txt"
    path.write_text("alpha 5.0 why\n\nbeta\nalpha 1.0\nbeta 2.0\n")
    monkeypatch.setattr(audit_badges, "FLOORS", str(path))
    assert audit_badges.floors() == {"alpha": "5.0", "beta": ""}


def test_a_url_is_listed_as_it_is_written() -> None:
    """A `&` in a query is no character reference (#3667)."""
    url = "https://img.shields.io/badge/a-b-blue?style=flat&logo=rust"
    body = f"[![a]({url})](LICENSE)"
    assert audit_badges.shields(body) == [url]
    assert audit_badges.link_target(body, url) == "LICENSE"


def test_a_shield_with_a_title_has_its_link() -> None:
    """The title after the URL is no part of either (#3667)."""
    body = '[![a](https://x/b "a title")](./docs/a.md#part)'
    assert audit_badges.link_target(body, "https://x/b") == "docs/a.md"


def test_a_link_in_a_comment_is_not_the_shield_s() -> None:
    """The live shield's link is read, not a deferred one's above it (#3667)."""
    body = "<!-- [![a](https://x/b)](old.md) -->\n[![a](https://x/b)](new.md)"
    assert audit_badges.link_target(body, "https://x/b") == "new.md"


def test_a_question_no_process_can_be_given_is_unanswered() -> None:
    """A NUL a README holds: no answer from either, never a traceback (#3667)."""
    with answering(support.answers_none):
        assert audit_badges.gh("api", "x\0") is None
        asked = audit_badges.ask("a walk", "https://x/\0")
    assert asked == audit_badges.Answer(code="", body=b"")


def test_an_answer_gh_garbled_is_the_repository_s_defect(gh_read: GhRead) -> None:
    """Named by its question, and the walk goes on (#3667)."""
    gh_read.org((200, '{"score": 5.0}'), (200, '{"score": 5.0}'))
    (gh_read.stubs / "gh.answers").write_bytes(b"repos/*/alpha/readme\t0\t\xff\n")
    gh_read.judged(
        1,
        ["audit:badges: beta: scorecard 5.0 (floor 5.0)"],
        "audit:badges: shield defects:"
        f" alpha(gh api repos/{OWNER}/alpha/readme: not UTF-8:"
        " byte 0 cannot be decoded)",
    )


def test_a_head_of_no_time_a_number_holds_is_judged(gh_read: GhRead) -> None:
    """A date past every float is no reason to end the walk (#3667)."""
    gh_read.wear(CODECOV)
    gh_read.answer(("repos/*/commits/*", 0, "abc1234\t1e999"))
    (gh_read.stubs / "main.code").write_text("200")
    (gh_read.stubs / "main.body").write_text(COVERED.replace("abc1234", "0ld0000"))
    gh_read.judged(0, ["audit:badges: alpha: codecov holds 90.5% for alpha at 0ld0000"])
