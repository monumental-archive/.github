"""embedded_shell.py's rewrite of `run:` blocks, on files nobody wrote.

The property of `test_embedded_shell.py`'s fixed rows (#1555, #1846),
over the workflows of tests/support/prop_workflows.py.

- Round trip (T): `rewritten`, whatever the formatter answers for each
  script, puts back every literal block it changes and leaves alone one it
  gives back as it was or cannot parse, every other value, and every line
  outside the blocks. A line of blanks in a rewritten block is left empty.

- V: the lint names each script shfmt would write another way, on its line,
  and each `disable=` directive; after the fixer no literal block is one
  of them, and a second run of it changes nothing.
- R: whatever shfmt answers is read, or refused by the file it was asked of.
- R: a file of any shape is judged or refused by its name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import functools
import json
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import embedded_shell as es
from belt import run_values
from belt.shell import DISABLE
from tests.support import prop_workflows as drawn
from tests.support import trees
from tests.support.answering import Answer, answering
from tests.support.ended import ended
from tests.support.prop_damaged import broken
from tests.support.prop_workflows import workflows

if TYPE_CHECKING:
    from collections.abc import Callable

    from tests.support.answering import Call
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
    # A block that is not where the parser says is left to the lint.
    moved = [""] * len(lines)
    assert es.rewritten(moved, found, formatter(answers)) == (0, moved)


FLOW = ".github/workflows/a.yml"
# Scripts by whether shfmt writes them as they are; None is one it cannot
# parse, or a value that is no script to it.
SCRIPTS: dict[str, bool | None] = {
    "echo a": True,
    "if true; then\n  echo a\nfi": True,
    "echo  a": False,
    "if true;then echo a;fi": False,
    "\n\nif true;then\n    echo a\nfi": False,
    "if true; then": None,
    "# shellcheck disable=SC2086\necho a": True,
}
FILES = workflows(
    drawn.of_jobs(
        drawn.built(
            drawn.steps(
                commands=st.tuples(
                    st.sampled_from(list(SCRIPTS)), st.sampled_from(["", "\n", "\n\n"])
                ).map("".join)
            )
        )
    )
)


def judged(run: run_values.Run) -> bool:
    """Say whether the lint names a value for its form.

    Returns:
        True for a script not in a folded block that shfmt writes another way.

    """
    return run.style != run_values.FOLDED and SCRIPTS[run.text.rstrip("\n")] is False


def scripts(runs: list[run_values.Run]) -> list[run_values.Run]:
    """List the values the lint judges, of those given in file order.

    Returns:
        Each that runs under bash or sh, an alias only where no value above
        it is the same script under the same shell.

    """
    found: list[run_values.Run] = []
    for run in runs:
        above = any((one.text, one.shell) == (run.text, run.shell) for one in found)
        if run_values.shell_family(run) and not (run.alias and above):
            found.append(run)
    return found


@given(FILES)
def test_the_fixer_leaves_nothing_it_can_write(workflow: Workflow) -> None:
    """Each finding by its line, then what is left when the blocks are written.

    A block written writes each alias of it too. An alias of another value is
    judged once the block above it that held the same script no longer does.
    """
    runs = list(run_values.runs_from(workflow.lines, workflow.runs))
    found = scripts(runs)
    bad = [run for run in found if judged(run)]
    blocks = [run for run in bad if run.style == run_values.LITERAL]
    written = {run.line for run in blocks}
    others = [
        run
        for run, origin in zip(runs, workflow.origins, strict=True)
        if origin not in written
    ]
    kept = [run for run in scripts(others) if judged(run)]
    disabled = [run for run in found if "disable=" in run.text]
    with trees.standing({FLOW: workflow.source}) as root:
        first = ended("lint:shell-embedded", lambda: es.main([]))
        fixed = ended("fix:shell-embedded", lambda: es.main(["--write"]))
        after = (root / FLOW).read_bytes()
        again = ended("fix:shell-embedded", lambda: es.main(["--write"]))
        last = ended("lint:shell-embedded", lambda: es.main([]))
        assert (root / FLOW).read_bytes() == after
    for said, left in ((first, bad), (last, kept)):
        assert said.status == int(bool(left or disabled))
        assert said.err.count(DISABLE) == len(disabled)
        assert said.err.count("is not shfmt-formatted") == len(left)
    for run in blocks:
        assert f"{FLOW}:{run.line + 1}: run: block is not" in first.err
    count = "embedded-shell: reformatted {} run: block(s)\n"
    assert fixed == (0, count.format(len(blocks)), "")
    assert again == (0, count.format(0), "")
    if not blocks:
        assert after == workflow.source


SOURCE = "echo  a\n"
ANSWERS = (
    st.binary(max_size=12)
    | st.text(max_size=12).map(str.encode)
    | st.just(f"#!/usr/bin/env bash\n{SOURCE}".encode())
)


@given(st.sampled_from([0, 0, 0, 1]), ANSWERS)
def test_whatever_shfmt_answers_is_read_or_refused(status: int, out: bytes) -> None:
    """Not UTF-8, it is refused by the file, which is left as it was."""

    def answer(call: Call) -> Answer:
        # The other call asks for a script's comments: it parses none.
        return Answer(status, out) if call.argv[-1] == "-" else Answer(1)

    flow = "jobs:\n  a:\n    steps:\n      - run: |\n          echo  a\n"
    with (
        trees.standing({FLOW: flow}) as root,
        answering(answer, real=["git", "yq"]),
    ):
        first = ended("lint:shell-embedded", lambda: es.main([]))
        fixed = ended("fix:shell-embedded", lambda: es.main(["--write"]))
        after = (root / FLOW).read_text()
    try:
        script = out.decode().replace("\r\n", "\n").partition("\n")[2]
    except UnicodeDecodeError:
        script = None
    if status == 0 and script is None:
        assert f"{FLOW}: what shfmt wrote is not UTF-8" in first.err
        assert f"{FLOW}: what shfmt wrote is not UTF-8" in fixed.err
        assert (first.status, fixed.status, after) == (1, 1, flow)
        return
    changed = status == 0 and script != SOURCE
    assert (first.status, fixed.status) == (int(changed), 0)
    assert f"reformatted {int(changed)} run: block(s)" in fixed.out
    assert (after == flow) or changed


@given(st.none() | drawn.DOCUMENT.flatmap(broken).map(json.dumps))
def test_any_shape_is_judged_or_refused(shape: str | None) -> None:
    """Never a traceback, by either half, and a finding names the file."""
    with trees.standing({} if shape is None else {FLOW: shape}):
        for argv in ([], ["--write"]):
            said = ended("lint:shell-embedded", functools.partial(es.main, argv))
            assert said.status == 0 or FLOW in said.err
