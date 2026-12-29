"""`belt certificate-issues` against a stub `gh` on PATH (#1250, #1339).

The stub records every argv and answers `issue list` from the row's
canned search result (or fails), and the listing of open issues that
filing reads (#3563) from its own. Each row calls the helper's `main` in
this process, the row's environment in place for the call (#1673,
#1699), ended as the launcher ends it, and asserts what gh received and
the message printed.

The reports start from stele v0.24.0's own output
(tests/testdata/rekor_monitor/SOURCE.md).
No live run produced a finding, so the finding rows add `findings` to a
copy of the real report in code, in the shape stele's signerVerdict
records them (internal/assert/reconcile.go at v0.24.0): subject
`CT index <n>`, assertion the condition, detail the reason, the CT index
and log, and the claims read.
"""

from __future__ import annotations

import functools
import json
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher
from belt.rekor_monitor import certificate_issues

if TYPE_CHECKING:
    from tests.support import shared as support
    from tests.support import standins

COMMAND = "certificate-issues"

DATA = Path(__file__).resolve().parents[2] / "testdata" / "rekor_monitor"

REPO = "example-owner/example-repo"
RUN = "https://github.com/example-owner/example-repo/actions/runs/300"
LOG = "https://ctfe.sigstore.dev/2022"
PREFIX = "rekor-monitor: certificate at CT index"
OTHER = "example-owner/other/.github/workflows/x.yml"

STUB = """\
import json, os, sys
with open(os.environ["STUB_CALLS"], "a") as f:
    # A body on standard input is logged where the argv says to read it.
    read = lambda: sys.stdin.buffer.read().decode()
    f.write(json.dumps([read() if a == "-" else a for a in sys.argv[1:]]) + "\\n")
if sys.argv[1:3] == ["issue", "list"]:
    if os.environ.get("STUB_LIST_FAIL"):
        print("HTTP 502: Bad Gateway", file=sys.stderr)
        sys.exit(1)
    search = "--search" in sys.argv
    print(os.environ["STUB_LIST"] if search else os.environ.get("STUB_OPEN", "[]"))
if sys.argv[1:3] == ["issue", "create"] and os.environ.get("STUB_CREATE_FAIL"):
    print("HTTP 403: Resource not accessible by integration", file=sys.stderr)
    sys.exit(1)
if sys.argv[1:3] == ["issue", "create"] and os.environ.get("STUB_CREATE_QUIET"):
    sys.exit(1)
"""


def finding(index: int, condition: str, why: str) -> dict[str, object]:
    """Write one finding as stele records it.

    Returns:
        The finding.

    """
    claims = '{"buildSignerDigest":"0000000000000000000000000000000000000000"}'
    detail = f"{why} (CT index {index} of {LOG}; claims read: {claims})"
    return {"subject": f"CT index {index}", "assertion": condition, "detail": detail}


def search(index: int) -> list[str]:
    """Build the dedupe search gh is asked for one index.

    Returns:
        The argv.

    """
    return [
        "issue",
        "list",
        "--repo",
        REPO,
        "--state",
        "all",
        "--limit",
        "100",
        "--search",
        f'"CT index {index}" in:title',
        "--json",
        "number,title",
    ]


# The listing of open issues that filing one reads first.
OPEN: list[str] = [
    "issue",
    "list",
    "--repo",
    REPO,
    "--state",
    "open",
    "--limit",
    "1000",
    "--json",
    "number,title,body,labels",
]


