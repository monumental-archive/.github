"""audit:adoption walks the population stele derives (S7 of #349; #2191).

The walk is `belt audit-adoption` (belt/audit_adoption.py), called in
process in a tree the row makes and tracks, against stub `gh` and
`stele` on PATH, and ended as the launcher ends a command: a missing
input is the one refusal (#2706), written by `launcher.ended`.
The stub `stele` prints the row's planted population document and
exits with its planted status; the stub `gh` answers a member's
`.github/workflows` from the row's planted list, and fails for a
member with none planted.

Each branch is a row asserting its message: the canon-only guard's
skip, the six preconditions, a stele that could not judge, a refused
document, an identity that cannot be read, one member and then every
member the walk could not read, the three reds (undeclared, unlisted,
gaps) each its own finding and undeclared alone still red, a gap
naming every workflow that meets it, the opt-out row that excuses one
gap and the one that does not, the clean walk, the `gh api` asked per
member, and the help. Three rows call a reader directly: an unread
member does not end the judging, and a precondition and a refused
document are each the refusal, with its exact words.
"""

import json
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from belt import (
    adoption_population,
    audit_adoption,
    findings,
    identity,
    launcher,
    stele_findings,
    tracked,
)
from tests.support import shared as support

if TYPE_CHECKING:
    from pathlib import Path

OWNER = "example-org"
TASK = "audit:adoption"
IDENTITY = 'owner = "example-org"\nrepo = "canon"\n'
# Everything a private exclusion owes, and the canon's own three
# self-callers: what the clean org's two members carry.
APP = ["ci.yml", "dependencies.yml", "deep-tests.yml", "records.yml"]
APP_STUBS = [*APP, "public-api.yml", "own-audits.yml"]
CANON_STUBS = [
    "gate.yml",
    "self-dependencies.yml",
    "self-deep-tests.yml",
    "self-records.yml",
]

GH_STUB = """#!/usr/bin/env bash
echo "$*" >> "${STUBS}/gh.argv"
repo="${2#repos/*/}"
repo="${repo%%/*}"
[[ -f ${STUBS}/${repo}.workflows ]] || exit 1
cat "${STUBS}/${repo}.workflows"
"""

STELE_STUB = """#!/usr/bin/env bash
echo "$*" > "${STUBS}/stele.argv"
cat "${STUBS}/population.json"
exit "$(cat "${STUBS}/stele.rc")"
"""


def member(repo: str, *, visibility: str = "private") -> dict[str, object]:
    """Build one member as stele prints it: an exclusion, untagged.

    Returns:
        The member.

    """
    return {
        "repo": repo,
        "tracks": [],
        "visibility": visibility,
        "releaseTags": False,
    }


def document(
    *members: dict[str, object],
    undeclared: list[str] | None = None,
    unlisted: list[str] | None = None,
) -> dict[str, object]:
    """Wrap members in the population document.

    Returns:
        The document.

    """
    return {
        "schema": stele_findings.SCHEMA,
        "members": list(members),
        "reconciliation": {
            "undeclared": undeclared or [],
            "unlisted": unlisted or [],
        },
    }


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


