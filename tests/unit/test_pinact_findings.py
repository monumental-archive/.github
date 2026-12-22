"""pinact's SARIF report, read into finding records (#1955).

Rows for `belt pinact-findings`, its `main` called in this process as
`audit:action-pins` runs it, ended as the launcher ends it,
ORG_FINDINGS and MISE_TASK_NAME set, in a tree that tracks the
workflow, over a stub `pinact` on PATH that logs its arguments, writes
the diff line pinact writes to stderr, prints the row's document and
exits with the row's status (#2706).

`audit:action-pins` asks the GitHub API (`--verify-comment`,
`--verify-min-age`), so its fixture is pinact 5.0.2's own SARIF from one
real run by the lane, quoted in QUOTED with its command:

    pinact run --config mise/pinact.yaml --fix=false --verify-comment
      --verify-min-age --format sarif .github/workflows/a.yml

over a workflow whose line 6 pins actions/checkout v4.1.0's commit with
the comment `# v4.2.0`, and whose line 7 is `actions/checkout@v4`; it
exited 3; SOURCE is that workflow, planted wherever a row runs, since
the message is `<ruleId>: <the file's line, trimmed>` (the owner's
ruling on #1955). One row runs the belt's pinned pinact itself with
`--no-api`, which needs no network, on two unpinned lines in one file:
one rule, one text, two records with two messages. Another moves the
resolved SHA in the text and the message stays; a missing file and a
line past the end are refused by name. With no action file tracked,
the command skips.
"""

import json
import os
import sys
from typing import TYPE_CHECKING

import pytest

from belt import decoded, findings, launcher, pinact_findings
from belt.skipped import Skip
from belt.tree import MISE
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "audit:action-pins"
PINACT_RED = 3  # pinact's status when it finds an unpinned action
PASSED_THROUGH = 2  # any other status of pinact's, the task's own
WORKFLOW = ".github/workflows/a.yml"
LIED = "8ade135a41bc03ea155e62e844d188df1ea18608"
FIXED = "11d5960a326750d5838078e36cf38b85af677262"
MISMATCH = (
    "failed to handle a line: action_version must be equal to"
    " commit_hash_of_version_annotation"
)
UNPINNED = (
    "Action should be pinned:       - uses: actions/checkout@v4 ->"
    f"       - uses: actions/checkout@{FIXED} # v4.4.0"
)


def location(line: int) -> dict[str, object]:
    """Write one SARIF location as pinact prints it.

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
    """Write one SARIF result as pinact prints it.

    Returns:
        The result.

    """
    return {
        "ruleId": rule,
        "level": "error",
        "message": {"text": text},
        "locations": [location(line)],
    }


def sarif(*results: object, version: str = "2.1.0") -> str:
    """Write a SARIF log as pinact 5.0.2 prints it.

    Returns:
        The document.

    """
    rules = [
        {
            "id": "unpinned-action",
            "shortDescription": {"text": "GitHub Action is not pinned to a commit SHA"},
        },
        {
            "id": "parse-error",
            "shortDescription": {"text": "Failed to parse or process action"},
        },
    ]
    doc: dict[str, object] = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": version,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "pinact",
                        "informationUri": ("https://github.com/suzuki-shunsuke/pinact"),
                        "rules": rules,
                    }
                },
                "results": list(results),
            }
        ],
    }
    return json.dumps(doc, indent=2)


FIX: dict[str, object] = {
    "artifactChanges": [
        {
            "artifactLocation": {"uri": WORKFLOW},
            "replacements": [
                {
                    "deletedRegion": {"startLine": 7},
                    "insertedContent": {
                        "text": f"      - uses: actions/checkout@{FIXED} # v4.4.0"
                    },
                }
            ],
        }
    ]
}
QUOTED = sarif(
    result("parse-error", MISMATCH, 6),
    result("unpinned-action", UNPINNED, 7) | {"fixes": [FIX]},
)
# The workflow the real run read, as the lane planted it.
SOURCE = (
    "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n"
    f"      - uses: actions/checkout@{LIED} # v4.2.0\n"
    "      - uses: actions/checkout@v4\n"
)
LIED_LINE = f"parse-error: - uses: actions/checkout@{LIED} # v4.2.0"
UNPINNED_LINE = "unpinned-action: - uses: actions/checkout@v4"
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
        "message": UNPINNED_LINE,
        "detail": [UNPINNED, "line 7"],
    },
]

STUB = """\
import os, sys
with open(os.environ["STUB_LOG"], "a") as log:
    log.write("\\t".join(sys.argv[1:]) + "\\n")
