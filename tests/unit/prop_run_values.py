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
- Refusal (R): `records` reads any answer into values or refuses it
  with a ValueError, and `runs_from` reads any lines beside them.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import example, given
from hypothesis import strategies as st

from belt import run_values, shell_ceiling, workflow_yaml
from tests.support.prop_workflows import Workflow, workflows

TEXT = st.from_regex(r"[a-z][a-z0-9 =$\"'_./-]{0,20}", fullmatch=True).map(str.rstrip)


# A block whose body is a blank line, then text; and a value YAML reads
# as a boolean, which the parser refuses by name.
BLANK_THEN_TEXT: list[str] = ["run: |", "   ", "x"]


NO_ANSWER: object = []


RUN_TRUE_LINES: list[str] = ["runs:", "  steps:", "    - run: true"]


RUN_TRUE: object = [
    {"line": "3", "style": "", "kind": "scalar", "shell": None, "name": None}
]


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


# Anything a JSON answer can hold, in the places RUNS's records go.
SCALAR: st.SearchStrategy[object] = (
    st.none() | st.booleans() | st.integers() | st.text(max_size=8)
)


RECORD: st.SearchStrategy[object] = st.dictionaries(
    st.sampled_from(["line", "style", "kind", "shell", "name", "path", "run"]),
    SCALAR,
    max_size=7,
)


ANSWER: st.SearchStrategy[object] = SCALAR | st.lists(RECORD | SCALAR, max_size=3)


@given(st.lists(st.text(max_size=30), max_size=12), ANSWER)
@example(BLANK_THEN_TEXT, NO_ANSWER)
@example(RUN_TRUE_LINES, RUN_TRUE)
def test_any_answer_is_read_or_refused(lines: list[str], answer: object) -> None:
    """Values or a ValueError naming where, never a traceback."""
    try:
        values = workflow_yaml.records(answer)
    except ValueError:
        return
    for run in run_values.runs_from(lines, values):
        assert run.source.endswith("\n")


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
