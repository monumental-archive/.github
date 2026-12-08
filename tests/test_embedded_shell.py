"""Table tests for the `run:` block ceiling (#1352) and the task one (#1544).

One row per guard branch of lint:workflow-shell, each driven through the
same reader the lint uses and each asserting the MESSAGE, not just the
outcome: a red that fires for the wrong reason looks exactly like a red
that fires for the right one. The fix rows read the debt file back from
disk after `--write`, never the verdict's own bookkeeping.

The last rows run the task bodies themselves, decoded from the belt's
config, in a scratch repository: the skip on a tree with no workflows
is a branch of the TASK, not the helper, and a guard that skips when it
should run looks like success.
"""

import os
import re
import subprocess
import tempfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

import pytest

from belt import decoded, workflow_yaml
from belt import embedded_shell as es
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable

# The weights rows read: the folded block's three lines, and the five
# lines of a block with a heredoc and comments, which weight counts as
# shell; and the two findings one folded block holds.
FOLDED_LINES = 3
COUNTED_LINES = 5
FINDINGS = 2

# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:shell-embedded"
# A literal block's format finding, naming the task that fixes it (#2499).
UNFORMATTED = "run: block is not shfmt-formatted — run fix:shell-embedded"


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


_HERE = support.MISE
# An empty result, named so the expected list carries its type.
NOTHING: list[object] = []

ISSUE = "\t# canon helper: #1386"
# A scratch repository must not inherit the caller's git: under a hook,
# GIT_DIR and GIT_INDEX_FILE point every `git` at the repository being
# pushed, and `git ls-files` would list the canon's own workflows.
GIT_ISOLATED = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


def workflow(*steps: str) -> str:
    """Wrap step texts (each starting `- `) in a one-job workflow.

    Returns:
        The workflow's text.

    """
    body = "".join(
        "".join(f"      {line}\n" if line else "\n" for line in s.splitlines())
        for s in steps
    )
    return f"on: push\njobs:\n  j:\n    runs-on: x\n    steps:\n{body}"


def step(name: str | None, lines: int, *, extra: str = "") -> str:
    """Build a step whose `run:` block holds `lines` counted lines.

    Returns:
        The step's text at zero indent.

    """
    head = f"- name: {name}\n  run: |\n" if name is not None else "- run: |\n"
    body = "".join(f"    echo {i}\n" for i in range(lines))
    return head + body + extra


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


@fixture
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
    rc = es.ceiling([str(t.wf)], t.debt, write=False)
    out, err = capfd.readouterr()
    assert (rc, err) == (0, "")
    assert "every run: block fits 15 lines or its debt entry" in out


