"""Table tests for `belt security-release`'s decision (#1167, #2191).

The command answers one question (should this repository release itself
to remedy an advisory?) as five smaller ones, and every "no" is a
sentence naming the question that failed. So every row here asserts THE
SENTENCE, never the bare `merge=false`: a row that declines for the
wrong reason must not pass for the right one.

WHAT IS REAL AND WHAT IS NOT. The command runs in process, in a real
git tree whose lockfiles are real. The four things it starts that reach
a network (`gh`, `stele assert blast-radius`, `mise run audit:*` and
`go list`) are stand-ins on PATH, because a decision table needs inputs
it can vary and the forge does not take requests.

The stand-in for `stele` replays REAL reports, not invented ones:
`tests/testdata/release/security-release/report-affected.json` is the
single-repository blast-radius report for monumental-archive/stele on
2026-11-14 (supported release v0.20.0, twenty undecided findings), and
`report-clean.json` is iiif-server's on the day v0.2.3 answered for
v0.2.2. Both are the engine's own output with the excused list dropped
and, for the first, the findings narrowed to the supported release.
The facts the command reads (`supportedReleases`,
`supportedReleasesAffected`) and the finding shape it parses are
therefore the ones stele emits, not the ones this file hoped it would.

The whole path was also run once against the live forge (stele's main,
its real Release PR, the real audits) before these rows were written;
that run is what found the missing-toolchain row below.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher, pinned
from belt.release import security_release
from tests.support import shared as support
from tests.support import standins
from tests.support.workflow_command import Runner, read_back

if TYPE_CHECKING:
    from collections.abc import Callable


COMMAND = "security-release"
DATA = Path(__file__).resolve().parents[2] / "testdata" / "release" / "security-release"

# The recorded stele reports: one affected, one clean.
AFFECTED = DATA / "report-affected.json"
CLEAN = DATA / "report-clean.json"

# The findings of the real report the real main remedies.
REMEDIED = 20

# What stele's main resolved on the day the affected report was taken:
# every flagged module bumped.
GO_FIXED = """\
github.com/klauspost/compress@v1.20.2
go.opentelemetry.io/otel/trace@v1.47.0
golang.org/x/crypto@v0.59.0
golang.org/x/net@v0.62.0
golang.org/x/text@v0.44.0
google.golang.org/grpc@v1.84.0
"""

# And what v0.20.0 itself resolved: a main that fixed nothing.
GO_UNFIXED = """\
github.com/klauspost/compress@v1.19.1
go.opentelemetry.io/otel/trace@v1.44.0
golang.org/x/crypto@v0.54.0
golang.org/x/net@v0.57.0
golang.org/x/text@v0.40.0
google.golang.org/grpc@v1.82.1
"""

PLAN: dict[str, object] = {
    "release": True,
    "version": "0.20.1",
    "bump": {"applied": "patch", "requested": "patch", "declared": False},
    "commit": {"subject": "chore: release v0.20.1"},
    "branch": {"name": "release/next"},
}

PR: dict[str, object] = {
    "number": 274,
    "title": "chore: release v0.20.1",
    "labels": [],
    "mergeStateStatus": "CLEAN",
}

# The real tools the stand-ins and the rows call, linked one by one into
# a private directory that is the whole of PATH beside the stand-ins
# (git: a row stages a lockfile after a run has set PATH). Inheriting a
# system directory instead is what made the missing-toolchain row pass
# on a laptop and fail on its first runner: the runner ships a `go` in
# /usr/bin, so "no go on PATH" was a fact about the machine rather than
# about the row.
REAL_TOOLS = ("bash", "env", "cat", "cp", "git")

# One stand-in per external command. Each logs how it was called to
# $FAKE/calls and reads its script from files in $FAKE, so a row varies
# an input by writing a file, never by editing shell.
FAKES = {
    "gh": """\
        #!/usr/bin/env bash
        said="gh $*"
        if [[ ${said} == *"--body-file - "* ]]; then
          # A body on standard input is logged where the words say to read it.
          IFS= read -r -d '' body || :
          said="${said%%--body-file - *}--body-file ${body} ${said#*--body-file - }"
        fi
        echo "${said}" >> "${FAKE}/calls"
        if [[ -f ${FAKE}/gh.fail ]]; then exit 1; fi
        case "$1 $2" in
          "pr list") cat "${FAKE}/pr.json" ;;
          "issue list")
            if [[ -f ${FAKE}/issues.fail ]]; then exit 1; fi
            cat "${FAKE}/issues.json" ;;
          "issue create")
            if [[ -f ${FAKE}/create.fail ]]; then exit 1; fi
            echo "https://example.invalid/issue/1" ;;
          "issue close")
            if [[ -f ${FAKE}/close.fail ]]; then exit 1; fi ;;
        esac
        """,
    "stele": """\
        #!/usr/bin/env bash
        echo "stele $*" >> "${FAKE}/calls"
        while [[ $# -gt 0 ]]; do
          if [[ $1 == --policy ]]; then cp "$2" "${FAKE}/policy-seen.json"; fi
          shift
        done
        cat "${FAKE}/report.json"
        exit "$(cat "${FAKE}/stele.rc")"
        """,
    "mise": """\
        #!/usr/bin/env bash
        if [[ $1 == which ]]; then
          command -v "$2" && exit
          echo "mise ERROR $2 is not a mise bin" >&2
          exit 1
        fi
        echo "mise $*" >> "${FAKE}/calls"
        if [[ -f ${FAKE}/fail-$2 ]]; then
          cat "${FAKE}/fail-$2" >&2
          exit 1
        fi
        """,
    "go": """\
        #!/usr/bin/env bash
        echo "go $*" >> "${FAKE}/calls"
        if [[ -f ${FAKE}/go.fail ]]; then exit 3; fi
        case "$1" in
          list) cat "${FAKE}/go-modules" ;;
          env) echo go1.27.4 ;;
        esac
        """,
}

NOTHING_REMEDIED = (
    "main still resolves every affected package of stele@v0.20.0 at its"
    " affected version, so a release would remedy nothing"
)


# The listing of open issues that filing or closing one reads first.
LISTING = (
    "gh issue list --repo monumental-archive/stele --state open --limit 1000"
    " --json number,title,body,labels"
)


def dumps(value: object) -> bytes:
    """Encode a planted document as JSON.

    Returns:
        The JSON document's bytes.

    """
    return json.dumps(value).encode()


def report_of(source: Path) -> dict[str, object]:
    """Read a recorded stele report, to plant a changed copy of it.

    Returns:
        The report's object.

    """
    return decoded.as_object(decoded.load_json(source.read_bytes()), "the report")


def refusal(load: Callable[[bytes], object], source: bytes) -> str:
    """Name the reason a loader gives for refusing a document.

    Returns:
        The refusal's text.

    """
    with pytest.raises(decoded.UndecodableError) as refused:
        load(source)
    return str(refused.value)


class Repo:
    """A throwaway tree, the stand-ins, and the inputs a row may vary."""

    def __init__(
        self,
        root: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        store: standins.Store,
    ) -> None:
        """Lay out the tree, the stand-ins and the passing case's inputs."""
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.root = root
        self.tree = root / "tree"
        self.fake = root / "fake"
        self.bin = root / "bin"
        self.tools = root / "tools"
        self.canon = root / "canon"
        self.output = root / "output"
        vex = self.canon / "security" / "vex"
        for d in (self.tree, self.fake, self.bin, self.tools, self.canon / "slsa", vex):
            d.mkdir(parents=True)
        for tool in REAL_TOOLS:
            (self.tools / tool).symlink_to(support.tool(tool))
        for name, body in FAKES.items():
            store.toolchain(self.bin / name, textwrap.dedent(body))
        (self.canon / "slsa" / "policy.json").write_bytes(
            dumps({
                "blastRadius": {
                    "supported": "latest-release",
                    "canary": {
                        "repo": "release-lab",
                        "tag": "v0.17.0",
                        "advisory": "RUSTSEC-2021-0127",
                    },
                }
            })
        )
        subprocess.run(["git", "init", "-q", str(self.tree)], check=True)
        # The passing case: a patch release, its own clean PR, an affected
        # supported release, a main that fixed it, audits green.
        self.plan(PLAN)
        self.pr(PR)
        self.report(AFFECTED.read_bytes(), 1)
        self.issues()
        (self.fake / "go-modules").write_text(GO_FIXED)
        self.track("go.mod", b"module example.invalid/stele\n")
        self.environ = {
            "PATH": os.pathsep.join([str(self.bin), str(self.tools)]),
            "HOME": str(root),
            "FAKE": str(self.fake),
            "PLAN": str(root / "plan.json"),
            "GITHUB_REPOSITORY": "monumental-archive/stele",
            "GITHUB_SERVER_URL": "https://github.com",
            "GITHUB_RUN_ID": "300",
            "GITHUB_OUTPUT": str(self.output),
            "GH_TOKEN": support.FAKE_CREDENTIAL,
            "ORG_FINDINGS": "",
        }

    def track(self, path: str, body: bytes) -> None:
        """Write one file into the tree and stage it, so git tracks it."""
        (self.tree / path).write_bytes(body)
        subprocess.run(["git", "-C", str(self.tree), "add", path], check=True)

    def untrack(self, path: str) -> None:
        """Take one file out of the tree and the index."""
        subprocess.run(["git", "-C", str(self.tree), "rm", "-qf", path], check=True)

    def plan(self, doc: dict[str, object]) -> None:
        """Write the release plan belt prepare-release would have."""
        (self.root / "plan.json").write_bytes(dumps(doc))

    def pr(self, doc: dict[str, object] | None) -> None:
        """Script what `gh pr list` answers; None is no open Release PR."""
        (self.fake / "pr.json").write_bytes(dumps([doc] if doc else []))

    def issues(self, *titles: str) -> None:
        """Script the open issues `gh issue list` finds, numbered from 1."""
        listed = [
            {"number": n, "title": title, "body": "", "labels": []}
            for n, title in enumerate(titles, 1)
        ]
        (self.fake / "issues.json").write_bytes(dumps(listed))

    def report(self, body: bytes, rc: int) -> None:
        """Script stele's report document and its exit status."""
        (self.fake / "report.json").write_bytes(body)
        (self.fake / "stele.rc").write_text(f"{rc}\n")

    def run(self, **overrides: str | None) -> tuple[int, str, str]:
        """Run the command in the tree, with only the inputs named here.

        An override of None unsets the variable.

        Returns:
            Its status, stdout and stderr.

        """
        if overrides.get("GITHUB_OUTPUT", "") is not None:
            self.output.write_text("")
        for name, value in {**self.environ, **overrides}.items():
            if value is None:
                self.monkeypatch.delenv(name, raising=False)
            else:
                self.monkeypatch.setenv(name, value)
        self.monkeypatch.setattr(sys, "argv", [COMMAND])
        self.monkeypatch.setattr(security_release, "ROOT", self.canon)
        self.monkeypatch.chdir(self.tree)
        self.capfd.readouterr()
        status = launcher.ended(lambda: security_release.main([]))
        out, err = self.capfd.readouterr()
        return status, out, err

    def outputs(self) -> dict[str, str]:
        """Read back the step outputs a workflow would see.

        Returns:
            Every `key=value` the command wrote to GITHUB_OUTPUT.

        """
        lines = self.output.read_text().splitlines()
        return dict(line.split("=", 1) for line in lines if "=" in line)

    def calls(self) -> str:
        """Read the stand-ins' call log.

        Returns:
            Every `gh` and `mise` invocation the command made, in order.

        """
        log = self.fake / "calls"
        return log.read_text() if log.exists() else ""

    def declines(self, reason: str) -> str:
        """Run, and require a clean 'no' carrying exactly this sentence.

        Returns:
            What the run printed.

        """
        status, out, err = self.run()
        assert status == 0, err
        assert f"security-release: no — {reason}\n" in out
        assert self.outputs() == {"merge": "false", "reason": reason}
        return out

    def fails(self, message: str, **overrides: str | None) -> None:
        """Run, and require a red step naming this finding and no decision."""
        status, _, err = self.run(**overrides)
        assert status == 1
        assert err == f"{COMMAND}: {message}\n"
        assert self.outputs() == {}


