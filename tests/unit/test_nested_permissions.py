"""Table tests for lint:nested-permissions, belt/nested_permissions.py (#1911, #2706).

Each row plants workflows in a tree it tracks, calls the command's
`main` there, ended as the launcher ends it, and asserts the exit
status and every line of the message: a `uses:` job that states its
permissions, one that does not (first, middle and last in the file), a
call into another repository, a file with no `uses:` job (not counted),
the job keys before `jobs:` (not jobs), a job written quoted or in flow
style, a key with trailing blanks or a carriage return, a file that does
not parse, one that is not UTF-8, and a tracked file gone from the disk.
With no workflow tracked, it skips.
"""

from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, nested_permissions

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support import shared as support

# The task that runs the command, whose name its findings carry (#1934).
TASK = "lint:nested-permissions"
CALL = "    uses: $/.github/workflows/ci.yml\n"
GRANT = "    permissions:\n      contents: read\n"
STEP = "    runs-on: ubuntu-26.04\n    steps:\n      - run: true\n"
TAIL = [
    "  it inherits the workflow-level default, not the caller grant —",
    "  state exactly what the called workflow needs, or the run dies as",
    "  startup_failure with no jobs and no log.",
]


def ok(checked: int) -> str:
    """Build the summary line for some checked workflows.

    Returns:
        Its text.

    """
    return f"lint:nested-permissions: {checked} workflow(s) with uses: jobs clean\n"


def red(*offenders: str) -> list[str]:
    """Build the red message naming some offenders.

    Returns:
        Its lines.

    """
    head = "lint:nested-permissions: nested uses: job with no permissions block:"
    return [head, *(f"  {o}" for o in offenders), *TAIL]


class Nested:
    """A tree of workflows, the command run in it."""

    def __init__(self, tree: Path, track: support.Track) -> None:
        """Make the row's tree a repository, with nothing tracked yet."""
        self.tree = tree
        self.track = track
        track(tree)

    def plant(self, name: str, text: str | bytes) -> str:
        """Write one workflow and track it.

        Returns:
            Its path from the tree's top.

        """
        rel = f".github/workflows/{name}"
        path = self.tree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text)
        self.track(self.tree)
        return rel

    @staticmethod
    def run() -> int:
        """Run the command, ended as the launcher ends it.

        Returns:
            Its status.

        """
        return launcher.ended(lambda: nested_permissions.main([]))