class Harness:
    """A stub gh, its call log and the real report, for each row."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, store: standins.Store
    ) -> None:
        """Lay out a stub gh, its call log, and the real report."""
        self.make_env = env
        self.dir = Path(str(tmp_path))
        bin_dir = self.dir / "bin"
        store.plant(bin_dir / "gh", f"#!{sys.executable}\n{STUB}")
        self.calls = self.dir / "calls.jsonl"
        self.report = self.dir / "report.json"
        raw = (DATA / "report-budget.json").read_bytes()
        self.doc = decoded.as_object(decoded.load_json(raw), "the report")
        # False: the row writes the report file itself (or none at all).
        self.write_report = True
        self.env = self.make_env(
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            GITHUB_REPOSITORY=REPO,
            STUB_CALLS=str(self.calls),
            STUB_LIST="[]",
        )

    def enter(self, monkeypatch: pytest.MonkeyPatch, **env: str) -> list[str]:
        """Write the report and set the leg's world for the helper's main.

        Returns:
            The argv the run is given.

        """
        if self.write_report:
            self.report.write_text(json.dumps(self.doc))
        argv = ["--report", str(self.report), "--run-url", RUN]
        # The leg runs `belt certificate-issues` with no mise task around
        # it, so the finding writer names the command (#1934).
        monkeypatch.setattr(sys, "argv", [COMMAND, *argv])
        for name, value in {**self.env, **env}.items():
            monkeypatch.setenv(name, value)
        return argv

    def gh_calls(self) -> list[list[str]]:
        """Read what the stub gh was called with.

        Returns:
            Each call's argv, in order.

        """
        if not self.calls.exists():
            return []
        lines = self.calls.read_bytes().splitlines()
        return [
            [
                decoded.as_str(arg, "an argument")
                for arg in decoded.as_array(decoded.load_json(line), "a call")
            ]
            for line in lines
        ]


@pytest.fixture
def harness(tmp_path: Path, env: support.Env, store: standins.Store) -> Harness:
    """Give each row its own Harness.

    Returns:
        The row's Harness.

    """
    return Harness(tmp_path, env=env, store=store)


def test_no_findings_files_nothing(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real report, no findings: exit 0, gh never called."""
    argv = harness.enter(monkeypatch)
    status = launcher.ended(lambda: certificate_issues.main(argv))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert harness.gh_calls() == []
    assert out.strip() == "findings: 0 certificate(s) did not reconcile"