@pytest.fixture
def repo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Repo:
    """Give each row a fresh passing case; each row breaks exactly one input.

    Returns:
        The row's Repo.

    """
    return Repo(Path(str(tmp_path)), monkeypatch, capfd, store)


def test_an_affected_release_that_main_remedies_releases(repo: Repo) -> None:
    """The real report against the real main: twenty remedied, a yes."""
    status, out, err = repo.run()
    assert status == 0, err
    assert repo.outputs() == {
        "merge": "true",
        "pr": "274",
        "reason": "stele@v0.20.0 is affected and main remedies it",
    }
    # All twenty findings of the real report are remedied by the real
    # main, and the report says which.
    assert out.startswith("security-release: releasing would remedy:\n")
    assert "\n  GO-2026-6603:golang.org/x/net@v0.57.0\n" in out
    assert out.count("\n  G") == REMEDIED, out
    assert out.endswith(
        "security-release: yes — merge Release PR #274 (chore: release v0.20.1)\n"
    )
    # Both publish-path checks ran, on this tree, before the yes.
    assert repo.calls().splitlines()[-2:] == [
        "mise run audit:deny",
        "mise run audit:go-vulns",
    ]


def test_the_org_canary_is_not_asked_of_one_repository(repo: Repo) -> None:
    """The canary lives in another repository's history; it is dropped."""
    repo.run()
    source = (repo.fake / "policy-seen.json").read_bytes()
    seen = decoded.as_object(decoded.load_json(source), "the policy")
    blast = decoded.as_object(seen["blastRadius"], "blastRadius")
    assert "canary" not in blast
    assert blast["supported"] == "latest-release"


