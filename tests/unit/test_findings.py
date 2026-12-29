"""The two writers of findings (#1890).

Rows for `mise/findings.sh` and `belt/findings.py`, each run as a task
runs it: a script that sources or imports the writer, in a child
process. The shell rows run under the belt's bash and under
`/bin/bash` (3.2 on macOS), with `set -euo pipefail` as every task
body has.

For each writer: a finding with a subject, one without, one with two
detail lines, and one whose message holds a quote, a backslash, a tab
and a non-ASCII character print the belt's form and append a record
that `json.loads` reads back to the same values; with `ORG_FINDINGS`
unset off a runner, or empty, nothing is written; unset on a runner
(`RUNNER_TEMP` and `GITHUB_JOB` set) the record goes to
`${RUNNER_TEMP}/findings/<job>-<16 hex>.jsonl`, and two findings of one
process to one file (#1976); with it naming a path under a file the
finding is still printed, one more line names the failure, and the
status is 0; the annotated entry prints `::error::` with the runner's
escaping; `task` is `MISE_TASK_NAME` when set; the job when the script is a
workflow step's own (directly under `RUNNER_TEMP`); the script's file
name otherwise. A character UTF-8 cannot carry, a lone surrogate in the
message or the subject, is printed and recorded as its backslash
escape, and the status is 0 (#1984). A `##[` anywhere is escaped, a
character beyond ASCII is recorded as itself, the records file's
missing directories are made, and `written()` counts each finding
(#2280).

`said()` is the head line and the indented detail lines exactly as the
writer prints them, with a subject and without, and `write()` prints
exactly that (#2706).
"""

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import decoded, findings, tree
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable

SHELL_WRITER = tree.MISE / "findings.sh"
SYSTEM_BASH = Path("/bin/bash")

SHELL_REPORTER = f"""set -euo pipefail
. "{SHELL_WRITER}"
entry=$1
shift
if [[ $entry == annotated ]]; then
  org_finding_annotated "$@"
else
  org_finding "$@"
fi
if [[ $entry == twice ]]; then
  org_finding "$@"
fi
"""

JOB_FILE = re.compile(r"^mutants-rust-[0-9a-f]{16}\.jsonl$")

AWKWARD = 'say "hi" \\ there\tnaïve ✓'


@dataclass(frozen=True)
class Writer:
    """One writer of findings, reporting as a task's script does.

    The Python writer is belt Python, called in this process; a shell
    writer is the reporter script under its bash, a child whose streams
    are this process's own.
    """

    name: str
    bash: str | None
    # The Python writer's records-file draw, patched in for the row.
    drawn: list[str]

    @property
    def script(self) -> str:
        """Name the reporter script a finding without a task names.

        Returns:
            Its file name.

        """
        return "reporter.py" if self.bash is None else "reporter.sh"

    def report(self, entry: str, *args: str) -> int:
        """Report one finding, as the reporter script given `args` does.

        Each report is one process: the Python writer's records file is
        drawn afresh, as a new process draws it.

        Returns:
            The status.

        """
        if self.bash is not None:
            argv = [self.bash, str(Path.cwd() / self.script), entry, *args]
            return subprocess.run(argv).returncode
        subject, message, *detail = args
        self.drawn.clear()
        findings.finding(subject, message, detail, annotate=entry == "annotated")
        if entry == "twice":
            findings.finding(subject, message, detail)
        return 0


WRITERS = ["python", "belt bash", "/bin/bash"]