@pytest.fixture
def tools(
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Tools:
    """Hand a planted run the fixtures it takes.

    Returns:
        The three, together.

    """
    return Tools(env, monkeypatch, capfd)


class Planted:
    """A canon's tree whose org is `app` and `canon`, both clean."""

    def __init__(self, tmp_path: Path, tools: Tools) -> None:
        """Plant the identity, the roster and the stub tools."""
        self.tools = tools
        self.tree = tmp_path / "tree"
        (self.tree / "security").mkdir(parents=True)
        (self.tree / "slsa").mkdir()
        (self.tree / "security" / "identity.toml").write_text(IDENTITY)
        (self.tree / "slsa" / "policy.json").write_text("{}\n")
        self.make_env = tools.env
        self.env = self.make_env(
            tmp_path,
            GITHUB_REPOSITORY_OWNER=OWNER,
            GH_TOKEN=support.FAKE_CREDENTIAL,
            STUBS=str(tmp_path / "stubs"),
        )
        self.git("init", "-q")
        self.git("add", "security/identity.toml", "slsa/policy.json")
        self.stubs = tmp_path / "stubs"
        self.bin = tmp_path / "bin"
        for where in (self.stubs, self.bin):
            where.mkdir()
        for name, text in (("gh", GH_STUB), ("stele", STELE_STUB)):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(0o755)
        self.env["PATH"] = f"{self.bin}:{self.env['PATH']}"
        self.population(document(member("app"), member("canon")))
        self.workflows("app", *APP_STUBS)
        self.workflows("canon", *CANON_STUBS)

    def git(self, *args: str) -> None:
        """Run git in the planted tree."""
        subprocess.run(["git", *args], cwd=self.tree, env=self.env, check=True)

    def population(self, doc: object, rc: int = 0) -> None:
        """Plant what stele prints, and its status: bytes as they are."""
        printed = doc if isinstance(doc, bytes) else json.dumps(doc).encode()
        (self.stubs / "population.json").write_bytes(printed)
        (self.stubs / "stele.rc").write_text(str(rc))

    def workflows(self, repo: str, *names: str) -> None:
        """Plant what GitHub lists in one member's .github/workflows."""
        text = "".join(f"{name}\n" for name in names)
        (self.stubs / f"{repo}.workflows").write_text(text)

    def optout(self, text: str) -> None:
        """Plant and track security/adoption-optout.txt."""
        (self.tree / "security" / "adoption-optout.txt").write_text(text)
        self.git("add", "security/adoption-optout.txt")

    def enter(self) -> None:
        """Stand in the planted tree, with its environment, as the task."""
        patch = self.tools.monkeypatch
        patch.setattr(identity, "ROOT", self.tree)
        for name, value in self.env.items():
            patch.setenv(name, value)
        patch.setenv("MISE_TASK_NAME", TASK)
        patch.setenv("ORG_FINDINGS", "")
        patch.chdir(self.tree)

    def run_audit(self, *argv: str) -> Done:
        """Run the walk in process, in the planted tree, as the task names it.

        Ended as the launcher ends it, so a refusal is its finding.

        Returns:
            Its status and what it printed.

        """
        self.enter()
        self.tools.capfd.readouterr()
        status = launcher.ended(lambda: audit_adoption.main(list(argv)))
        said = self.tools.capfd.readouterr()
        return Done(status, said.out, said.err)

    def red(self, *lines: str) -> Done:
        """Run the walk; assert it is red and its stderr opens with `lines`.

        Returns:
            The run.

        """
        done = self.run_audit()
        assert (done.returncode, done.stdout) == (1, ""), done.stderr
        assert done.stderr.splitlines()[: len(lines)] == list(lines)
        return done


@pytest.fixture
def org(tmp_path: Path, tools: Tools) -> Planted:
    """Plant the canon and its clean two-member org.

    Returns:
        The planted run.

    """
    return Planted(tmp_path, tools)


CLEAN = "audit:adoption: 2 roster repo(s), 10 derived obligations, no silent gaps\n"


def test_a_clean_org_passes_and_counts(org: Planted) -> None:
    """Every member carries what it owes: one line, the counts."""
    done = org.run_audit()
    assert (done.returncode, done.stdout, done.stderr) == (0, CLEAN, "")
    argv = (org.stubs / "stele.argv").read_text()
    assert argv == f"derive population --policy slsa/policy.json --org {OWNER}\n"


def test_gh_is_asked_for_each_members_workflows(org: Planted) -> None:
    """One `gh api` per member, in the document's order, naming the org."""
    done = org.run_audit()
    assert done.returncode == 0, done.stderr
    argv = (org.stubs / "gh.argv").read_text().splitlines()
    assert argv == [
        f"api repos/{OWNER}/{repo}/contents/.github/workflows --jq .[].name"
        for repo in ("app", "canon")
    ]


def test_the_help_says_what_the_walk_checks(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, then the docstring's first line."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        audit_adoption.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[0].startswith("usage: belt audit-adoption "), said[0]
    assert "Every org repository carries what its membership makes applicable." in said


def test_an_unread_member_does_not_end_the_judging() -> None:
    """Judging skips an unread member and goes on to the next."""
    pop = adoption_population.load(
        json.dumps(document(member("app"), member("canon"))).encode()
    )
    walk = audit_adoption.Walk()
    walk.judge(pop, {"canon": set(CANON_STUBS)}, "canon", [])
    none: list[str] = []
    assert (walk.checked, walk.gaps) == (4, none)


def test_an_untracked_roster_is_red(org: Planted) -> None:
    """The roster IS the population: missing, it reds (#693, #738)."""
    org.git("rm", "-q", "--cached", "slsa/policy.json")
    org.red(
        f"{TASK}: slsa/policy.json missing — the roster IS the population,",
        "  so without it there is nothing to walk (#693); a canon-only audit",
        "  reds on a missing input, never skips (#738)",
    )


def test_a_git_that_cannot_answer_is_red(org: Planted, tmp_path: Path) -> None:
    """Outside any repository git cannot say what is tracked.

    The guard's question is the first git is asked.
    """
    outside = tmp_path / "outside"
    outside.mkdir()
    org.tree = outside
    org.enter()
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=(
            r"^git could not say whether security/identity\.toml is tracked"
            r" \(exit 128\): fatal: not a git repository"
        ),
    ):
        audit_adoption.main([])
    assert org.tools.capfd.readouterr() == ("", "")


@pytest.mark.parametrize(
    ("tool", "line"),
    [
        pytest.param("gh", "gh missing", id="gh"),
        pytest.param(
            "stele",
            "stele missing from the belt — it holds the population",
            id="stele",
        ),
    ],
)
def test_a_missing_tool_is_red(org: Planted, tool: str, line: str) -> None:
    """The walk asks gh and stele, so either one missing is red by name."""
    (org.bin / tool).unlink()
    org.env["PATH"] = support.git_only(org.bin)
    org.red(f"{TASK}: {line}")


def test_an_unset_token_cannot_judge(org: Planted) -> None:
    """A credential that cannot see the private member is no credential (#692)."""
    org.env["GH_TOKEN"] = ""
    org.red(
        f"{TASK}: GH_TOKEN is unset — CANNOT_JUDGE. The population",
        "  contains a private member, and a credential that cannot see it",
        "  enumerates a short org and reports the difference as adoption",
        "  gaps (#692).",
    )


def test_an_unnamed_org_is_red(org: Planted) -> None:
    """The org is the environment's to name (#579)."""
    org.env["GITHUB_REPOSITORY_OWNER"] = ""
    org.red(
        f"{TASK}: GITHUB_REPOSITORY_OWNER: audit:adoption walks an org the"
        " environment names (#579) — Actions sets it; a local run exports it",
    )


def test_a_stele_that_could_not_read_cannot_judge(org: Planted) -> None:
    """Exit 4 (or any other but 0 and 1) is no population."""
    org.population(b"", rc=4)
    org.red(
        f"{TASK}: stele derive population exited 4 — CANNOT_JUDGE",
        "  (no population, no reconciliation: the roster would go unchecked)",
    )


def test_a_refused_document_derives_nothing(org: Planted) -> None:
    """The refusal names its field, then says nothing was derived."""
    org.population(document())
    org.red(
        f"{TASK}: population document has no members — a walk over nobody"
        " passes by covering nothing (#290 f7)",
        f"{TASK}: the population document was refused, so no obligations were derived",
    )


def test_a_population_that_is_not_utf8_is_refused_by_name(org: Planted) -> None:
    """Bytes that are not UTF-8 are the loader's refusal, never a traceback."""
    org.population(b"\xff\xfe{}")
    done = org.run_audit()
    want = [
        (
            f"{TASK}: population document is not JSON — not UTF-8: byte 0"
            " cannot be decoded"
        ),
        f"{TASK}: the population document was refused, so no obligations were derived",
    ]
    assert (done.returncode, done.stdout, done.stderr.splitlines()) == (1, "", want)


def test_a_refused_document_is_two_refusals_in_order(org: Planted) -> None:
    """The loader's refusal, then that nothing was derived: one group."""
    org.population(document())
    org.enter()
    with pytest.RaisesGroup(findings.RefusedError, findings.RefusedError) as refused:
        audit_adoption.derive(OWNER)
    assert refused.value.message == "the population document was refused"
    said = [
        (str(each), each.subject, each.detail, each.status)
        for each in refused.value.exceptions
        if isinstance(each, findings.RefusedError)
    ]
    assert said == [
        (
            (
                "population document has no members — a walk over nobody passes"
                " by covering nothing (#290 f7)"
            ),
            "",
            (),
            1,
        ),
        (
            "the population document was refused, so no obligations were derived",
            "",
            (),
            1,
        ),
    ]


def test_a_missing_tool_is_the_one_refusal(org: Planted) -> None:
    """A precondition's refusal carries its exact words and ends 1."""
    (org.bin / "gh").unlink()
    org.env["PATH"] = support.git_only(org.bin)
    org.enter()
    with pytest.raises(findings.RefusedError) as refused:
        audit_adoption.preconditions()
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        "gh missing",
        "",
        1,
    )