def test_a_policy_with_no_blast_radius_is_asked_as_it_is(repo: Repo) -> None:
    """Nothing to drop: the policy reaches stele unchanged."""
    (repo.canon / "slsa" / "policy.json").write_bytes(dumps({"other": 1}))
    repo.run()
    seen = decoded.load_json((repo.fake / "policy-seen.json").read_bytes())
    assert seen == {"other": 1}


def test_nothing_to_release(repo: Repo) -> None:
    """A plan that releases nothing ends the run."""
    repo.plan({"release": False})
    repo.declines(
        "nothing to release: main carries no releasable change since the last tag"
    )


def test_a_breaking_release_waits_for_a_maintainer(repo: Repo) -> None:
    """Stele's own v0.21.0: 0.x applied a minor bump, the range asked major."""
    bump = {"applied": "minor", "requested": "major", "declared": False}
    repo.plan({**PLAN, "bump": bump})
    repo.declines(
        "the pending release carries a breaking change, which waits for a maintainer"
    )


def test_a_plan_with_no_bump_is_not_breaking(repo: Repo) -> None:
    """No bump object reads as no requested bump."""
    repo.plan({k: v for k, v in PLAN.items() if k != "bump"})
    repo.run()
    assert repo.outputs()["merge"] == "true"


def test_no_release_pr(repo: Repo) -> None:
    """No open pull request on the plan's branch."""
    repo.pr(None)
    repo.declines("no open Release PR on release/next")


def test_a_release_pr_for_another_version_is_stale(repo: Repo) -> None:
    """A PR not yet refreshed to the release main describes is left."""
    repo.pr({**PR, "title": "chore: release v0.20.0"})
    repo.declines(
        "Release PR #274 is not the release main now describes"
        " (chore: release v0.20.1) — it has not been refreshed yet"
    )


def test_the_hold_label_is_a_veto(repo: Repo) -> None:
    """The maintainer's stop, among other labels."""
    repo.pr({**PR, "labels": [{"name": "dependencies"}, {"name": "hold"}]})
    repo.declines("Release PR #274 carries the hold label")


def test_another_label_is_no_veto(repo: Repo) -> None:
    """Only `hold` stops it."""
    repo.pr({**PR, "labels": [{"name": "dependencies"}]})
    repo.run()
    assert repo.outputs()["merge"] == "true"


def test_a_release_pr_that_is_not_clean_is_left_alone(repo: Repo) -> None:
    """Mergeable NOW, or not at all: nothing is armed for later."""
    repo.pr({**PR, "mergeStateStatus": "BLOCKED"})
    repo.declines("Release PR #274 is not mergeable as it stands (BLOCKED)")


def test_a_clean_supported_release_needs_no_release(repo: Repo) -> None:
    """iiif-server on the day v0.2.3 answered for v0.2.2."""
    repo.report(CLEAN.read_bytes(), 0)
    # The clean report is iiif-server's; ask as that repository.
    repo.environ["GITHUB_REPOSITORY"] = "monumental-archive/iiif-server"
    repo.declines(
        "the supported release iiif-server@v0.2.3 carries no undecided advisory"
    )


def test_no_support_window_declared(repo: Repo) -> None:
    """A policy with no window yields no fact, and the run says so."""
    bare = report_of(AFFECTED)
    bare["facts"] = []
    repo.report(dumps(bare), 1)
    repo.declines(
        "no supported release could be named for stele:"
        " the policy declares no support window"
    )


def test_a_report_with_no_facts_names_no_window(repo: Repo) -> None:
    """No `facts` key at all reads as no fact."""
    bare = report_of(AFFECTED)
    del bare["facts"]
    repo.report(dumps(bare), 1)
    repo.declines(
        "no supported release could be named for stele:"
        " the policy declares no support window"
    )


def test_a_name_with_a_dot_matches_only_itself(repo: Repo) -> None:
    """`a.b` is not a pattern: `axb@` is another repository (#1637)."""
    decoy = report_of(AFFECTED)
    decoy["facts"] = [
        {"name": "supportedReleases", "value": "axb@v0.20.0"},
        {"name": "supportedReleasesAffected", "value": "axb@v0.20.0"},
    ]
    repo.report(dumps(decoy), 1)
    repo.environ["GITHUB_REPOSITORY"] = "monumental-archive/a.b"
    repo.declines(
        "no supported release could be named for a.b:"
        " the policy declares no support window"
    )


