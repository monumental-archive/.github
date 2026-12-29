"""What the ceiling on shell counts (#1352, #3098)."""

from belt import shell_ceiling
from tests.support.shell_lints import read_runs, workflow

COUNTED_LINES = 5


def test_blank_and_comment_lines_do_not_count_heredocs_do() -> None:
    """Comments and blanks are free; a heredoc body is lines like any."""
    text = workflow(
        "- name: S\n  run: |\n    # why\n\n    cat > f <<'EOF'\n"
        "    a: 1\n    b: 2\n    EOF\n      # indented comment\n    echo done\n",
    )
    [run] = read_runs(text)
    assert shell_ceiling.weight(run.source) == COUNTED_LINES


def test_a_shell_line_ends_at_a_newline_alone() -> None:
    """A U+2028 or a form feed in a string makes no second line (#3566)."""
    assert shell_ceiling.weight("echo 'a\u2028b\fc'\n") == 1