@pytest.fixture
def nested(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Nested:
    """Give each row its own tree, entered, under the task's name.

    Returns:
        The row's Nested.

    """
    as_task(TASK)
    monkeypatch.chdir(tmp_path)
    return Nested(tmp_path, track)


def test_no_workflows_is_skipped_by_name(
    nested: Nested, capfd: pytest.CaptureFixture[str]
) -> None:
    """No workflow tracked: the task's own skip line, and 0."""
    assert nested.run() == 0
    assert capfd.readouterr() == (
        "lint:nested-permissions: no workflows, skipped\n",
        "",
    )


def test_stated_permissions_are_clean(
    nested: Nested, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every uses: job states permissions; only files with one count.

    The file with none comes first in git's order, so the files after it
    are read too.
    """
    nested.plant("a-none.yml", "jobs:\n  build:\n" + STEP)
    nested.plant("b-one.yml", "jobs:\n  ci:\n" + CALL + GRANT)
    nested.plant(
        "c-two.yml",
        "jobs:\n  a:\n" + GRANT + CALL + "  b:\n" + STEP + "  c:\n" + CALL + GRANT,
    )
    assert (nested.run(), capfd.readouterr()) == (0, (ok(2), ""))


def test_offenders_are_named_in_file_order(
    nested: Nested, capfd: pytest.CaptureFixture[str]
) -> None:
    """First, middle and last jobs offend: each named, file by file."""
    first = nested.plant(
        "first.yml",
        "jobs:\n  a:\n" + CALL + "  b:\n" + CALL + GRANT + "  c:\n" + CALL,
    )
    second = nested.plant("second.yaml", "jobs:\n  m:\n" + STEP + "  n:\n" + CALL)
    status = nested.run()
    out, err = capfd.readouterr()
    assert (status, out) == (nested_permissions.EXIT_RED, "")
    assert err.splitlines() == red(f"{first}:a", f"{first}:c", f"{second}:n")


def test_a_call_into_another_repository_is_judged(
    nested: Nested, capfd: pytest.CaptureFixture[str]
) -> None:
    """No other check sees one: the callee is in no tree they read (#3538)."""
    uses = f"    uses: owner/repo/.github/workflows/x.yml@{'1' * 40}\n"
    rel = nested.plant("wf.yml", "permissions: {}\njobs:\n  sign:\n" + uses)
    status = nested.run()
    out, err = capfd.readouterr()
    assert (status, out) == (nested_permissions.EXIT_RED, "")
    assert err.splitlines() == red(f"{rel}:sign")


def test_a_quoted_job_id_and_a_flow_job_are_judged(
    nested: Nested, capfd: pytest.CaptureFixture[str]
) -> None:
    """A job is one however it is written (#3452)."""
    rel = nested.plant(
        "wf.yml",
        'jobs:\n  "quoted":\n' + CALL + "  flow: {uses: $/.github/workflows/ci.yml}\n",
    )
    status = nested.run()
    out, err = capfd.readouterr()
    assert (status, out) == (nested_permissions.EXIT_RED, "")
    assert err.splitlines() == red(f"{rel}:quoted", f"{rel}:flow")


def test_keys_before_jobs_are_not_jobs(
    nested: Nested, capfd: pytest.CaptureFixture[str]
) -> None:
    """A two-space key above `jobs:` opens no job."""
    nested.plant(
        "wf.yml", "on:\n  workflow_call:\n" + CALL + "jobs:\n  ci:\n" + CALL + GRANT
    )
    assert (nested.run(), capfd.readouterr()) == (0, (ok(1), ""))


@pytest.mark.parametrize(
    ("text", "said"),
    [
        pytest.param(
            "jobs:\n" + CALL + "  ci:\n" + GRANT,
            "Error: bad file '-': ",
            id="a uses outside any job",
        ),
        pytest.param(
            "jobs:\n  ci:\n" + GRANT + "  x: y\n   deep:\n" + CALL,
            "Error: bad file '-': ",
            id="a key at an odd indent",
        ),
        pytest.param(
            "jobs:\n  ci:\n" + CALL + "jobs:\n" + GRANT,
            'duplicate key "jobs"',
            id="a second jobs key",
        ),
    ],
)
def test_text_no_parser_reads_is_refused_by_name(
    nested: Nested, capfd: pytest.CaptureFixture[str], text: str, said: str
) -> None:
    """A workflow that does not parse is never judged: exit 2."""
    rel = nested.plant("wf.yml", text)
    status = nested.run()
    out, err = capfd.readouterr()
    assert (status, out) == (nested_permissions.EXIT_ERROR, "")
    assert err.startswith(f"{TASK}: {rel}: {said}")


def test_trailing_blanks_and_carriage_returns(
    nested: Nested, capfd: pytest.CaptureFixture[str]
) -> None:
    """Trailing blanks still open a job, and a CRLF line reads as LF."""
    blanks = nested.plant("blanks.yml", "jobs: \t\n  ci:  \n" + CALL)
    crlf = nested.plant("crlf.yml", "jobs:\r\n  ci:\r\n" + CALL)
    status = nested.run()
    _out, err = capfd.readouterr()
    assert status == nested_permissions.EXIT_RED
    assert err.splitlines() == red(f"{blanks}:ci", f"{crlf}:ci")


def test_not_utf8_is_refused_by_name(
    nested: Nested, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow that is not UTF-8 is refused by name, exit 2."""
    rel = nested.plant("bad.yml", b"jobs: \xff\n")
    status = nested.run()
    _out, err = capfd.readouterr()
    assert status == nested_permissions.EXIT_ERROR
    assert err == f"{TASK}: {rel}: not UTF-8: byte 6 cannot be decoded\n"


def test_a_missing_file_is_refused_by_name(
    nested: Nested, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tracked workflow gone from the disk is refused by name, exit 2."""
    rel = nested.plant("gone.yml", "jobs:\n")
    (nested.tree / rel).unlink()
    status = nested.run()
    _out, err = capfd.readouterr()
    assert status == nested_permissions.EXIT_ERROR
    assert err == f"{TASK}: {rel}: [Errno 2] No such file or directory: '{rel}'\n"


def test_the_refusal_carries_its_file_and_status(nested: Nested) -> None:
    """The read refusal is raised where it is found: subject, words, status."""
    rel = nested.plant("bad.yml", b"jobs: \xff\n")
    with pytest.raises(findings.RefusedError) as refused:
        nested_permissions.read(rel)
    assert (refused.value.subject, str(refused.value), refused.value.status) == (
        rel,
        "not UTF-8: byte 6 cannot be decoded",
        nested_permissions.EXIT_ERROR,
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """It takes no workflow: argparse's exit 2 and its error."""
    with pytest.raises(SystemExit) as ended:
        nested_permissions.main([".github/workflows/ci.yml"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err.startswith("usage: belt nested-permissions "), err
    assert err.splitlines()[-1] == (
        "belt nested-permissions: error: unrecognized arguments:"
        " .github/workflows/ci.yml"
    )