def test_this_repository_is_picked_out_of_several(repo: Repo) -> None:
    """A fact names many repositories; only this one's release is read."""
    many = report_of(AFFECTED)
    many["facts"] = [
        {"name": "supportedReleases", "value": "edtf@v1.3.5 stele@v0.20.0"},
        {"name": "supportedReleasesAffected", "value": "edtf@v1.3.5"},
    ]
    repo.report(dumps(many), 1)
    repo.declines("the supported release stele@v0.20.0 carries no undecided advisory")


def test_a_withheld_window_is_said_in_the_engines_words(repo: Repo) -> None:
    """A newest release not read whole: stele's reason is passed on."""
    withheld = report_of(AFFECTED)
    why = "stele@v0.20.0(not read whole)"
    withheld["facts"] = [{"name": "supersessionWithheld", "value": why}]
    repo.report(dumps(withheld), 1)
    repo.declines(f"no supported release could be named for stele: {why}")


def test_a_scan_that_cannot_judge_releases_nothing(repo: Repo) -> None:
    """CANNOT_JUDGE is a no, not an error and not a yes."""
    repo.report(AFFECTED.read_bytes(), 4)
    repo.declines("the published SBOMs could not be judged (stele: CANNOT_JUDGE)")


def test_a_passing_scan_is_a_verdict(repo: Repo) -> None:
    """PASS is read as FAIL is: its facts decide."""
    repo.report(AFFECTED.read_bytes(), 0)
    repo.run()
    assert repo.outputs()["merge"] == "true"


def test_a_main_that_fixed_nothing_needs_a_human(repo: Repo) -> None:
    """v0.20.0's own module versions on main: a release changes nothing."""
    (repo.fake / "go-modules").write_text(GO_UNFIXED)
    repo.declines(NOTHING_REMEDIED)
    # Not asked to file, so nothing was filed and no audit was run.
    assert "gh issue" not in repo.calls()
    assert "mise run" not in repo.calls()


def test_one_remedied_package_is_enough(repo: Repo) -> None:
    """Everything unfixed but grpc: a release remedies something."""
    partly = GO_UNFIXED.replace("grpc@v1.82.1", "grpc@v1.84.0")
    (repo.fake / "go-modules").write_text(partly)
    _, out, _ = repo.run()
    assert repo.outputs().get("merge") == "true", out
    assert "\n  GO-2026-6443:google.golang.org/grpc@v1.82.1\n" in out
    assert "golang.org/x/net@v0.57.0" not in out


def test_module_paths_are_compared_lowercased(repo: Repo) -> None:
    """A module's case is go's own; the finding is purl-canonical."""
    upper = GO_UNFIXED.replace("klauspost", "KlausPost")
    (repo.fake / "go-modules").write_text(upper)
    repo.declines(NOTHING_REMEDIED)


@pytest.mark.parametrize(
    ("task", "first"),
    [("audit:deny", "mise run audit:deny"), ("audit:go-vulns", "mise run audit:deny")],
)
def test_a_tree_that_would_refuse_its_own_publish_is_not_tagged(
    repo: Repo, task: str, first: str
) -> None:
    """Stele v0.17.0's burn, caught before the version number is spent."""
    (repo.fake / f"fail-{task}").write_text("")
    repo.declines(
        f"main would refuse its own publish: {task} fails on the tree being released"
    )
    # The first red ends it: nothing runs after the check that failed.
    assert repo.calls().splitlines()[-1] == f"mise run {task}"
    assert first in repo.calls()


def test_the_issue_is_filed_once(repo: Repo) -> None:
    """Filed when asked and none is open; never a second time."""
    (repo.fake / "go-modules").write_text(GO_UNFIXED)
    status, out, err = repo.run(FILE_ISSUE="true")
    assert status == 0, err
    assert "security-release: opened an issue — this one needs a maintainer\n" in out
    calls = repo.calls()
    assert calls.count("gh issue create") == 1
    assert security_release.ISSUE_TITLE in calls
    # The body names the release, the reason and what still resolves.
    assert "`stele@v0.20.0` is this repository's supported release" in calls
    assert NOTHING_REMEDIED in calls
    assert "GO-2026-6603:golang.org/x/net@v0.57.0" in calls
    # An open one already says it.
    repo.issues(security_release.ISSUE_TITLE)
    (repo.fake / "calls").write_text("")
    _, out, _ = repo.run(FILE_ISSUE="true")
    assert "gh issue list" in repo.calls()
    assert "gh issue create" not in repo.calls()
    assert "opened an issue" not in out
    assert repo.outputs()["reason"] == NOTHING_REMEDIED


@pytest.mark.parametrize("task", ["audit:deny", "audit:go-vulns"])
def test_a_failed_publish_check_files_its_tail(repo: Repo, task: str) -> None:
    """The issue quotes the last lines the refusing check printed."""
    printed = [f"{task}: advisory {n} is in scope" for n in range(1, 26)]
    (repo.fake / f"fail-{task}").write_text("\n".join(printed) + "\n")
    why = f"main would refuse its own publish: {task} fails on the tree being released"
    last = "\n".join(printed[-20:])
    body = security_release.ISSUE_BODY.format(
        supported="stele@v0.20.0", why=why, detail=f"```text\n{last}\n```"
    )
    repo.run(FILE_ISSUE="true")
    assert repo.calls().endswith(
        f"gh issue create --repo monumental-archive/stele"
        f" --title {security_release.ISSUE_TITLE} --body-file {body}"
        " --label red-check\n"
    )


def test_issues_that_cannot_be_read_are_not_no_issue(repo: Repo) -> None:
    """A failed read reds the run; it never files a duplicate."""
    (repo.fake / "go-modules").write_text(GO_UNFIXED)
    (repo.fake / "issues.fail").write_text("")
    repo.fails("gh issue list failed (exit 1): no output", FILE_ISSUE="true")
    (repo.fake / "issues.fail").unlink()
    (repo.fake / "issues.json").write_bytes(b"{}")
    repo.fails(
        "gh issue list answered something that is not a list of issues:"
        " the answer is not a list",
        FILE_ISSUE="true",
    )
    assert "gh issue create" not in repo.calls()


