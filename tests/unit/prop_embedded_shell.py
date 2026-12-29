"""embedded_shell.py's rewrite of `run:` blocks, on files nobody wrote.

The property of `test_embedded_shell.py`'s fixed rows (#1555, #1846),
over the workflows of tests/support/prop_workflows.py.

- Round trip (T): `rewritten` with a formatter that returns each script as
  it is leaves the file byte for byte; with one that changes each
  script, every literal block reads back formatted, every other value
  as it was, and every line outside the blocks as it was. A line of
  blanks in a rewritten block is left empty.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import embedded_shell as es
from belt import run_values
from tests.support.prop_workflows import workflows

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support.prop_workflows import Workflow


def formatter(answers: dict[str, str]) -> Callable[[str], str | None]:
    """Stand in for shfmt, answering each script as it is drawn to.

    Returns:
        A formatter for es.rewritten: a script with a marker line put
        after it, the script itself, or None for one it cannot parse.

    """

    def run(source: str) -> str | None:
        return {
            "changed": source + "echo formatted\n",
            "same": source,
            "unparsed": None,
        }[answers[source]]

    return run


# The writer puts back exactly what the formatter gives, where it was.
@given(workflows(), st.data())
def test_rewrite_round_trip(workflow: Workflow, data: st.DataObject) -> None:
    """Changed scripts where they were; one unchanged or not parsed as it was."""
    lines = workflow.lines
    found = [
        r
        for r in run_values.runs_from(lines, workflow.runs)
        if run_values.shell_family(r)
    ]
    hows = st.sampled_from(["same", "changed", "unparsed"])
    answers = {run.source: data.draw(hows) for run in found}
    count, after = es.rewritten(lines, found, formatter(answers))
    changed = [
        run.style == run_values.LITERAL and answers[run.source] == "changed"
        for run in found
    ]
    assert count == sum(changed)
    marked = [i for i, line in enumerate(after) if "echo formatted" in line]
    assert len(marked) == count
    kept = [line for line in after if "echo formatted" not in line]
    assert [line if line.strip() else "" for line in kept] == [
        line if line.strip() else "" for line in lines
    ]
