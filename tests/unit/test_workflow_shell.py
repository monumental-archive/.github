"""Table tests for `belt workflow-shell`: the `run:` block ceiling (#1352).

One row per guard branch of lint:workflow-shell, each driven through the
same reader the lint uses and each asserting the MESSAGE, not just the
outcome: a red that fires for the wrong reason looks exactly like a red
that fires for the right one.
"""

import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import workflow_shell
from tests.support.shell_lints import NOT_UTF8, Planted, W, folded, step, workflow

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support


# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:workflow-shell"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


# An empty result, named so the expected list carries its type.
NOTHING: list[object] = []
ISSUE = "\t# canon helper: #1386"
# signer's sign.yml and its debt file, captured (tests/testdata/SOURCE.md).
SIGNER = Path(__file__).resolve().parents[1] / "testdata" / "workflow-shell"


class Tree:
    """A scratch directory holding one workflow and a debt file."""

    def __init__(self, root: Path, text: str, debt: str | None) -> None:
        """Write the workflow, and the debt file when one is given."""
        self.wf = root / "w.yml"
        self.wf.write_text(text)
        self.debt = root / "debt.txt"
        if debt is not None:
            self.debt.write_text(debt)

    def entry(self, name: str, lines: int) -> str:
        """Return one debt line naming this tree's workflow.

        Returns:
            The tab-separated entry, newline-terminated.

        """
        return f"{self.wf}\t{name}\t{lines}{ISSUE}\n"


class Ceiling:
    """The Done-when rows of #1352, one guard branch each."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def tree(self, text: str, debt: str | None = None) -> Tree:
        """Build a scratch tree that lives as long as the test.

        Returns:
            The tree.

        """
        tmp = tempfile.mkdtemp(dir=self.tmp)
        return Tree(Path(tmp), text, debt)


@pytest.fixture
def ceiling_state(tmp_path: Path) -> Ceiling:
    """Give each row its own Ceiling.

    Returns:
        The row's Ceiling.

    """
    return Ceiling(tmp_path)


def test_at_the_ceiling_passes(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """Fifteen counted lines is allowed with no entry."""
    t = ceiling_state.tree(workflow(step("Fits", 15)))
    rc = workflow_shell.ceiling([str(t.wf)], t.debt)
    out, err = capfd.readouterr()
    assert (rc, err) == (0, "")
    assert "every run: block holds at most 15 lines, or exactly" in out


def test_over_and_unlisted_is_red_by_file_and_step(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """Sixteen lines with no entry names the file, the step and the count."""
    t = ceiling_state.tree(workflow(step("Big", 16)))
    rc = workflow_shell.ceiling([str(t.wf)], t.debt)
    err = capfd.readouterr().err
    assert rc == 1
    assert err.splitlines() == [
        (
            f"{TASK}: {t.wf}:8: step 'Big' holds a run: block of 16 lines, over the "
            f"15-line ceiling, and {t.debt} does not list it — move the logic out "
            "(CONTRIBUTING.md)"
        ),
        (
            f"{TASK}: 1 finding(s) — a run: block holds at most 15 lines, or "
            "exactly the number its debt entry says"
        ),
    ]


def test_listed_and_equal_passes(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """An entry naming the block at its count covers it."""
    t = ceiling_state.tree(workflow(step("Big", 16)))
    t.debt.write_text(t.entry("Big", 16))
    rc = workflow_shell.ceiling([str(t.wf)], t.debt)
    assert (rc, capfd.readouterr().err) == (0, "")


def test_an_entry_whose_block_fits_is_red(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """An entry for a block now at the ceiling excuses nothing."""
    t = ceiling_state.tree(workflow(step("Big", 15)))
    t.debt.write_text(t.entry("Big", 16))
    rc = workflow_shell.ceiling([str(t.wf)], t.debt)
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"{t.debt}:1: step 'Big' in {t.wf} now fits the ceiling (15 lines) "
        "— remove the entry\n"
    ) in err


def test_an_entry_naming_no_block_is_red(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """An entry for a step that does not exist is red by its line."""
    t = ceiling_state.tree(workflow(step("Big", 16)))
    t.debt.write_text(t.entry("Big", 16) + t.entry("Gone", 40))
    rc = workflow_shell.ceiling([str(t.wf)], t.debt)
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"{t.debt}:2: step 'Gone' in {t.wf} names no run: block — remove the entry\n"
    ) in err


def test_unnamed_oversized_step_is_red(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """An oversized block in a step with no name cannot be keyed."""
    t = ceiling_state.tree(workflow(step(None, 16)))
    rc = workflow_shell.ceiling([str(t.wf)], t.debt)
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"{t.wf}:7: a run: block of 16 lines, over the 15-line ceiling, in a "
        "step with no name — the debt file keys on the step name"
    ) in err


def test_duplicated_step_name_is_red_even_when_listed(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two blocks sharing a name make the key ambiguous."""
    t = ceiling_state.tree(workflow(step("Twin", 16), step("Twin", 3)))
    t.debt.write_text(t.entry("Twin", 16))
    rc = workflow_shell.ceiling([str(t.wf)], t.debt)
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        "step 'Twin' holds a run: block of 16 lines, over the 15-line "
        "ceiling, and 2 run: blocks here share that name "
        "— the debt file keys on the step name"
    ) in err


