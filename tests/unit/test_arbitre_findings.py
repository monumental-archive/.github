"""arbitre's SARIF report, read into finding records (#1955, #3538, #3569).

Rows for `belt arbitre-findings`, its `main` called in this process as
`audit:actions` runs it, ended as the launcher ends it,
ORG_FINDINGS and MISE_TASK_NAME set, in a tree that tracks the
workflow, over a stub `arbitre` on PATH that logs its arguments and what
shellcheck is told, writes a line to stderr, prints the row's document
and exits with the row's status (#2706).

`audit:actions` asks GitHub, so its fixture is arbitre 3.2.0's own
SARIF from one real run by the lane, 2026-12-28, quoted in QUOTED with
its command:

    arbitre --config-file=mise/arbitre.yaml --online=strict
      --select=ref-version-mismatch,action-release-cooldown,stale-action-refs
      --format=sarif .github/workflows/a.yml

over a workflow that pins actions/checkout v7.0.1's commit with the
comment `# v7.0.0`, and jdx/mise-action v5.7.1, two days old that day;
it exited 1; SOURCE is those two lines, planted wherever a row runs,
since the message is `<ruleId>: <the file's line, trimmed>` (the owner's
ruling on #1955). Four rows run the belt's pinned arbitre itself: its
offline report is read, two lines of one rule two records with two
messages; a run that reaches no GitHub is refused, never green; and over
a stand-in GitHub each exemption of the delivered config lets its own pin
go and no other, and a call into another repository is held to the
workflow there (#3579). Another row moves the age in
the text and the message stays; a missing file and a line past the end
are refused by name. With no file tracked, the command skips.
"""

import base64
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import TYPE_CHECKING, override

import pytest

from belt import arbitre, arbitre_findings, decoded, findings, launcher, tool_run
from belt.tree import ROOT
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from tests.support import standins

TASK = "audit:actions"
UNFINISHED = 3  # arbitre's status when it skipped a lookup
WORKFLOW = ".github/workflows/a.yml"
LIED = "3d3c42e5aac5ba805825da76410c181273ba90b1"
YOUNG = "a5ec3d509d64a7ab52a24d42140b1d69468bb72d"
MISMATCH = (
    'the version comment "# v7.0.0" does not match the commit pinned in action'
    f' "actions/checkout@{LIED}": tag "v7.0.0" points to commit 9c091bb21b7c, but'
    ' the pinned commit is tagged "v7", "v7.0.1". either the comment is stale or'
    " the SHA is wrong, so check which one is meant: update the comment, or pin"
    " the commit of the version you mean"
)
COOLDOWN = (
    f'action "jdx/mise-action@{YOUNG}" is at a version that is younger than the'
    " cooldown of 7 days: v5.7.1 was released 2 days ago, on 2026-12-26. wait for"
    " the version to age before you use it: a compromised release is usually found"
    " within days"
)


def location(line: int) -> dict[str, object]:
    """Write one SARIF location as arbitre prints it.

    Returns:
        The location.

    """
    return {
        "physicalLocation": {
            "artifactLocation": {"uri": WORKFLOW},
            "region": {"startLine": line},
        }
    }


def result(rule: str, text: str, line: int) -> dict[str, object]:
    """Write one SARIF result as arbitre prints it.

    Returns:
        The result.

    """
    return {
        "ruleId": rule,
        "level": "warning",
        "message": {"text": text},
        "locations": [location(line)],
    }


def sarif(*results: object, version: str = "2.1.0") -> str:
    """Write a SARIF log as arbitre 3.2.0 prints it.

    Returns:
        The document.

    """
    doc: dict[str, object] = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": version,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "arbitre",
                        "version": "3.2.0",
                        "informationUri": "https://github.com/jdx/arbitre",
                    }
                },
                "results": list(results),
            }
        ],
    }
    return json.dumps(doc, indent=2)