def test_an_unreadable_identity_is_red(org: Planted) -> None:
    """The canon's own name spares it two subjects; it is never defaulted."""
    (org.tree / "security" / "identity.toml").write_text('owner = "example-org"\n')
    path = org.tree / "security" / "identity.toml"
    org.red(
        f"{TASK}: field 'repo' missing from {path} — declare it; a task never"
        " defaults an identity (#579)",
    )


def test_a_member_the_walk_cannot_read_cannot_judge(org: Planted) -> None:
    """Unreadable is never a gap (#692), and hides no read member's gaps."""
    (org.stubs / "app.workflows").unlink()
    org.workflows("canon")
    done = org.red(
        f"{TASK}: CANNOT_JUDGE — could not read .github/workflows in: app",
        "  The walk never saw these repositories, so it knows nothing about",
        "  what they have adopted. Red because unknown is not clean (#266),",
        "  but this is the credential's failure, not theirs: grant the token",
        "  Contents: read on every member of the population (#692).",
    )
    # canon, read and bare, still owes its stubs: an unread member hides
    # no other member's gaps.
    said = done.stderr.splitlines()
    assert f"{TASK}: population gaps:" in said
    assert (
        "  canon: missing ci (no workflow named ci.yml|gate.yml) and no opt-out row"
        in said
    )


