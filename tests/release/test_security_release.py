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
`testdata/security-release/report-affected.json` is the single-repository
blast-radius report for monumental-archive/stele on 2026-11-14 (supported
release v0.20.0, twenty undecided findings), and `report-clean.json` is
iiif-server's on the day v0.2.3 answered for v0.2.2. Both are the
engine's own output with the excused list dropped and, for the first,
the findings narrowed to the supported release. The facts the command
reads (`supportedReleases`, `supportedReleasesAffected`) and the finding
shape it parses are therefore the ones stele emits, not the ones this
file hoped it would.

The whole path was also run once against the live forge (stele's main,
its real Release PR, the real audits) before these rows were written;
that run is what found the missing-toolchain row below.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from belt import decoded
from belt.release import security_release
from belt.testing.typed_pytest import fixture
from tests import support

COMMAND = "security-release"
GIT = support.tool("git")
DATA = Path(__file__).resolve().parent / "testdata" / "security-release"

AFFECTED = (DATA / "report-affected.json").read_text()
CLEAN = (DATA / "report-clean.json").read_text()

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

# The real tools the stand-ins call, linked one by one into a private
# directory that is the whole of PATH beside the stand-ins. Inheriting a
# system directory instead is what made the missing-toolchain row pass
# on a laptop and fail on its first runner: the runner ships a `go` in
# /usr/bin, so "no go on PATH" was a fact about the machine rather than
# about the row.
REAL_TOOLS = ("bash", "env", "cat", "cp")