QUOTED = sarif(
    result("ref-version-mismatch", MISMATCH, 6),
    result("action-release-cooldown", COOLDOWN, 7),
)
# The two lines the real run judged, in the least workflow that holds them.
SOURCE = (
    "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n"
    f"      - uses: actions/checkout@{LIED} # v7.0.0\n"
    f"      - uses: jdx/mise-action@{YOUNG} # v5.7.1\n"
)
# A workflow the whole config finds nothing in, up to its jobs.
CLEAN = (
    "name: w\non: push\npermissions: {}\n"
    "concurrency:\n  group: w\n  cancel-in-progress: false\n"
    "defaults:\n  run:\n    shell: bash\n"
    "jobs:\n  a:\n    name: a\n"
)
STEPS = "    runs-on: ubuntu-26.04\n    timeout-minutes: 5\n    steps:\n"
LIED_LINE = f"ref-version-mismatch: - uses: actions/checkout@{LIED} # v7.0.0"
YOUNG_LINE = f"action-release-cooldown: - uses: jdx/mise-action@{YOUNG} # v5.7.1"
QUOTED_RECORDS: list[dict[str, object]] = [
    {
        "v": 1,
        "task": TASK,
        "subject": WORKFLOW,
        "message": LIED_LINE,
        "detail": [MISMATCH, "line 6"],
    },
    {
        "v": 1,
        "task": TASK,
        "subject": WORKFLOW,
        "message": YOUNG_LINE,
        "detail": [COOLDOWN, "line 7"],
    },
]
SAID = "warning: a line of arbitre's own"

STUB = """\
import os, sys
with open(os.environ["STUB_LOG"], "a") as log:
    log.write("\\t".join([*sys.argv[1:], os.environ["SHELLCHECK_OPTS"]]) + "\\n")
print("warning: a line of arbitre's own", file=sys.stderr)
with open(os.environ["STUB_DOC"]) as doc:
    sys.stdout.write(doc.read())
sys.exit(int(os.environ["STUB_RC"]))
"""


def records(file: Path) -> list[dict[str, object]]:
    """Read every record appended to a findings file.

    Returns:
        The records, in order; none when the file was not written.

    """
    if not file.exists():
        return []
    return [
        decoded.as_object(decoded.load_json(line), "a record")
        for line in file.read_bytes().splitlines()
    ]


def refused(file: Path, stderr: str, subject: str = "") -> None:
    """Hold a refusal to one record: its own, none of the report's (#1934)."""
    got = records(file)
    assert len(got) == 1
    assert got[0]["subject"] == subject
    at = f"{TASK}: {subject}: " if subject else f"{TASK}: "
    assert f"{at}{got[0]['message']}\n" in stderr


class Stubbed:
    """A stub arbitre on PATH, its log, the findings file."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        env: support.Env,
        track: support.Track,
        store: standins.Store,
    ) -> None:
        """Lay out the stub, its log, the findings file and the tracked workflow."""
        self.make_env = env
        self.track = track
        self.dir = tmp_path
        self.bin = self.dir / "bin"
        store.plant(self.bin / "arbitre", f"#!{sys.executable}\n{STUB}")
        self.log = self.dir / "arbitre.log"
        self.doc = self.dir / "doc.json"
        self.file = self.dir / "findings" / "job.jsonl"
        (self.dir / ".github" / "workflows").mkdir(parents=True)
        (self.dir / WORKFLOW).write_text(SOURCE)
        track(self.dir)

    def enter(self, monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
        """Stand in the row's directory as a task runs the adapter, under `env`."""
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("GH_TOKEN", "none")
        monkeypatch.chdir(self.dir)

    def stub_env(self, document: str, status: int, path: str | None) -> dict[str, str]:
        """Give a run the stub's answer and the findings file.

        Returns:
            The environment.

        """
        self.doc.write_text(document)
        return self.make_env(
            PATH=path or f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            ORG_FINDINGS=str(self.file),
            MISE_TASK_NAME=TASK,
            STUB_LOG=str(self.log),
            STUB_DOC=str(self.doc),
            STUB_RC=str(status),
        )


@pytest.fixture
def stubbed(
    tmp_path: Path, env: support.Env, track: support.Track, store: standins.Store
) -> Stubbed:
    """Give each row its own Stubbed.

    Returns:
        The row's Stubbed.

    """
    return Stubbed(tmp_path, env=env, track=track, store=store)