def test_every_unread_member_is_named(org: Planted) -> None:
    """Two members unread: both named, space-separated."""
    for repo in ("app", "canon"):
        (org.stubs / f"{repo}.workflows").unlink()
    org.red(f"{TASK}: CANNOT_JUDGE — could not read .github/workflows in: app canon")


def test_an_undeclared_repo_alone_is_red(org: Planted) -> None:
    """In the org and not in the roster, and nothing else: still exit 1."""
    org.population(document(undeclared=["stray"]), rc=1)
    done = org.red(f"{TASK}: in the org and NOT in the roster:", "  stray")
    assert "declared in the roster" not in done.stderr


def test_a_disagreeing_roster_names_both_directions(org: Planted) -> None:
    """A disagreeing roster (exit 1): no members, each direction its own red."""
    org.population(document(undeclared=["stray"], unlisted=["gone"]), rc=1)
    org.red(
        f"{TASK}: in the org and NOT in the roster:",
        "  stray",
        "  The roster is the org's statement of its own shape, so a",
        "  repository missing from it is walked by nothing and covered by",
        "  no claim. Declare it in slsa/policy.json — with its tracks, or with an",
        "  empty track list and a reason if it is an exclusion — or",
        "  transfer it out (#266, #693).",
        f"{TASK}: declared in the roster and NOT in the org listing:",
        "  gone",
        "  Either the repository is gone and the roster is stale, or the",
        "  token cannot see it — both are red, and neither is clean.",
    )