# One stand-in per external command. Each reads its script from files in
# $FAKE, so a row varies an input by writing a file, never by editing
# shell.
FAKES = {
    "gh": """\
        #!/usr/bin/env bash
        echo "gh $*" >> "${FAKE}/calls"
        if [[ -f ${FAKE}/gh.fail ]]; then exit 1; fi
        case "$1 $2" in
          "pr list") cat "${FAKE}/pr.json" ;;
          "issue list")
            if [[ -f ${FAKE}/issues.fail ]]; then exit 1; fi
            cat "${FAKE}/issues.json" ;;
          "issue create")
            if [[ -f ${FAKE}/create.fail ]]; then exit 1; fi
            echo "https://example.invalid/issue/1" ;;
        esac
        """,
    "stele": """\
        #!/usr/bin/env bash
        while [[ $# -gt 0 ]]; do
          if [[ $1 == --policy ]]; then cp "$2" "${FAKE}/policy-seen.json"; fi
          shift
        done
        cat "${FAKE}/report.json"
        exit "$(cat "${FAKE}/stele.rc")"
        """,
    "mise": """\
        #!/usr/bin/env bash
        echo "mise $*" >> "${FAKE}/calls"
        if [[ -f ${FAKE}/fail-$2 ]]; then
          echo "$2: an advisory is in scope"
          exit 1
        fi
        """,
    "go": """\
        #!/usr/bin/env bash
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


def dumps(value: object) -> str:
    """Encode a planted document as JSON.

    Returns:
        The JSON text.

    """
    return json.dumps(value)


def report_of(text: str) -> dict[str, object]:
    """Read a stele report, to plant a changed copy of it.

    Returns:
        The report's object.

    """
    return decoded.as_object(decoded.load_json(text), "the report")


class Repo:
    """A throwaway tree, the stand-ins, and the inputs a row may vary."""

    def __init__(
        self,
        root: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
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
            path = self.bin / name
            path.write_text(textwrap.dedent(body))
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
        (self.canon / "slsa" / "assert-policy.json").write_text(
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
        subprocess.run([GIT, "init", "-q", str(self.tree)], check=True)
        # The passing case: a patch release, its own clean PR, an affected
        # supported release, a main that fixed it, audits green.
        self.plan(PLAN)
        self.pr(PR)
        self.report(AFFECTED, 1)
        self.issues(0)
        (self.fake / "go-modules").write_text(GO_FIXED)
        self.track("go.mod", "module example.invalid/stele\n")
        self.environ = {
            "PATH": os.pathsep.join([str(self.bin), str(self.tools)]),
            "HOME": str(root),
            "FAKE": str(self.fake),
            "PLAN": str(root / "plan.json"),
            "GITHUB_REPOSITORY": "monumental-archive/stele",
            "GITHUB_OUTPUT": str(self.output),
            "GH_TOKEN": support.FAKE_CREDENTIAL,
            "ORG_CANON_DIR": str(self.canon),
            "ORG_FINDINGS": "",
        }

    def track(self, path: str, text: str) -> None:
        """Write one file into the tree and stage it, so git tracks it."""
        (self.tree / path).write_text(text)
        subprocess.run([GIT, "-C", str(self.tree), "add", path], check=True)

    def untrack(self, path: str) -> None:
        """Take one file out of the tree and the index."""
        subprocess.run([GIT, "-C", str(self.tree), "rm", "-qf", path], check=True)

    def plan(self, doc: dict[str, object]) -> None:
        """Write the release plan belt prepare-release would have."""
        (self.root / "plan.json").write_text(dumps(doc))

    def pr(self, doc: dict[str, object] | None) -> None:
        """Script what `gh pr list` answers; None is no open Release PR."""
        (self.fake / "pr.json").write_text(dumps([doc] if doc else []))

    def issues(self, count: int) -> None:
        """Script how many open issues `gh issue list` finds."""
        (self.fake / "issues.json").write_text(dumps([{"number": 1}] * count))

    def report(self, body: str, rc: int) -> None:
        """Script stele's report document and its exit status."""
        (self.fake / "report.json").write_text(body)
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
        self.monkeypatch.chdir(self.tree)
        self.capfd.readouterr()
        status = security_release.main([])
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


@fixture
def repo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Repo:
    """Give each row a fresh passing case; each row breaks exactly one input.

    Returns:
        The row's Repo.

    """
    return Repo(Path(str(tmp_path)), monkeypatch, capfd)


def test_an_affected_release_that_main_remedies_releases(repo: Repo) -> None:
    """The real report against the real main: twenty remedied, a yes."""
    status, out, err = repo.run()
    assert status == 0, err
    want: dict[str, str] = {
        "merge": "true",
        "pr": "274",
        "reason": "stele@v0.20.0 is affected and main remedies it",
    }
    assert repo.outputs() == want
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
    text = (repo.fake / "policy-seen.json").read_text()
    seen = decoded.as_object(decoded.load_json(text), "the policy")
    blast = decoded.as_object(seen["blastRadius"], "blastRadius")
    assert "canary" not in blast
    assert blast["supported"] == "latest-release"


def test_a_policy_with_no_blast_radius_is_asked_as_it_is(repo: Repo) -> None:
    """Nothing to drop: the policy reaches stele unchanged."""
    (repo.canon / "slsa" / "assert-policy.json").write_text(dumps({"other": 1}))
    repo.run()
    seen = decoded.load_json((repo.fake / "policy-seen.json").read_text())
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
    repo.report(CLEAN, 0)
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
    repo.report(AFFECTED, 4)
    repo.declines("the published SBOMs could not be judged (stele: CANNOT_JUDGE)")


def test_a_passing_scan_is_a_verdict(repo: Repo) -> None:
    """PASS is read as FAIL is: its facts decide."""
    repo.report(AFFECTED, 0)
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
    repo.issues(1)
    (repo.fake / "calls").write_text("")
    _, out, _ = repo.run(FILE_ISSUE="true")
    assert "gh issue list" in repo.calls()
    assert "gh issue create" not in repo.calls()
    assert "opened an issue" not in out
    assert repo.outputs()["reason"] == NOTHING_REMEDIED


def test_a_failed_publish_check_files_its_tail(repo: Repo) -> None:
    """The issue quotes what the refusing check printed."""
    (repo.fake / "fail-audit:deny").write_text("")
    repo.run(FILE_ISSUE="true")
    assert "audit:deny: an advisory is in scope" in repo.calls()


def test_issues_that_cannot_be_read_are_not_no_issue(repo: Repo) -> None:
    """A failed read reds the run; it never files a duplicate."""
    (repo.fake / "go-modules").write_text(GO_UNFIXED)
    (repo.fake / "issues.fail").write_text("")
    repo.fails("could not read this repository's issues", FILE_ISSUE="true")
    assert "gh issue create" not in repo.calls()


def test_an_issue_that_cannot_be_opened_is_red(repo: Repo) -> None:
    """Asked to file and refused: the run says so rather than declining."""
    (repo.fake / "go-modules").write_text(GO_UNFIXED)
    (repo.fake / "create.fail").write_text("")
    repo.fails("could not open the needs-a-maintainer issue", FILE_ISSUE="true")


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
    repo.track("Cargo.lock", CARGO_LOCK.format("1.53.1"))
    repo.declines(NOTHING_REMEDIED)
    repo.track("Cargo.lock", CARGO_LOCK.format("1.54.1"))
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
    repo.track("Cargo.lock", "not toml here\n")
    status, _, err = repo.run()
    assert status == 1
    assert err.startswith(f"{COMMAND}: Cargo.lock is not readable: ")
    assert repo.outputs() == {}


def test_a_package_lock_is_read_for_npm(repo: Repo) -> None:
    """The npm tree: install paths dropped, the root package skipped."""
    npm = report_of(AFFECTED)
    npm["findings"] = [
        {
            "subject": "stele@v0.20.0",
            "assertion": "GHSA-x:@scope/a@1.0.0",
            "detail": "GHSA-x affects @scope/a@1.0.0 (npm)",
        }
    ]
    repo.report(dumps(npm), 1)
    repo.untrack("go.mod")
    lock = {
        "packages": {
            "": {"version": "0.20.1"},
            "node_modules/b/node_modules/@scope/a": {"version": "1.0.0"},
            "node_modules/linked": {},
        }
    }
    repo.track("package-lock.json", dumps(lock))
    repo.declines(NOTHING_REMEDIED)
    lock["packages"] = {"node_modules/@scope/a": {"version": "1.1.0"}}
    repo.track("package-lock.json", dumps(lock))
    repo.run()
    assert repo.outputs().get("merge") == "true"


def test_a_package_lock_with_no_packages_resolves_nothing(repo: Repo) -> None:
    """A lockfile v1 has no `packages`: nothing npm resolves to compare."""
    repo.untrack("go.mod")
    repo.track("package-lock.json", dumps({"lockfileVersion": 1}))
    _, out, _ = repo.run()
    assert "a rebuild is the remedy" in out


def test_a_module_with_no_toolchain_is_loud(repo: Repo) -> None:
    """Found by the live run.

    With no `go`, every Go finding compared against nothing and the
    answer was "main remedies nothing" about a tree nobody had
    looked at.
    """
    (repo.bin / "go").unlink()
    repo.fails("go.mod present but go missing — pin go in mise.toml")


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
    repo.report("", 2)
    repo.fails("stele assert blast-radius exited 2")


def test_a_report_that_is_not_json_is_red(repo: Repo) -> None:
    """A verdict with no readable report decides nothing."""
    repo.report("not json", 1)
    status, _, err = repo.run()
    assert status == 1
    assert err.startswith(f"{COMMAND}: stele's report is not readable: ")
    assert repo.outputs() == {}


def test_a_plan_of_the_wrong_shape_is_red(repo: Repo) -> None:
    """A releasing plan with no commit cannot be decided on."""
    repo.plan({"release": True})
    repo.fails("cannot decide: the plan's commit is not an object")


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("PLAN", "PLAN is unset — belt prepare-release writes it"),
        ("GITHUB_REPOSITORY", "GITHUB_REPOSITORY is unset"),
    ],
)
def test_each_input_is_required(repo: Repo, name: str, message: str) -> None:
    """A missing input is named, and nothing is asked."""
    repo.fails(message, **{name: None})
    assert not repo.calls()


@pytest.mark.parametrize("tool", ["gh", "stele"])
def test_each_belt_tool_is_required(repo: Repo, tool: str) -> None:
    """A tool the belt should have put on PATH is named."""
    (repo.bin / tool).unlink()
    repo.fails(f"{tool} missing from the belt")


def test_a_local_run_writes_no_outputs_file(repo: Repo) -> None:
    """With no GITHUB_OUTPUT the decision is printed and nothing written."""
    status, out, _ = repo.run(GITHUB_OUTPUT=None)
    assert status == 0
    assert "security-release: yes" in out
    assert not repo.output.exists()