@pytest.fixture
def _as_a_task(
    tmp_path: Path, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Give the row a task's world.

    The environment is a started process's, with no task named and no
    records file; the directory is the row's, holding the shell
    reporter; the running program is the Python reporter.
    """
    for name in list(os.environ):
        monkeypatch.delenv(name)
    for name, value in env().items():
        if name not in {"MISE_TASK_NAME", "ORG_FINDINGS"}:
            monkeypatch.setenv(name, value)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "reporter.sh").write_text(SHELL_REPORTER)
    monkeypatch.setattr(sys, "argv", [str(tmp_path / "reporter.py")])


@pytest.fixture(params=WRITERS)
def writer(
    request: pytest.FixtureRequest, _as_a_task: None, monkeypatch: pytest.MonkeyPatch
) -> Writer:
    """Give the row each writer in turn, in a task's world.

    Returns:
        The writer.

    """
    drawn: list[str] = []
    monkeypatch.setattr(findings, "_drawn", drawn)
    bashes = {"belt bash": support.tool("bash"), "/bin/bash": str(SYSTEM_BASH)}
    return Writer(request.param, bashes.get(request.param), drawn)


def records(file: Path) -> list[dict[str, object]]:
    """Read back every record in a file.

    Returns:
        The records, in order.

    """
    return [
        decoded.as_object(decoded.load_json(line), "a record")
        for line in file.read_bytes().splitlines()
    ]


@pytest.fixture
def recording(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Name the task `lint:demo` and the records file a writer writes.

    Returns:
        The records file, not yet written.

    """
    file = tmp_path / "out" / "job.jsonl"
    monkeypatch.setenv("MISE_TASK_NAME", "lint:demo")
    monkeypatch.setenv("ORG_FINDINGS", str(file))
    return file


class Found(NamedTuple):
    """A row: the finding's words, what it prints, and the row's name."""

    subject: str
    message: str
    detail: list[str]
    printed: str
    name: str


FOUND = [
    Found(
        "Cargo.toml",
        "a pin is loose",
        [],
        "lint:demo: Cargo.toml: a pin is loose\n",
        "the form is task, subject, message",
    ),
    Found(
        "",
        "nothing is tracked",
        [],
        "lint:demo: nothing is tracked\n",
        "an empty subject is left out and recorded empty",
    ),
    Found(
        "chrono@0.4.45",
        "RUSTSEC-2026-0543 is undecided",
        ["reached through object_store 0.14.2", "and through arrow 57.0.0"],
        "lint:demo: chrono@0.4.45: RUSTSEC-2026-0543 is undecided\n"
        "  reached through object_store 0.14.2\n"
        "  and through arrow 57.0.0\n",
        "each detail line is indented two spaces",
    ),
    Found(
        "a\tb",
        AWKWARD,
        [AWKWARD],
        f"lint:demo: a\tb: {AWKWARD}\n  {AWKWARD}\n",
        "a quote, a backslash, a tab and non-ASCII survive",
    ),
]


@pytest.mark.parametrize("row", FOUND, ids=[row.name for row in FOUND])
def test_a_finding_is_printed_and_recorded(
    writer: Writer, recording: Path, capfd: pytest.CaptureFixture[str], row: Found
) -> None:
    """The belt's form on stderr; one record reading back the same values."""
    status = writer.report("plain", row.subject, row.message, *row.detail)
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", row.printed)
    assert records(recording) == [
        {
            "v": 1,
            "task": "lint:demo",
            "subject": row.subject,
            "message": row.message,
            "detail": row.detail,
        }
    ]
    assert recording.read_text().count("\n") == 1


@pytest.mark.parametrize(
    "planted",
    [
        pytest.param({}, id="unset off a runner"),
        pytest.param(
            {"ORG_FINDINGS": "", "RUNNER_TEMP": "runner", "GITHUB_JOB": "mutants-rust"},
            id="empty, on a runner too",
        ),
        pytest.param({"RUNNER_TEMP": "runner"}, id="a runner's temp and no job"),
        pytest.param({"GITHUB_JOB": "mutants-rust"}, id="a job and no runner's temp"),
    ],
)
def test_no_records_file_records_nothing(
    writer: Writer,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    planted: dict[str, str],
) -> None:
    """Without a records file the finding is printed and nothing is written."""
    monkeypatch.setenv("MISE_TASK_NAME", "lint:demo")
    for name, value in planted.items():
        monkeypatch.setenv(name, value)
    status = writer.report("plain", "x", "y")
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "lint:demo: x: y\n")
    assert not any(tmp_path.rglob("*.jsonl"))