GAP = "  app: missing scorecard (no workflow named scorecard.yml) and no opt-out row"
GAP_REASON = (
    "  wire the stub per docs/runbook.md, or record the exception in",
    (
        "  security/adoption-optout.txt as 'repo artifact YYYY-MM-DD reason'"
        " (#349 S7, #266)."
    ),
    "  An artifact a repository's declared membership does not make",
    "  applicable never reaches this list and needs no row (#693).",
)


def public_app(org: Planted) -> None:
    """Make `app` public, so it owes scorecard and dependency review."""
    org.population(document(member("app", visibility="public"), member("canon")))
    org.workflows("app", *APP_STUBS, "self-dependency-review.yml")


def test_a_missing_stub_is_a_gap(org: Planted) -> None:
    """The one artifact owed and not carried is named, with its names."""
    public_app(org)
    org.red(f"{TASK}: population gaps:", GAP, *GAP_REASON)


def test_a_gap_and_an_undeclared_repo_are_both_named(org: Planted) -> None:
    """One red never hides another: different defects, different owners."""
    org.population(document(member("app", visibility="public"), undeclared=["stray"]))
    org.workflows("app", *APP_STUBS, "dependency-review.yml")
    done = org.red(f"{TASK}: in the org and NOT in the roster:", "  stray")
    assert f"{TASK}: population gaps:" in done.stderr.splitlines()
    assert GAP in done.stderr.splitlines()


def test_a_gap_names_every_workflow_that_meets_it(org: Planted) -> None:
    """An artifact two names satisfy lists both, `|`-joined."""
    org.workflows("app", *[name for name in APP_STUBS if name != "ci.yml"])
    org.red(
        f"{TASK}: population gaps:",
        "  app: missing ci (no workflow named ci.yml|gate.yml) and no opt-out row",
    )


def test_a_dated_opt_out_row_excuses_one_gap(org: Planted) -> None:
    """`repo artifact YYYY-MM-DD reason` suppresses exactly that gap."""
    public_app(org)
    org.optout("# comment\napp\tscorecard  2026-12-04 waiting on the stub\n")
    done = org.run_audit()
    assert (done.returncode, done.stderr) == (0, ""), done.stderr
    assert done.stdout == CLEAN.replace("10 derived", "12 derived")


@pytest.mark.parametrize(
    "row",
    [
        pytest.param("app scorecard waiting on the stub\n", id="undated"),
        pytest.param("app scorecard 2026-12-04\n", id="no reason"),
        pytest.param("app scorecards 2026-12-04 reason\n", id="other artifact"),
        pytest.param("xapp scorecard 2026-12-04 reason\n", id="other repo"),
        pytest.param("ap. scorecard 2026-12-04 reason\n", id="pattern repo"),
    ],
)
def test_an_opt_out_row_that_is_not_dated_and_exact_excuses_nothing(
    org: Planted, row: str
) -> None:
    """A row excuses only its repository's artifact, dated, with a reason."""
    public_app(org)
    org.optout(row)
    org.red(f"{TASK}: population gaps:", GAP)


def test_an_argument_is_refused(capfd: pytest.CaptureFixture[str]) -> None:
    """The walk takes no arguments: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        audit_adoption.main(["--roster"])
    err = capfd.readouterr().err
    assert ended.value.code == support.USAGE
    assert err.splitlines()[-1] == (
        "belt audit-adoption: error: unrecognized arguments: --roster"
    )


def test_a_tree_that_is_not_the_canon_skips(org: Planted) -> None:
    """No tracked identity declaration: the task's skip line, and 0."""
    org.git("rm", "-q", "--cached", "security/identity.toml")
    done = org.run_audit()
    assert (done.returncode, done.stdout, done.stderr) == (
        0,
        "audit:adoption: no tracked security/identity.toml, not the canon, skipped\n",
        "",
    )
