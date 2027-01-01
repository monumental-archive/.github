"""task_shell.py's reading of a body, on shell nobody wrote.

- `mise_runs` finds exactly the runs a body executes, by their line in the
  source: one standing as its own command or in a substitution, quoted or
  not, never one a string says, nor one continued onto the line before as
  an argument (#1332, #3621).
- `read` ends on any text in a script or in shfmt's own refusal.
- `shell_in_run` holds a `run` of any shape to a list of task references.
- `task_weight` and `opens` read a file by its lines: its opening is the
  shebang and strict mode, whatever comments stand between, and its weight
  is every other line that is neither blank nor a comment.
- `excused` takes a marker on the run's own line or in the comment lines
  against its command, and nowhere else.
- `misread` finds a comment that opens as mise's directives do, whatever it
  says, and passes over a directive written as the canon writes one, and over
  any other comment.
- `main` names each fault a tree's tasks were given, and no other; any
  config at all is a verdict or a refusal.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import re

from hypothesis import assume, example, given
from hypothesis import strategies as st

from belt import decoded, shell_tree, task_shell
from tests.support import prop_toml, trees
from tests.support.ended import ended

# Shell-shaped text: the characters bash treats specially, plus ordinary
# ones, so quotes, escapes, substitutions and comments open and close at
# random.
SHELL_TEXT = st.text(alphabet="ab $=#'\"`\\\n\r\t;&|(){}<", max_size=200)


# A filler word that is never a command prefix or an assignment, so a
# line of them is a command that is not `mise`.
WORD = st.from_regex(r"x[a-z]{0,6}", fullmatch=True)


RUN = "mise run fix:x"


# A line that executes RUN wherever it stands, for its substitution.
SUBSTITUTED = [f'xa "$({RUN})"', f"xa $({RUN})", f'xa "b `{RUN}`"']


# A line that only says it.
SAID = [f'xa "{RUN}"', f"xa '$({RUN})'", f"xa {RUN}", f"# {RUN}"]


def filler(words: list[str], *, continued: bool) -> str:
    """Join filler words, continued onto the next line when asked.

    Returns:
        The line.

    """
    return " ".join(words) + (" \\" if continued and words else "")


WORDS: st.SearchStrategy[list[str]] = st.lists(WORD, max_size=4)


FILLER = st.builds(filler, WORDS, continued=st.booleans())


LINE = st.one_of(FILLER, st.sampled_from([RUN, *SUBSTITUTED, *SAID]))


# Two runs a continued line hides, or does not.
HIDDEN_RUN: list[str] = ["xa \\", "xb", RUN]


CONTINUED_RUN: list[str] = ["xa \\", RUN]


# Every executed `mise run`, on the line it is written on.
@given(st.lists(LINE, max_size=12))
@example(HIDDEN_RUN)
@example(CONTINUED_RUN)
def test_exactly_the_executed_lines(lines: list[str]) -> None:
    """A run is executed unless the line before continues onto it."""
    script = shell_tree.read(("\n".join(lines) + "\n").encode(), "x")
    expected = [
        at
        for at, line in enumerate(lines, 1)
        if line in SUBSTITUTED
        or (line == RUN and not (at > 1 and lines[at - 2].endswith("\\")))
    ]
    assert [run.line for run in task_shell.mise_runs(script)] == expected


@given(SHELL_TEXT)
@example('x="$(a\\\nb)" # c')
def test_any_text_is_read_or_refused_by_name(source: str) -> None:
    """Every line it says is one of the text's; any other end is a refusal."""
    with contextlib.suppress(shell_tree.UnparsedError):
        script = shell_tree.read(source.encode(), "x")
        said = {c.line for c in script.commands} | script.comments.keys()
        assert said <= set(range(1, source.count("\n") + 2))


REFERENCE: st.SearchStrategy[object] = st.fixed_dictionaries({
    "task": st.text(max_size=5)
})