def test_over_and_unlisted_is_red_by_file_and_step(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """Sixteen lines with no entry names the file, the step and the count."""
    t = ceiling_state.tree(workflow(step("Big", 16)))
    rc = es.ceiling([str(t.wf)], t.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert err.splitlines() == [
        (
            f"{TASK}: {t.wf}:8: step 'Big' holds a run: block of 16 lines, over the "
            f"15-line ceiling, and {t.debt} does not list it — move the logic out "
            "(CONTRIBUTING.md)"
        ),
        (
            f"{TASK}: 1 finding(s) — a run: block holds at most 15 lines, and the "
            "debt file only shrinks"
        ),
    ]


def test_listed_and_equal_passes(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """An entry naming the block at its count covers it."""
    t = ceiling_state.tree(workflow(step("Big", 16)))
    t.debt.write_text(t.entry("Big", 16))
    rc = es.ceiling([str(t.wf)], t.debt, write=False)
    out, err = capfd.readouterr()
    assert (rc, err) == (0, "")
    assert "lowers the entry" not in out


def test_listed_and_grown_is_red(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """A block past its entry's number is red, naming both numbers."""
    t = ceiling_state.tree(workflow(step("Big", 17)))
    t.debt.write_text("# header\n" + t.entry("Big", 16))
    rc = es.ceiling([str(t.wf)], t.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"step 'Big' holds 17 lines, more than its debt entry's 16 "
        f"({t.debt}:2) — the debt only shrinks"
    ) in err


def test_shrunk_but_over_passes_and_fix_lowers_it(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """A shrunk block passes; fix writes the new number, nothing else."""
    t = ceiling_state.tree(workflow(step("Big", 17), step("Other", 20)))
    before = "# keep me\n" + t.entry("Big", 30) + t.entry("Other", 20)
    t.debt.write_text(before)
    rc = es.ceiling([str(t.wf)], t.debt, write=False)
    out, err = capfd.readouterr()
    assert (rc, err) == (0, "")
    assert (
        f"{t.debt}:2: the block now holds 17 lines — "
        "mise run fix:workflow-shell lowers the entry"
    ) in out
    rc = es.ceiling([str(t.wf)], t.debt, write=True)
    out = capfd.readouterr().out
    assert rc == 0
    assert "1 entry(ies) lowered, 0 removed" in out
    assert t.debt.read_text() == "# keep me\n" + t.entry("Big", 17) + t.entry(
        "Other", 20
    )


def test_entry_whose_block_fits_is_stale_and_fix_removes_it(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """An entry for a block now at the ceiling is red; fix drops it."""
    t = ceiling_state.tree(workflow(step("Big", 15)))
    t.debt.write_text(t.entry("Big", 16))
    rc = es.ceiling([str(t.wf)], t.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"{t.debt}:1: step 'Big' in {t.wf} now fits the ceiling (15 lines) "
        "— remove the entry (mise run fix:workflow-shell)"
    ) in err
    es.ceiling([str(t.wf)], t.debt, write=True)
    out = capfd.readouterr().out
    assert "0 entry(ies) lowered, 1 removed" in out
    assert t.debt.read_text() == "\n"
    assert es.ceiling([str(t.wf)], t.debt, write=False) == 0


def test_entry_naming_nothing_is_stale_and_fix_removes_it(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """An entry for a step that does not exist is red; fix drops it."""
    t = ceiling_state.tree(workflow(step("Big", 16)))
    t.debt.write_text(t.entry("Big", 16) + t.entry("Gone", 40))
    rc = es.ceiling([str(t.wf)], t.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"{t.debt}:2: step 'Gone' in {t.wf} names no run: block "
        "— remove the entry (mise run fix:workflow-shell)"
    ) in err
    es.ceiling([str(t.wf)], t.debt, write=True)
    assert t.debt.read_text() == t.entry("Big", 16)


def test_unnamed_oversized_step_is_red(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """An oversized block in a step with no name cannot be keyed."""
    t = ceiling_state.tree(workflow(step(None, 16)))
    rc = es.ceiling([str(t.wf)], t.debt, write=False)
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
    rc = es.ceiling([str(t.wf)], t.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        "step 'Twin' holds a run: block of 16 lines, over the 15-line "
        "ceiling, and 2 run: blocks here share that name "
        "— the debt file keys on the step name"
    ) in err


def test_fix_never_adds_an_entry(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """An unlisted block stays red after fix, the file untouched."""
    t = ceiling_state.tree(workflow(step("Big", 16)))
    t.debt.write_text("# only a header\n")
    rc = es.ceiling([str(t.wf)], t.debt, write=True)
    out = capfd.readouterr().out
    assert rc == 0
    assert "0 entry(ies) lowered, 0 removed; it never adds one" in out
    assert t.debt.read_text() == "# only a header\n"
    assert es.ceiling([str(t.wf)], t.debt, write=False) == 1


def test_no_debt_file_is_an_empty_debt(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """A repository without the file is held to the bare ceiling."""
    t = ceiling_state.tree(workflow(step("Big", 16)))
    rc = es.ceiling([str(t.wf)], t.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert "does not list it" in err
    assert not t.debt.exists()
    assert es.ceiling([str(t.wf)], t.debt, write=True) == 0
    assert not t.debt.exists()


def folded(name: str, lines: int, header: str = ">-") -> str:
    """Build a step whose `run:` is a folded block of `lines` lines.

    Returns:
        The step's text at zero indent.

    """
    body = "".join(f"    word{i}\n" for i in range(lines))
    return f"- name: {name}\n  run: {header}\n{body}"


WHAT_SHELLCHECK_READS_AND_HOW_ROWS = [
    ("|", [False]),
    ("|-", [False]),
    ("|+", [False]),
    ("|2", [False]),
    ("|2-", [False]),
    (">", [True]),
    (">-", [True]),
    (">+", [True]),
    (">2", [True]),
    ("| # zizmor: ignore[github-env]", [False]),
    (">- # a note", [True]),
]


class Headers:
    """Every block-scalar header is counted; shellcheck reads `|` and `|-`."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def tree(self, text: str) -> Tree:
        """Build a scratch tree that lives as long as the test.

        Returns:
            The tree.

        """
        tmp = tempfile.mkdtemp(dir=self.tmp)
        return Tree(Path(tmp), text, None)


@fixture
def headers(tmp_path: Path) -> Headers:
    """Give each row its own Headers.

    Returns:
        The row's Headers.

    """
    return Headers(tmp_path)


def test_folded_over_the_ceiling_and_unlisted_is_red(
    headers: Headers, capfd: pytest.CaptureFixture[str]
) -> None:
    """A `>-` block is no opt-out: sixteen lines is red by step."""
    t = headers.tree(workflow(folded("Fold", 16)))
    rc = es.ceiling([str(t.wf)], t.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"{t.wf}:8: step 'Fold' holds a run: block of 16 lines, over the "
        f"15-line ceiling, and {t.debt} does not list it"
    ) in err


def test_folded_within_the_ceiling_passes(
    headers: Headers, capfd: pytest.CaptureFixture[str]
) -> None:
    """A folded block at fifteen lines passes like a literal one."""
    t = headers.tree(workflow(folded("Fold", 15)))
    rc = es.ceiling([str(t.wf)], t.debt, write=False)
    out, err = capfd.readouterr()
    assert (rc, err) == (0, "")
    assert "every run: block fits 15 lines or its debt entry" in out


@pytest.mark.usefixtures("headers")
def test_every_header_is_counted() -> None:
    """Each indicator form, and a trailing comment, reaches the ceiling."""
    for header in ["|", "|-", "|+", "|2", "|2-", "|-2", ">", ">-", ">+", ">2"]:
        style = es.LITERAL if header.startswith("|") else es.FOLDED
        for comment in ["", " # zizmor: ignore[github-env]"]:
            [run] = read_runs(workflow(folded("H", 16, header + comment)))
            assert (run.style, es.weight(run.source)) == (style, 16)


@pytest.mark.usefixtures("headers")
@pytest.mark.parametrize(("header", "folds"), WHAT_SHELLCHECK_READS_AND_HOW_ROWS)
def test_what_shellcheck_reads_and_how(
    tmp_path: Path, header: str, folds: list[object]
) -> None:
    """Every literal header is read as written, every folded one folded.

    A comment after the indicator changes nothing about either.
    """
    p = tmp_path / "w.yml"
    p.write_text(workflow(folded("H", 3, header)))
    read = [r.style == es.FOLDED for r in es.linted(p)]
    assert read == folds
    assert es.weight(next(es.runs(p)).source) == FOLDED_LINES


@pytest.mark.usefixtures("headers")
def test_mint_doi_folded_block_is_seen() -> None:
    """The canon's one `>-` block is read and counted (3 lines)."""
    path = _HERE.parent / ".github" / "workflows" / "mint-doi.yml"
    found = [r for r in es.runs(path) if r.style == es.FOLDED]
    weighed = [(r.name, es.weight(r.source)) for r in found]
    want: list[tuple[str | None, int]] = [
        ("Deposit, then publish — the DOI names the released bytes", 3)
    ]
    assert weighed == want


def action(header: str, body: str) -> str:
    """Build a composite action with one bash step under `header`.

    Returns:
        The action's text; the step's body starts on line 8.

    """
    lines = "".join(f"        {x}\n" if x else "\n" for x in body.split("\n"))
    return (
        "name: a\nruns:\n  using: composite\n  steps:\n"
        f"    - name: Act\n      shell: bash\n      run: {header}\n{lines}"
    )


A_FOLDED_BLOCK_IS_WEIGHED_BY_ITS_LINES_ROWS = [
    ("a\nb", 2),
    ("a\n\nb", 2),
    ("a\n  b\nc", 3),
    ("# c\na\nb", 2),
]


class Folded:
    """#1396: shellcheck reads a folded block as bash receives it."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def check(self, text: str, *, fmt: bool = True) -> tuple[Path, list[str]]:
        """Run shfmt and shellcheck over one action text.

        Returns:
            The file's path and the findings.

        """
        tmp = tempfile.mkdtemp(dir=self.tmp)
        path = Path(tmp) / "action.yml"
        path.write_text(text)
        return path, es.check(path, fmt=fmt, lint=True, source_path=self.tmp)


@fixture
def folded_state(tmp_path: Path) -> Folded:
    """Give each row its own Folded.

    Returns:
        The row's Folded.

    """
    return Folded(tmp_path)


def test_planted_finding_in_a_folded_composite_block(folded_state: Folded) -> None:
    """A finding inside `run: >-` in an action is reported on the block's line.

    The test that fails before #1396: the reader skipped folded blocks
    and this returned no finding at all.
    """
    path, found = folded_state.check(action(">-", "rm -rf\n${UNQUOTED}"))
    assert len(found) == 1, found
    assert found[0].startswith(f"{path}:8:"), found[0]
    assert "SC2086" in found[0]
    assert f"[{es.FOLDED_NOTE}]" in found[0]


def test_the_note_is_said_once_per_block(folded_state: Folded) -> None:
    """Two findings in one folded block: the note rides on the first."""
    _, found = folded_state.check(action(">", "echo ${A}\n\necho ${B}"))
    assert len(found) == FINDINGS, found
    noted = [es.FOLDED_NOTE in f for f in found]
    first_only: list[bool] = [True, False]
    assert noted == first_only
    assert all(":8:" in f for f in found), found


def test_folding_is_what_shellcheck_judges(folded_state: Folded) -> None:
    """A quoted string split across lines is one word once folded."""
    _, found = folded_state.check(action(">-", 'printf "%s\\n" "a\nb"'))
    assert found == NOTHING


def test_a_clean_folded_block_passes_and_shfmt_does_not_read_it(
    folded_state: Folded,
) -> None:
    """Text shfmt would reformat is not a finding in a folded block."""
    _, found = folded_state.check(action(">", "if true;then echo x;fi"))
    assert found == NOTHING
    _, literal = folded_state.check(action("|", "if true;then echo x;fi"))
    assert any("not shfmt-formatted" in f for f in literal), literal


@pytest.mark.parametrize(
    "header", ["|+", "|2", "|2-", "| # zizmor: ignore[github-env]"]
)
def test_literal_headers_get_both_passes(folded_state: Folded, header: str) -> None:
    """`|+`, an indicator and a commented header get shfmt and shellcheck."""
    path, found = folded_state.check(action(header, "if true;then echo ${X};fi"))
    assert f"{path}:8: {UNFORMATTED}" in found
    assert any("SC2086" in f for f in found), found


# A `disable=` directive in a `run:` value is red on its own line
# (#2365): above a command, and trailing a keyword.
A_DISABLE_DIRECTIVE_IN_A_RUN_IS_REFUSED_ROWS = [
    ("|", "echo ok\n# shellcheck disable=SC2086\necho ${X}", 9),
    ("|", "if true; then # shellcheck disable=SC2086\n  echo ${X}\nfi", 8),
]


@pytest.mark.parametrize(
    ("header", "body", "line"), A_DISABLE_DIRECTIVE_IN_A_RUN_IS_REFUSED_ROWS
)
def test_a_disable_directive_in_a_run_is_refused(
    folded_state: Folded, header: str, body: str, line: int
) -> None:
    """Planted: the directive is red by file and line, and only it."""
    path, found = folded_state.check(action(header, body), fmt=False)
    assert found == [
        (
            f"{path}:{line}: a disable= directive to shellcheck cannot go stale"
            " loudly: rewrite the site so the check passes (#2365)"
        )
    ]


def test_a_source_directive_in_a_run_is_clean(folded_state: Folded) -> None:
    """`source=` stays legal."""
    _, found = folded_state.check(
        action("|", '# shellcheck source=x.sh\necho "${X}"'), fmt=False
    )
    assert found == NOTHING


def test_commented_header_finding_lands_on_its_line(folded_state: Folded) -> None:
    """A literal block under `run: | # ...` reports on the finding's own line."""
    path, found = folded_state.check(
        action("| # zizmor: ignore[github-env]", "echo ok\nrm -rf ${GONE}"),
    )
    assert len(found) == 1, found
    assert found[0].startswith(f"{path}:9:"), found[0]
    assert "SC2086" in found[0]
    assert es.FOLDED_NOTE not in found[0]


@pytest.mark.usefixtures("folded_state")
def test_rewrite_keeps_a_header_comment() -> None:
    """The header line, comment included, survives the shfmt rewrite."""
    n, out = rewrite_text(action("| # keep", "if true;then echo x;fi"))
    assert n == 1
    assert out == action("| # keep", "if true; then echo x; fi")


@pytest.mark.usefixtures("folded_state")
@pytest.mark.parametrize(("body", "lines"), A_FOLDED_BLOCK_IS_WEIGHED_BY_ITS_LINES_ROWS)
def test_a_folded_block_is_weighed_by_its_lines(
    tmp_path: Path, body: str, lines: int
) -> None:
    """Folding joins lines; the ceiling counts the ones the file holds."""
    p = tmp_path / "action.yml"
    p.write_text(action(">", body) + "    - run: echo b\n")
    found = list(es.runs(p))
    assert es.weight(found[0].source) == lines
    assert found[1].source == "echo b\n"


class Parser:
    """#1846: every `run:` value is read, however the YAML spells it.

    The first four rows fail before #1846: the hand reader matched block
    headers with a line regex, so an anchored header, a single-line
    value, a flow mapping and a quoted key each gave no block at all.
    """

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def check(self, name: str, text: str) -> tuple[Path, list[str]]:
        """Run shfmt and shellcheck over one file's text.

        Returns:
            The file's path and the findings.

        """
        tmp = tempfile.mkdtemp(dir=self.tmp)
        path = Path(tmp) / name
        path.write_text(text)
        return path, es.check(path, fmt=True, lint=True, source_path=self.tmp)


@fixture
def parser(tmp_path: Path) -> Parser:
    """Give each row its own Parser.

    Returns:
        The row's Parser.

    """
    return Parser(tmp_path)


def test_an_anchored_literal_block_is_linted_at_its_line(parser: Parser) -> None:
    """`run: &x |` is a block like any other: SC2086 on its body line."""
    path, found = parser.check("action.yml", action("&x |", "rm -rf ${GONE}"))
    assert len(found) == 1, found
    assert found[0].startswith(f"{path}:8:"), found[0]
    assert "SC2086" in found[0]


def test_a_single_line_value_in_an_action_is_linted_at_its_line(parser: Parser) -> None:
    """A composite action's `run: rm -rf ${GONE}` is a finding on line 7.

    actionlint does not read an action, so nothing else checks it.
    """
    path, found = parser.check(
        "action.yml",
        "name: a\nruns:\n  using: composite\n  steps:\n"
        "    - name: Act\n      shell: bash\n      run: rm -rf ${GONE}\n",
    )
    assert len(found) == 1, found
    assert found[0].startswith(f"{path}:7:"), found[0]
    assert "SC2086" in found[0]


def test_a_flow_mapping_and_a_quoted_key_are_read(parser: Parser) -> None:
    """`- {run: ...}` and `- "run": ...` are each a value, at its line."""
    path, found = parser.check(
        "w.yml",
        workflow('- {name: F, run: "rm -rf ${FLOW}"}\n- "run": rm -rf ${QUOTED}\n'),
    )
    at = [(f.split(":")[1], "SC2086" in f) for f in found]
    want: list[tuple[str, bool]] = [("6", True), ("7", True)]
    assert at == want, found
    assert all(f.startswith(f"{path}:") for f in found), found


def test_an_alias_adds_no_second_finding(parser: Parser) -> None:
    """`run: *x` is its anchor's text, linted once where the anchor is."""
    path, found = parser.check(
        "w.yml",
        workflow("- name: A\n  run: &x |\n    rm -rf ${GONE}\n- name: B\n  run: *x\n"),
    )
    assert len(found) == 1, found
    assert found[0].startswith(f"{path}:8:"), found[0]
    [anchor, alias] = list(es.runs(path))
    assert (anchor.alias, alias.alias) == (False, True)
    assert alias.text == anchor.text


def test_an_alias_is_not_weighed_again(
    parser: Parser, capfd: pytest.CaptureFixture[str]
) -> None:
    """A 16-line anchor, listed, aliased in an unlisted step: one entry."""
    tmp = tempfile.mkdtemp(dir=parser.tmp)
    t = Tree(Path(tmp), workflow(step("Big", 16)), None)
    text = t.wf.read_text().replace("run: |", "run: &x |")
    t.wf.write_text(text + "      - name: Again\n        run: *x\n")
    t.debt.write_text(t.entry("Big", 16))
    rc = es.ceiling([str(t.wf)], t.debt, write=False)
    err = capfd.readouterr().err
    assert (rc, err) == (0, "")


def test_a_single_line_format_finding_carries_shfmt_text(parser: Parser) -> None:
    """Fixed by hand: the file, the line and what shfmt would write."""
    text = workflow("- run: if true;then echo x;fi\n")
    path, found = parser.check("w.yml", text)
    want: list[str] = [
        (
            f"{path}:6: run: value is not shfmt-formatted, and only a literal "
            "block is rewritten — shfmt writes it as: if true; then echo x; fi"
        )
    ]
    assert found == want
    assert es.rewrite(path) == 0
    assert path.read_text() == text


@pytest.mark.usefixtures("parser")
def test_a_file_yq_cannot_parse_is_refused_by_name(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not YAML: exit 1 naming the file, never an empty clean run."""
    path = tmp_path / "w.yml"
    path.write_text("on: [push\n")
    plain = es.main([str(path)])
    _out, said = capfd.readouterr()
    debt = tmp_path / "debt.txt"
    monkeypatch.setenv("MISE_TASK_NAME", "lint:workflow-shell")
    ceiling = es.main(["--ceiling", str(debt), str(path)])
    _out, err = capfd.readouterr()
    assert plain == 1
    assert said.startswith(f"{TASK}: {path}: ")
    assert ceiling == 1
    assert err.startswith(f"lint:workflow-shell: {path}: ")
    rewritten = es.main(["--write", str(path)])
    out, err = capfd.readouterr()
    assert (rewritten, out) == (1, "")
    assert err.startswith(f"lint:workflow-shell: {path}: ")
    assert len(err.splitlines()) == 1


def test_an_unparsed_workflow_does_not_hide_the_rest_from_the_lint(
    parser: Parser, capfd: pytest.CaptureFixture[str]
) -> None:
    """#2500: a file yq refuses stops only its own shfmt and shellcheck."""
    tmp = Path(tempfile.mkdtemp(dir=parser.tmp))
    gone = tmp / "gone.yml"
    gone.write_text("on: [push\n")
    act = tmp / "action.yml"
    act.write_text(action("|", "rm -rf ${GONE}"))
    rc = es.main([str(gone), str(act)])
    refusal, finding, tally = capfd.readouterr().err.splitlines()
    assert rc == 1
    assert refusal.startswith(f"{TASK}: {gone}: ")
    assert finding.startswith(f"{TASK}: {act}:8:")
    assert "SC2086" in finding
    assert tally.startswith(f"{TASK}: 2 finding(s) in `run:` values")


def test_an_unparsed_workflow_does_not_hide_the_rest_from_the_ceiling(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """#2500: the readable files are judged; the unread one's entry is not.

    Fix mode settles nothing while a file is unread: the entry it would
    drop as naming no block is the unread file's.
    """
    t = ceiling_state.tree(workflow(step("Big", 16)))
    gone = t.wf.parent / "gone.yml"
    gone.write_text("on: [push\n")
    debt = f"{gone}\tOld\t20{ISSUE}\n"
    t.debt.write_text(debt)
    rc = es.ceiling([str(gone), str(t.wf)], t.debt, write=False)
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
            f"{TASK}: 2 finding(s) — a run: block holds at most 15 lines, and the "
            "debt file only shrinks"
        ),
    ]
    rc = es.ceiling([str(gone), str(t.wf)], t.debt, write=True)
    out, err = capfd.readouterr()
    [refusal] = err.splitlines()
    assert (rc, out) == (1, "")
    assert refusal.startswith(f"{TASK}: {gone}: ")
    assert t.debt.read_text() == debt


@pytest.mark.usefixtures("parser")
def test_fix_mode_rewrites_a_literal_block_byte_for_byte() -> None:
    """A commented `|2+` header with trailing blanks: only the body moves.

    The parser locates the body: from the line after the header, as
    many lines as the value has before its trailing line breaks, at
    the indent its first non-blank line carries ahead of its text.
    """
    before = (
        "name: a\n"
        "runs:\n"
        "  using: composite\n"
        "  steps:\n"
        "    - name: Act\n"
        "      shell: bash\n"
        "      run: |2+ # keep me\n"
        "          if true;then\n"
        "            echo x;fi\n"
        "\n"
        "\n"
        "    # a comment between steps\n"
        "    - run: echo  next\n"
    )
    after = (
        "name: a\n"
        "runs:\n"
        "  using: composite\n"
        "  steps:\n"
        "    - name: Act\n"
        "      shell: bash\n"
        "      run: |2+ # keep me\n"
        "        if true; then\n"
        "          echo x\n"
        "        fi\n"
        "\n"
        "\n"
        "    # a comment between steps\n"
        "    - run: echo  next\n"
    )
    n, out = rewrite_text(before)
    assert (n, out.encode()) == (1, after.encode())
    assert rewrite_text(after) == (0, after)


class OrgConfig:
    """The org's shellcheck settings are the ones applied (#696, #733)."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path


@fixture
def org_config(tmp_path: Path) -> OrgConfig:
    """Give each row its own OrgConfig.

    Returns:
        The row's OrgConfig.

    """
    return OrgConfig(tmp_path)


def test_a_home_shellcheckrc_cannot_lower_the_org_checks(
    org_config: OrgConfig, env: support.Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A machine's own rc file does not switch a belt check off.

    Without `--rcfile`, shellcheck reads `~/.shellcheckrc`, so a
    `disable=` there silently dropped a check the belt enables; the
    delivered `mise/shellcheckrc` is passed instead and nothing else
    is read.
    """
    tmp = tempfile.mkdtemp(dir=org_config.tmp)
    home = Path(tmp) / "home"
    home.mkdir()
    (home / ".shellcheckrc").write_text("disable=SC2250\n")
    path = Path(tmp) / "wf.yml"
    path.write_text(workflow('- name: s\n  run: |\n    x=1\n    echo "$x"'))
    # The environment is built before the old one is cleared: it
    # reads the variables it keeps from this one.
    planted = env(home)
    for name in list(os.environ):
        monkeypatch.delenv(name)
    for name, value in planted.items():
        monkeypatch.setenv(name, value)
    found = es.check(path, fmt=False, lint=True, source_path=Path(tmp))
    assert any("[SC2250]" in f for f in found), found


def rewrite_text(text: str) -> tuple[int, str]:
    """Rewrite one action text in place.

    Returns:
        The number of blocks rewritten, and the file afterwards.

    """
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "action.yml"
        path.write_text(text)
        n = es.rewrite(path)
        return n, path.read_text()


# `--write` splices through the one reader and leaves folded text alone.
def test_literal_block_is_formatted_at_its_indent() -> None:
    """A `|` block comes back shfmt-formatted under the same key."""
    n, out = rewrite_text(action("|", "if true;then echo x;fi"))
    assert n == 1
    assert out == action("|", "if true; then echo x; fi")


def test_folded_block_is_never_rewritten() -> None:
    """A folded block is never handed to shfmt's rewrite."""
    text = action(">", "if true;then echo x;fi")
    assert rewrite_text(text) == (0, text)


def test_indentation_indicator_keeps_its_content_column() -> None:
    """`|2` content sits two past the key, and the rewrite writes it there.

    The leading spaces beyond the indicator are script text, which
    shfmt drops; reading the column from the deepest line instead
    would have written the result back two columns too far right.
    """
    text = action("|2", "  if true;then echo x;fi")
    n, out = rewrite_text(text)
    assert n == 1
    assert out == action("|2", "if true; then echo x; fi")


def test_keep_chomping_keeps_trailing_blank_lines() -> None:
    """`|+` trailing blank lines are value, and survive the rewrite."""
    text = action("|+", "if true;then echo x;fi\n\n")
    n, out = rewrite_text(text)
    assert n == 1
    assert out == action("|+", "if true; then echo x; fi\n\n")


def blank_after(first: str) -> str:
    """Build #1431's five-step workflow: blank lines after two blocks.

    The first block's body is `first`, on line 6, with a blank line and
    a comment after it; the third block's body is on line 14, with a
    blank line before the next step. The other blocks have none.

    Returns:
        The workflow's text.

    """
    return (
        "on: push\n"
        "jobs:\n"
        "  j:\n"
        "    steps:\n"
        "      - run: |\n"
        f"          {first}\n"
        "\n"
        "      # a comment\n"
        "      - name: two\n"
        "        run: |\n"
        "          echo two\n"
        "      - name: three\n"
        "        run: |\n"
        "          echo three\n"
        "\n"
        "      - run: |\n"
        "          echo four\n"
        "      - run: echo five\n"
    )


class TrailingBlank:
    """#1431: blank lines after a block are YAML layout, not shell."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def write(self, text: str) -> Path:
        """Write one workflow text to a scratch file.

        Returns:
            The file's path.

        """
        tmp = tempfile.mkdtemp(dir=self.tmp)
        path = Path(tmp) / "w.yml"
        path.write_text(text)
        return path


@fixture
def trailing_blank(tmp_path: Path) -> TrailingBlank:
    """Give each row its own TrailingBlank.

    Returns:
        The row's TrailingBlank.

    """
    return TrailingBlank(tmp_path)


def test_blank_line_after_a_literal_block_is_not_a_finding(
    trailing_blank: TrailingBlank,
) -> None:
    """A formatted block followed by a blank line is clean.

    The test that fails before #1431: the reader took the blank line
    as body, shfmt reported it, and lines 6 and 14 were red.
    """
    path = trailing_blank.write(blank_after("echo one"))
    found = es.check(path, fmt=True, lint=True, source_path=trailing_blank.tmp)
    assert found == NOTHING


def test_rewrite_keeps_blank_lines_after_a_block(trailing_blank: TrailingBlank) -> None:
    """`--write` on clean blocks rewrites none and changes no byte.

    The test that fails before #1431: the fixer reformatted two
    blocks by deleting the blank line after each.
    """
    text = blank_after("echo one")
    path = trailing_blank.write(text)
    assert es.rewrite(path) == 0
    assert path.read_text() == text


def test_unformatted_shell_before_a_blank_line_stays_red(
    trailing_blank: TrailingBlank,
) -> None:
    """The shell itself still reds, and the fix keeps the blank line."""
    path = trailing_blank.write(blank_after("if true;then echo x;fi"))
    found = es.check(path, fmt=True, lint=True, source_path=trailing_blank.tmp)
    want: list[str] = [f"{path}:6: {UNFORMATTED}"]
    assert found == want
    assert es.rewrite(path) == 1
    assert path.read_text() == blank_after("if true; then echo x; fi")


FIELDS = "an entry is <file>, <step name>, <lines>, `# <issue>`, tab-separated"
NOT_A_COUNT = "is not a line count over the 15-line ceiling"
NOTE = "the note is a `#` comment naming the issue that will remove the block"
MALFORMED_LINES_ROWS = [
    ("w.yml\tBig\t16\n", f"{FIELDS} — this line has 3 field(s)"),
    ("w.yml\t\t16\t# #1\n", f"{FIELDS} — this line has 4 field(s)"),
    ("w.yml\tBig\t15\t# #1\n", f"'15' {NOT_A_COUNT}"),
    ("w.yml\tBig\tmany\t# #1\n", f"'many' {NOT_A_COUNT}"),
    # A non-ASCII digit: isdigit took it and int() raised (#1555).
    ("w.yml\tBig\t\u00b2\t# #1\n", f"'\u00b2' {NOT_A_COUNT}"),
    ("w.yml\tBig\t16\tsoon #1\n", NOTE),
    ("w.yml\tBig\t16\t# later\n", NOTE),
    (
        "w.yml\tBig\t16\t# canon helper: #1352\n",
        (
            "a note naming #1352 says `unassigned`: name the issue that removes "
            "the block, or mark it unassigned"
        ),
    ),
]


# Lines of the debt file that are not entries are red, by line.
@pytest.mark.parametrize(("line", "message"), MALFORMED_LINES_ROWS)
def test_malformed_lines(tmp_path: Path, line: str, message: str) -> None:
    """Field count, count and note are each refused with their reason."""
    debt = tmp_path / "debt.txt"
    debt.write_text("# header\n\n" + line)
    entries, errors = es.read_debt(debt)
    assert entries == NOTHING
    assert errors == [f"{debt}:3: {message}"]


def test_umbrella_with_unassigned_is_an_entry(tmp_path: Path) -> None:
    """#1352 with `unassigned` reads; a longer number is another issue."""
    debt = tmp_path / "debt.txt"
    debt.write_text(
        "w.yml\tA\t16\t# stele: #1352 unassigned\n"
        "w.yml\tB\t16\t# canon helper: #13520\n",
    )
    entries, errors = es.read_debt(debt)
    assert errors == NOTHING
    steps = [e.step for e in entries]
    both: list[str] = ["A", "B"]
    assert steps == both


def test_listed_twice(tmp_path: Path) -> None:
    """The second copy of an entry is named."""
    debt = tmp_path / "debt.txt"
    debt.write_text("w.yml\tBig\t16\t# #1\n" * 2)
    entries, errors = es.read_debt(debt)
    assert len(entries) == 1
    want: list[str] = [f"{debt}:2: step 'Big' in w.yml is listed twice"]
    assert errors == want


def test_malformed_line_reds_the_lint(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A bad line reaches the verdict, not just the parser."""
    t = Tree(tmp_path, workflow(step("Small", 2)), "w.yml\tBig\n")
    rc = es.ceiling([str(t.wf)], t.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert "this line has 2 field(s)" in err


def read_runs(text: str) -> list[es.Run]:
    """Read a workflow text through the shared reader.

    Returns:
        Its Run records.

    """
    with TemporaryDirectory() as tmp:
        p = Path(tmp) / "w.yml"
        p.write_text(text)
        return list(es.runs(p))


# The weight and the step name, as the one reader sees them.
def test_blank_and_comment_lines_do_not_count_heredocs_do() -> None:
    """Comments and blanks are free; a heredoc body is lines like any."""
    text = workflow(
        "- name: S\n  run: |\n    # why\n\n    cat > f <<'EOF'\n"
        "    a: 1\n    b: 2\n    EOF\n      # indented comment\n    echo done\n",
    )
    [run] = read_runs(text)
    assert es.weight(run.source) == COUNTED_LINES


def test_step_names() -> None:
    """Each place a step can carry its name, and places that are not one."""
    rows = [
        ("- name: Plain\n  run: |\n    x\n", "Plain"),
        ("- name: 'Single quoted'\n  run: |\n    x\n", "Single quoted"),
        ('- name: "Double: quoted"\n  run: |\n    x\n', "Double: quoted"),
        ("- name: Commented # note\n  run: |\n    x\n", "Commented"),
        ("- run: |\n    x\n  name: After\n", "After"),
        ("- id: a\n  name: Middle\n  run: |-\n    x\n", "Middle"),
        ("- run: |\n    name: inside\n", None),
        ("- uses: a/b@c\n  with:\n    name: input\n  run: |\n    x\n", None),
        ("- name: First\n  run: |\n    x\n- run: |\n    y\n", "First"),
    ]
    for text, name in rows:
        assert read_runs(workflow(text))[0].name == name
    second = read_runs(workflow(rows[-1][0]))[1]
    assert second.name is None


def test_composite_action_steps() -> None:
    """A composite action's steps are read at their own indent."""
    text = (
        "runs:\n  using: composite\n  steps:\n"
        "    - name: Act\n      shell: bash\n      run: |\n        x\n"
    )
    [run] = read_runs(text)
    assert (run.name, run.line, es.place(run, 0)) == ("Act", 6, 7)


def test_the_shell_key_anywhere_in_the_step() -> None:
    """First on the `- ` line, or after the block: still the step's (#1555).

    Both were read as bash, so a python block went to shfmt and
    shellcheck.
    """
    rows = [
        ("- shell: python\n  run: |\n    print(1)\n", "python"),
        ("- run: |\n    print(1)\n  shell: python\n", "python"),
        ("- name: S\n  run: |\n    x\n  shell: sh\n", "sh"),
        ("- run: |\n    shell: python\n", "bash"),
        ("- shell: python\n  run: |\n    x\n- run: |\n    y\n", "python"),
    ]
    for text, shell in rows:
        assert read_runs(workflow(text))[0].shell == shell
    second = read_runs(workflow(rows[-1][0]))[1]
    assert second.shell == "bash"


def test_every_interpreter_is_held_but_shellcheck_reads_bash(tmp_path: Path) -> None:
    """The ceiling counts a python block; shellcheck's view skips it."""
    text = workflow("- name: Py\n  shell: python\n  run: |\n    print(1)\n")
    [run] = read_runs(text)
    assert run.shell == "python"
    p = tmp_path / "w.yml"
    p.write_text(text)
    read = list(es.linted(p))
    assert read == NOTHING


def run_task(
    root: Path, name: str, *, env: support.Env, task_run: support.TaskRunner
) -> subprocess.CompletedProcess[str]:
    """Run one task body under the interpreter mise uses.

    Returns:
        The finished process.

    """
    environ = {**env(**GIT_ISOLATED), "ORG_BELT_DIR": str(_HERE)}
    as_mise = task_run(name)
    return subprocess.run(
        as_mise.argv,
        cwd=root,
        env=environ | as_mise.env,
        capture_output=True,
        text=True,
    )


class Task:
    """The task bodies, run as mise runs them, in a scratch repository."""

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.make_env = env
        self.tmp = tmp_path

    def repo(self) -> Path:
        """Initialise an empty git repository.

        Returns:
            Its root.

        """
        tmp = tempfile.mkdtemp(dir=self.tmp)
        root = Path(tmp)
        subprocess.run(
            ["git", "init", "-q", str(root)],
            check=True,
            env=self.make_env(**GIT_ISOLATED),
        )
        return root


@fixture
def task_state(tmp_path: Path, env: support.Env) -> Task:
    """Give each row its own Task.

    Returns:
        The row's Task.

    """
    return Task(tmp_path, env=env)


@pytest.mark.belt_child
@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("lint:workflow-shell", "no workflows, actions or templates, skipped"),
        (
            "fix:workflow-shell",
            "no workflows, actions or templates, nothing to fix",
        ),
        ("fix:shell-embedded", "no workflows or actions, skipped"),
    ],
)
def test_no_workflows_skips_clean(
    task_state: Task,
    name: str,
    message: str,
    env: support.Env,
    task_run: support.TaskRunner,
) -> None:
    """A tree tracking no workflow skips each task by name."""
    root = task_state.repo()
    r = run_task(root, name, env=env, task_run=task_run)
    assert r.returncode == 0, r.stderr
    assert f"{name}: {message}" in r.stdout


@pytest.mark.belt_child
def test_tracked_workflow_is_held(
    task_state: Task, env: support.Env, task_run: support.TaskRunner
) -> None:
    """The task reaches the helper: an oversized tracked block is red."""
    root = task_state.repo()
    wf = root / ".github" / "workflows" / "w.yml"
    wf.parent.mkdir(parents=True)
    wf.write_text(workflow(step("Big", 16)))
    subprocess.run(
        ["git", "-C", str(root), "add", "."], check=True, env=env(**GIT_ISOLATED)
    )
    r = run_task(root, "lint:workflow-shell", env=env, task_run=task_run)
    assert r.returncode == 1
    assert (
        ".github/workflows/w.yml:8: step 'Big' holds a run: block of 16 lines, "
        "over the 15-line ceiling, and security/workflow-shell-debt.txt does "
        "not list it"
    ) in r.stderr


@pytest.mark.belt_child
def test_fix_formats_a_tracked_literal_block_and_nothing_else(
    task_state: Task, env: support.Env, task_run: support.TaskRunner
) -> None:
    """fix:shell-embedded rewrites the block; every other byte is kept."""
    root = task_state.repo()
    wf = root / ".github" / "workflows" / "w.yml"
    wf.parent.mkdir(parents=True)
    wf.write_text(
        workflow(
            "- run: |\n    if true;then echo x;fi\n",
            "- run: echo  next\n",
        )
    )
    subprocess.run(
        ["git", "-C", str(root), "add", "."], check=True, env=env(**GIT_ISOLATED)
    )
    r = run_task(root, "fix:shell-embedded", env=env, task_run=task_run)
    assert r.returncode == 0, r.stderr
    assert wf.read_text() == workflow(
        "- run: |\n    if true; then echo x; fi\n",
        "- run: echo  next\n",
    )


@pytest.mark.belt_child
def test_untracked_workflow_is_not_read(
    task_state: Task, env: support.Env, task_run: support.TaskRunner
) -> None:
    """Tracked files only: an untracked workflow leaves the tree skipped."""
    root = task_state.repo()
    wf = root / ".github" / "workflows" / "w.yml"
    wf.parent.mkdir(parents=True)
    wf.write_text(workflow(step("Big", 16)))
    r = run_task(root, "lint:workflow-shell", env=env, task_run=task_run)
    assert r.returncode == 0, r.stderr
    assert "skipped" in r.stdout


def config(root: Path, **tasks: int) -> str:
    """Plant file tasks of the given weights, and the config naming them.

    Each task's file opens as every task file does (#2189), then holds a
    comment, a blank line and that many counted lines.

    Returns:
        The TOML text, each stanza naming its file under mise-tasks/.

    """
    out = ""
    for name, lines in tasks.items():
        task = name.replace("_", ":")
        rel = f"mise-tasks/{task.replace(':', '/')}"
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        body = "# why\n\n" + "".join(f"echo {i}\n" for i in range(lines))
        path.write_text(OPENING + body)
        out += f'[tasks."{task}"]\nfile = "{rel}"\n'
    return out


# How every task file opens (#2189); the ceiling counts neither line.
OPENING = "#!/usr/bin/env bash\nset -euo pipefail\n"


class Tasks:
    """The Done-when rows of #1544: task bodies under the same ceiling."""

    def __init__(self, tmp_path: Path) -> None:
        """Give each row a scratch directory for the config and the debt."""
        self.root = tmp_path
        self.cfg = self.root / "mise.toml"
        self.debt = self.root / "debt.txt"

    def enter(self, monkeypatch: pytest.MonkeyPatch, text: str, *, write: bool) -> None:
        """Write the config, and run as the task that weighs it in this mode."""
        self.cfg.write_text(text)
        monkeypatch.setenv(
            "MISE_TASK_NAME", "fix:task-shell" if write else "lint:task-shell"
        )
        monkeypatch.setenv("ORG_FINDINGS", "")

    def entry(self, name: str, lines: int, note: str = "# #1544 unassigned") -> str:
        """Return one debt line naming this row's config.

        Returns:
            The tab-separated entry, newline-terminated.

        """
        return f"{self.cfg}\t{name}\t{lines}\t{note}\n"


@fixture
def tasks_state(tmp_path: Path) -> Tasks:
    """Give each row its own Tasks.

    Returns:
        The row's Tasks.

    """
    return Tasks(tmp_path)


def test_tasks_at_the_ceiling_passes(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Fifteen counted lines, comments and blanks free, needs no entry."""
    tasks_state.enter(monkeypatch, config(tasks_state.root, lint_a=15), write=False)
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    out, err = capfd.readouterr()
    assert (rc, err) == (0, "")
    assert "every task body fits 15 lines or its debt entry (0 over" in out


def test_a_config_that_is_not_toml_is_refused_by_name(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An undecodable config is a refusal naming it, in each mode (#1681)."""
    with pytest.raises(decoded.UndecodableError) as refused:
        decoded.load_toml(b"lint")
    why = str(refused.value)
    for write, label in ((False, "lint:task-shell"), (True, "fix:task-shell")):
        tasks_state.enter(monkeypatch, "lint", write=write)
        rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=write)
        out, err = capfd.readouterr()
        assert (rc, out) == (1, "")
        assert err.splitlines()[0] == f"{label}: {tasks_state.cfg}: not TOML: {why}"
        assert len(err.splitlines()) == (1 if write else 2)


def test_tasks_that_is_not_a_table_is_refused_by_name(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`tasks = 1` has no bodies to weigh; it is named, not a crash."""
    tasks_state.enter(monkeypatch, "tasks = 1\n", write=False)
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    out, err = capfd.readouterr()
    assert (rc, out) == (1, "")
    assert err.splitlines()[0] == (
        f"lint:task-shell: {tasks_state.cfg}: tasks is not a table"
    )


def test_an_undecodable_config_does_not_hide_the_rest(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """#2500: the decoded config is judged; the unread one's entries are not.

    With a config unread, a task file is not known to be undeclared, so
    an entry keyed by one is not judged either; and fix mode writes
    nothing.
    """
    with pytest.raises(decoded.UndecodableError) as refused:
        decoded.load_toml(b"lint")
    why = str(refused.value)
    other = tasks_state.root / "other"
    other.mkdir()
    second = other / "mise.toml"
    second.write_text(config(other, lint_a=16))
    task = tasks_state.root / "mise-tasks" / "fix" / "b"
    debt = (
        tasks_state.entry("lint:old", 20) + f"{task}\tfix:b\t20\t# #1544 unassigned\n"
    )
    tasks_state.debt.write_text(debt)
    files = [str(tasks_state.cfg), str(second)]
    tasks_state.enter(monkeypatch, "lint", write=False)
    rc = es.task_ceiling(files, tasks_state.debt, write=False)
    out, err = capfd.readouterr()
    assert (rc, out) == (1, "")
    assert err.splitlines() == [
        f"lint:task-shell: {tasks_state.cfg}: not TOML: {why}",
        (
            f"lint:task-shell: {second}: task 'lint:a' holds a body of 16 lines, "
            f"over the 15-line ceiling, and {tasks_state.debt} does not list it — "
            "move the logic out (CONTRIBUTING.md)"
        ),
        (
            "lint:task-shell: 2 finding(s) — task shell lives in a file of at most "
            "15 lines, the debt file only shrinks, and no task runs `mise run` "
            "unanswered"
        ),
    ]
    tasks_state.enter(monkeypatch, "lint", write=True)
    rc = es.task_ceiling(files, tasks_state.debt, write=True)
    out, err = capfd.readouterr()
    assert (rc, out) == (1, "")
    assert err == f"fix:task-shell: {tasks_state.cfg}: not TOML: {why}\n"
    assert tasks_state.debt.read_text() == debt


def test_no_debt_file_and_no_long_body_passes(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A repository with nothing over the ceiling carries no file."""
    tasks_state.enter(
        monkeypatch, config(tasks_state.root, lint_a=3, fix_a=4), write=False
    )
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    out = capfd.readouterr().out
    assert rc == 0
    assert "task-shell: every task body fits" in out
    assert not tasks_state.debt.exists()


def test_over_the_ceiling_and_unlisted_is_red_by_name(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Sixteen lines with no entry is red, naming the task."""
    tasks_state.enter(monkeypatch, config(tasks_state.root, lint_a=16), write=False)
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert err.splitlines() == [
        (
            f"lint:task-shell: {tasks_state.cfg}: task 'lint:a' holds a body of 16 "
            f"lines, over the 15-line ceiling, and {tasks_state.debt} does not list "
            "it — move the logic out (CONTRIBUTING.md)"
        ),
        (
            "lint:task-shell: 1 finding(s) — task shell lives in a file of at most "
            "15 lines, the debt file only shrinks, and no task runs `mise run` "
            "unanswered"
        ),
    ]


# Shell in a `run` (#2189): a string, or a list holding one, is red by
# file and task; a list of task references is mise's sequence and
# passes. On main the lint weighed a `run` string as a body, so the
# first row's message is one main's lint never printed.
def test_a_run_string_is_red_naming_the_file_and_task(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`run = "echo x"` is shell outside a file."""
    tasks_state.enter(monkeypatch, '[tasks."lint:x"]\nrun = "echo x"\n', write=False)
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"lint:task-shell: {tasks_state.cfg}: task 'lint:x' carries shell in `run`"
        " — move it to an executable file and name it with `file =` (a `run`"
        " may only list task references, #2189)\n"
    ) in err


def test_a_run_list_holding_a_string_is_red(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A string beside a task reference is shell in a `run`."""
    text = '[tasks."cov:a"]\nrun = [{ task = "test" }, "echo x"]\n'
    tasks_state.enter(monkeypatch, text, write=False)
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert f"{tasks_state.cfg}: task 'cov:a' carries shell in `run`" in err


def test_a_run_list_of_task_references_is_green(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """coverage:adopt's shape: references alone are mise's sequence."""
    text = '[tasks."cov:a"]\nrun = [{ task = "cov:start" }, { task = "test" }]\n'
    tasks_state.enter(monkeypatch, text, write=False)
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    out, err = capfd.readouterr()
    assert (rc, err) == (0, "")
    assert "every task body fits 15 lines" in out


def test_a_file_that_names_nothing_is_red(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A stanza's `file` that is not there has no shell to hold."""
    text = '[tasks."lint:x"]\nfile = "mise-tasks/lint/x"\n'
    tasks_state.enter(monkeypatch, text, write=False)
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    gone = tasks_state.root / "mise-tasks" / "lint" / "x"
    assert f"{tasks_state.cfg}: task 'lint:x': {gone} is not a file" in err


def test_a_file_names_its_env_like_mise(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`{{ env.NAME }}` resolves from the environment; unset is red."""
    text = config(tasks_state.root, lint_a=16).replace(
        '"mise-tasks/', '"{{ env.ORG_PROBE_DIR }}/mise-tasks/'
    )
    tasks_state.enter(monkeypatch, text, write=False)
    monkeypatch.setenv("ORG_PROBE_DIR", str(tasks_state.root))
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    assert rc == 1
    assert "task 'lint:a' holds a body of 16 lines" in capfd.readouterr().err
    monkeypatch.delenv("ORG_PROBE_DIR")
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    assert rc == 1
    assert (
        f"lint:task-shell: {tasks_state.cfg}: task 'lint:a': `file = "
        '"{{ env.ORG_PROBE_DIR }}/mise-tasks/lint/a"` names a variable this '
        "environment does not set\n"
    ) in capfd.readouterr().err


def test_a_belt_config_weighs_its_own_tracked_files(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The tree under review, never the belt the environment carries.

    A config whose `[env]` defines ORG_BELT_DIR is a belt, so its
    `{{ env.ORG_BELT_DIR }}` is its own directory. In CI the variable
    names the delivered `.org-canon` copy: read through it, the stanza
    weighed that copy and the tracked file was weighed again, keyed by
    its path, as a task no stanza names.
    """
    belt = tasks_state.root / "mise"
    tracked = belt / "tasks" / "lint" / "a"
    tracked.parent.mkdir(parents=True)
    tracked.write_text(OPENING + "".join(f"echo {i}\n" for i in range(16)))
    delivered = tasks_state.root / "delivered" / "tasks" / "lint" / "a"
    delivered.parent.mkdir(parents=True)
    delivered.write_text(OPENING + "echo 0\n")
    cfg = belt / "config.toml"
    cfg.write_text(
        '[env]\nORG_BELT_DIR = "anything"\n'
        '[tasks."lint:a"]\nfile = "{{ env.ORG_BELT_DIR }}/tasks/lint/a"\n',
    )
    tasks_state.enter(monkeypatch, "", write=False)
    monkeypatch.setenv("ORG_BELT_DIR", str(delivered.parent.parent.parent))
    rc = es.task_ceiling([str(cfg), str(tracked)], tasks_state.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert f"{cfg}: task 'lint:a' holds a body of 16 lines" in err
    assert f"{tracked}: task" not in err
    assert "lint:task-shell: 1 finding(s)" in err


def test_an_undeclared_task_file_is_a_task_of_its_own(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A file in mise-tasks/ no stanza names is weighed, keyed by its path."""
    config(tasks_state.root, lint_a=16)
    path = tasks_state.root / "mise-tasks" / "lint" / "a"
    tasks_state.enter(monkeypatch, "", write=False)
    rc = es.task_ceiling(
        [str(tasks_state.cfg), str(path)], tasks_state.debt, write=False
    )
    err = capfd.readouterr().err
    assert rc == 1
    assert f"{path}: task 'lint:a' holds a body of 16 lines" in err


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("mise-tasks/lint/a", "lint:a"),
        ("sub/.mise-tasks/test", "test"),
        ("mise/tasks/ci/_default", "ci"),
        (".config/mise/tasks/fix/x", "fix:x"),
        ("src/lint/a", None),
        ("not-mise-tasks/a", None),
        # `_default` alone names no group.
        ("mise-tasks/_default", None),
        # The task directory is the first one in the path.
        ("mise-tasks/a/mise-tasks/b", "a:mise-tasks:b"),
        # A component only ending in a task directory's name is passed
        # over, and the search goes on along the path (#2465).
        ("x-mise-tasks/a/mise-tasks/b", "b"),
        ("x-mise-tasks/b", None),
    ],
)
def test_a_task_file_is_named_by_its_path(path: str, name: str | None) -> None:
    """`:` for `/` below a task directory; `_default` names the group."""
    assert es.task_name(path) == name


# The leading `set -euo pipefail` is the old pin's flags, moved into the
# file (#2189): the ceiling does not count it. Anywhere else it is a line.
@pytest.mark.parametrize(
    ("source", "weight"),
    [
        pytest.param(OPENING + "echo 1\necho 2\n", 2, id="leading set"),
        pytest.param("#!/usr/bin/env bash\necho 1\necho 2\n", 2, id="no set"),
        pytest.param(
            "#!/usr/bin/env bash\n# why\n\nset -euo pipefail\necho 1\n",
            1,
            id="set after comments",
        ),
        pytest.param(
            "#!/usr/bin/env bash\necho 1\nset -euo pipefail\n", 2, id="set not leading"
        ),
        pytest.param(OPENING + "set -euo pipefail\n", 1, id="a second set"),
    ],
)
def test_the_leading_set_line_is_not_counted(source: str, weight: int) -> None:
    """One leading `set -euo pipefail` is free; any other counts."""
    assert es.task_weight(source) == weight


def test_listed_passes(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A body at or under its entry is green."""
    tasks_state.debt.write_text(tasks_state.entry("lint:a", 20))
    tasks_state.enter(monkeypatch, config(tasks_state.root, lint_a=20), write=False)
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    out, err = capfd.readouterr()
    assert (rc, err) == (0, "")
    assert "(1 over the ceiling, all listed)" in out


def test_listed_body_that_grew_is_red(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A body past its entry's number is red; the debt only shrinks."""
    tasks_state.debt.write_text(tasks_state.entry("lint:a", 20))
    tasks_state.enter(monkeypatch, config(tasks_state.root, lint_a=21), write=False)
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"{tasks_state.cfg}: task 'lint:a' holds 21 lines, more than its debt "
        f"entry's 20 ({tasks_state.debt}:1) — the debt only shrinks"
    ) in err


def test_stale_entries_are_red(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An entry whose body fits, or is gone, is red by its line."""
    tasks_state.debt.write_text(
        tasks_state.entry("lint:a", 20) + tasks_state.entry("lint:gone", 30)
    )
    tasks_state.enter(monkeypatch, config(tasks_state.root, lint_a=15), write=False)
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"{tasks_state.debt}:1: task 'lint:a' in {tasks_state.cfg} now fits the "
        "ceiling "
        "(15 lines) — remove the entry (mise run fix:task-shell)"
    ) in err
    assert (
        f"{tasks_state.debt}:2: task 'lint:gone' in {tasks_state.cfg} names no "
        "task body "
        "— remove the entry (mise run fix:task-shell)"
    ) in err


def test_shrunk_entry_is_noted_and_lowered(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A body that shrank is green; fix writes its new number."""
    tasks_state.debt.write_text("# head\n" + tasks_state.entry("lint:a", 20))
    tasks_state.enter(monkeypatch, config(tasks_state.root, lint_a=18), write=False)
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    out = capfd.readouterr().out
    assert rc == 0
    assert out == (
        f"{tasks_state.debt}:2: the body now holds 18 lines — mise run "
        "fix:task-shell lowers the entry\ntask-shell: every task body fits 15 "
        "lines or its debt entry (1 over the ceiling, all listed)\n"
    )
    tasks_state.enter(monkeypatch, config(tasks_state.root, lint_a=18), write=True)
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=True)
    out = capfd.readouterr().out
    assert rc == 0
    assert "1 entry(ies) lowered, 0 removed" in out
    assert tasks_state.debt.read_text() == "# head\n" + tasks_state.entry("lint:a", 18)


def test_fix_removes_stale_and_never_adds_to_a_file(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """With a debt file, fix settles it down and leaves new bodies red."""
    tasks_state.debt.write_text(
        tasks_state.entry("lint:a", 20) + tasks_state.entry("lint:gone", 30)
    )
    tasks_state.enter(
        monkeypatch, config(tasks_state.root, lint_a=20, lint_b=17), write=True
    )
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=True)
    out = capfd.readouterr().out
    assert rc == 0
    assert "0 entry(ies) lowered, 1 removed" in out
    assert tasks_state.debt.read_text() == tasks_state.entry("lint:a", 20)
    tasks_state.enter(
        monkeypatch, config(tasks_state.root, lint_a=20, lint_b=17), write=False
    )
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert "task 'lint:b' holds a body of 17 lines" in err


def test_fix_generates_an_absent_file(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """With no debt file, fix writes every body over the ceiling."""
    tasks_state.enter(
        monkeypatch, config(tasks_state.root, lint_a=16, lint_b=3, fix_c=40), write=True
    )
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=True)
    out = capfd.readouterr().out
    assert rc == 0
    assert f"generated {tasks_state.debt} with 2 entry(ies)" in out
    text = tasks_state.debt.read_text()
    assert text.startswith(es.TASK_HEADER)
    assert text.removeprefix(es.TASK_HEADER) == tasks_state.entry(
        "lint:a", 16
    ) + tasks_state.entry("fix:c", 40)
    tasks_state.enter(
        monkeypatch,
        config(tasks_state.root, lint_a=16, lint_b=3, fix_c=40),
        write=False,
    )
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    out, err = capfd.readouterr()
    assert (rc, err) == (0, "")
    assert "(2 over the ceiling, all listed)" in out


def test_fix_with_nothing_over_writes_no_file(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A repository with nothing over the ceiling gets no debt file."""
    tasks_state.enter(monkeypatch, config(tasks_state.root, lint_a=3), write=True)
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=True)
    out = capfd.readouterr().out
    assert rc == 0
    assert out == "fix:task-shell: every task body fits; no debt file needed\n"
    assert not tasks_state.debt.exists()


def test_umbrella_is_1544(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """A task note naming #1544 must say `unassigned`; #1352 is any issue."""
    tasks_state.debt.write_text(
        tasks_state.entry("lint:a", 20, "# canon helper: #1544")
        + tasks_state.entry("lint:b", 20, "# #1352"),
    )
    tasks_state.enter(
        monkeypatch, config(tasks_state.root, lint_a=20, lint_b=20), write=False
    )
    rc = es.task_ceiling([str(tasks_state.cfg)], tasks_state.debt, write=False)
    err = capfd.readouterr().err
    assert rc == 1
    assert (
        f"{tasks_state.debt}:1: a note naming #1544 says `unassigned`: name the issue "
        "that removes the body, or mark it unassigned"
    ) in err
    assert "task 'lint:a' holds a body of 20 lines" in err
    assert "lint:b" not in err


def test_listed_twice_names_the_task(tasks_state: Tasks) -> None:
    """A duplicate entry is named as a task, not a step."""
    tasks_state.debt.write_text(tasks_state.entry("lint:a", 20) * 2)
    _, errors = es.read_debt(tasks_state.debt, es.TASKS)
    want: list[str] = [
        f"{tasks_state.debt}:2: task 'lint:a' in {tasks_state.cfg} is listed twice"
    ]
    assert errors == want


def test_non_tasks_carry_nothing(tasks_state: Tasks) -> None:
    """A non-table task, and one with neither `run` nor `file`, carry nothing."""
    tasks_state.cfg.write_text('[tasks]\nalias = "x"\n[tasks.d]\ndepends = ["alias"]\n')
    bodies, findings, refused = es.task_files([str(tasks_state.cfg)])
    assert (bodies, findings, refused) == ([], [], {})


class TaskShellTask:
    """lint:task-shell and fix:task-shell, run as mise runs them.

    The first row fails before #1544: on main the belt defines neither
    task, so decoding the body raises KeyError.
    """

    def __init__(self, tmp_path: Path, *, env: support.Env) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.make_env = env
        self.tmp = tmp_path

    def repo(self) -> Path:
        """Initialise an empty git repository.

        Returns:
            Its root.

        """
        tmp = tempfile.mkdtemp(dir=self.tmp)
        root = Path(tmp)
        subprocess.run(
            ["git", "init", "-q", str(root)],
            check=True,
            env=self.make_env(**GIT_ISOLATED),
        )
        return root


@fixture
def task_shell_task(tmp_path: Path, env: support.Env) -> TaskShellTask:
    """Give each row its own TaskShellTask.

    Returns:
        The row's TaskShellTask.

    """
    return TaskShellTask(tmp_path, env=env)


def track(root: Path, text: str, *, env: support.Env) -> None:
    """Write and stage a root mise.toml."""
    (root / "mise.toml").write_text(text)
    subprocess.run(
        ["git", "-C", str(root), "add", "."], check=True, env=env(**GIT_ISOLATED)
    )


@pytest.mark.belt_child
def test_tracked_long_body_is_red_then_generated(
    task_shell_task: TaskShellTask, env: support.Env, task_run: support.TaskRunner
) -> None:
    """The lint reaches the helper; fix generates; the lint goes green."""
    root = task_shell_task.repo()
    track(root, config(root, lint_a=16), env=env)
    r = run_task(root, "lint:task-shell", env=env, task_run=task_run)
    assert r.returncode == 1
    assert (
        "mise.toml: task 'lint:a' holds a body of 16 lines, over the 15-line "
        "ceiling, and security/task-shell-debt.txt does not list it"
    ) in r.stderr
    r = run_task(root, "fix:task-shell", env=env, task_run=task_run)
    assert r.returncode == 0, r.stderr
    assert "generated security/task-shell-debt.txt with 1 entry(ies)" in r.stdout
    r = run_task(root, "lint:task-shell", env=env, task_run=task_run)
    assert r.returncode == 0, r.stderr
    assert "(1 over the ceiling, all listed)" in r.stdout


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("lint:task-shell", "no mise config or task file tracked, skipped"),
        ("fix:task-shell", "no mise config or task file tracked, nothing to fix"),
    ],
)
def test_no_mise_config_skips_clean(
    task_shell_task: TaskShellTask,
    name: str,
    message: str,
    env: support.Env,
    task_run: support.TaskRunner,
) -> None:
    """A tree tracking no mise config skips both tasks by name."""
    root = task_shell_task.repo()
    r = run_task(root, name, env=env, task_run=task_run)
    assert r.returncode == 0, r.stderr
    assert f"{name}: {message}" in r.stdout


def test_untracked_config_is_not_read(
    task_shell_task: TaskShellTask, env: support.Env, task_run: support.TaskRunner
) -> None:
    """Tracked files only: an untracked long body leaves the tree skipped."""
    root = task_shell_task.repo()
    (root / "mise.toml").write_text(config(root, lint_a=16))
    r = run_task(root, "lint:task-shell", env=env, task_run=task_run)
    assert r.returncode == 0, r.stderr
    assert "skipped" in r.stdout


# `--ceiling` and `--task-ceiling` on the command line exit by the verdict.
#
# `main(argv)` is called in the test process (#1697); one row starts
# the helper as a process.
def test_exit_status(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    """Red is exit 1 with the finding on stderr; green is exit 0."""
    t = Tree(tmp_path, workflow(step("Big", 16)), None)
    argv = ["--ceiling", str(t.debt), str(t.wf)]
    red = es.main(argv)
    _out, said = capfd.readouterr()
    t.debt.write_text(t.entry("Big", 16))
    green = es.main(argv)
    _out, err = capfd.readouterr()
    assert red == 1
    assert "step 'Big' holds a run: block of 16 lines" in said
    assert green == 0, err


def test_task_ceiling_exit_status(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--task-ceiling` red, then green when listed."""
    cfg, debt = tmp_path / "mise.toml", tmp_path / "debt.txt"
    cfg.write_text(config(tmp_path, lint_a=16))
    argv = ["--task-ceiling", str(debt), str(cfg)]
    red = es.main(argv)
    _out, said = capfd.readouterr()
    debt.write_text(f"{cfg}\tlint:a\t16\t# #1544 unassigned\n")
    green = es.main(argv)
    _out, err = capfd.readouterr()
    assert red == 1
    assert "task 'lint:a' holds a body of 16 lines" in said
    assert green == 0, err


# A task never executes `mise run` (#764), held by lint:task-shell over
# the task files (#2189).
#
# A nested mise races the parallel lint fan-out and cannot resolve its
# own lockfile (#82). What the table adds is both directions of every
# branch: an echoed remedy MAY say "run mise run fix:x" to a human, and
# lint:audit-scheduled greps the workflows for that exact string, so a
# check that cannot tell text from a command would red the belt for
# documenting its own rule.
def nested(body: str) -> list[str]:
    """Run the nested-mise check over one planted task file.

    Returns:
        The findings, which the row then reads or asserts empty.

    """
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        path = root / "mise-tasks" / "lint" / "probe"
        path.parent.mkdir(parents=True)
        path.write_text(OPENING + body)
        cfg = root / "mise.toml"
        cfg.write_text('[tasks."lint:probe"]\nfile = "mise-tasks/lint/probe"\n')
        bodies, _, _ = es.task_files([str(cfg)])
        return [f.removeprefix(f"{path}") for f in es.nested(bodies)]


def test_a_planted_invocation_reds_naming_the_task_and_line() -> None:
    """The finding has to be actionable: which task, which line."""
    found = nested('echo "one"\nmise run fix:probe\n')
    # The file opens with two lines, so the body's second is line 4.
    assert found == [
        (
            ":4: lint:probe: the task executes `mise run` — a nested mise races the "
            "parallel lint fan-out and cannot resolve its own lockfile, which made "
            "`mise run ci` unrunnable locally (#82). Share the step as a script "
            "both tasks invoke, or compose with `depends = [...]`; if dispatching "
            "by name is the job, answer for it with a `# nested-mise: <why>` "
            "comment on or above the line."
        )
    ]


def test_an_unplanted_body_is_green() -> None:
    """The other direction, so the row above is not vacuously true."""
    assert nested('echo "hello"\n') == list[str]()


def test_an_echoed_remedy_stays_green() -> None:
    """A message MAY tell a human to run the task. It may not run it."""
    assert nested('echo "  run mise run fix:probe" >&2\n') == list[str]()


def test_a_grep_pattern_stays_green() -> None:
    """lint:audit-scheduled greps the workflows for this exact string."""
    assert nested('grep -rEq "mise run audit:${t}" .github/workflows/\n') == list[str]()


def test_a_comment_inside_a_body_stays_green() -> None:
    """The belt states the rule in prose beside the code obeying it."""
    assert nested("# never obtained via `mise run fix:probe`\ntrue\n") == list[str]()


def test_an_unquoted_argument_is_not_a_command() -> None:
    """Position decides, not the presence of the words."""
    assert nested("echo mise run fix:probe\n") == list[str]()


def test_a_quoted_span_across_lines_stays_quoted() -> None:
    """The belt's awk programs run to fifty lines inside one `'…'`."""
    body = "awk '\nBEGIN { print \"x\" }\nmise run not-a-command\n' file\n"
    assert nested(body) == list[str]()


def test_an_assignment_prefix_is_still_a_command() -> None:
    """`CITATION_OUT=… mise run fix:citation` was the #764 site itself."""
    assert len(nested('OUT="${tmp}" mise run fix:probe > /dev/null\n')) == 1


def test_an_operator_leaves_command_position() -> None:
    """lint:tracks reached its fix half through `&&` inside a subshell."""
    assert len(nested('(cd "${tmp}" && mise run fix:probe) || true\n')) == 1


def test_a_command_substitution_is_a_command() -> None:
    """fix:input-forwarding read its API out of `$(mise run …)`."""
    assert len(nested("missing=$(mise run lint:probe 2>&1)\n")) == 1


def test_scrub_preserves_offsets() -> None:
    """Findings name lines, so the scrub may not move a character."""
    source = "echo \"a#b\" 'c'  # tail\nmise run x\n"
    assert len(es.scrub(source)) == len(source)
    assert es.scrub(source).count("\n") == source.count("\n")


def test_a_marker_above_the_line_excuses_it() -> None:
    """Where dispatching by name IS the job, the reason is written down."""
    body = '# nested-mise: dispatching by name is the job\nmise run "${t}"\n'
    assert nested(body) == list[str]()


def test_a_marker_may_end_a_block_of_comment_lines() -> None:
    """A reason long enough to be a reason takes more than one line."""
    body = (
        "# nested-mise: the names come from the caller's own config\n"
        "# and this task is collected by nothing, so the fan-out the\n"
        "# race needs never runs it.\n"
        'mise run "${t}"\n'
    )
    assert nested(body) == list[str]()


def test_a_trailing_marker_excuses_its_own_line() -> None:
    """On the line is as close as a marker can sit to what it excuses."""
    assert (
        nested('mise run "${t}"  # nested-mise: dispatch is the job\n') == list[str]()
    )


def test_a_marker_with_no_reason_is_not_a_marker() -> None:
    """An empty exemption is the seam the marker exists to prevent."""
    assert len(nested("# nested-mise:\nmise run fix:probe\n")) == 1


def test_code_between_the_marker_and_the_line_breaks_the_block() -> None:
    """A marker must answer for the invocation, not for its neighbour."""
    body = "# nested-mise: a reason\necho hi\nmise run fix:probe\n"
    assert len(nested(body)) == 1


# A command whose run sits two continuations down: unmarked it is red,
# so the marked row is not green for want of a command.
CONTINUED = (
    'if out=$(X="${tmp}" \\\n'
    '  Y="${belt}" \\\n'
    '  mise run "${task}" 2>&1); then\n'
    "  true\n"
    "fi\n"
)


def test_a_marker_above_a_continued_command_excuses_its_run() -> None:
    """The run sits two continuations down; the marker is above line one."""
    marker = "# nested-mise: running the assembled gate is the job\n"
    assert nested(marker + CONTINUED) == list[str]()
    [found] = nested(CONTINUED)
    assert found.startswith(":5: lint:probe: the task executes `mise run`")


def test_a_run_after_a_continuation_is_named_on_its_own_line() -> None:
    """Counted in the source, so a continuation above moves nothing."""
    found = nested("echo a \\\n  b\nmise run fix:probe\n")
    assert len(found) == 1
    assert found[0].startswith(":5:")


# lint:badges never runs fix:badges through a nested mise (#394): the
# derivation is `belt badges` (belt/badges.py), which both tasks start.
# These rows run the check over the REAL task file, as it is and with
# #394's old line put back.
BADGES = support.task_file("lint:badges")
BADGES_NOW = (
    '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}/belt" badges lint\n'
)
BADGES_OLD = "mise run fix:badges > /dev/null\n"


def badges_findings(source: str) -> list[str]:
    """Run the check over lint:badges' file holding `source`.

    Returns:
        The findings.

    """
    body = es.TaskBody("mise/config.toml", "lint:badges", BADGES, source)
    return es.nested([body])


def test_the_belt_as_it_is_runs_the_derivation_directly() -> None:
    """The real file starts the belt's derivation, and the check is silent."""
    source = BADGES.read_text()
    assert badges_findings(source) == list[str]()
    assert source.count(BADGES_NOW) == 1


def test_the_old_nested_call_is_named() -> None:
    """#394's line, back in the real file, is refused by task name."""
    source = BADGES.read_text().replace(BADGES_NOW, BADGES_OLD)
    found = badges_findings(source)
    assert len(found) == 1, found
    assert ": lint:badges: the task executes `mise run` — a nested mise" in found[0]


# The Done-when rows of #2189, through the task itself in a planted
# repository: a `run` string, and `mise run test` in a task file with
# and without its marker.
@pytest.mark.belt_child
def test_the_task_reds_a_run_string(
    task_shell_task: TaskShellTask, env: support.Env, task_run: support.TaskRunner
) -> None:
    """`run = "echo x"` is red, naming the file and the task."""
    root = task_shell_task.repo()
    track(root, '[tasks."lint:x"]\nrun = "echo x"\n', env=env)
    r = run_task(root, "lint:task-shell", env=env, task_run=task_run)
    assert r.returncode == 1
    assert (
        "lint:task-shell: mise.toml: task 'lint:x' carries shell in `run`" in r.stderr
    )


@pytest.mark.belt_child
@pytest.mark.parametrize(
    ("marker", "red"),
    [
        pytest.param("", True, id="unanswered"),
        pytest.param(
            "# nested-mise: dispatching the suite is the job\n", False, id="marked"
        ),
    ],
)
def test_the_task_holds_a_nested_mise_run(
    task_shell_task: TaskShellTask,
    env: support.Env,
    task_run: support.TaskRunner,
    *,
    marker: str,
    red: bool,
) -> None:
    """`mise run test` in a task file is refused unless a marker answers."""
    root = task_shell_task.repo()
    path = root / "mise-tasks" / "lint" / "probe"
    path.parent.mkdir(parents=True)
    path.write_text(OPENING + marker + "mise run test\n")
    track(root, '[tasks."lint:probe"]\nfile = "mise-tasks/lint/probe"\n', env=env)
    r = run_task(root, "lint:task-shell", env=env, task_run=task_run)
    if red:
        assert r.returncode == 1
        assert (
            "lint:task-shell: mise-tasks/lint/probe:3: lint:probe: the task executes"
            " `mise run`"
        ) in r.stderr
    else:
        assert r.returncode == 0, r.stderr


def test_a_gcc_line_number_int_refuses_is_skipped() -> None:
    """`²` is a digit `int()` refuses: no finding, no crash (#2422)."""
    run = es.Run(1, es.LITERAL, "true", "true", "bash", None, alias=False)
    gcc = "x:²:1: warning: SC2086\nx:3:1: note: SC2034\n"
    assert es.mapped(gcc, Path("w.yml"), run) == ["w.yml:3:note: SC2034"]


# Rows the python leg's survivors asked for (#1872): each pins a branch
# a caller sees that no row above reached in the test process.
def literal(line: int, text: str) -> es.Run:
    """Build a literal block's Run whose header is on `line`.

    Returns:
        The Run, its source the script shfmt reads.

    """
    return es.Run(line, es.LITERAL, text, es.script(text), "bash", None, alias=False)


def test_the_variable_is_not_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Both belt variables name an empty directory: the planted tree answers.

    `.org-canon` is the package's own tree, never a tree the environment
    names (#2638, section F).
    """
    canon, empty = tmp_path / "canon", tmp_path / "empty"
    canon.mkdir()
    empty.mkdir()
    (canon / "held.sh").write_text("true\n")
    monkeypatch.setattr(es, "ROOT", canon)
    monkeypatch.setenv("ORG_BELT_DIR", str(empty))
    monkeypatch.setenv("ORG_CANON_DIR", str(empty))
    text = ". .org-canon/held.sh\n"
    assert es.unfollowed(Path("w.yml"), literal(6, text), es.script(text)) == []
    with es.canon_source_path() as source_path:
        assert (source_path / ".org-canon").resolve() == canon.resolve()


def test_a_canon_source_the_canon_lacks_is_named(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Each source the canon does not hold, on its line; a held one is not."""
    (tmp_path / "held.sh").write_text("true\n")
    monkeypatch.setattr(es, "ROOT", tmp_path)
    text = "echo a\n. .org-canon/held.sh\nsource '.org-canon/gone.sh'\n"
    found = es.unfollowed(Path("w.yml"), literal(6, text), es.script(text))
    assert found == [
        (
            f"w.yml:9: sources .org-canon/gone.sh, which the canon tree ({tmp_path})"
            " does not hold: shellcheck cannot follow it, and SC1091 is not shown"
            " (#1715)"
        )
    ]


def test_the_lint_names_a_canon_source_the_canon_lacks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The check reports it by the file it read, and shellcheck adds none."""
    monkeypatch.setattr(es, "ROOT", tmp_path)
    path = tmp_path / "action.yml"
    path.write_text(action("|", ". .org-canon/gone.sh"))
    found = es.check(path, fmt=False, lint=True, source_path=tmp_path)
    assert found == [
        (
            f"{path}:8: sources .org-canon/gone.sh, which the canon tree ({tmp_path})"
            " does not hold: shellcheck cannot follow it, and SC1091 is not shown"
            " (#1715)"
        )
    ]


def test_a_directive_is_found_past_a_values_own_shebang(tmp_path: Path) -> None:
    """The value is read as bash whatever shebang its text opens with.

    shfmt reads a `#!/bin/sh` script as POSIX, where an array does not
    parse, and an unparsed script has no directive to find.
    """
    path = tmp_path / "action.yml"
    body = "#!/bin/sh\na=(1 2)\n# shellcheck disable=SC2086\necho ${a[0]}"
    path.write_text(action("|", body))
    found = es.check(path, fmt=False, lint=True, source_path=tmp_path)
    assert (
        f"{path}:10: a disable= directive to shellcheck cannot go stale loudly:"
        " rewrite the site so the check passes (#2365)"
    ) in found


def test_every_unformatted_value_is_named_without_the_lint(tmp_path: Path) -> None:
    """Format only: each block that shfmt would change, in file order."""
    path = tmp_path / "w.yml"
    path.write_text(
        workflow(
            "- run: |\n    if true;then echo x;fi\n",
            "- run: |\n    if true;then echo y;fi\n",
        ),
    )
    found = es.check(path, fmt=True, lint=False, source_path=tmp_path)
    assert found == [
        f"{path}:7: {UNFORMATTED}",
        f"{path}:9: {UNFORMATTED}",
    ]


@pytest.mark.parametrize(
    ("text", "script"),
    [
        pytest.param("echo X\n\n\n", "echo X\n", id="trailing breaks"),
        pytest.param("echo x  \n", "echo x  \n", id="trailing spaces stay"),
        pytest.param("echo x", "echo x\n", id="no break"),
    ],
)
def test_a_script_ends_in_one_line_break(text: str, script: str) -> None:
    """Line breaks after the text are layout; nothing else is taken."""
    assert es.script(text) == script


def test_a_value_not_from_its_file_is_named_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The parser's refusal names the file once, whoever wrote it first."""
    path = tmp_path / "w.yml"
    path.write_text("on: push\n")

    def refused(_path: object) -> list[workflow_yaml.Run]:
        raise ValueError(reason)

    monkeypatch.setattr(workflow_yaml, "runs", refused)
    reason = "runs[0]: not an object"
    bare = f"^{re.escape(f'{path}: {reason}')}$"
    with pytest.raises(ValueError, match=bare):
        list(es.runs(path))
    reason = f"{path}: yq said no"
    with pytest.raises(ValueError, match=f"^{re.escape(reason)}$"):
        list(es.runs(path))


def test_an_empty_value_is_skipped_and_the_rest_read() -> None:
    """No Run for a blank value; the shell defaults to bash, lowercased."""

    def found(line: int, text: str, shell: str | None) -> workflow_yaml.Run:
        return workflow_yaml.Run(line, "", text, None, shell, "steps", alias=False)

    values = [found(1, "  ", None), found(2, "echo a", None), found(3, "x", " PY ")]
    got = [(r.line, r.shell) for r in es.runs_from(["a", "b", "c"], values)]
    want: list[tuple[int, str]] = [(2, "bash"), (3, "py")]
    assert got == want


# actionlint's test (`runShellcheck`): `bash` or `sh`, or a command line
# starting with either; every other value, a name merely holding `sh`
# among them, is not linted (#2465).
@pytest.mark.parametrize(
    ("shell", "read"),
    [
        ("bash", True),
        ("sh", True),
        ("bash -e {0}", True),
        ("sh -e {0}", True),
        ("pwsh", False),
        ("powershell", False),
        ("zsh", False),
        ("fish", False),
        ("dash", False),
        ("python", False),
        ("cmd", False),
        ("bashful", False),
    ],
)
def test_only_bash_and_sh_are_linted(*, shell: str, read: bool) -> None:
    """The values shfmt and shellcheck read, as actionlint reads them."""
    run = es.Run(1, "", "x", "x\n", shell, None, alias=False)
    assert es.shell_family(run) is read


def test_a_pwsh_step_draws_no_finding(parser: Parser) -> None:
    """`Write-Output $env:X` is PowerShell: shellcheck never reads it."""
    _, found = parser.check(
        "w.yml", workflow("- shell: pwsh\n  run: Write-Output $env:X\n")
    )
    assert found == NOTHING


def test_shfmt_answers_none_for_shell_it_cannot_parse() -> None:
    """An unparsed script is no format finding; a parsed one is formatted."""
    assert (es.shfmt("if\n"), es.shfmt("echo  x\n")) == (None, "echo x\n")


def test_a_rewrite_splices_each_block_where_the_parser_put_it() -> None:
    """Both blocks, at their indent; a block's blank lines stay empty."""
    lines = ["a: |", "", "  one", "b: |", "  two", "end"]
    found = [literal(1, "\none\n"), literal(4, "two\n")]
    count, after = es.rewritten(lines, found, lambda src: src.upper() + "\nz\n")
    assert (count, after) == (
        2,
        ["a: |", "", "  ONE", "", "  z", "b: |", "  TWO", "", "  z", "end"],
    )


def test_a_block_not_where_the_parser_says_is_left() -> None:
    """A later block that moved is left to the lint; an earlier one is not."""
    lines = ["a: |", "  one", "b: |", "  moved"]
    found = [literal(1, "one\n"), literal(3, "two\n")]
    count, after = es.rewritten(lines, found, str.upper)
    assert (count, after) == (1, ["a: |", "  ONE", "b: |", "  moved"])


def test_an_over_block_after_a_small_one_is_red(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """The small block first: every block is weighed, not up to one that fits."""
    t = ceiling_state.tree(workflow(step("Small", 2), step("Big", 16)))
    assert es.ceiling([str(t.wf)], t.debt, write=False) == 1
    assert "step 'Big' holds a run: block of 16 lines" in capfd.readouterr().err


def test_a_stale_entry_ahead_of_a_kept_one_is_dropped_alone() -> None:
    """Settling drops line 1 and keeps line 2."""
    verdict = es.Verdict([], {}, {1}, [])
    assert es.settled("gone\nkept\n", verdict) == "kept\n"


def test_fix_writes_a_generated_file_where_its_directories_do_not_exist(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The debt file's directories are made, however deep."""
    debt = tasks_state.root / "security" / "debt" / "task-shell.txt"
    tasks_state.enter(monkeypatch, config(tasks_state.root, lint_a=16), write=True)
    assert es.task_ceiling([str(tasks_state.cfg)], debt, write=True) == 0
    assert f"generated {debt} with 1 entry(ies)" in capfd.readouterr().out
    assert debt.read_text().endswith(tasks_state.entry("lint:a", 16))


@pytest.mark.parametrize(
    ("config", "root"),
    [
        ("r/mise.toml", "r"),
        ("r/mise/config.toml", "r"),
        ("r/.config/mise/conf.d/belt.toml", "r"),
        ("/r/.mise/config.toml", "/r"),
    ],
)
def test_a_config_resolves_against_the_directory_above_its_own(
    config: str, root: str
) -> None:
    """Out of every `mise/`, `.config/` and `conf.d/` it sits in."""
    assert es.config_root(Path(config)) == Path(root)


@pytest.mark.parametrize(
    ("raw", "given", "resolved"),
    [
        pytest.param("t/a", {}, Path("r/t/a"), id="relative"),
        pytest.param("/abs/a", {}, Path("/abs/a"), id="absolute"),
        pytest.param("{{ env.ORG_X }}/a", {"ORG_X": "/d"}, Path("/d/a"), id="env"),
        pytest.param(
            "{{ env.ORG_UNSET_1872 }}/a",
            {},
            '`file = "{{ env.ORG_UNSET_1872 }}/a"` names a variable this'
            " environment does not set",
            id="unset",
        ),
        pytest.param(
            "{{ vars.x }}/a",
            {},
            '`file = "{{ vars.x }}/a"` carries a template this lint cannot resolve',
            id="other template",
        ),
        pytest.param(
            "{% if x %}a{% endif %}",
            {},
            '`file = "{% if x %}a{% endif %}"` carries a template this lint'
            " cannot resolve",
            id="tag",
        ),
    ],
)
def test_a_file_resolves_as_mise_resolves_it(
    raw: str, given: dict[str, str], resolved: Path | str
) -> None:
    """Its env, then its config's root; a template it cannot read is named."""
    assert es.resolved(raw, Path("r/mise.toml"), given) == resolved


def test_a_belt_may_state_its_env_as_an_array_of_tables() -> None:
    """`[[env]]` names ORG_BELT_DIR as well as `[env]` does."""
    data: dict[str, object] = {"env": [{"A": "1"}, {"ORG_BELT_DIR": "x"}]}
    assert es.own_belt(data, Path("r/mise/config.toml")) == {"ORG_BELT_DIR": "r/mise"}


def test_every_task_of_a_config_is_read_past_one_with_nothing(
    tasks_state: Tasks,
) -> None:
    """A non-table, a task with no file, and a file that is gone end nothing."""
    config(tasks_state.root, lint_d=3)
    tasks_state.cfg.write_text(
        '[tasks]\nalias = "x"\n[tasks."lint:a"]\ndepends = ["x"]\n'
        '[tasks."lint:b"]\nfile = "gone"\n[tasks."lint:c"]\nrun = "echo"\n'
        '[tasks."lint:d"]\nfile = "mise-tasks/lint/d"\n',
    )
    bodies, findings, _ = es.task_files([str(tasks_state.cfg)])
    assert [b.name for b in bodies] == ["lint:d"]
    assert findings == [
        f"{tasks_state.cfg}: task 'lint:b': {tasks_state.root / 'gone'} is not a file",
        (
            f"{tasks_state.cfg}: task 'lint:c' carries shell in `run` — move it to an"
            " executable file and name it with `file =` (a `run` may only list task"
            " references, #2189)"
        ),
    ]


def test_every_config_and_task_file_is_read(tmp_path: Path) -> None:
    """Two configs' bodies and findings, and an undeclared task file."""
    one, two = tmp_path / "one", tmp_path / "two"
    for root in (one, two):
        root.mkdir()
        (root / "mise.toml").write_text(
            config(root, lint_a=1) + '[tasks."lint:x"]\nrun = "echo"\n'
        )
    undeclared = one / "mise-tasks" / "fix" / "b"
    undeclared.parent.mkdir()
    undeclared.write_text(OPENING)
    other = tmp_path / "README"
    other.write_text("")
    # A `.toml` is a config, never a task file, wherever it sits.
    toml = one / "mise-tasks" / "fix" / "c.toml"
    toml.write_text("")
    files = [str(one / "mise.toml"), str(two / "mise.toml"), str(other)]
    bodies, findings, _ = es.task_files([*files, str(toml), str(undeclared)])
    assert [(b.config, b.name, b.file) for b in bodies] == [
        (str(one / "mise.toml"), "lint:a", one / "mise-tasks" / "lint" / "a"),
        (str(two / "mise.toml"), "lint:a", two / "mise-tasks" / "lint" / "a"),
        (str(undeclared), "fix:b", undeclared),
    ]
    assert [f.split(":")[0] for f in findings] == [
        str(one / "mise.toml"),
        str(two / "mise.toml"),
    ]


SCRUB_ROWS = [
    pytest.param("# x\nab", "   \nab", id="a comment opening the text"),
    pytest.param("a#b", "a#b", id="a hash inside a word"),
    pytest.param(" #b", "   ", id="a hash after a space"),
    pytest.param("x;#y", "x;  ", id="a hash after an operator"),
    pytest.param("'x'#y", "   #y", id="a hash after a quote"),
    pytest.param("ab\n", "ab\n", id="plain text"),
    pytest.param("'a\\' b", "     b", id="a backslash in single quotes"),
    pytest.param('"a\\"b" c', "       c", id="an escaped quote in double quotes"),
    pytest.param('"\\"a"', "     ", id="an escape opening double quotes"),
    pytest.param('"a\\', "   ", id="a last backslash in double quotes"),
    pytest.param("\\'x", "  x", id="an escaped quote"),
    pytest.param("\\x", "  ", id="an escape opening the text"),
    pytest.param("a\\'b", "a  b", id="an escape after one character"),
    pytest.param("a\\", "a\\", id="a last backslash"),
    pytest.param("a\\\nb", "a  b", id="an escaped newline"),
    pytest.param('"a\\\nb"', "      ", id="an escaped newline in double quotes"),
    pytest.param('"a\\\n', "    ", id="an escaped last newline in double quotes"),
    pytest.param('"a\nb"', "  \n  ", id="a newline in double quotes"),
]


@pytest.mark.parametrize(("source", "scrubbed"), SCRUB_ROWS)
def test_scrub_blanks_quotes_escapes_and_comments(source: str, scrubbed: str) -> None:
    """Each character blanked or kept as bash reads it, offsets kept."""
    assert es.scrub(source) == scrubbed


@pytest.mark.parametrize(
    ("source", "lines"),
    [
        pytest.param("mise run x", [0], id="a run opening the text"),
        pytest.param("x mise run y", [], id="an argument"),
        pytest.param("\nmise run x", [1], id="a run after a blank line"),
        pytest.param("a; mise run x\n(mise run y)", [0, 1], id="after operators"),
    ],
)
def test_a_run_is_found_by_its_position(source: str, lines: list[int]) -> None:
    """A run in command position, on the line it is written on."""
    assert list(es.nested_runs(source)) == lines


MARKED = "# nested-mise: why"


@pytest.mark.parametrize(
    ("lines", "index", "excused"),
    [
        pytest.param([MARKED, "mise run x"], 1, True, id="marker on line one"),
        pytest.param(["mise run x", MARKED], 0, False, id="marker below"),
        pytest.param([MARKED, "# more", "mise run x"], 2, True, id="comment block"),
        pytest.param(["# a comment", "mise run x"], 1, False, id="no marker"),
        pytest.param(["  " + MARKED, "mise run x"], 1, True, id="indented marker"),
        pytest.param([MARKED, "", "mise run x"], 2, False, id="blank line"),
        pytest.param([f"mise run x  {MARKED}"], 0, True, id="trailing marker"),
        pytest.param([MARKED, "A=1 \\", "mise run x"], 2, True, id="continued"),
        pytest.param([MARKED, "A=1 \\", "  B=2 \\", "mise run x"], 3, True, id="twice"),
        pytest.param(
            [MARKED, "echo", "A=1 \\", "mise run x"], 3, False, id="code above"
        ),
        pytest.param([f"{MARKED} \\", "mise run x"], 1, True, id="a comment's \\"),
        pytest.param([f"x {MARKED}", "mise run x"], 1, False, id="code on line one"),
        pytest.param(
            ["true", f"x {MARKED}", "mise run x"], 2, False, id="code before a marker"
        ),
        # The rows #1872 found: the old walk read `\ `, `\\` and a quoted
        # marker as scan does not.
        pytest.param(
            [MARKED, "echo a \\ ", "mise run x"], 2, False, id="escaped space"
        ),
        pytest.param(
            [MARKED, "echo \\\\", "mise run x"], 2, False, id="escaped backslash"
        ),
        pytest.param(
            ['echo "# nested-mise: x"; mise run x'], 0, False, id="quoted marker"
        ),
        pytest.param(
            ["x='", MARKED, "'", "mise run x"], 3, False, id="marker in quotes"
        ),
    ],
)
def test_a_marker_answers_from_the_comments_above_the_command(
    *, lines: list[str], index: int, excused: bool
) -> None:
    """The comment block directly above the command's first line."""
    assert es.excused("\n".join(lines) + "\n", index) is excused


# Through the check a caller runs: each is red, and was green before
# #1872 read continuations and markers as scan does.
@pytest.mark.parametrize(
    ("body", "line"),
    [
        pytest.param(f"{MARKED}\necho a \\ \nmise run x\n", 5, id="escaped space"),
        pytest.param(f"{MARKED}\necho \\\\\nmise run x\n", 5, id="backslash"),
        pytest.param('echo "# nested-mise: x"; mise run x\n', 3, id="quoted marker"),
    ],
)
def test_only_a_comment_above_the_command_answers(body: str, line: int) -> None:
    """A marker in quotes, or above another command, answers for nothing."""
    assert [f.split(" ", 1)[0] for f in nested(body)] == [f":{line}:"]


def test_an_excused_run_does_not_excuse_the_next() -> None:
    """Each run answers for itself."""
    found = nested(f"{MARKED}\nmise run a\nmise run b\n")
    assert [f.split(" ", 1)[0] for f in found] == [":5:"]


@pytest.mark.parametrize(("flag"), ["--no-format", "--no-lint", "--write"])
def test_a_switch_takes_no_value(
    flag: str, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Last on the line, a switch still leaves the files to the files."""
    path = tmp_path / "w.yml"
    path.write_text(workflow("- run: echo ok\n"))
    assert es.main([str(path), flag]) == 0
    assert not capfd.readouterr().err


def test_the_help_says_what_the_command_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, the description, and each option's line."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as ended:
        es.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    said = [" ".join(line.split()) for line in out.splitlines()]
    assert said[0].startswith("usage: belt embedded-shell "), said[0]
    doc = "Lint and format-check the shell embedded in `run:` blocks (#82)."
    assert any(line.startswith(doc) for line in said), said
    for line in [
        "--write format blocks in place",
        "--ceiling DEBT hold blocks to the line ceiling, net of this debt file (#1352)",
        (
            "--task-ceiling DEBT hold mise task shell to its rules and the ceiling, net"
            " of this debt"
        ),
    ]:
        assert line in said, said


def test_the_lint_reds_every_file_with_a_finding(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each file's findings, then their count; exit 1."""
    one, two = tmp_path / "one.yml", tmp_path / "two.yml"
    one.write_text(workflow("- run: rm -rf ${A}\n"))
    two.write_text(workflow("- run: if true;then echo x;fi\n"))
    assert es.main(["--no-lint", str(one), str(two)]) == 1
    out, err = capfd.readouterr()
    assert not out
    assert err.splitlines() == [
        (
            f"{TASK}: {two}:6: run: value is not shfmt-formatted, and only a literal"
            " block is rewritten — shfmt writes it as: if true; then echo x; fi"
        ),
        (
            f"{TASK}: 1 finding(s) in `run:` values — the same bar the belt applies"
            " to standalone scripts"
        ),
    ]
    assert es.main(["--no-format", str(one), str(two)]) == 1
    found = capfd.readouterr().err.splitlines()[:-1]
    assert [line.startswith(f"{TASK}: {one}:6:") for line in found] == [True]


def test_the_lint_follows_the_canon_and_says_when_clean(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A source of the canon is followed: SC2119 is a finding made inside it."""
    sourced = tmp_path / "w.yml"
    sourced.write_text(
        workflow(
            "- run: |\n    . .org-canon/mise/workflow-command.sh\n"
            "    [[ -n ${X:-} ]] || { org_error; exit 1; }\n"
        ),
    )
    assert es.main([str(sourced)]) == 1
    assert "[SC2119]" in capfd.readouterr().err
    clean = tmp_path / "clean.yml"
    clean.write_text(workflow("- run: echo ok\n"))
    assert es.main([str(clean)]) == 0
    assert capfd.readouterr() == (
        "embedded-shell: every run: value is shfmt-clean and shellcheck-clean\n",
        "",
    )


def test_write_reformats_and_counts(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--write` rewrites each file's literal blocks and says how many."""
    files = [tmp_path / "one.yml", tmp_path / "two.yml"]
    for path in files:
        path.write_text(workflow("- run: |\n    if true;then echo x;fi\n"))
    assert es.main(["--write", *map(str, files)]) == 0
    assert capfd.readouterr().out == "embedded-shell: reformatted 2 run: block(s)\n"
    want = workflow("- run: |\n    if true; then echo x; fi\n")
    assert [p.read_text() for p in files] == [want, want]


def test_write_settles_both_debt_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--ceiling` and `--task-ceiling` with `--write` settle, never lint."""
    t = Tree(tmp_path, workflow(step("Big", 16)), None)
    t.debt.write_text(t.entry("Big", 20))
    assert es.main(["--ceiling", str(t.debt), "--write", str(t.wf)]) == 0
    assert t.debt.read_text() == t.entry("Big", 16)
    cfg, debt = tmp_path / "mise.toml", tmp_path / "task-debt.txt"
    cfg.write_text(config(tmp_path, lint_a=16))
    monkeypatch.setenv("MISE_TASK_NAME", "fix:task-shell")
    assert es.main(["--task-ceiling", str(debt), "--write", str(cfg)]) == 0
    assert debt.read_text().endswith(f"{cfg}\tlint:a\t16\t# #1544 unassigned\n")
    assert "fix:task-shell: no debt file; generated" in capfd.readouterr().out


def test_a_marker_may_end_the_body() -> None:
    """A last line with no line break still carries its marker."""
    assert es.excused(f"mise run x  {MARKED}", 0) is True
    assert es.excused("mise run x  # nested-mise:", 0) is False


# Rows #2638's survivors asked for: each pins a branch a caller sees.
def test_a_folded_block_ends_at_a_line_that_is_not_its_text() -> None:
    """A line that is not the next piece of the text is not the block's."""
    lines = ["run: >", "  echo a", "  echo b"]
    assert es.folded_lines(lines, 1, "echo a echo c") == ["echo a"]


def test_every_file_is_weighed(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """A block over the ceiling is red though a later file is read after it."""
    big = ceiling_state.tree(workflow(step("Big", 16)))
    small = ceiling_state.tree(workflow(step("Small", 2)))
    assert es.ceiling([str(big.wf), str(small.wf)], big.debt, write=False) == 1
    assert f"{big.wf}:8: step 'Big' holds a run: block of 16 lines" in (
        capfd.readouterr().err
    )


def test_an_entry_after_a_stale_one_is_judged(
    ceiling_state: Ceiling, capfd: pytest.CaptureFixture[str]
) -> None:
    """An entry naming no block does not end the judging of the next."""
    t = ceiling_state.tree(workflow(step("Big", 16)))
    t.debt.write_text(t.entry("Gone", 20) + t.entry("Big", 20))
    assert es.ceiling([str(t.wf)], t.debt, write=False) == 1
    out, err = capfd.readouterr()
    assert out == (
        f"{t.debt}:2: the block now holds 16 lines — {es.SETTLE} lowers the entry\n"
    )
    assert (
        f"{t.debt}:1: step 'Gone' in {t.wf} names no run: block — remove the entry"
        in err
    )


def test_an_undeclared_task_files_entry_is_judged(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Every config read: an entry keyed by a task file is held like any."""
    config(tasks_state.root, lint_a=3)
    path = tasks_state.root / "mise-tasks" / "lint" / "a"
    tasks_state.debt.write_text(f"{path}\tlint:a\t20\t# #1544 unassigned\n")
    tasks_state.enter(monkeypatch, "", write=False)
    rc = es.task_ceiling(
        [str(tasks_state.cfg), str(path)], tasks_state.debt, write=False
    )
    assert rc == 1
    assert (
        f"{tasks_state.debt}:1: task 'lint:a' in {path} now fits the ceiling (3 lines)"
    ) in capfd.readouterr().err


def test_a_read_configs_entry_is_judged_past_an_unread_one(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """One config refused: an entry keyed by another config is still held."""
    other = tasks_state.root / "other"
    other.mkdir()
    second = other / "mise.toml"
    second.write_text(config(other, lint_a=3))
    tasks_state.debt.write_text(f"{second}\tlint:gone\t20\t# #1544 unassigned\n")
    tasks_state.enter(monkeypatch, "lint", write=False)
    files = [str(tasks_state.cfg), str(second)]
    assert es.task_ceiling(files, tasks_state.debt, write=False) == 1
    assert (
        f"{tasks_state.debt}:1: task 'lint:gone' in {second} names no task body"
    ) in capfd.readouterr().err


def test_a_task_file_that_does_not_read_is_not_its_configs_refusal(
    tasks_state: Tasks,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The body's own refusal ends the command; the config is not refused."""
    tasks_state.enter(monkeypatch, config(tasks_state.root, lint_a=3), write=False)
    (tasks_state.root / "mise-tasks" / "lint" / "a").write_bytes(
        OPENING.encode() + b"\xff\n"
    )
    with pytest.raises(decoded.UndecodableError) as refused:
        es.task_files([str(tasks_state.cfg)])
    assert str(refused.value) == f"not UTF-8: byte {len(OPENING)} cannot be decoded"


# A workflow that is not UTF-8 is refused by name, once, by each handler
# that reads it: the lint, the ceiling and the rewrite.
NOT_UTF8 = workflow("- run: echo a\n").encode() + b"      - run: echo \xff\n"


def test_the_lint_names_a_workflow_that_is_not_utf8(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The file, then the loaders' refusal, and the count."""
    path = tmp_path / "w.yml"
    path.write_bytes(NOT_UTF8)
    assert es.main(["--no-format", "--no-lint", str(path)]) == 1
    at = len(NOT_UTF8) - 2
    assert capfd.readouterr().err.splitlines()[0] == (
        f"{TASK}: {path}: not UTF-8: byte {at} cannot be decoded"
    )


def test_the_ceiling_names_a_workflow_that_is_not_utf8(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The refusal of a file whose blocks were not weighed names it."""
    path = tmp_path / "w.yml"
    path.write_bytes(NOT_UTF8)
    monkeypatch.setenv("MISE_TASK_NAME", "lint:workflow-shell")
    assert es.ceiling([str(path)], tmp_path / "debt.txt", write=False) == 1
    at = len(NOT_UTF8) - 2
    assert capfd.readouterr().err.splitlines()[0] == (
        f"lint:workflow-shell: {path}: not UTF-8: byte {at} cannot be decoded"
    )


def test_the_rewrite_names_a_workflow_that_is_not_utf8(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--write` refuses it by name and leaves it as it was."""
    path = tmp_path / "w.yml"
    path.write_bytes(NOT_UTF8)
    assert es.main(["--write", str(path)]) == 1
    at = len(NOT_UTF8) - 2
    assert capfd.readouterr() == (
        "",
        f"{TASK}: {path}: not UTF-8: byte {at} cannot be decoded\n",
    )
    assert path.read_bytes() == NOT_UTF8
