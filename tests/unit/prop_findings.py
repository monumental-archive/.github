"""findings.py, the Python writer of findings, on any text and any job (#1984).

The properties, over any subject, message and detail lines Hypothesis's
`st.text()` draws (lone surrogates among them, as `os.fsdecode` makes
of a file name that is not UTF-8, and the runner's own command marks),
under any mix of the names the writer decides by (`ORG_FINDINGS`,
`MISE_TASK_NAME`, `RUNNER_TEMP`, `GITHUB_JOB`) and any place of the
running script:

- R: `finding()` returns, prints the head line and each detail line as
  the runner cannot take for a command, but for the one annotation asked
  for, and the file `docs/findings.md` names for that job gains exactly
  one line that reads back as `_text` of what was given; where it names
  none, no file is written; where the file cannot be written, one more
  line says so.
- V: `leg` is what a label adds after its task's name and a colon, and
  nothing for any other label.

What is expected is modelled apart in the tests.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import dataclasses
import io
import os
import re
import sys
import tempfile
from contextlib import redirect_stderr
from pathlib import Path

import pytest
from hypothesis import assume, example, given
from hypothesis import strategies as st

from belt import decoded, findings

# Any text, and often one that holds what the runner or the writer reads.
TEXT = st.lists(
    st.one_of(
        st.sampled_from([
            "::error::x",
            "::",
            "##[",
            "#",
            "\r",
            "\n",
            "%",
            " ",
            "\udcff",
        ]),
        st.text(),
    ),
    max_size=4,
).map("".join)
JOB = st.from_regex(r"[A-Za-z_][A-Za-z0-9_-]{0,8}", fullmatch=True)
TASK = st.from_regex(r"[a-z]{1,6}(:[a-z]{1,6})?", fullmatch=True)


def printed(s: str) -> str:
    """Model the writer's `_text`, apart from it (#1984).

    Returns:
        The text, each character UTF-8 cannot carry as its backslash
        escape.

    """
    return s.encode(errors="backslashreplace").decode()


def logged(line: str) -> str:
    """Model one plain log line, apart from the writer's `_plain`.

    Returns:
        The line, with nothing in it the runner reads as a command or as
        a line's end.

    """
    line = line.translate({ord("\r"): "\\r", ord("\n"): "\\n"})
    line = re.sub(r"##(?=\[)", r"##\\", line)
    return re.sub(r"^(\s*)(?=::)", r"\1\\", line)


def annotation(line: str) -> str:
    """Model an error annotation, as the runner unescapes one.

    Returns:
        The command, one line.

    """
    escapes = {"%": "%25", "\r": "%0D", "\n": "%0A"}
    return f"::error::{re.sub(r'[%\r\n]', lambda found: escapes[found[0]], line)}"


@dataclasses.dataclass(frozen=True)
class World:
    """The job a finding is written in, every name set, empty or unset.

    A path is one below the example's own directory.
    """

    task: str | None  # MISE_TASK_NAME
    named: str | None  # ORG_FINDINGS
    temp: str | None  # RUNNER_TEMP
    job: str | None  # GITHUB_JOB
    script: str  # the running script
    annotate: bool  # whether the finding is asked for as an annotation

    def environ(self, scratch: Path) -> dict[str, str]:
        """Write the job's environment.

        Returns:
            Each name that is set.

        """
        placed = {"ORG_FINDINGS": self.named, "RUNNER_TEMP": self.temp}
        given = {
            **{k: v and str(scratch / v) for k, v in placed.items()},
            "MISE_TASK_NAME": self.task,
            "GITHUB_JOB": self.job,
        }
        return {name: value for name, value in given.items() if value is not None}

    def writer(self) -> str:
        """Model the task a finding is written under.

        Returns:
            mise's name for it; the job for a step's own script; the
            script's file name.

        """
        place, _, name = self.script.rpartition("/")
        step = bool(self.job and self.temp) and place == self.temp
        return self.task or (self.job if step and self.job else name)

    def file(self) -> str | None:
        """Model where the record goes, as a pattern of its path.

        Returns:
            The pattern; None where nothing is recorded.

        """
        if self.named is not None:
            return re.escape(self.named) if self.named else None
        if not (self.temp and self.job):
            return None
        return rf"{self.temp}/findings/{re.escape(self.job)}-[0-9a-f]{{16}}\.jsonl"


# `blocked` is a file, so nothing can be written below it.
WORLD = st.builds(
    World,
    task=st.none() | st.just("") | TASK,
    named=st.sampled_from([None, None, "", "out/job.jsonl", "blocked/job.jsonl"]),
    temp=st.sampled_from([None, "", "temp", "blocked"]),
    job=st.none() | st.just("") | JOB,
    script=st.sampled_from(["temp/step.sh", "temp/below/step.sh", "belt/lint.py"]),
    annotate=st.booleans(),
)

# The runner's own step script, with no task of mise's.
STEP = World(None, None, "temp", "mutants", "temp/step.sh", annotate=False)


@given(WORLD, TEXT, TEXT, st.lists(TEXT, max_size=4))
@example(STEP, "bad\udcffname", "x\ud800y", ["\udfff"])
def test_a_finding_is_printed_and_recorded_where_the_job_says(
    world: World, subject: str, message: str, detail: list[str]
) -> None:
    """The lines the log shows, and one record, or none, in the one file."""
    said = io.StringIO()
    with (
        tempfile.TemporaryDirectory() as made,
        pytest.MonkeyPatch.context() as patched,
        redirect_stderr(said),
    ):
        scratch = Path(made)
        (scratch / "blocked").touch()
        for name in list(os.environ):
            patched.delenv(name)
        for name, value in world.environ(scratch).items():
            patched.setenv(name, value)
        patched.setattr(sys, "argv", [str(scratch / world.script)])
        # A new process has drawn no file yet.
        patched.setattr(findings, "_drawn", [])
        findings.finding(subject, message, detail, annotate=world.annotate)
        written = {
            str(path.relative_to(scratch)): path.read_bytes()
            for path in scratch.rglob("*.jsonl")
        }
    task, where = world.writer(), world.file()
    lines = said.getvalue().split("\n")[:-1]
    head = printed(f"{task}: {subject}: {message}" if subject else f"{task}: {message}")
    assert lines[: 1 + len(detail)] == [
        annotation(head) if world.annotate else logged(head),
        *(logged(f"  {printed(line)}") for line in detail),
    ]
    extra = lines[1 + len(detail) :]
    if where is None or where.startswith("blocked"):
        assert written == {}
        assert [f"{task}: the finding was not recorded in " in e for e in extra] == [
            True
        ] * (where is not None)
        return
    assert extra == []
    ((path, raw),) = written.items()
    assert re.fullmatch(where, path)
    assert raw.endswith(b"\n"), raw
    assert raw.count(b"\n") == 1, raw
    assert decoded.as_object(decoded.load_json(raw), "the record") == {
        "v": findings.VERSION,
        "task": task,
        "subject": printed(subject),
        "message": printed(message),
        "detail": [printed(line) for line in detail],
    }


# A name the environment can carry, one that holds the label's own mark too.
NAME = st.one_of(
    TASK,
    st.builds("{}: {}".format, TASK, TASK),
    st.text(
        st.characters(blacklist_characters="\x00", blacklist_categories=["Cs"]),
        min_size=1,
    ),
)


@given(NAME, TEXT, NAME)
def test_a_leg_is_what_the_label_adds_to_the_task(
    task: str, rest: str, other: str
) -> None:
    """The rest after `<task>: `; nothing for the task's own name or another's."""
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("MISE_TASK_NAME", task)
        assert findings.leg(f"{task}: {rest}") == rest
        assert not findings.leg(task)
        assume(not f"{other}: ".startswith(f"{task}: "))
        assert not findings.leg(f"{other}: python")