@given(st.none() | prop_toml.VALUE | st.lists(REFERENCE | prop_toml.VALUE, max_size=3))
def test_a_run_holds_no_shell_only_as_a_list_of_references(run: object) -> None:
    """Absent holds none, and so does an empty list."""
    steps = run if decoded.is_array(run) else [run]
    references = [
        decoded.is_object(step) and isinstance(step.get("task"), str) for step in steps
    ]
    free = run is None or (decoded.is_array(run) and all(references))
    assert task_shell.shell_in_run(run) == (not free)


# A task file's lines, by what each is.
FREE = st.sampled_from(["", "   ", "# a note", "  # set -euo pipefail"])
CODE = st.sampled_from(["true", "  echo '# x'", "set -eu", "set -euo pipefail"])
STRICT = "set -euo pipefail"
SHEBANG = "#!/usr/bin/env bash"


@given(st.lists(FREE, max_size=3), st.none() | st.just(STRICT), st.lists(FREE | CODE))
def test_a_body_weighs_its_code_and_not_its_opening(
    above: list[str], strict: str | None, below: list[str]
) -> None:
    """One strict line that leads the code is the opening, and no later one."""
    code = [line for line in below if line.strip() and line.strip()[0] != "#"]
    source = "\n".join([SHEBANG, *above, *([strict] if strict else []), *below])
    leads = strict is None and code[:1] == [STRICT]
    assert task_shell.task_weight(source) == len(code) - leads
    assert task_shell.opens(source) == (strict is not None or leads)


@given(st.text(max_size=20), st.lists(FREE | CODE, max_size=3))
def test_any_other_first_line_does_not_open(first: str, rest: list[str]) -> None:
    """The shebang whole, and on line 1."""
    source = "\n".join([first, STRICT, *rest])
    assert task_shell.opens(source) == (first == SHEBANG)


# A line's text: no newline, which would end it.
SAYING = st.text(st.characters(exclude_characters="\n", codec="utf-8"), max_size=20)
TAKEN = st.from_regex(
    r"(#|//|::|--)[ \t]{0,3}(MISE|USAGE|\[MISE\]|\[USAGE\])", fullmatch=True
)
CLEAR = st.sampled_from(["# a ", "# `MISE", "## MISE", " # MISE", "# [MISE ", "true #"])


@given(
    st.data(),
    st.lists(st.sampled_from(["taken", "clear", "directive", "array", "usage"])),
)
def test_a_comment_is_misread_by_how_it_opens(
    data: st.DataObject, kinds: list[str]
) -> None:
    """Whatever it goes on to say; and a directive's own lines never are."""
    lines: list[str] = []
    expected: list[int] = []
    for kind in kinds:
        if kind == "taken":
            lines.append(data.draw(TAKEN) + " " + data.draw(SAYING))
            # Either of these is how the canon writes a directive.
            assume(not re.match(r"#USAGE |#MISE .*=", lines[-1]))
            expected.append(len(lines))
        elif kind == "clear":
            lines.append(data.draw(CLEAR) + data.draw(SAYING))
        elif kind == "usage":
            lines.append("#USAGE " + data.draw(SAYING))
        elif kind == "array":
            items = data.draw(st.lists(st.text(max_size=5), max_size=3))
            said = [f"#MISE   {prop_toml.string(item)}," for item in items]
            lines += ["#MISE depends=[", *said, "#MISE ]"]
        else:
            table = data.draw(prop_toml.document("depends", "env", size=3))
            written = prop_toml.written(table).split("\n")[:-1]
            lines += [f"#MISE {line}" for line in written]
    assert task_shell.misread("\n".join(lines)) == expected


MARKER = " nested-mise: the job"
COMMENTS = st.dictionaries(
    st.integers(1, 8),
    st.builds(
        shell_tree.Comment,
        st.sampled_from([MARKER, " a note", " nested-mise:", " nested-mise:  "]),
        st.booleans(),
    ),
)


