"""Table tests for lint:gate-stub, belt/gate_stub.py (#1911, #2706).

tests/repo/test_gate_stub_task.py holds the concurrency requirement
through the task's own file, on the canon's real stub and gate.
These rows call the command in process, standing in a tree of their
own whose workflows git tracks, with the canon's identity planted as
the package's tree, a row per branch, each asserting its message: no
workflow (the skip), the `edited` type (as a list item and on a
`types:` line, and named only in a comment), the `merge_group:`
trigger (indented, and at column 0), all three unmet at once across
two callers, each concurrency line held alone, a job's own lines, which
are not the top-level block's (#2803), what is not a gate
caller (no `ci.yml` call, another repository's, no `pull_request`), a
caller in the canon itself (`./`), and the refusals: a workflow that
is not UTF-8, one gone from the disk, no identity, and an argument.
"""

import subprocess
import textwrap
from typing import TYPE_CHECKING

import pytest

from belt import findings, gate_stub, gate_stub_fix, identity, launcher
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:gate-stub"
CANON = "monumental-archive/.github"
OK = ["lint:gate-stub: ok"]
TRIGGERS = (
    "on:\n  pull_request:\n    types: [opened, synchronize, reopened, edited]\n"
    "  merge_group:\n    types:\n      - checks_requested\n"
)
CONCURRENCY = (
    f"concurrency:\n  group: {gate_stub_fix.GROUP}\n"
    f"  cancel-in-progress: {gate_stub_fix.CANCEL}\n"
)
JOB = f"jobs:\n  ci:\n    uses: {CANON}/.github/workflows/ci.yml@{'a' * 40} # v1\n"
GOOD = TRIGGERS + CONCURRENCY + JOB
# Lines of a job that read like the block's.
JOB_BLOCK = "    concurrency:\n      group: deploy\n      cancel-in-progress: false\n"
JOB_INPUT = "    with:\n      group: deploy\n"


def unedited(files: str) -> list[str]:
    """Build the `edited` message for some callers.

    Returns:
        Its lines.

    """
    return [
        "lint:gate-stub: gate caller's pull_request trigger lacks the edited type,",
        "  so title/base edits keep a stale verdict (#427). Set",
        f"  types: [opened, synchronize, reopened, edited] in:{files}",
    ]


def unqueued(files: str) -> list[str]:
    """Build the merge_group message for some callers.

    Returns:
        Its lines.

    """
    return [
        "lint:gate-stub: gate caller has no merge_group trigger, so the merge",
        "  queue's own run never starts and a queued pull request waits for a",
        '  check that cannot report (#1117). Under "on": add',
        "    merge_group:",
        "      types:",
        "        - checks_requested",
        f"  in:{files}",
    ]


def ungrouped(files: str) -> list[str]:
    """Build the concurrency message for some callers.

    Returns:
        Its lines.

    """
    return [
        "lint:gate-stub: gate caller's concurrency group is shared: a merged pull",
        "  request's event cancels the push gate (#1195), a push replaces the one",
        "  pending (#1617). Run mise run fix:gate-stub, or set in a top-level",
        "  concurrency: block",
        f"    group: {gate_stub_fix.GROUP}",
        f"    cancel-in-progress: {gate_stub_fix.CANCEL}",
        f"  in:{files}",
    ]


class Lint:
    """A planted tree of tracked workflows, the working directory."""

    def __init__(self, tree: Path, env: support.Env) -> None:
        """Plant an empty tree."""
        self.tree = tree
        self.env = env()
        subprocess.run(["git", "init", "-q"], cwd=tree, env=self.env, check=True)

    def plant(self, name: str, text: str | bytes) -> str:
        """Write one workflow, tracked.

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
        subprocess.run(
            ["git", "add", "--", rel], cwd=self.tree, env=self.env, check=True
        )
        return rel


@pytest.fixture
def lint(
    tmp_path_factory: pytest.TempPathFactory,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Lint:
    """Give each row a tree to stand in and a canon tree declaring the canon.

    Returns:
        The row's Lint.

    """
    as_task(TASK)
    canon = tmp_path_factory.mktemp("canon")
    (canon / "security").mkdir()
    (canon / "security" / "identity.toml").write_text(
        'owner = "monumental-archive"\nrepo = ".github"\n'
    )
    monkeypatch.setattr(identity, "ROOT", canon)
    tree = tmp_path_factory.mktemp("tree")
    monkeypatch.chdir(tree)
    return Lint(tree, env)


def test_no_workflow_is_skipped(lint: Lint, capfd: pytest.CaptureFixture[str]) -> None:
    """A tree tracking no workflow: the task's skip line, 0 (#2706)."""
    assert lint.tree.is_dir()
    assert gate_stub.main([]) == 0
    assert capfd.readouterr() == ("lint:gate-stub: no workflows, skipped\n", "")