print("-       - uses: actions/checkout@v4", file=sys.stderr)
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


def refused(file: Path, stderr: str) -> None:
    """Hold a refusal to one record: its own, none of the report's (#1934)."""
    got = records(file)
    assert len(got) == 1
    assert got[0]["subject"] == ""
    assert f"{TASK}: {got[0]['message']}\n" in stderr


class Stubbed:
    """A stub pinact on PATH, its log, the findings file."""

    def __init__(
        self, tmp_path: Path, *, env: support.Env, track: support.Track
    ) -> None:
        """Lay out the stub, its log, the findings file and the tracked workflow."""
        self.make_env = env
        self.track = track
        self.dir = tmp_path
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        stub = self.bin / "pinact"
        stub.write_text(f"#!{sys.executable}\n{STUB}")
        stub.chmod(0o755)
        self.log = self.dir / "pinact.log"
        self.doc = self.dir / "doc.json"
        self.file = self.dir / "findings" / "job.jsonl"
        (self.dir / ".github" / "workflows").mkdir(parents=True)
        (self.dir / WORKFLOW).write_text(SOURCE)
        track(self.dir)

    def enter(self, monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
        """Stand in the row's directory as a task runs the adapter, under `env`."""
        for name, value in env.items():
            monkeypatch.setenv(name, value)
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
def stubbed(tmp_path: Path, env: support.Env, track: support.Track) -> Stubbed:
    """Give each row its own Stubbed.

    Returns:
        The row's Stubbed.

    """
    return Stubbed(tmp_path, env=env, track=track)


class Adapter(Stubbed):
    """The adapter over a stub pinact."""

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
def adapter(tmp_path: Path, env: support.Env, track: support.Track) -> Adapter:
    """Give each row its own Adapter.

    Returns:
        The row's Adapter.

    """
    return Adapter(tmp_path, env=env, track=track)


def run() -> int:
    """Run the command as the task does, ended as the launcher ends it.

    Returns:
        Its status.

    """
    return launcher.ended(lambda: pinact_findings.main([]))


def test_the_quoted_report_is_two_records(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """The real run's log: two records, the lines in the detail, its 3."""
    adapter.answer(monkeypatch, QUOTED, PINACT_RED)
    status = run()
    out, err = capfd.readouterr()
    assert status == PINACT_RED, err
    assert records(adapter.file) == QUOTED_RECORDS
    assert err.splitlines() == [
        "-       - uses: actions/checkout@v4",
        f"{TASK}: {WORKFLOW}: {LIED_LINE}",
        f"  {MISMATCH}",
        "  line 6",
        f"{TASK}: {WORKFLOW}: {UNPINNED_LINE}",
        f"  {UNPINNED}",
        "  line 7",
    ]
    assert out == f"{TASK}: pinact: 2 finding(s)\n"


def test_a_clean_report_records_nothing(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No results: no record, pinact's 0."""
    adapter.answer(monkeypatch, sarif(), 0)
    status = run()
    out, err = capfd.readouterr()
    assert status == 0, err
    assert records(adapter.file) == []
    assert out == f"{TASK}: pinact: 0 finding(s)\n"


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
    adapter.answer(monkeypatch, '{"version": "2.1.0"}', PINACT_RED)
    status = run()
    out, err = capfd.readouterr()
    assert status == 1, err
    assert (
        f"{TASK}: pinact exited 3: the output is not pinact's report:"
        " runs is not a list"
    ) in err
    refused(adapter.file, err)
    assert out == ""


def test_output_that_is_not_json_is_refused_by_name(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A human report: refused with pinact's status, exit 1."""
    adapter.answer(monkeypatch, "ERROR failed to handle a line\n", PINACT_RED)
    status = run()
    _out, err = capfd.readouterr()
    assert status == 1, err
    assert f"{TASK}: pinact exited 3: the output is not pinact's report" in err
    refused(adapter.file, err)


def test_a_malformed_result_records_none(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """One result with no location: refused, none of the report's recorded."""
    bad = result("parse-error", MISMATCH, 6) | {"locations": []}
    adapter.answer(monkeypatch, sarif(result("parse-error", "x", 1), bad), PINACT_RED)
    status = run()
    _out, err = capfd.readouterr()
    assert status == 1, err
    assert "runs[0].results[1]: locations is empty" in err
    refused(adapter.file, err)


RESULT = "runs[0].results[0]"
AT = f"{RESULT}: locations[0]"
LOCATED = result("parse-error", MISMATCH, 6)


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
    with pytest.raises(pinact_findings.NotAReportError) as refused:
        pinact_findings.read_report(sarif(item).encode())
    assert str(refused.value) == f"the output is not pinact's report: {message}"


WRONG_LOGS: list[tuple[object, str]] = [
    ([], "the report is not an object"),
    ({"version": 2}, "version is not a string"),
    ({"version": "2.1.0", "runs": [1]}, "runs[0] is not an object"),
    ({"version": "2.1.0", "runs": [{"results": {}}]}, "runs[0]: results is not a list"),
]


@pytest.mark.parametrize(("doc", "message"), WRONG_LOGS)
def test_each_wrong_log_is_refused_by_its_path(doc: object, message: str) -> None:
    """The log and its runs, wrongly shaped: the refusal names where."""
    with pytest.raises(pinact_findings.NotAReportError) as refused:
        pinact_findings.read_report(json.dumps(doc).encode())
    assert str(refused.value) == f"the output is not pinact's report: {message}"


def test_help_names_the_command(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` says what the command runs."""
    monkeypatch.setenv("COLUMNS", "80")
    with pytest.raises(SystemExit) as done:
        pinact_findings.main(["--help"])
    assert done.value.code == 0
    assert capsys.readouterr().out == (
        "usage: belt pinact-findings [-h]\n"
        "\n"
        "Run pinact over the action files and record each result\n"
        "\n"
        "options:\n"
        "  -h, --help  show this help message and exit\n"
    )


def test_another_resolved_sha_leaves_the_message(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A release moves the SHA in the text: the message is unchanged."""
    later = UNPINNED.replace(FIXED, "f" * 40)
    adapter.answer(monkeypatch, sarif(result("unpinned-action", later, 7)), PINACT_RED)
    status = run()
    _out, err = capfd.readouterr()
    assert status == PINACT_RED, err
    got = [(r["message"], r["detail"]) for r in records(adapter.file)]
    assert got == [(UNPINNED_LINE, [later, "line 7"])]


def test_a_missing_file_is_refused_by_name(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A result naming a file that is not there: refused, 1, its one record."""
    (adapter.dir / WORKFLOW).unlink()
    adapter.answer(monkeypatch, QUOTED, PINACT_RED)
    status = run()
    _out, err = capfd.readouterr()
    assert status == 1, err
    assert (
        f"{TASK}: pinact exited 3: the output is not pinact's report:"
        f" runs[0].results[0]: locations[0]: {WORKFLOW}: [Errno 2] No such file"
        f" or directory: '{WORKFLOW}'\n"
    ) in err
    refused(adapter.file, err)


def test_a_file_that_is_not_utf8_is_refused_by_name(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A result naming a file that is not UTF-8: decoded's refusal, by name."""
    (adapter.dir / WORKFLOW).write_bytes(b"jobs: \xff\n")
    adapter.answer(monkeypatch, QUOTED, PINACT_RED)
    status = run()
    _out, err = capfd.readouterr()
    assert status == 1, err
    assert (
        f"{TASK}: pinact exited 3: the output is not pinact's report:"
        f" runs[0].results[0]: locations[0]: {WORKFLOW}: not UTF-8: byte 6"
        " cannot be decoded\n"
    ) in err
    refused(adapter.file, err)


def test_a_line_past_the_end_is_refused_by_name(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A result past the file's last line: refused, 1, its one record."""
    adapter.answer(monkeypatch, sarif(result("parse-error", MISMATCH, 8)), PINACT_RED)
    status = run()
    _out, err = capfd.readouterr()
    assert status == 1, err
    assert f"runs[0].results[0]: locations[0]: {WORKFLOW} has no line 8" in err
    refused(adapter.file, err)


def test_pinact_s_status_is_the_exit(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A 2 from pinact with a clean log exits 2."""
    adapter.answer(monkeypatch, sarif(), PASSED_THROUGH)
    status = run()
    _out, err = capfd.readouterr()
    assert status == PASSED_THROUGH, err
    assert records(adapter.file) == []


def test_one_run_over_every_action_file_on_the_belt_s_config(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`pinact run --format sarif`, the belt's config, nothing fixed, both verified."""
    (adapter.dir / "x").mkdir()
    (adapter.dir / "x" / "action.yml").write_text("runs: {}\n")
    adapter.track(adapter.dir)
    adapter.answer(monkeypatch, sarif(), 0)
    status = run()
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert adapter.log.read_text().splitlines() == [
        "\t".join([
            "run",
            "--format",
            "sarif",
            "--config",
            str(MISE / "pinact.yaml"),
            "--fix=false",
            "--verify-comment",
            "--verify-min-age",
            WORKFLOW,
            "x/action.yml",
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
        ("audit:action-pins: no workflows or actions, skipped\n", ""),
    )


def test_no_pinact_is_refused_by_name(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """No pinact on PATH: refused by name, exit 1, its one record."""
    adapter.answer(
        monkeypatch, sarif(), 0, path=support.git_only(adapter.dir / "empty")
    )
    status = run()
    _out, err = capfd.readouterr()
    assert status == 1, err
    assert f"{TASK}: pinact is not on PATH" in err
    refused(adapter.file, err)


def test_no_pinact_is_refused_where_it_is_found(tmp_path: Path) -> None:
    """The refusal carries its words and the status 1."""
    with pytest.raises(findings.RefusedError) as refused_by:
        pinact_findings.recorded([str(tmp_path / "pinact"), "run"])
    assert (str(refused_by.value), refused_by.value.status) == (
        "pinact is not on PATH",
        1,
    )


def test_a_report_not_read_here_is_refused_with_pinact_s_status(
    adapter: Adapter, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal carries pinact's status in its words, and the status 1."""
    adapter.answer(monkeypatch, '{"version": "2.1.0"}', PINACT_RED)
    with pytest.raises(findings.RefusedError) as refused_by:
        pinact_findings.recorded(["pinact", "run"])
    assert (str(refused_by.value), refused_by.value.status) == (
        "pinact exited 3: the output is not pinact's report: runs is not a list",
        1,
    )


def test_the_pinned_pinact_offline_gives_two_messages(
    adapter: Adapter,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Two unpinned actions in one file, judged by pinact with `--no-api`.

    One rule, one text, one file: two records with two messages.
    """
    if support.optional_tool("pinact") is None:
        pytest.skip("the belt's pinact is not on PATH")
    (adapter.dir / WORKFLOW).write_text(
        "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n"
        "      - uses: actions/checkout@v4\n"
        "      - uses: actions/setup-go@v5\n"
    )
    adapter.enter(
        monkeypatch,
        env(ORG_FINDINGS=str(adapter.file), MISE_TASK_NAME=TASK),
    )
    status = pinact_findings.recorded([
        "pinact",
        "run",
        "--format",
        "sarif",
        "--fix=false",
        "--no-api",
        WORKFLOW,
    ])
    _out, err = capfd.readouterr()
    assert status != 0, err
    cannot = "failed to handle a line: action can't be pinned"
    assert records(adapter.file) == [
        {
            "v": 1,
            "task": TASK,
            "subject": WORKFLOW,
            "message": "parse-error: - uses: actions/checkout@v4",
            "detail": [cannot, "line 6"],
        },
        {
            "v": 1,
            "task": TASK,
            "subject": WORKFLOW,
            "message": "parse-error: - uses: actions/setup-go@v5",
            "detail": [cannot, "line 7"],
        },
    ]


def test_the_tracked_action_files_or_the_skip(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first step (#2885): what the command works on, or its skip."""
    monkeypatch.chdir(tmp_path)
    track(tmp_path)
    assert pinact_findings.action_files() == Skip("no workflows or actions")
    planted = tmp_path / "x/action.yml"
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_text("")
    track(tmp_path)
    assert pinact_findings.action_files() == ["x/action.yml"]