@given(COMMENTS, st.integers(1, 8), st.integers(0, 2))
def test_a_marker_excuses_only_against_what_it_is_for(
    comments: dict[int, shell_tree.Comment], command: int, below: int
) -> None:
    """On the run's line, or in the unbroken comment lines above its command."""
    run = task_shell.MiseRun(command + below, command, belt=False, names=[])
    near = [run.line]
    line = command - 1
    while line in comments and comments[line].alone:
        near.append(line)
        line -= 1
    marked = any(at in comments and comments[at].text == MARKER for at in near)
    assert bool(task_shell.excused(run, comments)) == marked


# What can be wrong with one task, and the words its finding has.
FAULTS = {
    "shell in run": "carries shell in `run`",
    "no file": "is not a file",
    "unopened": "a task file opens `",
    "nested": "the task executes `mise run`",
    "lost": "the task sets X and starts `mise run`",
    "misread": "mise reads this line as a directive",
    "oversized": "holds a body of 16 lines",
    "unparsed": "`if` must be followed by a statement list",
}

# The lines a task's file has past its own where a fault is in its shell.
ADDED = {
    "nested": ["mise run y"],
    "misread": ["# MISE_TASK_DIR names it"],
    "oversized": ["true"] * 15,
    "unparsed": ["if"],
}


def planting(faults: list[str]) -> dict[str, str]:
    """Write a tree of one task for each fault, and one with none.

    Returns:
        Each file's text by its path.

    """
    tasks: dict[str, object] = {}
    files: dict[str, str] = {}
    for n, fault in enumerate(["", *faults]):
        lines = [STRICT, "mise run belt -- x", *ADDED.get(fault, [])]
        task: dict[str, object] = {"file": f"mise-tasks/t{n}"}
        if fault == "shell in run":
            task = {"run": ["true"]}
        elif fault == "no file":
            task["file"] = f"mise-tasks/none{n}"
        elif fault == "unopened":
            lines[0] = "set -eu"
        elif fault == "lost":
            task["env"] = {"X": "1", "Y": "1"}
        tasks[f"t{n}"] = task
        if fault not in {"shell in run", "no file"}:
            files[f"mise-tasks/t{n}"] = "\n".join([SHEBANG, *lines, ""])
    return {
        "mise.toml": prop_toml.written({"tasks": tasks, "env": {"X": "0", "Z": "0"}}),
        **files,
    }


@given(st.lists(st.sampled_from(sorted(FAULTS)), max_size=2))
def test_each_fault_of_a_trees_tasks_is_named(faults: list[str]) -> None:
    """One finding for each, and the count of them last."""
    with trees.standing(planting(faults)):
        status, out, err = ended("lint:task-shell", lambda: task_shell.main([]))
    if not faults:
        assert (status, out, err) == (
            0,
            "task-shell: every task body fits 15 lines\n",
            "",
        )
        return
    assert (status, out) == (1, "")
    for fault in faults:
        assert err.count(FAULTS[fault]) >= faults.count(fault), err
    assert f"lint:task-shell: {len(faults)} finding(s) — " in err


@given(st.from_regex(r"[a-z]{0,5}", fullmatch=True))
def test_nothing_tracked_is_a_skip(name: str) -> None:
    """Whatever else the tree holds."""
    with trees.standing({f"x{name}": ""}):
        status, out, err = ended("lint:task-shell", lambda: task_shell.main([]))
    skip = "lint:task-shell: no mise config or task file tracked, skipped\n"
    assert (status, out, err) == (0, skip, "")


BELT = "git::https://github.com/o/c.git//mise/include/base.toml?ref=x"


@given(prop_toml.document("tasks", "include", "env"))
@example({"include": [BELT]})
@example({"include": ["gone.toml"]})
def test_any_config_is_a_verdict_or_a_refusal_by_file(doc: dict[str, object]) -> None:
    """An `include` that is not there is one."""
    with trees.standing({"mise.toml": prop_toml.written(doc)}):
        status, _, err = ended("lint:task-shell", lambda: task_shell.main([]))
    assert (status, bool(err)) in {(0, False), (1, True)}