def test_one_issue_per_certificate(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two conditions of one certificate and one of another: two issues."""
    harness.doc["findings"] = [
        finding(448200001, "foreign", f"called {OTHER}"),
        finding(448200001, "chain", "no candidate pins the signer at the digest"),
        finding(448199999, "run", "the forge answers 404 for run 1"),
    ]
    argv = harness.enter(monkeypatch)
    status = launcher.ended(lambda: certificate_issues.main(argv))
    out, err = capfd.readouterr()
    assert status == 0, err
    calls = harness.gh_calls()
    first, second = (c for c in calls if c[:2] == ["issue", "create"])
    assert calls == [
        search(448199999),
        OPEN,
        first,
        search(448200001),
        OPEN,
        second,
    ]
    assert first[:6] == [
        "issue",
        "create",
        "--repo",
        REPO,
        "--title",
        f"{PREFIX} 448199999 did not reconcile (run)",
    ]
    assert second[5] == f"{PREFIX} 448200001 did not reconcile (foreign, chain)"
    text = second[7]
    assert f"- CT index: 448200001 ({LOG})\n" in text
    assert f"- Found by: {RUN}\n" in text
    assert (
        f"- **foreign**: called {OTHER} (CT index 448200001 of {LOG}; claims read:"
        in text
    )
    chain = "- **chain**: no candidate pins the signer at the digest (CT index"
    assert chain in text
    filed = "findings: CT index 448200001: filed (foreign, chain)"
    assert filed in out
    assert "findings: 2 certificate(s) did not reconcile" in out


def test_one_condition_twice_is_one_line(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two findings of one condition: one line, both reasons (#1557).

    prop_certificate_issues.py's shrunk example was two findings with no
    condition at all, written as two lines that each named "".
    """
    harness.doc["findings"] = [
        finding(448200001, "chain", "no candidate pins the signer"),
        finding(448200001, "chain", "the digest is\nnot the release's"),
    ]
    argv = harness.enter(monkeypatch)
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == 0, err
    create = harness.gh_calls()[-1]
    assert create[5] == f"{PREFIX} 448200001 did not reconcile (chain)"
    text = create[7]
    assert text.count("- **chain**: ") == 1
    assert "- **chain**: no candidate pins the signer (CT index" in text
    assert "; the digest is not the release's (CT index" in text


def test_already_filed_is_not_filed_again(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An issue for the index, open or closed: no second one."""
    harness.doc["findings"] = [finding(448200001, "run", "gone")]
    listing = [
        {"number": 5, "title": f"{PREFIX} 4482000010 did not reconcile (run)"},
        {"number": 6, "title": f"{PREFIX} 448200001 did not reconcile (run)"},
    ]
    argv = harness.enter(monkeypatch, STUB_LIST=json.dumps(listing))
    status = launcher.ended(lambda: certificate_issues.main(argv))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert harness.gh_calls() == [search(448200001)]
    assert "findings: CT index 448200001: already filed as #6" in out


def test_a_longer_index_is_not_this_one(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A title for CT index 4482000010 does not dedupe CT index 448200001."""
    harness.doc["findings"] = [finding(448200001, "run", "gone")]
    listing = [
        {"number": 5, "title": f"{PREFIX} 4482000010 did not reconcile (run)"},
    ]
    argv = harness.enter(monkeypatch, STUB_LIST=json.dumps(listing))
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == 0, err
    assert harness.gh_calls()[-1][:2] == ["issue", "create"]


def test_search_failure_saves_nothing(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dedupe search failing: exit 2 by name, nothing created."""
    harness.doc["findings"] = [finding(448200001, "run", "gone")]
    argv = harness.enter(monkeypatch, STUB_LIST_FAIL="1")
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == certificate_issues.EXIT_ERROR
    assert harness.gh_calls() == [search(448200001)]
    assert err.strip() == (
        "certificate-issues:"
        " gh issue list failed (exit 1): HTTP 502: Bad Gateway;"
        " the checkpoint is not saved"
    )


def test_create_failure_saves_nothing(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An issue that cannot be created: exit 2 by name."""
    harness.doc["findings"] = [finding(448200001, "run", "gone")]
    argv = harness.enter(monkeypatch, STUB_CREATE_FAIL="1")
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == certificate_issues.EXIT_ERROR
    assert err.strip() == (
        "certificate-issues:"
        " gh issue create failed (exit 1): HTTP 403: Resource not"
        " accessible by integration; the checkpoint is not saved"
    )


def test_no_report(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stele refused before judging (empty stdout): exit 2 by name."""
    harness.write_report = False
    harness.report.write_text("")
    argv = harness.enter(monkeypatch)
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == certificate_issues.EXIT_ERROR
    assert harness.gh_calls() == []
    assert err.strip() == (
        "certificate-issues:"
        " stele wrote no report: it refused before judging (its reason"
        " is in its own step); the checkpoint is not saved"
    )


def test_report_not_json(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A report that is not JSON: exit 2 by name."""
    harness.write_report = False
    text = "stele assert: the run could not see enough\n"
    harness.report.write_text(text)
    argv = harness.enter(monkeypatch)
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == certificate_issues.EXIT_ERROR
    prefix = f"certificate-issues: {harness.report}: stele's report is not JSON: "
    assert err.startswith(prefix)


def test_report_not_utf8(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A report that is not UTF-8: exit 2 by name, never a traceback.

    prop_certificate_issues.py's shrunk example (#1557): the one byte 0x80.
    """
    harness.write_report = False
    harness.report.write_bytes(b"\x80")
    argv = harness.enter(monkeypatch)
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == certificate_issues.EXIT_ERROR, err
    assert err.startswith(
        f"certificate-issues: {harness.report}: stele's report is not JSON: "
    )


def test_report_nested_past_the_parser(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """JSON nested past the parser's depth: exit 2 by name (#1557)."""
    harness.write_report = False
    harness.report.write_bytes(b"[" * 100_000)
    argv = harness.enter(monkeypatch)
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == certificate_issues.EXIT_ERROR, err
    assert err.startswith(
        f"certificate-issues: {harness.report}: stele's report is not JSON: "
    )


def test_report_from_another_target(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another verb's report: exit 2 by name, nothing filed."""
    harness.doc["target"] = "assert tags"
    argv = harness.enter(monkeypatch)
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == certificate_issues.EXIT_ERROR
    assert err.strip() == (
        "certificate-issues:"
        " the report is not stele's assert signer-certificates report;"
        " the checkpoint is not saved"
    )


def test_a_report_from_another_target_raises_the_refusal(tmp_path: Path) -> None:
    """The reader's refusal: its words, no subject, this tool's status 2."""
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"target": "assert tags"}))
    with pytest.raises(findings.RefusedError) as refused:
        certificate_issues.read_report(report)
    assert (str(refused.value), refused.value.subject, refused.value.status) == (
        "the report is not stele's assert signer-certificates report",
        "",
        2,
    )


def test_subject_not_a_ct_index(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A finding that is no CT index's, or no object: exit 2, nothing filed."""
    rows: dict[str, tuple[object, str]] = {
        "another subject": (
            {"subject": "population", "assertion": "run", "detail": "x"},
            "a finding's subject is not a CT index: 'population'",
        ),
        "a subject that is not text": (
            {"subject": 7, "assertion": "run", "detail": "x"},
            "a finding's subject is not a CT index: 7",
        ),
        "no subject": (
            {"assertion": "run", "detail": "x"},
            "a finding's subject is not a CT index: ''",
        ),
        "no object": (7, "a finding is not an object: 7"),
    }
    for item, why in rows.values():
        harness.doc["findings"] = [item]
        argv = harness.enter(monkeypatch)
        status = launcher.ended(functools.partial(certificate_issues.main, argv))
        err = capfd.readouterr().err
        assert status == certificate_issues.EXIT_ERROR
        assert harness.gh_calls() == []
        assert err.strip() == f"certificate-issues: {why}; the checkpoint is not saved"


def test_no_repository(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """GITHUB_REPOSITORY unset: exit 2 by name, gh never called."""
    argv = harness.enter(monkeypatch, GITHUB_REPOSITORY="")
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == certificate_issues.EXIT_ERROR
    assert harness.gh_calls() == []
    assert err.strip() == f"{COMMAND}: GITHUB_REPOSITORY must be set"


def test_a_search_answer_that_is_not_a_list_of_issues(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each wrong shape of the search's answer: exit 2 by name."""
    harness.doc["findings"] = [finding(448200001, "run", "gone")]
    title = json.dumps(f"{PREFIX} 448200001 did not reconcile (run)")
    rows = {
        '{"number": 7}': "the answer is not a list",
        "[7]": "issue 0 is not an object",
        '[{"number": 7}]': "issue 0: title is not a string",
        f'[{{"number": "7", "title": {title}}}]': ("issue 0: number is not an integer"),
    }
    for answer, why in rows.items():
        argv = harness.enter(monkeypatch, STUB_LIST=answer)
        status = launcher.ended(functools.partial(certificate_issues.main, argv))
        err = capfd.readouterr().err
        assert status == certificate_issues.EXIT_ERROR
        assert err.strip() == (
            "certificate-issues:"
            " gh issue list answered something that is not a list"
            f" of issues: {why}; the checkpoint is not saved"
        )


def test_a_search_answer_that_is_not_json(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A search answer that is not strict JSON: exit 2 by name."""
    harness.doc["findings"] = [finding(448200001, "run", "gone")]
    argv = harness.enter(monkeypatch, STUB_LIST='{"a": 1, "a": 2}')
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == certificate_issues.EXIT_ERROR
    assert err.strip() == (
        "certificate-issues: gh issue list answered something that is not JSON:"
        ' duplicate key "a"; the checkpoint is not saved'
    )


def test_findings_that_are_not_a_list(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Findings of another kind, falsy or not: exit 2 by name (#1683)."""
    values: tuple[object, ...] = ("", 0, {}, "ab")
    for value in values:
        harness.doc["findings"] = value
        argv = harness.enter(monkeypatch)
        status = launcher.ended(functools.partial(certificate_issues.main, argv))
        err = capfd.readouterr().err
        assert status == certificate_issues.EXIT_ERROR
        assert err.strip() == (
            "certificate-issues:"
            f" the report's findings are not a list: {value!r};"
            " the checkpoint is not saved"
        )


def test_report_with_a_key_twice(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A report that is not strict JSON is not JSON here: exit 2 by name."""
    harness.write_report = False
    harness.report.write_text('{"target": "x", "target": "y"}')
    argv = harness.enter(monkeypatch)
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == certificate_issues.EXIT_ERROR
    assert err.strip() == (
        f"certificate-issues: {harness.report}:"
        ' stele\'s report is not JSON: duplicate key "target";'
        " the checkpoint is not saved"
    )


def test_the_issue_filed(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A certificate's issue, every argument and the whole body."""
    harness.doc["findings"] = [finding(448200001, "run", "gone")]
    argv = harness.enter(monkeypatch)
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == 0, err
    detail = finding(448200001, "run", "gone")["detail"]
    body = "\n".join([
        "The signer-identity watch found a certificate at CT index 448200001",
        "that does not reconcile against a signing the org performed.",
        "",
        f"- CT index: 448200001 ({LOG})",
        f"- Found by: {RUN}",
        "",
        "Failed, with stele's reason and the claims it read:",
        f"- **run**: {detail}",
        "",
        'Runbook: docs/runbook.md, "rekor-monitor: a certificate did not reconcile".',
        "",
    ])
    create = [
        "issue",
        "create",
        "--repo",
        REPO,
        "--title",
        f"{PREFIX} 448200001 did not reconcile (run)",
        "--body-file",
        body,
        "--label",
        "red-check",
    ]
    assert harness.gh_calls() == [search(448200001), OPEN, create]


def test_an_open_issue_the_search_missed_is_not_filed_again(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The search index lags: an open issue of the title is the one filed."""
    harness.doc["findings"] = [finding(448200001, "run", "gone")]
    named = {"number": 7, "title": f"{PREFIX} 448200001 did not reconcile (run)"}
    argv = harness.enter(monkeypatch, STUB_OPEN=json.dumps([named]))
    status = launcher.ended(lambda: certificate_issues.main(argv))
    out, err = capfd.readouterr()
    assert status == 0, err
    assert harness.gh_calls() == [search(448200001), OPEN]
    assert "findings: CT index 448200001: already filed as #7" in out


def test_fields_left_out_are_empty(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No log, no condition, no reason: each written empty, never "None"."""
    del harness.doc["subject"]
    harness.doc["findings"] = [{"subject": "CT index 5"}]
    argv = harness.enter(monkeypatch)
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == 0, err
    call = harness.gh_calls()[-1]
    assert call[5] == f"{PREFIX} 5 did not reconcile ()"
    assert "\n- CT index: 5 ()\n" in call[7]
    assert "\n- ****: \n" in call[7]


def test_a_filed_certificate_does_not_stop_the_next(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first index already filed: the second is still filed."""
    harness.doc["findings"] = [
        finding(448200001, "run", "gone"),
        finding(448200002, "run", "gone"),
    ]
    listing = [{"number": 6, "title": f"{PREFIX} 448200001 did not reconcile (run)"}]
    argv = harness.enter(monkeypatch, STUB_LIST=json.dumps(listing))
    status = launcher.ended(lambda: certificate_issues.main(argv))
    out, err = capfd.readouterr()
    assert status == 0, err
    heads = [c[:2] for c in harness.gh_calls()]
    assert heads == [*[["issue", "list"]] * 3, ["issue", "create"]]
    assert out.splitlines() == [
        "findings: CT index 448200001: already filed as #6",
        "findings: CT index 448200002: filed (run)",
        "findings: 2 certificate(s) did not reconcile",
    ]


def test_a_failure_that_says_nothing(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The forge failing with no output: exit 2, the absence named."""
    harness.doc["findings"] = [finding(448200001, "run", "gone")]
    argv = harness.enter(monkeypatch, STUB_CREATE_QUIET="1")
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == certificate_issues.EXIT_ERROR
    assert err.strip() == (
        "certificate-issues:"
        " gh issue create failed (exit 1): no output; the checkpoint is not saved"
    )


def test_no_report_file(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No report file at all: exit 2, named as stele writing none."""
    harness.write_report = False
    argv = harness.enter(monkeypatch)
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == certificate_issues.EXIT_ERROR
    assert err.strip() == (
        "certificate-issues:"
        " stele wrote no report: it refused before judging (its reason"
        " is in its own step); the checkpoint is not saved"
    )


def test_repository_unset(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """GITHUB_REPOSITORY absent, not only empty: exit 2 by name."""
    argv = harness.enter(monkeypatch)
    monkeypatch.delenv("GITHUB_REPOSITORY")
    status = launcher.ended(lambda: certificate_issues.main(argv))
    err = capfd.readouterr().err
    assert status == certificate_issues.EXIT_ERROR
    assert harness.gh_calls() == []
    assert err.strip() == f"{COMMAND}: GITHUB_REPOSITORY must be set"


def test_each_argument_is_required(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No arguments: a usage error naming both, nothing filed."""
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        certificate_issues.main([])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.splitlines()[-1] == (
        "belt certificate-issues: error: the following arguments are required:"
        " --report, --run-url"
    )


def test_an_index_longer_than_a_log_s_is_no_index(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """More digits than an integer reader takes: exit 2 by name (#3668)."""
    subject = f"CT index {'9' * 4301}"
    harness.doc["findings"] = [{"subject": subject}]
    argv = harness.enter(monkeypatch)
    status = launcher.ended(lambda: certificate_issues.main(argv))
    assert (status, capfd.readouterr().err) == (
        certificate_issues.EXIT_ERROR,
        (
            f"{COMMAND}: a finding's subject is not a CT index: {subject!r};"
            " the checkpoint is not saved\n"
        ),
    )


def test_a_nul_in_a_finding_is_filed(
    harness: Harness, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """In the title and in the body, where no argument holds one: U+FFFD."""
    harness.doc["findings"] = [
        {"subject": "CT index 5", "assertion": "a\0b", "detail": "c\0d"}
    ]
    argv = harness.enter(monkeypatch)
    status = launcher.ended(lambda: certificate_issues.main(argv))
    assert (status, capfd.readouterr().err) == (0, "")
    call = harness.gh_calls()[-1]
    assert call[5] == f"{PREFIX} 5 did not reconcile (a\ufffdb)"
    assert "\n- **a\ufffdb**: c\ufffdd\n" in call[7]


@pytest.mark.parametrize("breaks", ["\r", "\f", "\u2028", "\r\n"])
def test_a_field_opens_no_line_of_the_body(breaks: str) -> None:
    """Markdown ends a line at a carriage return, so a field is folded (#3566)."""
    assert certificate_issues.one_line(f"a{breaks}- b") == "a - b"
