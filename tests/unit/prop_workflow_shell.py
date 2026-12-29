"""workflow_shell.py's debt line, on lines nobody wrote (#1555).

- Refusal (R): `parse_entry` reads any debt line into an entry or a
  sentence; none raises.
- Round trip (T): an entry written as the file spells it reads back as
  written, and one at or under the ceiling is refused.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import example, given
from hypothesis import strategies as st

from belt import shell_ceiling, workflow_shell
from tests.support.prop_workflows import NAME


# A debt line is an entry or a sentence, never a traceback.
@given(
    st.one_of(
        st.text(max_size=40),
        st.lists(st.text(max_size=10), min_size=4, max_size=4).map("\t".join),
    )
)
@example("ci.yml\tbuild\t²\t# #1")
def test_any_line_is_read(raw: str) -> None:
    """An Entry over the ceiling, or a message."""
    got = workflow_shell.parse_entry(raw, 1)
    if isinstance(got, str):
        assert got
    else:
        assert got.lines > shell_ceiling.CEILING


@given(
    st.from_regex(r"\.github/workflows/[a-z]{1,6}\.yml", fullmatch=True),
    NAME.filter(bool),
    st.integers(1, 200),
    st.integers(1, 9999),
)
def test_an_entry_reads_back(file: str, step: str, count: int, issue: int) -> None:
    """Written as the file spells it, read back as written."""
    note = f"# #{issue}"
    got = workflow_shell.parse_entry(f"{file}\t{step}\t{count}\t{note}", 1)
    if count <= shell_ceiling.CEILING:
        assert isinstance(got, str)
    else:
        assert got == workflow_shell.Entry(file, step, count, 1)
