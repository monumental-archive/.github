"""embedded_shell.py's rewrite of `run:` blocks, on files nobody wrote.

The property of `test_embedded_shell.py`'s fixed rows (#1555, #1846),
over prop_run_values.py's generated workflows.

- Round trip (T): `rewritten` with a formatter that returns each script as
  it is leaves the file byte for byte; with one that changes each
  script, every literal block reads back formatted, every other value
  as it was, and every line outside the blocks as it was.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import embedded_shell as es
from belt import run_values
from tests.unit.prop_run_values import workflow

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.unit.prop_run_values import Drawn


def formatter(*, change: bool) -> Callable[[str], str | None]:
    """Stand in for shfmt: echo the script, or append a marker line.

    Returns:
        A formatter for es.rewritten.

    """

    def run(source: str) -> str:
        return source + "echo formatted\n" if change else source

    return run


# The writer puts back exactly what the formatter gives, where it was.
@given(workflow(), st.sampled_from(["same", "changed"]))
def test_rewrite_round_trip(drawn: Drawn, how: str) -> None:
    """Unchanged scripts, unchanged lines; changed ones, where they were."""
    lines, expected, answered = drawn
    found = [
        r for r in run_values.runs_from(lines, answered) if run_values.shell_family(r)
    ]
    count, after = es.rewritten(lines, found, formatter(change=how == "changed"))
    # A block's text ends in a line break; a single-line value's never.
    blocks = [v[3] in {"bash", "sh"} and v[1].endswith("\n") for v in expected]
    if how == "same":
        assert (count, after) == (0, lines)
        return
    assert count == sum(blocks)
    marked = [i for i, line in enumerate(after) if "echo formatted" in line]
    assert len(marked) == count
    kept = [line for line in after if "echo formatted" not in line]
    assert kept == lines
