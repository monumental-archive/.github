"""fix:gate-stub's own rows, belt/gate_stub_fix.py in process (#1617, #2706).

The block rewrite on text alone, a row per form, to the byte; and the
command standing in a tree of its own, with the canon's identity
planted as the package's tree: no workflow (the skip), a workflow that
is not UTF-8 and no identity (the one refusal, the launcher's
finding), and its help and usage error. The rows on the canon's own
stub, linted after, are tests/repo/test_gate_stub_fix.py's.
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
    ],
)
def test_the_block_is_rewritten_and_nothing_else(text: str, want: str) -> None:
    """Each row's block, to the byte (#1617)."""
    assert gate_stub_fix.fix(text) == want


def test_no_workflow_is_skipped(
    tree: Path, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tree tracking no workflow: the task's skip line, 0 (#2706)."""
    track(tree)
    assert gate_stub_fix.main([]) == 0
    assert capfd.readouterr() == ("fix:gate-stub: no workflows, skipped\n", "")


def test_a_workflow_not_utf8_is_the_launchers_finding(
    tree: Path, track: support.Track, capfd: pytest.CaptureFixture[str]
) -> None:
    """The loader's refusal, uncaught, is a finding and never a traceback (#2706)."""
    flows = tree / ".github" / "workflows"
    flows.mkdir(parents=True)
    (flows / "gate.yml").write_bytes(b"on: \xff\n")
    track(tree)
    assert launcher.ended(lambda: gate_stub_fix.main([])) == 1
    assert capfd.readouterr() == (
        "",
        "fix:gate-stub: not UTF-8: byte 4 cannot be decoded\n",
    )


def test_no_identity_is_the_launchers_finding(
    tree: Path,
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The canon is the identity's, never a default: its refusal, exit 1 (#579)."""
    flows = tree / ".github" / "workflows"
    flows.mkdir(parents=True)
    (flows / "gate.yml").write_text("on: push\n")
    track(tree)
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