def test_a_failed_append_is_said_and_is_not_fatal(
    writer: Writer,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A path under a file: printed, one more line names it, status 0."""
    blocker = tmp_path / "a-file"
    blocker.touch()
    target = blocker / "out" / "job.jsonl"
    monkeypatch.setenv("MISE_TASK_NAME", "lint:demo")
    monkeypatch.setenv("ORG_FINDINGS", str(target))
    status = writer.report("plain", "x", "y", "z")
    out, err = capfd.readouterr()
    assert (status, out) == (0, "")
    first, second, failed = err.splitlines()
    assert (first, second) == ("lint:demo: x: y", "  z")
    assert failed.startswith(f"lint:demo: the finding was not recorded in {target}: ")
    assert not target.exists()


def test_the_annotated_entry_escapes_as_the_runner_reads(
    writer: Writer, recording: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """`::error::`, with `%`, CR and LF escaped; the record is the same."""
    message = "50% done\nnext"
    status = writer.report("annotated", "s", message, "one detail")
    out, err = capfd.readouterr()
    assert (status, out, err) == (
        0,
        "",
        "::error::lint:demo: s: 50%25 done%0Anext\n  one detail\n",
    )
    assert records(recording)[0]["message"] == message


def test_a_plain_line_cannot_open_a_command(
    writer: Writer, capfd: pytest.CaptureFixture[str]
) -> None:
    """A message of a newline and a command prints one line, the command escaped."""
    status = writer.report("plain", "", "x\n::error::forged", "::warning::w")
    out, err = capfd.readouterr()
    assert (status, out) == (0, "")
    first, second = err.splitlines()
    assert first.endswith(": x\\n::error::forged"), first
    assert second == "  \\::warning::w"


def test_a_carriage_return_is_written_as_its_escape(
    writer: Writer, capfd: pytest.CaptureFixture[str]
) -> None:
    """CR begins a new line for the runner too: a backslash and `r`."""
    status = writer.report("plain", "", "x\r::error::forged", "a\r\nb")
    out, err = capfd.readouterr()
    assert (status, out) == (0, "")
    assert err == f"{writer.script}: x\\r::error::forged\n  a\\r\\nb\n"


def test_the_task_is_mise_s_name_when_set(
    writer: Writer,
    recording: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MISE_TASK_NAME names the task in the line and the record."""
    monkeypatch.setenv("MISE_TASK_NAME", "audit:deny")
    status = writer.report("plain", "s", "m")
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "audit:deny: s: m\n")
    assert records(recording)[0]["task"] == "audit:deny"


@pytest.mark.parametrize(
    "planted",
    [
        pytest.param({}, id="no task, off a runner"),
        pytest.param(
            {"RUNNER_TEMP": "/elsewhere", "GITHUB_JOB": "attach"},
            id="a runner's temp elsewhere",
        ),
        pytest.param(
            {"RUNNER_TEMP": "/", "GITHUB_JOB": "attach"}, id="below the runner's temp"
        ),
        pytest.param({"RUNNER_TEMP": "{tmp}", "GITHUB_JOB": ""}, id="no job"),
    ],
)
def test_the_task_is_the_script_s_name_otherwise(
    writer: Writer,
    recording: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    planted: dict[str, str],
) -> None:
    """Where mise named no task and no step script ran, the script's file name."""
    monkeypatch.delenv("MISE_TASK_NAME")
    for name, value in planted.items():
        monkeypatch.setenv(name, value.format(tmp=Path.cwd()))
    status = writer.report("plain", "s", "m")
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", f"{writer.script}: s: m\n")
    assert records(recording)[0]["task"] == writer.script


