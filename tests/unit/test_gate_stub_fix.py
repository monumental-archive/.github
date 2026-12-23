"""fix:gate-stub's own rows, belt/gate_stub_fix.py in process (#1617, #2706).

The block rewrite on text alone, a row per form, to the byte; and the
command standing in a tree of its own, with the canon's identity
planted as the package's tree: a caller rewritten, one left byte for
byte, callers with no block named together, a workflow that is no gate
caller passed over, no workflow (the skip), a workflow that is not
UTF-8 and no identity (the one refusal, the launcher's finding), and
its help and usage error. The rows on the canon's own stub, linted
after, are tests/repo/test_gate_stub_fix.py's.
"""

from typing import TYPE_CHECKING

import pytest

from belt import gate_stub_fix, identity, launcher
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "fix:gate-stub"
GROUP = f"  group: {gate_stub_fix.GROUP}\n"
CANCEL = f"  cancel-in-progress: {gate_stub_fix.CANCEL}\n"
WORKFLOWS = ".github/workflows"
PULL_REQUEST = "on:\n  pull_request:\n"
JOB = "jobs:\n  ci:\n    uses: monumental-archive/.github/.github/workflows/ci.yml@v1\n"
# A gate caller whose two lines are both wrong, one with a comment, and
# what the fixer makes of it.
WRONG = (
    PULL_REQUEST + "concurrency:\n  group: x # why\n  cancel-in-progress: true\n" + JOB
)
RIGHT = PULL_REQUEST + "concurrency:\n" + GROUP.replace("\n", " # why\n") + CANCEL + JOB


@pytest.fixture
def tree(
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    as_task: Callable[[str], None],
) -> Path:
    """Give a row a tree to stand in and a canon tree declaring the canon.

    Returns:
        The tree, the working directory.

    """
    as_task(TASK)
    canon = tmp_path_factory.mktemp("canon")
    (canon / "security").mkdir()
    (canon / "security" / "identity.toml").write_text(
        'owner = "monumental-archive"\nrepo = ".github"\n'
    )
    monkeypatch.setattr(identity, "ROOT", canon)
    planted = tmp_path_factory.mktemp("tree")
    monkeypatch.chdir(planted)
    return planted


@pytest.fixture
def flows(tree: Path) -> Path:
    """Give the tree a workflow directory.

    Returns:
        It, empty.

    """
    made = tree / WORKFLOWS
    made.mkdir(parents=True)
    return made


# A block whose lines the lint takes, in forms other than the wanted ones:
# the key inside another group, and a cancel line with trailing blanks.
OTHER_FORMS = (
    "concurrency:\n"
    "  group: ci-${{ " + gate_stub_fix.KEY + " }}\n"
    "  cancel-in-progress: ${{ github.event_name == 'pull_request' }} \t\n"
)
# The fixer reads a line as its lint does (#2496): a group whose key is
# only in its comment passes, and a cancel spaced apart does not.
KEY_IN_COMMENT = "concurrency:\n  group: x # " + gate_stub_fix.KEY + "\n" + CANCEL
TAB_GROUP = GROUP.replace("  ", "\t", 1)
TAB_CANCEL = CANCEL.replace("  ", "\t", 1)