def test_an_issue_that_cannot_be_opened_is_red(repo: Repo) -> None:
    """Asked to file and refused: the run says so rather than declining."""
    (repo.fake / "go-modules").write_text(GO_UNFIXED)
    (repo.fake / "create.fail").write_text("")
    repo.fails("gh issue create failed (exit 1): no output", FILE_ISSUE="true")


UNAFFECTED = "the supported release stele@v0.20.0 carries no undecided advisory"
REMEDY = "stele@v0.20.0 is affected and main remedies it"


@pytest.mark.parametrize("affected", [True, False])
def test_a_run_that_needs_nobody_closes_the_issue(
    repo: Repo, *, affected: bool
) -> None:
    """It would release, or nothing is affected: the open issue is closed."""
    title = security_release.ISSUE_TITLE
    repo.issues(f"{title} again", title)
    if not affected:
        repo.report(clean_report(), 0)
    status, out, err = repo.run(FILE_ISSUE="true")
    assert status == 0, err
    why = REMEDY if affected else UNAFFECTED
    assert repo.outputs()["reason"] == why
    assert repo.calls().count("stele assert") == 1
    run = "https://github.com/monumental-archive/stele/actions/runs/300"
    asked = [c for c in repo.calls().splitlines() if c.startswith("gh issue")]
    assert asked == [
        LISTING,
        (
            "gh issue close 2 --repo monumental-archive/stele"
            f" --comment No longer needed: {why}, by {run}."
        ),
    ]
    assert "security-release: closed #2 — nobody is needed\n" in out


@pytest.mark.parametrize("asked", ["true", None])
def test_a_run_that_needs_nobody_closes_nothing_else(
    repo: Repo, asked: str | None
) -> None:
    """None open of the title, or not asked to keep the issue: none closed."""
    titles = () if asked else (security_release.ISSUE_TITLE,)
    repo.issues("another issue", *titles)
    _, out, _ = repo.run(FILE_ISSUE=asked)
    assert repo.outputs()["merge"] == "true"
    assert "gh issue close" not in repo.calls()
    assert ("gh issue list" in repo.calls()) == (asked is not None)
    assert "nobody is needed" not in out


def clean_report() -> bytes:
    """Write the affected report as it reads once a release fixed it.

    Returns:
        The report: the release supported, and not affected.

    """
    clean = report_of(AFFECTED)
    clean["facts"] = [{"name": "supportedReleases", "value": "stele@v0.20.0"}]
    return dumps(clean)


HELD: dict[str, object] = {**PR, "labels": [{"name": "hold"}]}
HELD_NO = "Release PR #274 carries the hold label"
NO_RELEASE = "nothing to release: main carries no releasable change since the last tag"


@pytest.mark.parametrize(
    ("plan", "reason"), [(None, HELD_NO), ("", NO_RELEASE)], ids=["held", "no plan"]
)
def test_a_run_that_stops_early_closes_an_issue_that_is_settled(
    repo: Repo, plan: str | None, reason: str
) -> None:
    """Question 3 is asked for the open issue; the "no" is still its own."""
    repo.issues(security_release.ISSUE_TITLE)
    repo.pr(HELD)
    repo.report(clean_report(), 0)
    given = {} if plan is None else {"PLAN": plan}
    status, out, err = repo.run(FILE_ISSUE="true", **given)
    assert status == 0, err
    assert repo.outputs() == {"merge": "false", "reason": reason}
    assert repo.calls().count("stele assert") == 1
    run = "https://github.com/monumental-archive/stele/actions/runs/300"
    assert repo.calls().endswith(
        "gh issue close 1 --repo monumental-archive/stele"
        f" --comment No longer needed: {UNAFFECTED}, by {run}.\n"
    )
    assert "security-release: closed #1 — nobody is needed\n" in out


@pytest.mark.parametrize(
    ("status", "said"),
    [
        (1, ""),
        (
            4,
            (
                "security-release: the open issue stands — the published SBOMs"
                " could not be judged (stele: CANNOT_JUDGE)\n"
            ),
        ),
    ],
    ids=["affected", "cannot judge"],
)
def test_a_run_that_stops_early_leaves_an_issue_that_may_hold(
    repo: Repo, status: int, said: str
) -> None:
    """Still affected, or not known to be clean: the issue stands."""
    repo.issues(security_release.ISSUE_TITLE)
    repo.pr(HELD)
    repo.report(AFFECTED.read_bytes(), status)
    ended, out, err = repo.run(FILE_ISSUE="true")
    assert ended == 0, err
    assert out == f"{said}security-release: no — {HELD_NO}\n"
    assert repo.outputs() == {"merge": "false", "reason": HELD_NO}
    assert repo.calls().count("stele assert") == 1
    assert "gh issue close" not in repo.calls()


@pytest.mark.parametrize("asked", ["true", None])
def test_a_run_that_stops_early_scans_nothing_with_none_open(
    repo: Repo, asked: str | None
) -> None:
    """None open, or not asked to keep the issue: no scan and no close."""
    repo.issues(*(["another issue"] if asked else [security_release.ISSUE_TITLE]))
    repo.pr(HELD)
    repo.report(clean_report(), 0)
    repo.run(FILE_ISSUE=asked)
    assert repo.outputs() == {"merge": "false", "reason": HELD_NO}
    calls = repo.calls().splitlines()
    assert calls[1:] == ([LISTING] if asked else [])


def test_a_scan_that_cannot_judge_leaves_the_issue(repo: Repo) -> None:
    """Question 3 reached and not answered: scanned once, nothing closed."""
    repo.issues(security_release.ISSUE_TITLE)
    repo.report(AFFECTED.read_bytes(), 4)
    repo.run(FILE_ISSUE="true")
    assert repo.outputs()["merge"] == "false"
    assert repo.calls().count("stele assert") == 1
    assert "gh issue" not in repo.calls()


def test_an_issue_that_cannot_be_closed_is_red(repo: Repo) -> None:
    """The close refused: the run says so, and decides nothing."""
    repo.issues(security_release.ISSUE_TITLE)
    (repo.fake / "close.fail").write_text("")
    repo.fails("gh issue close failed (exit 1): no output", FILE_ISSUE="true")