def test_no_debt_file_is_an_empty_debt(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """A repository without the file is held to the bare ceiling."""
    t = ceiling_state.tree(workflow(step("Big", 16)))
    rc = workflow_shell.ceiling([str(t.wf)], t.debt)
    err = capfd.readouterr().err
    assert rc == 1
    assert "does not list it" in err


def test_folded_over_the_ceiling_and_unlisted_is_red(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """A `>-` block is no opt-out: sixteen lines is red by step."""
    t = ceiling_state.tree(workflow(folded("Fold", 16)))
    rc = workflow_shell.ceiling([str(t.wf)], t.debt)
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"{t.wf}:8: step 'Fold' holds a run: block of 16 lines, over the "
        f"15-line ceiling, and {t.debt} does not list it"
    ) in err


def test_folded_within_the_ceiling_passes(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """A folded block at fifteen lines passes like a literal one."""
    t = ceiling_state.tree(workflow(folded("Fold", 15)))
    rc = workflow_shell.ceiling([str(t.wf)], t.debt)
    out, err = capfd.readouterr()
    assert (rc, err) == (0, "")
    assert "every run: block holds at most 15 lines, or exactly" in out


def test_an_alias_is_not_weighed_again(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """A 16-line anchor, listed, aliased in an unlisted step: one entry."""
    t = ceiling_state.tree(workflow(step("Big", 16)))
    text = t.wf.read_text().replace("run: |", "run: &x |")
    t.wf.write_text(text + "      - name: Again\n        run: *x\n")
    t.debt.write_text(t.entry("Big", 16))
    rc = workflow_shell.ceiling([str(t.wf)], t.debt)
    err = capfd.readouterr().err
    assert (rc, err) == (0, "")


def test_an_unparsed_workflow_does_not_hide_the_rest_from_the_ceiling(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """#2500: the readable files are judged; the unread one's entry is not."""
    t = ceiling_state.tree(workflow(step("Big", 16)))
    gone = t.wf.parent / "gone.yml"
    gone.write_text("on: [push\n")
    t.debt.write_text(f"{gone}\tOld\t20{ISSUE}\n")
    rc = workflow_shell.ceiling([str(gone), str(t.wf)], t.debt)
    refusal, *rest = capfd.readouterr().err.splitlines()
    assert rc == 1
    assert refusal.startswith(f"{TASK}: {gone}: ")
    assert rest == [
        (
            f"{TASK}: {t.wf}:8: step 'Big' holds a run: block of 16 lines, over the "
            f"15-line ceiling, and {t.debt} does not list it — move the logic out "
            "(CONTRIBUTING.md)"
        ),
        (
            f"{TASK}: 2 finding(s) — a run: block holds at most 15 lines, or "
            "exactly the number its debt entry says"
        ),
    ]


FIELDS = "an entry is <file>, <step name>, <lines>, `# <issue>`, tab-separated"


NOT_A_COUNT = "is not a line count over the 15-line ceiling"


NOTE = "the note is a `#` comment naming an issue"


MALFORMED_LINES_ROWS = [
    ("w.yml\tBig\t16\n", f"{FIELDS} — this line has 3 field(s)"),
    ("w.yml\t\t16\t# #1\n", f"{FIELDS} — this line has 4 field(s)"),
    ("w.yml\tBig\t15\t# #1\n", f"'15' {NOT_A_COUNT}"),
    ("w.yml\tBig\tmany\t# #1\n", f"'many' {NOT_A_COUNT}"),
    # A non-ASCII digit: isdigit took it and int() raised (#1555).
    ("w.yml\tBig\t\u00b2\t# #1\n", f"'\u00b2' {NOT_A_COUNT}"),
    # More digits than int() reads (#3653).
    (f"w.yml\tBig\t{'9' * 5000}\t# #1\n", f"'{'9' * 5000}' {NOT_A_COUNT}"),
    ("w.yml\tBig\t16\tsoon #1\n", NOTE),
    ("w.yml\tBig\t16\t# later\n", NOTE),
]


# Lines of the debt file that are not entries are red, by line.
@pytest.mark.parametrize(("line", "message"), MALFORMED_LINES_ROWS)
def test_malformed_lines(tmp_path: Path, line: str, message: str) -> None:
    """Field count, count and note are each refused with their reason."""
    debt = tmp_path / "debt.txt"
    debt.write_text("# header\n\n" + line)
    entries, errors = workflow_shell.read_debt(debt)
    assert entries == NOTHING
    assert errors == [f"{debt}:3: {message}"]


def test_listed_twice(tmp_path: Path) -> None:
    """The second copy of an entry is named."""
    debt = tmp_path / "debt.txt"
    debt.write_text("w.yml\tBig\t16\t# #1\n" * 2)
    entries, errors = workflow_shell.read_debt(debt)
    assert len(entries) == 1
    assert errors == [f"{debt}:2: step 'Big' in w.yml is listed twice"]


def test_malformed_line_reds_the_lint(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A bad line reaches the verdict, not just the parser."""
    t = Tree(tmp_path, workflow(step("Small", 2)), "w.yml\tBig\n")
    rc = workflow_shell.ceiling([str(t.wf)], t.debt)
    err = capfd.readouterr().err
    assert rc == 1
    assert "this line has 2 field(s)" in err


@pytest.fixture
def planted(
    tmp_path: Path,
    track: support.Track,
    as_task: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
) -> Planted:
    """Give each row its own tree, entered.

    Returns:
        The row's Planted.

    """
    root = tmp_path / "tree"
    root.mkdir()
    monkeypatch.chdir(root)
    return Planted(root, track, as_task)


def test_no_workflows_skips_clean(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tree tracking no workflow skips the task by name."""
    planted.write("README.md", "hi\n")
    assert (planted.task("lint:workflow-shell"), capfd.readouterr()) == (
        0,
        ("lint:workflow-shell: no workflows, actions or templates, skipped\n", ""),
    )


def test_a_file_yq_cannot_parse_is_refused_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Not YAML: exit 1 naming the file, never an empty clean run."""
    planted.write(W, "on: [push\n")
    assert planted.task("lint:workflow-shell") == 1
    assert capfd.readouterr().err.startswith(f"lint:workflow-shell: {W}: ")


def test_tracked_workflow_is_held(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The task reaches the helper: an oversized tracked block is red."""
    planted.write(W, workflow(step("Big", 16)))
    assert planted.task("lint:workflow-shell") == 1
    assert (
        ".github/workflows/w.yml:8: step 'Big' holds a run: block of 16 lines, "
        "over the 15-line ceiling, and security/workflow-shell-debt.txt does "
        "not list it"
    ) in capfd.readouterr().err


def test_a_template_is_held_by_the_ceiling(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The ceiling reads the workflow templates beside the action files."""
    planted.write("workflow-templates/t.yml", workflow(step("Big", 16)))
    assert planted.task("lint:workflow-shell") == 1
    assert (
        "workflow-templates/t.yml:8: step 'Big' holds a run: block of 16 lines"
    ) in capfd.readouterr().err


def test_untracked_workflow_is_not_read(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Tracked files only: an untracked workflow leaves the tree skipped."""
    planted.write(W, workflow(step("Big", 16)), tracked=False)
    assert (planted.task("lint:workflow-shell"), capfd.readouterr()) == (
        0,
        ("lint:workflow-shell: no workflows, actions or templates, skipped\n", ""),
    )


# The command exits by the verdict, `main(argv)` called in the test
# process (#1697), as the task's file starts it.
def test_exit_status(planted: Planted, capfd: pytest.CaptureFixture[str]) -> None:
    """Red is exit 1 with the finding on stderr; green is exit 0."""
    planted.write(W, workflow(step("Big", 16)))
    red = planted.task("lint:workflow-shell")
    _out, said = capfd.readouterr()
    planted.write("security/workflow-shell-debt.txt", f"{W}\tBig\t16{ISSUE}\n")
    green = planted.task("lint:workflow-shell")
    _out, err = capfd.readouterr()
    assert red == 1
    assert "step 'Big' holds a run: block of 16 lines" in said
    assert green == 0, err


@pytest.mark.parametrize("lines", [17, 19])
def test_a_listed_block_is_held_to_its_exact_number(
    planted: Planted, capfd: pytest.CaptureFixture[str], lines: int
) -> None:
    """#3097: one line shorter or longer than its entry, still over: red."""
    planted.write(W, workflow(step("Big", lines)))
    planted.write("security/workflow-shell-debt.txt", f"# why\n{W}\tBig\t18{ISSUE}\n")
    assert planted.task("lint:workflow-shell") == 1
    assert capfd.readouterr() == (
        "",
        (
            f"lint:workflow-shell: {W}:8: step 'Big' holds {lines} lines, and its entry"
            " (security/workflow-shell-debt.txt:2) says 18: an entry's number is exact,"
            f" so write {lines} there by hand\n"
            "lint:workflow-shell: 1 finding(s) — a run: block holds at most 15 lines,"
            " or exactly the number its debt entry says\n"
        ),
    )


def test_the_signers_one_entry_is_exact(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The org's one listed block, captured beside its list, is green."""
    planted.write(
        ".github/workflows/sign.yml", (SIGNER / "signer-sign.yml").read_bytes()
    )
    planted.write(
        "security/workflow-shell-debt.txt", (SIGNER / "signer-debt.txt").read_bytes()
    )
    assert (planted.task("lint:workflow-shell"), capfd.readouterr()) == (
        0,
        (
            (
                "workflow-shell: every run: block holds at most 15 lines, or exactly"
                " the number its debt entry says\n"
            ),
            "",
        ),
    )


def test_an_over_block_after_a_small_one_is_red(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """The small block first: every block is weighed, not up to one that fits."""
    t = ceiling_state.tree(workflow(step("Small", 2), step("Big", 16)))
    assert workflow_shell.ceiling([str(t.wf)], t.debt) == 1
    assert "step 'Big' holds a run: block of 16 lines" in capfd.readouterr().err


def test_every_file_is_weighed(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """A block over the ceiling is red though a later file is read after it."""
    big = ceiling_state.tree(workflow(step("Big", 16)))
    small = ceiling_state.tree(workflow(step("Small", 2)))
    assert workflow_shell.ceiling([str(big.wf), str(small.wf)], big.debt) == 1
    assert f"{big.wf}:8: step 'Big' holds a run: block of 16 lines" in (
        capfd.readouterr().err
    )


def test_an_entry_after_a_stale_one_is_judged(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """An entry naming no block does not end the judging of the next."""
    t = ceiling_state.tree(workflow(step("Fits", 2)))
    t.debt.write_text(t.entry("Gone", 20) + t.entry("Fits", 20))
    assert workflow_shell.ceiling([str(t.wf)], t.debt) == 1
    err = capfd.readouterr().err
    assert f"{t.debt}:1: step 'Gone' in {t.wf} names no run: block" in err
    assert f"{t.debt}:2: step 'Fits' in {t.wf} now fits the ceiling (2 lines)" in err


def test_the_ceiling_names_a_workflow_that_is_not_utf8(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The refusal of a file whose blocks were not weighed names it."""
    path = tmp_path / "w.yml"
    path.write_bytes(NOT_UTF8)
    monkeypatch.setenv("MISE_TASK_NAME", "lint:workflow-shell")
    assert workflow_shell.ceiling([str(path)], tmp_path / "debt.txt") == 1
    at = len(NOT_UTF8) - 2
    assert capfd.readouterr().err.splitlines()[0] == (
        f"lint:workflow-shell: {path}: not UTF-8: byte {at} cannot be decoded"
    )
