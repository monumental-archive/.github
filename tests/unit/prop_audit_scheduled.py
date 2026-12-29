"""audit_scheduled.py, what runs an audit, on trees nobody wrote.

The properties of `test_audit_scheduled.py`'s fixed rows (#3655), over
generated workflows and tasks:

- V: an audit task of the repository's is run exactly when a job calls the
  canon's repo-own-audits.yml, or a `run` starts it by its whole name; each
  one that is not is named, in order, and with no workflow every one is.
- V: in the belt's own tree each audit no workflow starts, by its name or
  by the command its file starts, is named, and no other.
- R: a workflow of any shape is read or refused by its name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import functools
import json
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import audit_scheduled, decoded
from tests.support import prop_toml, trees
from tests.support import prop_workflows as drawn
from tests.support.ended import ended
from tests.support.prop_damaged import broken

if TYPE_CHECKING:
    from tests.support.prop_workflows import Workflow

TASK = "lint:audit-scheduled"
FLOWS = ".github/workflows"
CANON = "monumental-archive/.github"
# None is a task of the belt's.
OWN = ("audit:own", "audit:own-long", "audit:p")
COMMANDS: st.SearchStrategy[object] = st.sampled_from([
    *(f"mise run {task}" for task in OWN),
    "mise run audit:own\necho after\n",
    "mise run audit:pages",
    "mise run audit:p && true",
    "mise audit:own",
    "echo ok",
])
CALLS = st.sampled_from([
    f"{CANON}/.github/workflows/repo-own-audits.yml@v1",
    "$/.github/workflows/repo-own-audits.yaml",
    "o/r/.github/workflows/repo-own-audits.yml@v1",
    "$/.github/workflows/own-audits.yml",
])
JOBS = st.one_of(
    drawn.built(drawn.steps(commands=COMMANDS)),
    drawn.built(drawn.steps(commands=COMMANDS)),
    drawn.called(CALLS),
)


def collects(workflow: Workflow) -> bool:
    """Say whether a job calls the canon's collector.

    Returns:
        True when one does, in the canon's own spelling or another's.

    """
    canon = f"{CANON}/.github/workflows/repo-own-audits.yml@"
    return any(
        used.reference.startswith((canon, "$/.github/workflows/repo-own-audits.y"))
        for used in workflow.uses
    )


def started(workflow: Workflow) -> set[str]:
    """Name the tasks a workflow's commands start.

    Returns:
        Each word a command has after `mise run`.

    """
    words = [run.text.split() for run in workflow.runs]
    return {
        task
        for text in words
        for mise, run, task in zip(text, text[1:], text[2:], strict=False)
        if (mise, run) == ("mise", "run")
    }


@given(
    own=st.sets(st.sampled_from(OWN)),
    files=st.booleans(),
    tree=st.dictionaries(
        st.sampled_from([f"{FLOWS}/a.yml", f"{FLOWS}/b.yaml"]),
        drawn.workflows(drawn.of_jobs(JOBS)),
    ),
)
def test_each_audit_a_repository_defines_is_run(
    *, own: set[str], files: bool, tree: dict[str, Workflow]
) -> None:
    """Each task no workflow runs is named, wherever the task is defined."""
    tree = dict(sorted(tree.items()))
    tasks: dict[str, str | bytes] = (
        {f"mise-tasks/{task.replace(':', '/')}": "#!/bin/sh\n" for task in own}
        if files
        else {
            "mise.toml": prop_toml.written({"tasks": dict.fromkeys(own, "true")}),
        }
    )
    flows = {name: held.source for name, held in tree.items()}
    with trees.standing({**tasks, **flows}):
        said = ended(TASK, lambda: audit_scheduled.main([]))
    names = sorted(own)
    ran = {task for held in tree.values() for task in started(held)}
    missing = [task for task in names if task not in ran]
    count = f"{TASK}: {len(names)} repo-defined audit task(s), "
    if not names:
        clean = f"{TASK}: this repository defines no audit:* of its own\n"
        assert said == (0, clean, "")
    elif not tree:
        assert (said.status, said.out) == (1, "")
        assert decoded.lines(said.err)[1 : len(names) + 1] == [
            f"    {t}" for t in names
        ]
    elif any(map(collects, tree.values())):
        assert said == (0, f"{count}collected by repo-own-audits.yml\n", "")
    elif missing:
        head = "repo-defined audit task(s) no workflow runs"
        assert (said.status, said.out) == (1, "")
        assert decoded.lines(said.err)[0] == f"{TASK}: {head}: {' '.join(missing)}"
    else:
        assert said == (0, f"{count}each run by a workflow here\n", "")


@functools.cache
def audits() -> dict[str, list[str]]:
    """Read how a workflow starts each of the belt's audits.

    Returns:
        The spellings of each, by its name, sorted.

    """
    return audit_scheduled.belt_starts()


@given(st.data())
def test_each_audit_the_belt_defines_is_run(data: st.DataObject) -> None:
    """By its name or its command; one that is not is named."""
    tasks = data.draw(st.sets(st.sampled_from(list(audits())), max_size=3))
    commands = [
        data.draw(st.sampled_from(starts)) + data.draw(st.sampled_from(["", " --x"]))
        for task, starts in audits().items()
        if task not in tasks
    ]
    # A longer name is no start of the task.
    commands += [f"{start}-x" for task in tasks for start in audits()[task]]
    steps: list[object] = [{"run": command} for command in commands]
    flow = json.dumps({"jobs": {"a": {"steps": steps}}})
    with trees.standing({audit_scheduled.BELT: "", f"{FLOWS}/a.yml": flow}):
        said = ended(TASK, lambda: audit_scheduled.main([]))
    if tasks:
        assert said.status == 1
        assert decoded.lines(said.err)[0] == (
            f"{TASK}: belt audit task(s) no workflow ever runs:"
            f" {' '.join(sorted(tasks))}"
        )
    else:
        assert (said.status, said.err) == (0, "")
        assert f"{len(audits())} belt audit task(s), every one" in said.out


@given(drawn.of_jobs(JOBS).flatmap(broken))
def test_any_shape_is_read_or_refused(shape: object) -> None:
    """Never a traceback, and a refusal names the file."""
    with trees.standing({f"{FLOWS}/a.yml": json.dumps(shape)}):
        said = ended(TASK, lambda: audit_scheduled.main([]))
    assert said.status == 0 or f"{FLOWS}/a.yml" in said.err