@pytest.mark.parametrize("name", ["GITHUB_SERVER_URL", "GITHUB_RUN_ID"])
def test_closing_names_the_run(repo: Repo, name: str) -> None:
    """The run cannot be named: refused, and nothing is closed."""
    repo.issues(security_release.ISSUE_TITLE)
    repo.fails(f"{name} must be set", FILE_ISSUE="true", **{name: None})
    assert "gh issue close" not in repo.calls()


def test_findings_only_in_an_ecosystem_this_tree_does_not_resolve(repo: Repo) -> None:
    """An image red only in its OS layer: the rebuild is the remedy."""
    os_only = report_of(AFFECTED)
    for listed in decoded.as_array(os_only["findings"], "findings"):
        finding = decoded.as_object(listed, "a finding")
        finding["assertion"] = "CVE-2026-0001:libssl3@3.5.1-1"
        finding["detail"] = "CVE-2026-0001 affects libssl3@3.5.1-1 (Debian:13)"
    repo.report(dumps(os_only), 1)
    _, out, _ = repo.run()
    assert repo.outputs().get("merge") == "true", out
    assert (
        "security-release: no finding of stele@v0.20.0 is in an ecosystem"
        " this tree resolves — a rebuild is the remedy\n"
    ) in out


def test_a_detail_with_no_ecosystem_compares_nothing(repo: Repo) -> None:
    """No closing `(<ecosystem>)`: the finding is not comparable."""
    odd = report_of(AFFECTED)
    odd["findings"] = [
        {
            "subject": "stele@v0.20.0",
            "assertion": "GO-2026-6603:golang.org/x/net@v0.62.0",
            "detail": "GO-2026-6603 affects golang.org/x/net@v0.62.0",
        },
        {"subject": "stele@v0.20.0", "assertion": "", "detail": "(Go)"},
    ]
    repo.report(dumps(odd), 1)
    _, out, _ = repo.run()
    assert "a rebuild is the remedy" in out
    assert repo.outputs()["merge"] == "true"


def test_another_releases_findings_are_not_compared(repo: Repo) -> None:
    """Only the supported release's findings are held against main."""
    other = report_of(AFFECTED)
    for listed in decoded.as_array(other["findings"], "findings"):
        decoded.as_object(listed, "a finding")["subject"] = "stele@v0.19.0"
    repo.report(dumps(other), 1)
    (repo.fake / "go-modules").write_text(GO_UNFIXED)
    _, out, _ = repo.run()
    assert "a rebuild is the remedy" in out


CRATE_FINDING = {
    "subject": "stele@v0.20.0",
    "assertion": "RUSTSEC-2026-0386:tokio@1.53.1",
    "detail": "RUSTSEC-2026-0386 affects tokio@1.53.1 (crates.io)",
}
CARGO_LOCK = '[[package]]\nname = "tokio"\nversion = "{}"\nsource = "registry"\n'


def test_a_cargo_lock_is_read_for_crates(repo: Repo) -> None:
    """The same question asked of a Rust tree, both answers."""
    crates = report_of(AFFECTED)
    crates["findings"] = [CRATE_FINDING]
    repo.report(dumps(crates), 1)
    repo.untrack("go.mod")
    repo.track("Cargo.lock", CARGO_LOCK.format("1.53.1").encode())
    repo.declines(NOTHING_REMEDIED)
    repo.track("Cargo.lock", CARGO_LOCK.format("1.54.1").encode())
    _, out, _ = repo.run()
    assert repo.outputs().get("merge") == "true", out
    assert "\n  RUSTSEC-2026-0386:tokio@1.53.1\n" in out


def test_an_untracked_lockfile_is_not_read(repo: Repo) -> None:
    """Whether the tree has a lockfile is git's answer, not the disk's."""
    crates = report_of(AFFECTED)
    crates["findings"] = [CRATE_FINDING]
    repo.report(dumps(crates), 1)
    (repo.tree / "Cargo.lock").write_text(CARGO_LOCK.format("1.53.1"))
    _, out, _ = repo.run()
    assert "a rebuild is the remedy" in out


def test_a_cargo_lock_that_is_not_toml_is_red(repo: Repo) -> None:
    """A lockfile the reader refuses is named, never read as empty."""
    repo.track("Cargo.lock", b"not toml here\n")
    why = refusal(decoded.load_toml, b"not toml here\n")
    repo.fails(f"Cargo.lock: cannot decide: {why}")


def test_a_module_with_no_toolchain_is_loud(repo: Repo) -> None:
    """Found by the live run.

    With no `go`, every Go finding compared against nothing and the
    answer was "main remedies nothing" about a tree nobody had
    looked at.
    """
    (repo.bin / "go").unlink()
    repo.fails(
        standins.refused(COMMAND, "go").removeprefix(f"{COMMAND}: ").removesuffix("\n")
    )


def test_a_go_that_fails_is_loud(repo: Repo) -> None:
    """A module go cannot list is red, never an empty resolution."""
    (repo.fake / "go.fail").write_text("")
    repo.fails("go list exited 3")


def test_a_forge_that_cannot_be_read_is_not_an_absent_pr(repo: Repo) -> None:
    """A failed read reds the run; it is never read as "no PR"."""
    (repo.fake / "gh.fail").write_text("")
    repo.fails("could not read this repository's pull requests")


def test_an_engine_that_crashes_is_not_a_verdict(repo: Repo) -> None:
    """Any exit but PASS, FAIL or CANNOT_JUDGE reds the run."""
    repo.report(b"", 2)
    repo.fails("stele assert blast-radius exited 2")


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("PLAN", "PLAN must be set (belt prepare-release writes it)"),
        ("GITHUB_REPOSITORY", "GITHUB_REPOSITORY must be set"),
    ],
)
def test_each_input_is_required(repo: Repo, name: str, message: str) -> None:
    """A missing input is named, and nothing is asked."""
    repo.fails(message, **{name: None})
    assert not repo.calls()


def test_a_repository_of_another_shape_is_refused(repo: Repo) -> None:
    """It is named, never a traceback, and nothing is asked (#3723)."""
    repo.fails("'stele' is not a repository's owner/name", GITHUB_REPOSITORY="stele")
    assert not repo.calls()