@pytest.mark.parametrize(
    ("text", "want"),
    [
        pytest.param(
            "on: push\nconcurrency:\njobs: {}\n",
            "on: push\nconcurrency:\n" + GROUP + CANCEL + "jobs: {}\n",
            id="an empty block gets both lines",
        ),
        pytest.param(
            "concurrency:\n\njobs: {}\n",
            "concurrency:\n" + GROUP + CANCEL + "\njobs: {}\n",
            id="before the blank lines that end it",
        ),
        pytest.param(
            "on: push\nconcurrency:\n" + GROUP + "\n\njobs: {}\n",
            "on: push\nconcurrency:\n" + GROUP + CANCEL + "\n\njobs: {}\n",
            id="after its last line and before the blank lines",
        ),
        pytest.param(
            "concurrency:\n" + GROUP.rstrip("\n"),
            "concurrency:\n" + GROUP + CANCEL,
            id="at the end of a file with no last newline",
        ),
        pytest.param(
            "concurrency:\n" + GROUP + "  cancel-in-progress: true",
            "concurrency:\n" + GROUP + CANCEL,
            id="a rewritten last line gets its newline",
        ),
        pytest.param(
            "concurrency:\n" + CANCEL + "jobs: {}\n",
            "concurrency:\n" + CANCEL + GROUP + "jobs: {}\n",
            id="a missing group alone",
        ),
        pytest.param(
            "concurrency:\n\t# why\n\tgroup: x\n\n\tcancel-in-progress: true # c\n"
            "jobs: {}\n",
            "concurrency:\n\t# why\n"
            + TAB_GROUP
            + "\n"
            + TAB_CANCEL.replace("\n", " # c\n")
            + "jobs: {}\n",
            id="a tab indent, a comment and a blank line inside",
        ),
        pytest.param(OTHER_FORMS, OTHER_FORMS, id="right lines in another form"),
        pytest.param(KEY_IN_COMMENT, KEY_IN_COMMENT, id="the key in a comment"),
        pytest.param(
            "concurrency:\n" + GROUP + CANCEL.replace(": ", ":   "),
            "concurrency:\n" + GROUP + CANCEL,
            id="a cancel spaced apart",
        ),
        pytest.param(
            "env:\n  group: x\nconcurrency:\n" + GROUP + CANCEL,
            "env:\n  group: x\nconcurrency:\n" + GROUP + CANCEL,
            id="a group line above the block is not the block's",
        ),
        pytest.param(
            "concurrency:\n# why\n  group: x\n# and\n"
            "  cancel-in-progress: true\njobs: {}\n",
            "concurrency:\n# why\n" + GROUP + "# and\n" + CANCEL + "jobs: {}\n",
            id="a comment at column 0 does not end the block",
        ),
        pytest.param(
            "concurrency:\n" + GROUP + "\n# the jobs\njobs: {}\n",
            "concurrency:\n" + GROUP + CANCEL + "\n# the jobs\njobs: {}\n",
            id="a missing line goes before the next key's comment",
        ),
        pytest.param(
            "concurrency:\n  group: x # a\u2028b\fc\n" + CANCEL,
            "concurrency:\n" + GROUP.replace("\n", " # a\u2028b\fc\n") + CANCEL,
            id="a line ends at a newline alone",
        ),
    ],
)
def test_the_block_is_rewritten_and_nothing_else(text: str, want: str) -> None:
    """Each row's block, to the byte (#1617)."""
    assert gate_stub_fix.fix(text) == want


def test_a_text_with_no_top_level_block_has_no_rewrite() -> None:
    """None, a job's own concurrency block included, which is not the workflow's."""
    text = PULL_REQUEST + JOB + "    concurrency:\n      group: x\n"
    assert gate_stub_fix.fix(text) is None


