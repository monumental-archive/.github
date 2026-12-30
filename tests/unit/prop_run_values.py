"""run_values.py's `run:` reader, on files nobody wrote.

The properties of `test_run_values.py`'s fixed rows (#1555, #1846),
over the workflows and actions of tests/support/prop_workflows.py.

- Round trip (T): every `run:` value of a file, however it is written,
  reads through `runs()` as the value drawn: its line, its style, its
  text, its step's name, its `shell:` (bash when none), whether it is an
  alias, and the lines the ceiling counts, a folded block's as the file
  holds them.
- Invariance (V): a folded block of plain lines weighs as many lines as
  the file holds.
- Coverage (C): `linted` leaves no script that bash or sh runs unjudged
  under that shell, and judges none twice for an alias.
- Invariance (V): `runs_from` reads any value beside any lines, and leaves
  out the one that holds no command.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import given
from hypothesis import strategies as st

from belt import run_values, shell_ceiling, workflow_yaml
from tests.support.prop_workflows import Workflow, workflows

TEXT = st.from_regex(r"[a-z][a-z0-9 =$\"'_./-]{0,20}", fullmatch=True).map(str.rstrip)


# A file's values, as written; one with no command has none.
@given(workflows())
def test_values_read_back(workflow: Workflow) -> None:
    """Every field of every value, in every form."""
    expected = [
        run_values.Run(
            line=run.line,
            style=run.style,
            text=run.text,
            source=source,
            shell=(run.shell or "bash").strip().lower(),
            name=run.name,
            alias=run.alias,
        )
        for run, source in zip(workflow.runs, workflow.sources, strict=True)
        if run.text.strip()
    ]
    with workflow.planted() as path:
        assert list(run_values.runs(path)) == expected


@given(workflows())
def test_every_script_is_linted_under_each_shell(workflow: Workflow) -> None:
    """Each value written out, and an alias only where no other is its script's."""
    with workflow.planted() as path:
        found = list(run_values.linted(path))
    shell = [
        run
        for run in run_values.runs_from(workflow.lines, workflow.runs)
        if run_values.shell_family(run)
    ]
    assert {(run.text, run.shell) for run in found} == {
        (run.text, run.shell) for run in shell
    }
    assert [run for run in found if not run.alias] == [
        run for run in shell if not run.alias
    ]
    for i, run in enumerate(found):
        above = {(one.text, one.shell) for one in found[:i]}
        assert not run.alias or (run.text, run.shell) not in above


# Any value the parser can hand over: one of blanks alone among them.
VALUES = st.lists(
    st.builds(
        workflow_yaml.Run,
        line=st.integers(1, 14),
        style=st.sampled_from(["", "single", "double", "literal", "folded"]),
        text=st.text(max_size=20),
        name=st.none() | st.text(max_size=8),
        shell=st.none() | st.text(max_size=8),
        path=st.just("jobs/j/steps/0"),
        alias=st.booleans(),
    ),
    max_size=3,
)


@given(st.lists(st.text(max_size=30), max_size=12), VALUES)
def test_any_value_is_read_beside_any_lines(
    lines: list[str], values: list[workflow_yaml.Run]
) -> None:
    """One Run for each that holds a command, its source ending in a line break."""
    found = list(run_values.runs_from(lines, values))
    assert [run.text for run in found] == [
        run.text for run in values if run.text.strip()
    ]
    assert all(run.source.endswith("\n") for run in found)


# Plain lines fold to one line, and weigh as many as the file holds.
@given(st.lists(TEXT.filter(bool), min_size=1, max_size=6))
def test_plain_lines_join_and_are_counted(body: list[str]) -> None:
    """The ceiling counts each of the file's lines, not the folded text."""
    lines = ["runs:", "  steps:", "    - run: >-"]
    lines += [f"        {x}" for x in body]
    lines.append("    - run: echo after")
    answered = [
        workflow_yaml.Run(
            3, "folded", " ".join(body), None, None, "runs/steps/0", alias=False
        ),
        workflow_yaml.Run(
            len(lines), "", "echo after", None, None, "runs/steps/1", alias=False
        ),
    ]
    [run, after] = list(run_values.runs_from(lines, answered))
    assert run.source == "\n".join(body) + "\n"
    assert shell_ceiling.weight(run.source) == len(body)
    assert after.source == "echo after\n"