def test_an_unset_input_is_raised_as_the_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The command raises the one refusal: its words, no subject, and 1."""
    monkeypatch.delenv("PLAN", raising=False)
    with pytest.raises(findings.RefusedError) as refused:
        security_release.main([])
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        "PLAN must be set (belt prepare-release writes it)",
        "",
        1,
    )


@pytest.mark.parametrize("tool", ["gh", "stele"])
def test_each_belt_tool_is_required(repo: Repo, tool: str) -> None:
    """A tool the belt should have put on PATH is named."""
    (repo.bin / tool).unlink()
    repo.fails(f"{tool} is not on PATH\n  {pinned.FIX}")


def test_a_reason_cannot_add_an_output(runner: Runner) -> None:
    """A reason holding a newline and `merge=true` stays the reason (#3708)."""
    said = {"merge": "false", "reason": "a\nmerge=true"}
    security_release.emit(said)
    assert read_back(runner.outputs()) == [*said.items()]


def test_a_local_run_writes_no_outputs_file(repo: Repo) -> None:
    """With no GITHUB_OUTPUT the decision is printed and nothing written."""
    status, out, _ = repo.run(GITHUB_OUTPUT=None)
    assert status == 0
    assert "security-release: yes" in out
    assert not repo.output.exists()


def test_each_tool_is_asked_exactly_what_the_decision_needs(repo: Repo) -> None:
    """The passing case's calls, in order: the forge, stele, go, the audits."""
    repo.run()
    calls = re.sub(r"--policy \S+", "--policy <policy>", repo.calls())
    assert calls.splitlines() == [
        (
            "gh pr list --repo monumental-archive/stele --head release/next"
            " --state open --json number,title,labels,mergeStateStatus"
        ),
        (
            "stele assert blast-radius --repo monumental-archive/stele"
            f" --policy <policy> --vex {repo.canon}/security/vex --json"
        ),
        f"go list -m -f {security_release.GO_MODULE} all",
        "go env GOVERSION",
        "mise run audit:deny",
        "mise run audit:go-vulns",
    ]


def test_the_issue_names_every_finding_main_still_resolves(repo: Repo) -> None:
    """The issue is looked for by title, then filed with each finding a line."""
    (repo.fake / "go-modules").write_text(GO_UNFIXED)
    repo.run(FILE_ISSUE="true")
    findings = decoded.as_array(report_of(AFFECTED)["findings"], "findings")
    standing = "\n".join(
        sorted(
            decoded.as_str(decoded.as_object(each, "a finding")["assertion"], "it")
            for each in findings
        )
    )
    body = security_release.ISSUE_BODY.format(
        supported="stele@v0.20.0",
        why=NOTHING_REMEDIED,
        detail=f"```text\n{standing}\n```",
    )
    title = security_release.ISSUE_TITLE
    # After the four calls of the passing case: the forge, stele and go.
    assert repo.calls().split("\n", 5)[4:] == [
        LISTING,
        (
            f"gh issue create --repo monumental-archive/stele --title {title}"
            f" --body-file {body} --label red-check\n"
        ),
    ]


def test_a_policy_with_no_canary_is_asked_as_it_is(repo: Repo) -> None:
    """A blast radius with no canary has nothing to drop."""
    policy = {"blastRadius": {"supported": "latest-release"}}
    (repo.canon / "slsa" / "policy.json").write_bytes(dumps(policy))
    repo.run()
    assert decoded.load_json((repo.fake / "policy-seen.json").read_bytes()) == policy


def test_the_toolchains_stdlib_is_compared(repo: Repo) -> None:
    """A stdlib advisory at the toolchain's own version still stands."""
    stdlib = report_of(AFFECTED)
    stdlib["findings"] = [
        {
            "subject": "stele@v0.20.0",
            "assertion": "GO-2026-0002:stdlib@v1.27.4",
            "detail": "GO-2026-0002 affects stdlib@v1.27.4 (Go)",
        }
    ]
    repo.report(dumps(stdlib), 1)
    repo.declines(NOTHING_REMEDIED)


def test_every_ecosystem_the_tree_has_is_resolved(repo: Repo) -> None:
    """A tree with a module and a Cargo.lock: both read."""
    mixed = report_of(AFFECTED)
    mixed["findings"] = [
        *decoded.as_array(mixed["findings"], "findings"),
        CRATE_FINDING,
    ]
    repo.report(dumps(mixed), 1)
    repo.track("Cargo.lock", CARGO_LOCK.format("1.54.1").encode())
    _, out, _ = repo.run()
    assert out.count("\n  ") == REMEDIED + 1, out
    assert "\n  RUSTSEC-2026-0386:tokio@1.53.1\n" in out


def test_a_finding_that_cannot_be_compared_is_passed_over(repo: Repo) -> None:
    """One with no assertion, no ecosystem or a foreign one; the next is read."""
    odd = report_of(AFFECTED)
    odd["findings"] = [
        {"subject": "stele@v0.20.0", "assertion": "", "detail": "(Go)"},
        {
            "subject": "stele@v0.20.0",
            "assertion": "CVE-2026-0001:libssl3@3.5.1-1",
            "detail": "CVE-2026-0001 affects libssl3@3.5.1-1 (Debian:13)",
        },
        {
            "subject": "stele@v0.20.0",
            "assertion": "GHSA-0000:golang.org/x/net@v0.57.0",
            "detail": "GHSA-0000 affects golang.org/x/net@v0.57.0",
        },
        {
            "subject": "stele@v0.20.0",
            "assertion": "GO-2026-6603:golang.org/x/net@v0.57.0",
            "detail": "GO-2026-6603 affects golang.org/x/net@v0.57.0 (Go)",
        },
    ]
    repo.report(dumps(odd), 1)
    _, out, _ = repo.run()
    assert out.startswith(
        "security-release: releasing would remedy:\n"
        "  GO-2026-6603:golang.org/x/net@v0.57.0\n"
        "security-release: yes"
    )


@pytest.mark.parametrize(
    "assertion",
    [
        "GO-2026-6603",
        "GO-2026-6603:golang.org/x/net:v2@v0.57.0",
        "GO-2026-6603:golang.org/x/net",
    ],
)
def test_an_assertion_that_is_no_finding_is_named(repo: Repo, assertion: str) -> None:
    """No colon, a second or no version is a refusal that quotes it (#3649)."""
    odd = report_of(AFFECTED)
    odd["findings"] = [
        {"subject": "stele@v0.20.0", "assertion": assertion, "detail": "(Go)"}
    ]
    repo.report(dumps(odd), 1)
    repo.fails(
        "cannot decide: a finding's assertion is not"
        f" <advisory>:<package>@<version>: {assertion}"
    )


def test_a_go_that_prints_no_text_is_named(repo: Repo) -> None:
    """A module list that is not UTF-8 resolves nothing by guess (#3649)."""
    (repo.fake / "go-modules").write_bytes(b"example.com/\xff@v1.0.0\n")
    repo.fails("go list is not readable: not UTF-8: byte 12 cannot be decoded")


def test_the_log_of_a_check_is_quoted_whatever_it_holds(repo: Repo) -> None:
    """A byte that is no text is its escape, and no line closes the fence (#3649)."""
    (repo.fake / "fail-audit:deny").write_bytes(b"a \xff\n```\n@everyone\n")
    repo.run(FILE_ISSUE="true")
    assert "\n````text\na \\xff\n```\n@everyone\n````\n" in repo.calls()


def report_with(key: str, value: object) -> bytes:
    """Plant the affected report with one key's value replaced.

    Returns:
        The report document.

    """
    report = report_of(AFFECTED)
    report[key] = value
    return dumps(report)


SUPPORTED = "stele@v0.20.0"

# Each input a row may replace, by the name a row gives it; any other
# name is a file of the tree, written and staged.
INPUTS = {
    "plan": ("plan.json",),
    "pr": ("fake", "pr.json"),
    "policy": ("canon", "slsa", "policy.json"),
    "report": ("fake", "report.json"),
}


def plant(repo: Repo, name: str, body: bytes) -> None:
    """Replace one input with a document."""
    if name not in INPUTS:
        repo.track(name, body)
        return
    repo.root.joinpath(*INPUTS[name]).write_bytes(body)


@pytest.mark.parametrize(
    ("name", "body", "message"),
    [
        ("plan", dumps({"release": True}), "the plan's commit is not an object"),
        (
            "plan",
            dumps({**PLAN, "commit": {}}),
            "the plan's commit subject is not a string",
        ),
        ("plan", dumps({**PLAN, "branch": []}), "the plan's branch is not an object"),
        (
            "plan",
            dumps({**PLAN, "branch": {}}),
            "the plan's branch name is not a string",
        ),
        ("plan", dumps({**PLAN, "bump": "patch"}), "the plan's bump is not an object"),
        ("plan", b"[]", "the plan is not an object"),
        ("pr", b"{}", "gh pr list is not a list"),
        ("pr", b"[1]", "the Release PR is not an object"),
        (
            "pr",
            dumps([{**PR, "number": "274"}]),
            "the Release PR's number is not an integer",
        ),
        ("pr", dumps([{**PR, "labels": {}}]), "the Release PR's labels is not a list"),
        ("pr", dumps([{**PR, "labels": ["hold"]}]), "a label is not an object"),
        ("policy", b"[]", "the policy is not an object"),
        ("report", b"[]", "the report is not an object"),
        ("Cargo.lock", b'package = "x"\n', "Cargo.lock's packages is not a list"),
        ("Cargo.lock", b"package = [1]\n", "a Cargo.lock package is not an object"),
        (
            "Cargo.lock",
            b"[[package]]\nname = 1\n",
            "a package's name is not a string",
        ),
        (
            "Cargo.lock",
            b'[[package]]\nname = "tokio"\n',
            "tokio's version is not a string",
        ),
    ],
)
def test_a_document_of_the_wrong_shape_is_named(
    repo: Repo, name: str, body: bytes, message: str
) -> None:
    """Each value read is named when it is not the shape the decision needs."""
    plant(repo, name, body)
    repo.fails(f"cannot decide: {message}")


# The affected report with one key's value replaced, by key and value.
@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("facts", "x", "the facts is not a list"),
        ("facts", [1], "a fact is not an object"),
        (
            "facts",
            [{"name": "supportedReleases", "value": 1}],
            "the fact supportedReleases is not a string",
        ),
        ("findings", "x", "the findings is not a list"),
        ("findings", [1], "a finding is not an object"),
        (
            "findings",
            [{"subject": SUPPORTED, "assertion": 1, "detail": ""}],
            "a finding's assertion is not a string",
        ),
        (
            "findings",
            [{"subject": SUPPORTED, "assertion": "", "detail": 1}],
            "a finding's detail is not a string",
        ),
    ],
)
def test_a_report_of_the_wrong_shape_is_named(
    repo: Repo, key: str, value: object, message: str
) -> None:
    """Each report value read is named when it is not the shape needed."""
    plant(repo, "report", report_with(key, value))
    repo.fails(f"cannot decide: {message}")


@pytest.mark.parametrize(
    ("name", "where"),
    [
        ("pr", "gh pr list"),
        ("report", "stele's report"),
    ],
)
def test_a_document_that_is_not_json_is_named(
    repo: Repo, name: str, where: str
) -> None:
    """An answer the loader refuses is named with the loader's reason."""
    plant(repo, name, b"not json")
    why = refusal(decoded.load_json, b"not json")
    repo.fails(f"{where} is not readable: {why}")


@pytest.mark.parametrize("name", ["plan", "policy"])
def test_a_file_that_is_not_json_is_named_by_its_path(repo: Repo, name: str) -> None:
    """A file the loader refuses is the finding's subject (#3116)."""
    plant(repo, name, b"not json")
    why = refusal(decoded.load_json, b"not json")
    status, _, err = repo.run()
    assert status == 1
    assert (
        err == f"{COMMAND}: {repo.root.joinpath(*INPUTS[name])}: cannot decide: {why}\n"
    )
    assert repo.outputs() == {}