def test_a_wrong_caller_is_rewritten_and_named(
    tree: Path, flows: Path, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """Both lines become the wanted ones, the comment and the rest kept (#1617)."""
    gate = flows / "gate.yml"
    gate.write_text(WRONG)
    track(tree)
    assert gate_stub_fix.main([]) == 0
    assert capfd.readouterr() == (
        (
            f"{TASK}: rewrote the concurrency lines in {WORKFLOWS}/gate.yml\n"
            f"{TASK}: ok\n"
        ),
        "",
    )
    assert gate.read_text() == RIGHT


def test_a_right_caller_is_left_byte_for_byte(
    tree: Path, flows: Path, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """A caller with nothing to rewrite is not written: its CRLFs stay."""
    gate = flows / "gate.yml"
    right = RIGHT.replace("\n", "\r\n").encode()
    gate.write_bytes(right)
    track(tree)
    assert gate_stub_fix.main([]) == 0
    assert capfd.readouterr() == (f"{TASK}: ok\n", "")
    assert gate.read_bytes() == right


def test_callers_with_no_block_are_named_together_and_left(
    tree: Path, flows: Path, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """One message naming both, 0 and no ok; the caller between is fixed (#2496)."""
    blockless = PULL_REQUEST + JOB
    first, wrong, last = (flows / name for name in ("a.yml", "b.yml", "c.yml"))
    first.write_text(blockless)
    wrong.write_text(WRONG)
    last.write_text(blockless)
    track(tree)
    assert gate_stub_fix.main([]) == 0
    assert capfd.readouterr() == (
        (
            f"{TASK}: rewrote the concurrency lines in {WORKFLOWS}/b.yml\n"
            f"{TASK}: no top-level concurrency block to rewrite, so none was"
            " written; add one by hand under the triggers:\n"
            f"  concurrency:\n  {GROUP}  {CANCEL}"
            f"  in: {WORKFLOWS}/a.yml {WORKFLOWS}/c.yml\n"
        ),
        "",
    )
    assert (first.read_text(), last.read_text()) == (blockless, blockless)
    assert wrong.read_text() == RIGHT


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(WRONG.replace("ci.yml", "slsa.yml"), id="another workflow"),
        pytest.param(
            WRONG.replace("uses: monumental-archive/", "uses: other/"),
            id="another repository's ci.yml",
        ),
        pytest.param(WRONG.replace("pull_request:", "push:"), id="no pull_request"),
    ],
)
def test_a_workflow_that_is_no_gate_caller_is_passed_over(
    text: str,
    tree: Path,
    flows: Path,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """It is left as it is, and the caller after it is still fixed."""
    other = flows / "check.yml"
    other.write_text(text)
    gate = flows / "gate.yml"
    gate.write_text(WRONG)
    track(tree)
    assert gate_stub_fix.main([]) == 0
    assert capfd.readouterr() == (
        (
            f"{TASK}: rewrote the concurrency lines in {WORKFLOWS}/gate.yml\n"
            f"{TASK}: ok\n"
        ),
        "",
    )
    assert other.read_text() == text
    assert gate.read_text() == RIGHT


def test_no_workflow_is_skipped(
    tree: Path, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tree tracking no workflow: the task's skip line, 0 (#2706)."""
    track(tree)
    assert gate_stub_fix.main([]) == 0
    assert capfd.readouterr() == ("fix:gate-stub: no workflows, skipped\n", "")


def test_a_workflow_not_utf8_is_the_launchers_finding(
    tree: Path, flows: Path, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """The loader's refusal, uncaught, is a finding and never a traceback (#2706)."""
    (flows / "gate.yml").write_bytes(b"on: \xff\n")
    track(tree)
    assert launcher.ended(lambda: gate_stub_fix.main([])) == 1
    assert capfd.readouterr() == (
        "",
        "fix:gate-stub: not UTF-8: byte 4 cannot be decoded\n",
    )


def test_no_identity_is_the_launchers_finding(
    flows: Path,
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The canon is the identity's, never a default: its refusal, exit 1 (#579)."""
    (flows / "gate.yml").write_text("on: push\n")
    track(flows.parents[1])
    monkeypatch.setattr(identity, "ROOT", tmp_path)
    assert launcher.ended(lambda: gate_stub_fix.main([])) == 1
    declaration = tmp_path / "security" / "identity.toml"
    assert capfd.readouterr() == (
        "",
        (
            f"{TASK}: {declaration} missing — a tree carrying the belt owes the"
            " identity declaration (#579)\n"
        ),
    )


def test_the_fixer_help_names_it_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` names the command and what it does."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        gate_stub_fix.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt gate-stub-fix [-h]\n\n"
            "Fix every tracked gate caller\n\n"
            "options:\n"
            "  -h, --help  show this help message and exit\n"
        ),
        "",
    )


def test_the_fixer_refuses_an_argument(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fixer reads its own workflows: one named is argparse's exit 2."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        gate_stub_fix.main(["x.yml"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (support.USAGE, "")
    assert err == (
        "usage: belt gate-stub-fix [-h]\n"
        "belt gate-stub-fix: error: unrecognized arguments: x.yml\n"
    )