def test_a_step_script_s_finding_names_the_job(
    writer: Writer,
    recording: Path,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The runner's step script, directly under RUNNER_TEMP: GITHUB_JOB."""
    monkeypatch.delenv("MISE_TASK_NAME")
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("GITHUB_JOB", "attach")
    status = writer.report("plain", "s", "m")
    out, err = capfd.readouterr()
    assert (status, out, err) == (0, "", "attach: s: m\n")
    assert records(recording)[0]["task"] == "attach"


def test_findings_append(writer: Writer, recording: Path) -> None:
    """A second finding is a second line of the same file."""
    assert writer.report("plain", "", "one") == 0
    assert writer.report("plain", "", "two") == 0
    assert [r["message"] for r in records(recording)] == ["one", "two"]


@pytest.fixture
def on_a_runner(
    _as_a_task: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Make the row a job's step, ORG_FINDINGS unset (#1976), in a task's world.

    Returns:
        The runner's temp directory.

    """
    temp = tmp_path / "runner"
    temp.mkdir()
    monkeypatch.setenv("MISE_TASK_NAME", "lint:demo")
    monkeypatch.setenv("RUNNER_TEMP", str(temp))
    monkeypatch.setenv("GITHUB_JOB", "mutants-rust")
    return temp


def job_files(temp: Path) -> list[Path]:
    """List the files under a runner's temp, each a job's records file.

    Returns:
        The files, sorted.

    """
    files = sorted(p for p in temp.rglob("*") if p.is_file())
    for file in files:
        assert file.parent == temp / "findings"
        assert re.search(JOB_FILE, file.name)
    return files


def test_on_a_runner_the_writer_names_the_file(
    writer: Writer, on_a_runner: Path
) -> None:
    """Unset on a runner: one record in findings/<job>-<16 hex>.jsonl."""
    assert writer.report("plain", "s", "m", "d") == 0
    (file,) = job_files(on_a_runner)
    assert records(file) == [
        {
            "v": 1,
            "task": "lint:demo",
            "subject": "s",
            "message": "m",
            "detail": ["d"],
        }
    ]


def test_one_process_writes_one_file(writer: Writer, on_a_runner: Path) -> None:
    """Two findings of one process land in one file, in order."""
    assert writer.report("twice", "s", "m", "d") == 0
    (file,) = job_files(on_a_runner)
    messages = [r["message"] for r in records(file)]
    assert messages == ["m", "m"]


def test_two_processes_write_two_files(writer: Writer, on_a_runner: Path) -> None:
    """Two legs of one matrix share GITHUB_JOB and never a file."""
    assert writer.report("plain", "s", "m", "d") == 0
    assert writer.report("plain", "s", "m") == 0
    first, second = job_files(on_a_runner)
    assert first != second


# Sourcing the shell writer runs no command (#1934).
def test_an_empty_path_still_loads_the_writer(env: support.Env) -> None:
    """PATH empty: no output, status 0, org_finding defined."""
    for bash in (support.tool("bash"), str(SYSTEM_BASH)):
        for _how, source, cwd in (
            ("absolute", str(SHELL_WRITER), None),
            ("no slash", SHELL_WRITER.name, SHELL_WRITER.parent),
        ):
            done = subprocess.run(
                [
                    bash,
                    "--norc",
                    "-euo",
                    "pipefail",
                    "-c",
                    f'. "{source}"; declare -F org_finding > /dev/null',
                ],
                capture_output=True,
                text=True,
                env=env(PATH=""),
                cwd=cwd,
            )
            assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


# A lone surrogate is recorded as its backslash escape (#1984).
def test_a_lone_surrogate_is_recorded_as_printed(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exit 0, one record json.loads reads, the stderr line the same text."""
    file = tmp_path / "out" / "job.jsonl"
    monkeypatch.setenv("MISE_TASK_NAME", "t")
    monkeypatch.setenv("ORG_FINDINGS", str(file))
    findings.finding(os.fsdecode(b"bad\xffname"), "x\ud800y")
    out, err = capfd.readouterr()
    lines = file.read_bytes().splitlines()
    assert len(lines) == 1
    got = decoded.as_object(decoded.load_json(lines[0]), "a record")
    assert got["message"] == "x\\ud800y"
    assert got["subject"] == "bad\\udcffname"
    assert (out, err) == ("", "t: bad\\udcffname: x\\ud800y\n")


def test_a_character_beyond_ascii_is_recorded_as_itself(
    writer: Writer, recording: Path
) -> None:
    """The record holds `naïve ✓` as printed, never as its JSON escape."""
    assert writer.report("plain", "", AWKWARD) == 0
    assert "naïve ✓" in recording.read_text()


def test_a_runner_command_opener_mid_line_is_escaped(
    writer: Writer, capfd: pytest.CaptureFixture[str]
) -> None:
    """`##[` anywhere gets a backslash before its `[`."""
    status = writer.report("plain", "", "a ##[group] b", "x##[error]")
    out, err = capfd.readouterr()
    assert (status, out) == (0, "")
    assert err.splitlines()[1:] == ["  x##\\[error]"]
    assert err.splitlines()[0].endswith(": a ##\\[group] b")


def test_the_records_file_s_directories_are_made(
    writer: Writer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ORG_FINDINGS two directories below any that exists: both are made."""
    file = tmp_path / "a" / "b" / "job.jsonl"
    monkeypatch.setenv("MISE_TASK_NAME", "lint:demo")
    monkeypatch.setenv("ORG_FINDINGS", str(file))
    assert writer.report("plain", "s", "m") == 0
    assert [r["message"] for r in records(file)] == ["m"]


def test_each_finding_is_counted_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two findings raise `written()` by two (#2280)."""
    monkeypatch.setenv("MISE_TASK_NAME", "lint:demo")
    monkeypatch.setenv("ORG_FINDINGS", "")
    before = findings.written()
    findings.finding("", "one")
    findings.finding("", "two")
    assert findings.written() == before + 2


def test_a_refusal_is_written_under_the_task_it_was_raised_in(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Raised under one task, written after the name moved: the first (#2690)."""
    monkeypatch.setenv("ORG_FINDINGS", "")
    monkeypatch.setenv("MISE_TASK_NAME", "coverage:check")
    refusal = findings.RefusedError("m", ["d"])
    monkeypatch.setenv("MISE_TASK_NAME", "lint:demo")
    capfd.readouterr()
    refusal.write()
    assert capfd.readouterr() == ("", "coverage:check: m\n  d\n")


@pytest.mark.parametrize(
    ("subject", "said"),
    [
        pytest.param(
            "REUSE.toml",
            "fix:badges: REUSE.toml: no licence\n  MIT\n  0BSD",
            id="a subject",
        ),
        pytest.param("", "fix:badges: no licence\n  MIT\n  0BSD", id="none"),
    ],
)
def test_said_is_what_write_prints(
    subject: str,
    said: str,
    as_task: Callable[[str], None],
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The head, then each detail line indented two spaces; write prints it."""
    as_task("fix:badges")
    refused = findings.RefusedError("no licence", ["MIT", "0BSD"], subject=subject)
    assert refused.said() == said
    refused.write()
    assert capfd.readouterr() == ("", f"{said}\n")


def test_said_escapes_as_the_writer_does(as_task: Callable[[str], None]) -> None:
    """A line break, a leading `::` and a surrogate, as the log line has them."""
    as_task("lint:x")
    refused = findings.RefusedError("a\nb", ["::x", "\udcff"])
    assert refused.said() == "lint:x: a\\nb\n  \\::x\n  \\udcff"


def test_said_records_and_counts_nothing(
    as_task: Callable[[str], None], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Saying is not writing: no record, and the launcher's count unchanged."""
    as_task("lint:x")
    record = tmp_path / "findings.jsonl"
    monkeypatch.setenv("ORG_FINDINGS", str(record))
    before = findings.written()
    findings.RefusedError("no licence").said()
    assert findings.written() == before
    assert not record.exists()


@pytest.mark.parametrize(
    ("task", "label", "leg"),
    [
        pytest.param("audit:mutants", "audit:mutants: python", "python", id="a leg"),
        pytest.param("audit:mutants", "audit:mutants", "", id="the task alone"),
        pytest.param("audit:mutants", "measured: python", "", id="another's name"),
        pytest.param("lint: all", "lint: all: python", "python", id="a mark in it"),
    ],
)
def test_a_leg_is_the_label_after_the_task_s_name(
    task: str, label: str, leg: str, as_task: Callable[[str], None]
) -> None:
    """What follows `<task>: `, and nothing for any other label."""
    as_task(task)
    assert findings.leg(label) == leg