class Adapter(Stubbed):
    """The adapter over a stub arbitre."""

    def answer(
        self,
        monkeypatch: pytest.MonkeyPatch,
        document: str,
        status: int,
        path: str | None = None,
    ) -> None:
        """Have the stub answer `document` and `status` when the adapter runs."""
        self.enter(monkeypatch, self.stub_env(document, status, path))


@pytest.fixture
def adapter(
    tmp_path: Path, env: support.Env, track: support.Track, store: standins.Store
) -> Adapter:
    """Give each row its own Adapter.

    Returns:
        The row's Adapter.

    """
    return Adapter(tmp_path, env=env, track=track, store=store)


def run() -> int:
    """Run the command as the task does, ended as the launcher ends it.

    Returns:
        Its status.

    """
    return launcher.ended(lambda: arbitre_findings.main([]))


def test_the_quoted_report_is_two_records(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The real run's log: two records, the lines in the detail, its 1."""
    adapter.answer(monkeypatch, QUOTED, arbitre.REPORTED)
    status = run()
    out, err = capfd.readouterr()
    assert status == arbitre.REPORTED, err
    assert records(adapter.file) == QUOTED_RECORDS
    assert err.splitlines() == [
        SAID,
        f"{TASK}: {WORKFLOW}: {LIED_LINE}",
        f"  {MISMATCH}",
        "  line 6",
        f"{TASK}: {WORKFLOW}: {YOUNG_LINE}",
        f"  {COOLDOWN}",
        "  line 7",
    ]
    assert out == f"{TASK}: arbitre: 2 finding(s)\n"


def test_a_clean_report_records_nothing(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No results: no record, arbitre's 0."""
    adapter.answer(monkeypatch, sarif(), 0)
    status = run()
    out, err = capfd.readouterr()
    assert status == 0, err
    assert records(adapter.file) == []
    assert out == f"{TASK}: arbitre: 0 finding(s)\n"


def test_another_sarif_version_is_refused_by_name(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """SARIF 2.2: refused, both versions named, exit 1, its one record."""
    adapter.answer(monkeypatch, sarif(version="2.2.0"), 0)
    status = run()
    out, err = capfd.readouterr()
    assert status == 1, err
    assert "the report is SARIF 2.2.0; this adapter reads SARIF 2.1.0" in err
    refused(adapter.file, err)
    assert out == ""


def test_an_unknown_shape_is_refused_by_name(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A log with no `runs`: refused by name, exit 1, its one record."""
    adapter.answer(monkeypatch, '{"version": "2.1.0"}', arbitre.REPORTED)
    status = run()
    out, err = capfd.readouterr()
    assert status == 1, err
    assert (
        f"{TASK}: arbitre exited 1: the output is not arbitre's report:"
        " runs is not a list"
    ) in err
    refused(adapter.file, err)
    assert out == ""


def test_output_that_is_not_json_is_refused_by_name(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A human report: refused with arbitre's status, exit 1."""
    adapter.answer(monkeypatch, "ERROR failed to handle a line\n", arbitre.REPORTED)
    status = run()
    _out, err = capfd.readouterr()
    assert status == 1, err
    assert f"{TASK}: arbitre exited 1: the output is not arbitre's report" in err
    refused(adapter.file, err)


def test_a_malformed_result_records_none(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """One result with no location: refused, none of the report's recorded."""
    bad = result("ref-version-mismatch", MISMATCH, 6) | {"locations": []}
    adapter.answer(
        monkeypatch,
        sarif(result("ref-version-mismatch", "x", 1), bad),
        arbitre.REPORTED,
    )
    status = run()
    _out, err = capfd.readouterr()
    assert status == 1, err
    assert "runs[0].results[1]: locations is empty" in err
    refused(adapter.file, err)


RESULT = "runs[0].results[0]"
AT = f"{RESULT}: locations[0]"
LOCATED = result("ref-version-mismatch", MISMATCH, 6)


def at(physical: dict[str, object]) -> dict[str, object]:
    """Write the result with one physical location, as a row shapes it.

    Returns:
        The result.

    """
    return LOCATED | {"locations": [{"physicalLocation": physical}]}


# Each field the reader reads, wrongly shaped in turn, and the path its
# refusal names.
WRONG_FIELDS: list[tuple[object, str]] = [
    (1, f"{RESULT} is not an object"),
    (LOCATED | {"message": 1}, f"{RESULT}: message is not an object"),
    (LOCATED | {"message": {}}, f"{RESULT}: message.text is not a string"),
    (LOCATED | {"locations": {}}, f"{RESULT}: locations is not a list"),
    (LOCATED | {"locations": [1]}, f"{AT} is not an object"),
    (LOCATED | {"locations": [{}]}, f"{AT}: physicalLocation is not an object"),
    (at({}), f"{AT}: artifactLocation is not an object"),
    (at({"artifactLocation": {}}), f"{AT}: artifactLocation.uri is not a string"),
    (at({"artifactLocation": {"uri": WORKFLOW}}), f"{AT}: region is not an object"),
    (
        at({"artifactLocation": {"uri": "a\0b"}, "region": {"startLine": 1}}),
        f"{AT}: the uri is not a path",
    ),
    (
        at({"artifactLocation": {"uri": WORKFLOW}, "region": {"startLine": "6"}}),
        f"{AT}: region.startLine is not an integer",
    ),
    (
        {k: v for k, v in LOCATED.items() if k != "ruleId"},
        f"{RESULT}: ruleId is not a string",
    ),
]


@pytest.mark.parametrize(("item", "message"), WRONG_FIELDS)
def test_each_wrong_field_is_refused_by_its_path(
    stubbed: Stubbed, monkeypatch: pytest.MonkeyPatch, item: object, message: str
) -> None:
    """Every field of a result, wrongly shaped: the refusal names where."""
    monkeypatch.chdir(stubbed.dir)
    with pytest.raises(arbitre_findings.NotAReportError) as refused:
        arbitre_findings.read_report(sarif(item).encode())
    assert str(refused.value) == f"the output is not arbitre's report: {message}"


WRONG_LOGS: list[tuple[object, str]] = [
    ([], "the report is not an object"),
    ({"version": 2}, "version is not a string"),
    ({"version": "2.1.0", "runs": [1]}, "runs[0] is not an object"),
    ({"version": "2.1.0", "runs": [{"results": {}}]}, "runs[0]: results is not a list"),
]


@pytest.mark.parametrize(("doc", "message"), WRONG_LOGS)
def test_each_wrong_log_is_refused_by_its_path(doc: object, message: str) -> None:
    """The log and its runs, wrongly shaped: the refusal names where."""
    with pytest.raises(arbitre_findings.NotAReportError) as refused:
        arbitre_findings.read_report(json.dumps(doc).encode())
    assert str(refused.value) == f"the output is not arbitre's report: {message}"


def test_a_day_later_leaves_the_message(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The age in the text moves: the message is unchanged."""
    later = COOLDOWN.replace("2 days ago", "3 days ago")
    adapter.answer(
        monkeypatch,
        sarif(result("action-release-cooldown", later, 7)),
        arbitre.REPORTED,
    )
    status = run()
    _out, err = capfd.readouterr()
    assert status == arbitre.REPORTED, err
    got = [(r["message"], r["detail"]) for r in records(adapter.file)]
    assert got == [(YOUNG_LINE, [later, "line 7"])]


def test_a_missing_file_is_refused_by_name(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A result naming a file that is not there: refused, 1, its one record."""
    (adapter.dir / WORKFLOW).unlink()
    adapter.answer(monkeypatch, QUOTED, arbitre.REPORTED)
    status = run()
    _out, err = capfd.readouterr()
    assert status == 1, err
    assert (
        f"{TASK}: {WORKFLOW}: arbitre exited 1: the output is not arbitre's report:"
        " runs[0].results[0]: locations[0]: [Errno 2] No such file"
        f" or directory: '{WORKFLOW}'\n"
    ) in err
    refused(adapter.file, err, WORKFLOW)


def test_a_uri_is_read_as_the_file_it_names(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The pinned arbitre's own report, of a name its URI has to encode."""
    named = ".github/workflows/a b%20é#.yml"
    (adapter.dir / named).write_text(
        "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n"
        "      - uses: actions/checkout@v4\n"
    )
    adapter.enter(monkeypatch, adapter.make_env(ORG_FINDINGS=str(adapter.file)))
    command = [*arbitre.COMMAND, "--no-online", "--select=unpinned-uses"]
    status = arbitre_findings.recorded([*command, "--format=sarif", named])
    _out, err = capfd.readouterr()
    assert status == arbitre.REPORTED, err
    assert [(each["subject"], each["message"]) for each in records(adapter.file)] == [
        (named, "unpinned-uses: - uses: actions/checkout@v4")
    ]


def test_a_uri_of_bytes_that_are_not_utf8_names_their_file() -> None:
    """The path is the one the file system gives such a name, here of no file."""
    item = at({"artifactLocation": {"uri": "a%FF.yml"}, "region": {"startLine": 1}})
    with pytest.raises(arbitre_findings.NotAReportError) as refused_by:
        arbitre_findings.read_report(sarif(item).encode())
    assert refused_by.value.subject == os.fsdecode(b"a\xff.yml")


def test_a_file_that_is_not_utf8_is_refused_by_name(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A result naming a file that is not UTF-8: decoded's refusal, by name."""
    (adapter.dir / WORKFLOW).write_bytes(b"jobs: \xff\n")
    adapter.answer(monkeypatch, QUOTED, arbitre.REPORTED)
    status = run()
    _out, err = capfd.readouterr()
    assert status == 1, err
    assert (
        f"{TASK}: {WORKFLOW}: arbitre exited 1: the output is not arbitre's report:"
        " runs[0].results[0]: locations[0]: not UTF-8: byte 6"
        " cannot be decoded\n"
    ) in err
    refused(adapter.file, err, WORKFLOW)


@pytest.mark.parametrize("ends", ["\r", "\x85", "\u2028", "\u2029"])
def test_a_line_end_git_does_not_count_is_refused_by_name(
    ends: str,
    adapter: Adapter,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Its line is numbered by YAML's lines, not the file's (#3566)."""
    (adapter.dir / WORKFLOW).write_bytes(f"# a\n# b{ends}# c\n".encode())
    adapter.answer(monkeypatch, QUOTED, arbitre.REPORTED)
    status = run()
    _out, err = capfd.readouterr()
    assert status == 1, err
    assert (
        f"{TASK}: {WORKFLOW}: arbitre exited 1: the output is not arbitre's report:"
        f" runs[0].results[0]: locations[0]: line 2 holds a U+{ord(ends):04X}, which"
        " ends a line in YAML and not in git\n"
    ) in err
    refused(adapter.file, err, WORKFLOW)


def test_a_line_past_the_end_is_refused_by_name(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A result past the file's last line: refused, 1, its one record."""
    adapter.answer(
        monkeypatch,
        sarif(result("ref-version-mismatch", MISMATCH, 8)),
        arbitre.REPORTED,
    )
    status = run()
    _out, err = capfd.readouterr()
    assert status == 1, err
    assert f"runs[0].results[0]: locations[0]: {WORKFLOW} has no line 8" in err
    refused(adapter.file, err)


def test_a_run_that_did_not_finish_is_refused_after_its_findings(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A 3 from arbitre: what it found is recorded, then that it judged not all."""
    adapter.answer(monkeypatch, QUOTED, UNFINISHED)
    status = run()
    out, err = capfd.readouterr()
    said = "arbitre exited 3: not every action was judged"
    assert (status, out) == (1, f"{TASK}: arbitre: 2 finding(s)\n")
    *report, last = records(adapter.file)
    assert report == QUOTED_RECORDS
    assert (last["subject"], last["message"]) == ("", said)
    assert err.splitlines()[-1] == f"{TASK}: {said}"


def test_the_audit_selects_no_rules(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """One command line: the whole delivered config, online, SARIF (#3579).

    shellcheck is told where the canon tree is, as in the gate.
    """
    (adapter.dir / "x").mkdir()
    (adapter.dir / "x" / "action.yml").write_text("runs: {}\n")
    adapter.track(adapter.dir)
    adapter.answer(monkeypatch, sarif(), 0)
    status = run()
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert adapter.log.read_text().splitlines() == [
        "\t".join([
            *arbitre.COMMAND[1:],
            "--online=strict",
            "--online-token-env=GH_TOKEN",
            "--format=sarif",
            WORKFLOW,
            "x/action.yml",
            f" --source-path={ROOT}",
        ])
    ]


def test_no_action_file_is_skipped_by_name(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No workflow or action tracked: the task's own skip line, and 0."""
    (tmp_path / "a.yml").write_text("on: push\n")
    track(tmp_path)
    as_task(TASK)
    monkeypatch.chdir(tmp_path)
    assert (run(), capfd.readouterr()) == (
        0,
        ("audit:actions: no workflows, actions or templates, skipped\n", ""),
    )


@pytest.mark.parametrize("token", [None, ""])
def test_no_token_is_refused_before_arbitre_starts(
    token: str | None,
    adapter: Adapter,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """GH_TOKEN unset or empty: one finding, 1, arbitre never run (#310)."""
    adapter.answer(monkeypatch, sarif(), 0)
    if token is None:
        monkeypatch.delenv("GH_TOKEN")
    else:
        monkeypatch.setenv("GH_TOKEN", token)
    status = run()
    out, err = capfd.readouterr()
    assert (status, out) == (1, "")
    assert err.splitlines() == [
        f"{TASK}: GH_TOKEN is unset — GitHub answers 60 requests an hour without one,",
        "  too few to judge every action; refusing to start",
    ]
    refused(adapter.file, err)
    assert not adapter.log.exists()


def test_no_arbitre_is_refused_by_name(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No arbitre on PATH: refused by name, exit 127, its one record."""
    adapter.answer(
        monkeypatch, sarif(), 0, path=support.git_only(adapter.dir / "empty")
    )
    status = run()
    _out, err = capfd.readouterr()
    assert status == tool_run.NOT_FOUND, err
    refused(adapter.file, err, "arbitre")


def test_an_arbitre_that_cannot_be_started_is_refused(tmp_path: Path) -> None:
    """In the system's words: a PATH may end in a file, or hold one not run."""
    (tmp_path / "file").touch()
    with pytest.raises(findings.RefusedError) as refused_by:
        arbitre_findings.started([str(tmp_path / "file" / "arbitre")])
    got = refused_by.value
    assert (str(got), got.subject, got.status) == (
        "Not a directory",
        "arbitre",
        tool_run.NOT_EXECUTABLE,
    )


def test_no_arbitre_is_refused_where_it_is_found(tmp_path: Path) -> None:
    """The refusal carries the system's words and the shell's status."""
    with pytest.raises(findings.RefusedError) as refused_by:
        arbitre_findings.recorded([str(tmp_path / "arbitre"), "run"])
    assert (str(refused_by.value), refused_by.value.status) == (
        "No such file or directory",
        tool_run.NOT_FOUND,
    )


def test_a_report_not_read_here_is_refused_with_arbitre_s_status(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal carries arbitre's status in its words, and the status 1."""
    adapter.answer(monkeypatch, '{"version": "2.1.0"}', arbitre.REPORTED)
    with pytest.raises(findings.RefusedError) as refused_by:
        arbitre_findings.recorded(["arbitre", "run"])
    assert (str(refused_by.value), refused_by.value.status) == (
        "arbitre exited 1: the output is not arbitre's report: runs is not a list",
        1,
    )


def test_the_pinned_arbitre_s_report_is_read(
    adapter: Adapter,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Two unpinned actions in one file, judged by arbitre offline.

    One rule, one file: two records with two messages.
    """
    (adapter.dir / WORKFLOW).write_text(
        "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n"
        "      - uses: actions/checkout@v4\n"
        "      - uses: actions/setup-go@v5\n"
    )
    adapter.enter(
        monkeypatch,
        env(ORG_FINDINGS=str(adapter.file), MISE_TASK_NAME=TASK),
    )
    command = [*arbitre.COMMAND, "--no-online", "--select=unpinned-uses"]
    status = arbitre_findings.recorded([*command, "--format=sarif", WORKFLOW])
    _out, err = capfd.readouterr()
    assert status == arbitre.REPORTED, err
    assert [record["message"] for record in records(adapter.file)] == [
        "unpinned-uses: - uses: actions/checkout@v4",
        "unpinned-uses: - uses: actions/setup-go@v5",
    ]


def test_the_pinned_arbitre_without_github_is_never_green(
    adapter: Adapter,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Nothing listens where GitHub should: exit 1, by name, no finding."""
    (adapter.dir / WORKFLOW).write_text(
        f"{CLEAN}{STEPS}      - uses: jdx/mise-action@{YOUNG} # v5.7.1\n"
    )
    adapter.enter(
        monkeypatch,
        env(
            ORG_FINDINGS=str(adapter.file),
            MISE_TASK_NAME=TASK,
            GITHUB_API_URL="http://127.0.0.1:9",
        ),
    )
    status = run()
    out, err = capfd.readouterr()
    assert (status, out) == (1, f"{TASK}: arbitre: 0 finding(s)\n"), err
    refused(adapter.file, err)
    assert "arbitre exited 3: not every action was judged" in err


COMPOSITE = "name: x\ndescription: x\nruns:\n  using: composite\n  steps: []\n"
IMAGE = (
    "name: x\ndescription: x\n"
    "runs:\n  using: docker\n  image: docker://ghcr.io/x/x:v1\n"
)
TWO_DAYS = timedelta(days=2)


@pytest.fixture
def github() -> Iterator[tuple[str, dict[str, object]]]:
    """Answer arbitre's requests on this machine, in the shapes GitHub gives.

    Yields:
        The address, and the answers by path for the row to fill; a path
        with none is a 404.

    """
    answers: dict[str, object] = {}

    class Answer(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked = answers.get(self.path)
            body = json.dumps(asked).encode()
            self.send_response(404 if asked is None else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        @override
        def log_message(self, *_: object) -> None:
            """Say nothing: a row reads what arbitre writes to stderr."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", answers
    server.shutdown()
    server.server_close()


# The pins the config's exemptions are for, and a third party's beside each:
# what the step uses, its comment, the tag GitHub has on the commit, and
# the action's definition.
PINS = [
    ("jdx/mise-action", "v5.7.1", "v5.7.1", COMPOSITE),
    ("monumental-archive/.github/.github/actions/x", "v9.9.9", "v9.9.9", COMPOSITE),
    ("monumental-archive/signer/.github/actions/x", "main", None, COMPOSITE),
    ("actions/untagged", "main", None, COMPOSITE),
    ("actions/mistagged", "v1.0.0", "v2.0.0", COMPOSITE),
    ("ossf/scorecard-action", "v2.6.0", "v2.6.0", IMAGE),
    ("actions/image", "v1.0.0", "v1.0.0", IMAGE),
]
COOLED = "action-release-cooldown"
# Each finding, by rule and repository, and which the config lets go.
REPORTED = {
    (COOLED, "jdx/mise-action"),
    (COOLED, "actions/untagged"),
    (COOLED, "actions/mistagged"),
    (COOLED, "ossf/scorecard-action"),
    (COOLED, "actions/image"),
    ("stale-action-refs", "actions/untagged"),
    ("ref-version-mismatch", "actions/mistagged"),
    ("unpinnable-action", "actions/image"),
}
EXEMPT = {
    (COOLED, "monumental-archive/.github"),
    (COOLED, "monumental-archive/signer"),
    ("stale-action-refs", "monumental-archive/signer"),
    ("unpinnable-action", "ossf/scorecard-action"),
}


def pinned(
    answers: dict[str, object], uses: str, sha: str, tag: str | None, text: str
) -> None:
    """Have GitHub answer for one pin, two days old.

    `uses` ends in the file `text` is.
    """
    then = (datetime.now(UTC) - TWO_DAYS).strftime("%Y-%m-%dT%H:%M:%SZ")
    owner, name, path = uses.split("/", 2)
    repo = f"/repos/{owner}/{name}"
    answers |= {
        "/advisories?ecosystem=actions&per_page=100": [],
        repo: {
            "full_name": f"{owner}/{name}",
            "archived": False,
            "default_branch": "main",
            "owner": {"login": owner},
        },
        f"{repo}/contents/{path}?ref={sha}": {
            "type": "file",
            "encoding": "base64",
            "size": len(text),
            "content": base64.b64encode(text.encode()).decode(),
        },
        f"{repo}/tags?per_page=100": (
            [{"name": tag, "commit": {"sha": sha}}] if tag else []
        ),
        f"{repo}/git/ref/heads/main": {
            "ref": "refs/heads/main",
            "object": {"type": "commit", "sha": sha},
        },
        f"{repo}/compare/{sha}...{sha}?per_page=1": {"status": "identical"},
        f"{repo}/releases/tags/{tag}": {"tag_name": tag, "published_at": then},
        f"{repo}/git/commits/{sha}": {"sha": sha, "committer": {"date": then}},
    }


def served(answers: dict[str, object]) -> str:
    """Have GitHub answer for each of PINS.

    Returns:
        The workflow that uses them.

    """
    steps = ""
    for number, (uses, comment, tag, text) in enumerate(PINS, 1):
        sha = str(number) * 40
        steps += f"      - uses: {uses}@{sha} # {comment}\n"
        pinned(answers, f"{uses}/action.yml", sha, tag, text)
    return f"{CLEAN}{STEPS}{steps}"


def judged(file: Path) -> set[tuple[str, str]]:
    """Read which rule each record is of, and which repository it is on.

    Returns:
        The pairs.

    """
    said = [str(record["message"]) for record in records(file)]
    return {
        (
            line.split(": ")[0],
            "/".join(line.split("uses: ")[1].split("@")[0].split("/")[:2]),
        )
        for line in said
    }


def test_the_config_exempts_its_own_pins_and_no_other(
    adapter: Adapter,
    env: support.Env,
    github: tuple[str, dict[str, object]],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each exemption lets its pin go; the same finding elsewhere is red.

    Without the config's ignores each exempt pin is a finding. The
    signer's `# main` is not one of them for `ref-version-mismatch`:
    arbitre reads a version there, and a branch's name is none (#1340).
    """
    address, answers = github
    (adapter.dir / WORKFLOW).write_text(served(answers))
    adapter.enter(
        monkeypatch,
        env(
            ORG_FINDINGS=str(adapter.file),
            MISE_TASK_NAME=TASK,
            GITHUB_API_URL=address,
            XDG_CACHE_HOME=str(adapter.dir / "cache"),
        ),
    )
    status = run()
    out, err = capfd.readouterr()
    assert judged(adapter.file) == REPORTED, err
    assert (status, out) == (1, f"{TASK}: arbitre: {len(REPORTED)} finding(s)\n")
    adapter.file.unlink()
    arbitre_findings.recorded([*arbitre_findings.ONLINE, "--no-ignores", WORKFLOW])
    assert judged(adapter.file) == REPORTED | EXEMPT


def test_a_call_into_another_repository_is_held_to_its_workflow(
    adapter: Adapter,
    env: support.Env,
    github: tuple[str, dict[str, object]],
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An input and a secret it does not take, and one of each it requires.

    The four rules are offline ones that read a callee elsewhere only
    online, so a selection of the online rules left them out (#3579).
    """
    address, answers = github
    uses, sha = "monumental-archive/signer/.github/workflows/sign.yml", "1" * 40
    takes = (
        "on:\n  workflow_call:\n"
        "    inputs:\n      due: {type: string, required: true}\n"
        "    secrets:\n      key: {required: true}\n"
        "jobs:\n  a:\n    runs-on: ubuntu-26.04\n    steps:\n      - run: echo ok\n"
    )
    pinned(answers, uses, sha, None, takes)
    (adapter.dir / WORKFLOW).write_text(
        f"{CLEAN}    uses: {uses}@{sha} # main\n"
        "    with:\n      no-such-input: x\n"
        "    secrets:\n      no-such-secret: ${{ secrets.CODECOV_TOKEN }}\n"
    )
    adapter.enter(
        monkeypatch,
        env(
            ORG_FINDINGS=str(adapter.file),
            MISE_TASK_NAME=TASK,
            GITHUB_API_URL=address,
            XDG_CACHE_HOME=str(adapter.dir / "cache"),
        ),
    )
    status = run()
    _out, err = capfd.readouterr()
    assert status == arbitre.REPORTED, err
    assert {str(record["message"]) for record in records(adapter.file)} == {
        "unknown-workflow-input: no-such-input: x",
        "unknown-workflow-secret: no-such-secret: ${{ secrets.CODECOV_TOKEN }}",
        f"missing-workflow-input: uses: {uses}@{sha} # main",
        f"missing-workflow-secret: uses: {uses}@{sha} # main",
    }
