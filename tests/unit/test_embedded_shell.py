"""Table tests for `belt embedded-shell`: shfmt and shellcheck on `run:` values.

lint:shell-embedded and fix:shell-embedded (#82), each row asserting the
MESSAGE, not just the outcome: a red that fires for the wrong reason
looks exactly like a red that fires for the right one.

The rows that run a task run the command in process as the task's file
starts it, its words read from that file (#2706), in a tree the row
tracks: the skip on a tree with no workflows is a branch a task takes,
and a guard that skips when it should run looks like success. The
reader of the values is tests/unit/test_run_values.py's.
"""

import os
import tempfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

import pytest

from belt import embedded_shell as es
from belt import launcher, run_values, shell_ceiling
from tests.support.shell_lints import (
    NOT_UTF8,
    Planted,
    W,
    action,
    folded,
    read_runs,
    workflow,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support import shared as support


# The task that runs the helper, whose name its findings carry (#1934).
TASK = "lint:shell-embedded"
# A literal block's format finding, naming the task that fixes it (#2499).
UNFORMATTED = "run: block is not shfmt-formatted — run fix:shell-embedded"


@pytest.fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")


# An empty result, named so the expected list carries its type.
NOTHING: list[object] = []


# The planted folded block's lines, and the findings one such block holds.
FOLDED_LINES = 3
FINDINGS = 2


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


@pytest.mark.parametrize(("header", "folds"), WHAT_SHELLCHECK_READS_AND_HOW_ROWS)
def test_what_shellcheck_reads_and_how(
    tmp_path: Path, header: str, folds: list[object]
) -> None:
    """Every literal header is read as written, every folded one folded.

    A comment after the indicator changes nothing about either.
    """
    p = tmp_path / "w.yml"
    p.write_text(workflow(folded("H", 3, header)))
    read = [r.style == run_values.FOLDED for r in es.linted(p)]
    assert read == folds
    assert shell_ceiling.weight(next(run_values.runs(p)).source) == FOLDED_LINES


class Folded:
    """#1396: shellcheck reads a folded block as bash receives it."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def check(self, text: str) -> tuple[Path, list[str]]:
        """Run shfmt and shellcheck over one action text.

        Returns:
            The file's path and the findings.

        """
        tmp = tempfile.mkdtemp(dir=self.tmp)
        path = Path(tmp) / "action.yml"
        path.write_text(text)
        return path, es.check(path, self.tmp)


@pytest.fixture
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
    assert noted == [True, False]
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
    path, found = folded_state.check(action(header, body))
    assert found == [
        (
            f"{path}:{line}: a disable= directive to shellcheck cannot go stale"
            " loudly: rewrite the site so the check passes (#2365)"
        )
    ]


def test_a_source_directive_in_a_run_is_clean(folded_state: Folded) -> None:
    """`source=` stays legal."""
    _, found = folded_state.check(action("|", '# shellcheck source=x.sh\necho "${X}"'))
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


def test_rewrite_keeps_a_header_comment() -> None:
    """The header line, comment included, survives the shfmt rewrite."""
    n, out = rewrite_text(action("| # keep", "if true;then echo x;fi"))
    assert n == 1
    assert out == action("| # keep", "if true; then echo x; fi")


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
        return path, es.check(path, self.tmp)


@pytest.fixture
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
    assert at == [("6", True), ("7", True)], found
    assert all(f.startswith(f"{path}:") for f in found), found


def test_an_alias_adds_no_second_finding(parser: Parser) -> None:
    """`run: *x` is its anchor's text, linted once where the anchor is."""
    path, found = parser.check(
        "w.yml",
        workflow("- name: A\n  run: &x |\n    rm -rf ${GONE}\n- name: B\n  run: *x\n"),
    )
    assert len(found) == 1, found
    assert found[0].startswith(f"{path}:8:"), found[0]
    [anchor, alias] = list(run_values.runs(path))
    assert (anchor.alias, alias.alias) == (False, True)
    assert alias.text == anchor.text


def test_a_single_line_format_finding_carries_shfmt_text(parser: Parser) -> None:
    """Fixed by hand: the file, the line and what shfmt would write."""
    text = workflow("- run: if true;then echo x;fi\n")
    path, found = parser.check("w.yml", text)
    assert found == [
        (
            f"{path}:6: run: value is not shfmt-formatted, and only a literal "
            "block is rewritten — shfmt writes it as: if true; then echo x; fi"
        )
    ]
    assert es.rewrite(path) == 0
    assert path.read_text() == text


def test_a_file_yq_cannot_parse_is_refused_by_name(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Not YAML: exit 1 naming the file, never an empty clean run."""
    planted.write(W, "on: [push\n")
    plain = planted.task("lint:shell-embedded")
    _out, said = capfd.readouterr()
    assert plain == 1
    assert said.startswith(f"lint:shell-embedded: {W}: ")
    rewritten = planted.task("fix:shell-embedded")
    out, err = capfd.readouterr()
    assert (rewritten, out) == (1, "")
    assert err.startswith(f"fix:shell-embedded: {W}: ")
    assert len(err.splitlines()) == 1


def test_an_unparsed_workflow_does_not_hide_the_rest_from_the_lint(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """#2500: a file yq refuses stops only its own shfmt and shellcheck."""
    planted.write(".github/workflows/gone.yml", "on: [push\n")
    planted.write("x/action.yml", action("|", "rm -rf ${GONE}"))
    rc = main()
    refusal, finding, tally = capfd.readouterr().err.splitlines()
    assert rc == 1
    assert refusal.startswith(f"{TASK}: .github/workflows/gone.yml: ")
    assert finding.startswith(f"{TASK}: x/action.yml:8:")
    assert "SC2086" in finding
    assert tally.startswith(f"{TASK}: 2 finding(s) in `run:` values")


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


@pytest.fixture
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
    found = es.check(path, Path(tmp))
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


@pytest.fixture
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
    found = es.check(path, trailing_blank.tmp)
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
    found = es.check(path, trailing_blank.tmp)
    assert found == [f"{path}:6: {UNFORMATTED}"]
    assert es.rewrite(path) == 1
    assert path.read_text() == blank_after("if true; then echo x; fi")


def test_every_interpreter_is_held_but_shellcheck_reads_bash(tmp_path: Path) -> None:
    """The ceiling counts a python block; shellcheck's view skips it."""
    text = workflow("- name: Py\n  shell: python\n  run: |\n    print(1)\n")
    [run] = read_runs(text)
    assert run.shell == "python"
    p = tmp_path / "w.yml"
    p.write_text(text)
    read = list(es.linted(p))
    assert read == NOTHING


UNSPACED = workflow("- run: |\n    if true;then echo x;fi\n")


def main(*argv: str) -> int:
    """Run the command, ended as the launcher ends it.

    Returns:
        Its status.

    """
    return launcher.ended(lambda: es.main(list(argv)))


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


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("lint:shell-embedded", "no workflows or actions, skipped"),
        ("fix:shell-embedded", "no workflows or actions, skipped"),
    ],
)
def test_no_workflows_skips_clean(
    planted: Planted, name: str, message: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A tree tracking no workflow skips each task by name."""
    planted.write("README.md", "hi\n")
    assert (planted.task(name), capfd.readouterr()) == (0, (f"{name}: {message}\n", ""))


def test_fix_formats_a_tracked_literal_block_and_nothing_else(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """fix:shell-embedded rewrites the block; every other byte is kept."""
    path = planted.write(
        W,
        workflow(
            "- run: |\n    if true;then echo x;fi\n",
            "- run: echo  next\n",
        ),
    )
    status = planted.task("fix:shell-embedded")
    _out, err = capfd.readouterr()
    assert status == 0, err
    assert path.read_text() == workflow(
        "- run: |\n    if true; then echo x; fi\n",
        "- run: echo  next\n",
    )


def test_a_gcc_line_number_int_refuses_is_skipped() -> None:
    """`²` is a digit `int()` refuses: no finding, no crash (#2422)."""
    run = run_values.Run(
        1, run_values.LITERAL, "true", "true", "bash", None, alias=False
    )
    gcc = "x:²:1: warning: SC2086\nx:3:1: note: SC2034\n"
    assert es.mapped(gcc, Path("w.yml"), run) == ["w.yml:3:note: SC2034"]


# Rows the python leg's survivors asked for (#1872): each pins a branch
# a caller sees that no row above reached in the test process.
def literal(line: int, text: str) -> run_values.Run:
    """Build a literal block's Run whose header is on `line`.

    Returns:
        The Run, its source the script shfmt reads.

    """
    return run_values.Run(
        line,
        run_values.LITERAL,
        text,
        run_values.script(text),
        "bash",
        None,
        alias=False,
    )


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
    assert es.unfollowed(Path("w.yml"), literal(6, text), run_values.script(text)) == []
    with es.canon_source_path() as source_path:
        assert (source_path / ".org-canon").resolve() == canon.resolve()


def test_a_canon_source_the_canon_lacks_is_named(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Each source the canon does not hold, on its line; a held one is not."""
    (tmp_path / "held.sh").write_text("true\n")
    monkeypatch.setattr(es, "ROOT", tmp_path)
    text = "echo a\n. .org-canon/held.sh\nsource '.org-canon/gone.sh'\n"
    found = es.unfollowed(Path("w.yml"), literal(6, text), run_values.script(text))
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
    found = es.check(path, tmp_path)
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
    found = es.check(path, tmp_path)
    assert (
        f"{path}:10: a disable= directive to shellcheck cannot go stale loudly:"
        " rewrite the site so the check passes (#2365)"
    ) in found


def test_every_unformatted_value_is_named(tmp_path: Path) -> None:
    """Each block that shfmt would change, in file order."""
    path = tmp_path / "w.yml"
    path.write_text(
        workflow(
            "- run: |\n    if true;then echo x;fi\n",
            "- run: |\n    if true;then echo y;fi\n",
        ),
    )
    found = es.check(path, tmp_path)
    assert found == [
        f"{path}:7: {UNFORMATTED}",
        f"{path}:9: {UNFORMATTED}",
    ]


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
    run = run_values.Run(1, "", "x", "x\n", shell, None, alias=False)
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


def test_a_switch_alone_runs_on_the_tracked_files(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A switch takes no value: the files are the selection's."""
    planted.write(W, workflow("- run: echo ok\n"))
    assert main("--write") == 0
    assert not capfd.readouterr().err


@pytest.mark.parametrize(
    "flag", ["--ceiling", "--task-ceiling", "--no-format", "--no-lint"]
)
def test_the_command_takes_no_other_flag(
    planted: Planted, capfd: pytest.CaptureFixture[str], flag: str
) -> None:
    """The ceilings are commands of their own, and each check always runs (#3098)."""
    planted.write(W, workflow("- run: echo ok\n"))
    with pytest.raises(SystemExit) as ended:
        main(flag)
    assert ended.value.code == 2
    assert f"unrecognized arguments: {flag}" in capfd.readouterr().err


def test_the_lint_reds_every_file_with_a_finding(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each file's findings, then their count; exit 1."""
    one = planted.write(".github/workflows/one.yml", workflow("- run: rm -rf ${A}\n"))
    two = planted.write(
        ".github/workflows/two.yml", workflow("- run: if true;then echo x;fi\n")
    )
    one_at, two_at = (str(p.relative_to(planted.root)) for p in (one, two))
    assert main() == 1
    out, err = capfd.readouterr()
    assert not out
    found, *rest = err.splitlines()
    assert found.startswith(f"{TASK}: {one_at}:6:")
    assert rest == [
        (
            f"{TASK}: {two_at}:6: run: value is not shfmt-formatted, and only a"
            " literal block is rewritten — shfmt writes it as: if true; then echo x; fi"
        ),
        (
            f"{TASK}: 2 finding(s) in `run:` values — the same bar the belt applies"
            " to standalone scripts"
        ),
    ]


def test_the_lint_follows_the_canon_and_says_when_clean(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """A source of the canon is followed: SC2119 is a finding made inside it."""
    planted.write(
        W,
        workflow(
            "- run: |\n    . .org-canon/mise/workflow-command.sh\n"
            "    [[ -n ${X:-} ]] || { org_error; exit 1; }\n"
        ),
    )
    assert main() == 1
    assert "[SC2119]" in capfd.readouterr().err
    planted.write(W, workflow("- run: echo ok\n"))
    assert main() == 0
    assert capfd.readouterr() == (
        "embedded-shell: every run: value is shfmt-clean and shellcheck-clean\n",
        "",
    )


def test_write_reformats_and_counts(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--write` rewrites each file's literal blocks and says how many."""
    files = [
        planted.write(f".github/workflows/{name}.yml", UNSPACED)
        for name in ("one", "two")
    ]
    assert main("--write") == 0
    assert capfd.readouterr().out == "embedded-shell: reformatted 2 run: block(s)\n"
    want = workflow("- run: |\n    if true; then echo x; fi\n")
    assert [p.read_text() for p in files] == [want, want]


def test_the_lint_names_a_workflow_that_is_not_utf8(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """The file, then the loaders' refusal, and the count."""
    planted.write(W, NOT_UTF8)
    assert main() == 1
    at = len(NOT_UTF8) - 2
    assert capfd.readouterr().err.splitlines()[0] == (
        f"{TASK}: {W}: not UTF-8: byte {at} cannot be decoded"
    )


def test_the_rewrite_names_a_workflow_that_is_not_utf8(
    planted: Planted, capfd: pytest.CaptureFixture[str]
) -> None:
    """`--write` refuses it by name and leaves it as it was."""
    path = planted.write(W, NOT_UTF8)
    assert main("--write") == 1
    at = len(NOT_UTF8) - 2
    assert capfd.readouterr() == (
        "",
        f"{TASK}: {W}: not UTF-8: byte {at} cannot be decoded\n",
    )
    assert path.read_bytes() == NOT_UTF8