def test_a_conforming_caller_is_ok(
    lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """Every requirement met, `edited` as a list item too: ok."""
    listed = GOOD.replace(
        "    types: [opened, synchronize, reopened, edited]\n",
        "    types:\n      - opened\n      -   edited\n",
    )
    lint.plant("gate.yml", GOOD)
    lint.plant("listed.yaml", listed)
    status = gate_stub.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == OK
    assert err == ""


def test_not_a_gate_caller_is_not_held(
    lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """No ci.yml call, another repository's, or no pull_request: not held."""
    rows = {
        "no call": "on:\n  pull_request:\njobs:\n  a:\n    runs-on: x\n",
        "foreign": "on:\n  pull_request:\n" + JOB.replace(CANON, "other/repo"),
        "no pull_request": "on:\n  push:\n" + JOB,
    }
    for i, text in enumerate(rows.values()):
        lint.plant(f"{i}.yml", text)
    status = gate_stub.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == OK


def test_edited_only_in_a_comment_is_red(
    lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """`edited` after a `#` on the types line is not the type."""
    rel = lint.plant(
        "gate.yml",
        GOOD.replace("reopened, edited]", "reopened] # edited"),
    )
    status = gate_stub.main([])
    out, err = capfd.readouterr()
    assert status == 1
    assert err.splitlines() == unedited(f" {rel}")
    assert out == ""


def test_an_unindented_merge_group_is_red(
    lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """`merge_group:` at column 0 is not a trigger under `on:`."""
    rel = lint.plant("gate.yml", GOOD.replace("  merge_group:", "merge_group:"))
    assert gate_stub.main([]) == 1
    assert capfd.readouterr().err.splitlines() == unqueued(f" {rel}")


def test_all_three_unmet_name_every_caller(
    lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """A bare caller in the canon (`./`) and one elsewhere: three messages."""
    own = "jobs:\n  ci:\n    uses: ./.github/workflows/ci.yaml\n"
    local = lint.plant("self.yml", "on:\n  pull_request:\n" + own)
    lint.plant("clean.yml", GOOD)
    bare = lint.plant("bare.yml", "on:\n  pull_request:\n" + JOB)
    assert gate_stub.main([]) == 1
    files = f" {bare} {local}"
    expected = [*unedited(files), *unqueued(files), *ungrouped(files)]
    assert capfd.readouterr().err.splitlines() == expected


@pytest.mark.parametrize(
    "line",
    [
        pytest.param(
            f"\t cancel-in-progress: {gate_stub_fix.CANCEL} \t# why  \n",
            id="indent and comment",
        ),
        pytest.param(
            f"  cancel-in-progress: {gate_stub_fix.CANCEL} \t\r\n", id="trailing blanks"
        ),
    ],
)
def test_a_cancel_line_compares_without_its_comment(
    line: str, lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """Indent, a trailing comment and trailing blanks are dropped first."""
    commented = GOOD.replace(f"  cancel-in-progress: {gate_stub_fix.CANCEL}\n", line)
    lint.plant("gate.yml", commented)
    status = gate_stub.main([])
    out, err = capfd.readouterr()
    assert status == 0, err
    assert out.splitlines() == OK


@pytest.mark.parametrize(
    ("old", "new"),
    [
        pytest.param(f"  group: {gate_stub_fix.GROUP}\n", "", id="no group"),
        pytest.param(
            f"  cancel-in-progress: {gate_stub_fix.CANCEL}\n", "", id="no cancel"
        ),
        pytest.param(
            f"  group: {gate_stub_fix.GROUP}\n",
            "  group: ${{ github.workflow }}-${{ github.ref }}\n",
            id="a group without the key",
        ),
        pytest.param(
            f"  cancel-in-progress: {gate_stub_fix.CANCEL}\n",
            "  cancel-in-progress: true\n",
            id="another cancel",
        ),
        pytest.param(
            f"  cancel-in-progress: {gate_stub_fix.CANCEL}\n",
            f"  cancel-in-progress: {gate_stub_fix.CANCEL}\n"
            "  cancel-in-progress: true\n",
            id="a second cancel that disagrees",
        ),
        pytest.param(
            f"  cancel-in-progress: {gate_stub_fix.CANCEL}\n",
            f"  cancel-in-progress: {gate_stub_fix.CANCEL}\N{NO-BREAK SPACE}\n",
            id="a cancel ending in a no-break space, which is not a blank",
        ),
    ],
)
def test_each_concurrency_line_is_held_alone(
    old: str, new: str, lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """Either line absent, or either one wrong, with the other right: red."""
    rel = lint.plant("gate.yml", GOOD.replace(old, new))
    status = gate_stub.main([])
    out, err = capfd.readouterr()
    assert status == 1
    assert err.splitlines() == ungrouped(f" {rel}")
    assert out == ""


def test_comments_inside_the_block_are_passed_over(
    lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """Neither an indented comment nor one at column 0 ends the block (#2803)."""
    commented = GOOD.replace("concurrency:\n", "concurrency:\n# why\n  # and\n")
    lint.plant("gate.yml", commented)
    assert gate_stub.main([]) == 0
    assert capfd.readouterr() == ("lint:gate-stub: ok\n", "")


@pytest.mark.parametrize(
    "elsewhere",
    [
        pytest.param(JOB_BLOCK, id="a job's own concurrency block"),
        pytest.param(JOB_INPUT, id="an input named group"),
    ],
)
def test_a_line_outside_the_top_level_block_is_not_judged(
    elsewhere: str, lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """A right block is ok, whatever a job's own lines say (#2803)."""
    lint.plant("gate.yml", GOOD + elsewhere)
    assert gate_stub.main([]) == 0
    assert capfd.readouterr() == ("lint:gate-stub: ok\n", "")


def test_the_wanted_lines_in_a_jobs_block_are_not_the_workflows(
    lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """No top-level block is red, though a job's holds both lines (#2803)."""
    rel = lint.plant("gate.yml", TRIGGERS + JOB + textwrap.indent(CONCURRENCY, "    "))
    assert gate_stub.main([]) == 1
    out, err = capfd.readouterr()
    assert out == ""
    assert err.splitlines() == ungrouped(f" {rel}")


def test_a_caller_after_one_that_is_not_is_held(
    lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow that is no gate caller does not end the walk."""
    lint.plant("a.yml", "on:\n  push:\n" + JOB)
    bare = lint.plant("b.yml", "on:\n  pull_request:\n" + JOB)
    assert gate_stub.main([]) == 1
    files = f" {bare}"
    assert capfd.readouterr().err.splitlines() == [
        *unedited(files),
        *unqueued(files),
        *ungrouped(files),
    ]


def test_not_utf8_is_the_one_refusal(lint: Lint) -> None:
    """A workflow that is not UTF-8: refused, the file its subject, 2 (#2706)."""
    rel = lint.plant("bad.yml", b"on: \xff\n")
    with pytest.raises(findings.RefusedError) as refused:
        gate_stub.main([])
    assert str(refused.value) == "not UTF-8: byte 4 cannot be decoded"
    assert (refused.value.subject, refused.value.status) == (rel, 2)


def test_not_utf8_is_the_launchers_finding(
    lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """Ended as the launcher ends it: refused by name, exit 2."""
    rel = lint.plant("bad.yml", b"on: \xff\n")
    assert launcher.ended(lambda: gate_stub.main([])) == 2
    err = capfd.readouterr().err
    assert err == f"lint:gate-stub: {rel}: not UTF-8: byte 4 cannot be decoded\n"


def test_a_workflow_gone_from_the_disk_is_refused(
    lint: Lint, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tracked workflow that does not exist is refused by name, exit 2."""
    rel = lint.plant("gone.yml", GOOD)
    (lint.tree / rel).unlink()
    assert launcher.ended(lambda: gate_stub.main([])) == 2
    assert capfd.readouterr().err == (
        f"lint:gate-stub: {rel}: [Errno 2] No such file or directory: '{rel}'\n"
    )


def test_no_identity_is_the_launchers_finding(
    lint: Lint,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The canon is the identity's, never a default: its refusal, exit 1 (#579)."""
    lint.plant("gate.yml", GOOD)
    monkeypatch.setattr(identity, "ROOT", tmp_path)
    assert launcher.ended(lambda: gate_stub.main([])) == 1
    declaration = tmp_path / "security" / "identity.toml"
    assert capfd.readouterr() == (
        "",
        (
            f"{TASK}: {declaration} missing — a tree carrying the belt owes the"
            " identity declaration (#579)\n"
        ),
    )


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command reads its own workflows: one named is argparse's exit 2."""
    with pytest.raises(SystemExit) as ended:
        gate_stub.main([".github/workflows/gate.yml"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (support.USAGE, "")
    assert err.splitlines() == [
        "usage: belt gate-stub [-h]",
        "belt gate-stub: error: unrecognized arguments: .github/workflows/gate.yml",
    ]


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` names the command and what it does."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        gate_stub.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt gate-stub [-h]\n\n"
            "Judge every tracked gate caller\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )
