"""lint:task-shell: task shell lives in files of at most 15 lines (#1544).

The ceiling on `run:` blocks, held on the second place shell lives, a
mise task's file: one number, its lines told by the same counter
(belt/shell_ceiling.py), and no list excuses a file over it (#3097).
Task shell lives in files (#2189): a stanza names its body with
`file =`, and a file in one of mise's own task directories is a task by
its path. A `run` holds no shell: it is absent, or a list whose every
entry is a task reference (`{ task = "name" }`), the sequence mise runs
in one process. Every task file opens one way, the bash
shebang then strict mode, so no task runs under the machine's `sh` and
lint:shell, which finds shell by its shebang, reads them all (#3114).
And no task executes `mise run` unanswered (#764), but for `mise run
belt`, the way to the belt's Python (#3459).

And no task sets a variable it then loses (#3609). A `mise run` in a task,
`mise run belt` too, prepares another task and gives it the project's
`[env]` afresh, so a name both the task and `[env]` set reaches the
command as `[env]` has it, and nothing says so. `[env]` is that of each
tracked config and of every file it includes, the belt's own among them,
which mise merges into it (#3621). This is a guard: the shape is mise's.
The value belongs on the command, `mise run belt -- measured env NAME=value
<command>`.

And no comment opens as a directive (#3969). mise takes a line for one by how
it opens, whatever follows the word, so a comment that wraps in front of
`MISE_TASK_DIR` has mise warn of an invalid usage spec whenever the task
starts. This is a guard too: the shape is mise's, and where a comment wraps
is nobody's decision. A directive is written with its word directly after the
`#`, `#MISE <key>=<value>` or `#USAGE <declaration>`, which no comment's wrap
makes: a comment is written with a space there.

What a task runs is read from shfmt's parse (belt/shell_tree.py), so a file
shfmt cannot parse is red in its words.

Every mise config by name and every file in a task directory, tracked
only, none under vendor/, read by belt/mise_config.py. None tracked is
a clean skip.
"""

import argparse
import itertools
import re
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import decoded, findings, mise_config, shell_tree, tracked, workflow_command
from belt.shell_ceiling import CEILING, counted
from belt.skipped import skipped
from belt.tree import ROOT

if TYPE_CHECKING:
    from collections.abc import Iterator

# The task-shell selection: every mise config by name, and every file in
# a task directory, none under vendor/.
TASK_SHELL = (
    ":!vendor/**",
    "*mise.toml",
    "*mise.*.toml",
    "*mise/config.toml",
    "*mise/config.*.toml",
    "*mise/conf.d/*.toml",
    "*mise-tasks/*",
    "*mise/tasks/*",
)
# The line every task file starts with (#2189): the shell it runs under,
# and what lint:shell finds it by.
SHEBANG = "#!/usr/bin/env bash"
# The strict-mode line every task file opens with (#2189). It replaced
# the `[task_config] shell` pin's flags, which the ceiling never
# counted, so a leading one is not counted either; anywhere else it is
# a line like any other.
STRICT = "set -euo pipefail"
# A line mise takes for a directive, by how it opens alone: the pattern of
# `scan_usage_comments` in mise's src/task/usage_script.rs, at 2026.12.22.
TAKEN = re.compile(r"^(?:#|//|::|--)\s*(?:(USAGE|MISE)|\[(USAGE|MISE)\])(.*)$")
# How the canon writes the two kinds. What a declaration of a task's arguments
# says is mise's to judge; a setting is a key and its value in TOML.
DECLARATION = "#USAGE "
WORD = "#MISE "
KEYED = re.compile(WORD + r"""[\w"'][^=]*=""")
# The commands that run the command given them: `mise run` behind one is run.
RUNNERS = frozenset({"command", "env", "exec", "nohup"})
# The marker that answers for an invocation, `capability-boundary:`-shaped:
# absolute by default, and every exception a named, lintable reason. An
# empty marker is not a marker — the reason is the whole point.
NESTED_MARKER_RE = re.compile(r".*\bnested-mise:\s*\S")


class TaskBody(NamedTuple):
    """One task's shell: the file it runs, and its text."""

    config: str  # the declaring config, or the task file for an undeclared one
    name: str
    file: Path
    source: str
    env: frozenset[str] = frozenset()  # the names the task's own `env` sets


def shell_in_run(run: object) -> bool:
    """Say whether a task's `run` holds shell.

    Returns:
        True for a string, or a list holding anything but a task
        reference.

    """
    if run is None:
        return False
    if not decoded.is_array(run):
        return True
    return not all(
        decoded.is_object(step) and isinstance(step.get("task"), str) for step in run
    )


def task_weight(source: str) -> int:
    """Count a task file's lines that are neither blank nor a comment.

    The leading `set -euo pipefail` is not counted: it is the pin's
    flags, moved into the file (#2189).

    Returns:
        The number the ceiling is held against.

    """
    lines = [x for x in decoded.lines(source) if counted(x)]
    if lines and lines[0].strip() == STRICT:
        lines = lines[1:]
    return len(lines)


def task_bodies(
    tasks: list[mise_config.DeclaredTask],
) -> tuple[list[TaskBody], list[str]]:
    """Read each declared task's shell.

    A body that does not read is not a config's refusal: it ends the
    command.

    Returns:
        Each body, and a finding for each `run` that holds shell and each
        `file` that names nothing.

    """
    bodies: list[TaskBody] = []
    red: list[str] = []
    for task in tasks:
        at = f"{task.config}: task '{task.name}'"
        if shell_in_run(task.definition.get("run")):
            red.append(
                f"{at} carries shell in `run` — move it to an "
                "executable file and name it with `file =` (a `run` may only "
                "list task references, #2189)"
            )
        if isinstance(task.file, Path):
            source = decoded.text_file(task.file)
            own = task.definition.get("env")
            env = frozenset(own if decoded.is_object(own) else ())
            bodies.append(TaskBody(task.config, task.name, task.file, source, env))
        elif task.file is not None:
            red.append(f"{at}: {task.file}")
    return bodies, red


class MiseRun(NamedTuple):
    """One `mise run` a task executes."""

    line: int  # where its `mise` stands
    command: int  # where the command it is starts
    belt: bool  # `mise run belt`, the way to the belt's Python (#3459)
    names: list[str]  # the variables set in front of it


def in_front(word: shell_tree.Word) -> bool:
    """Say whether a word may stand before the command it is part of.

    Returns:
        True for one of RUNNERS, and for the `NAME=value` `env` takes.

    """
    return word.text in RUNNERS or "=" in word.text


def mise_runs(script: shell_tree.Script) -> Iterator[MiseRun]:
    """Find every `mise run` a script EXECUTES, `mise run belt` included.

    Executed, not merely written: a remedy a task echoes to a human MAY
    say "run mise run fix:x", and lint:audit-scheduled greps the workflows
    for that very string. Both are words of another command.

    Yields:
        Each, as shfmt's tree has them.

    """
    for command in script.commands:
        front = list(itertools.takewhile(in_front, command.words))
        words = command.words[len(front) :]
        said = [word.text for word in words]
        if said[:2] == ["mise", "run"]:
            belt = said[2:3] == ["belt"]
            given = [w.text.partition("=")[0] for w in front if "=" in w.text]
            names = [*command.assigned, *given]
            yield MiseRun(words[0].line, command.line, belt, names)


def excused(run: MiseRun, comments: dict[int, shell_tree.Comment]) -> bool:
    """Say whether a marker answers for an invocation.

    On its own line, or anywhere in the run of comment lines directly
    above the command — which is where a reason long enough to BE a reason
    fits. A blank line or any code between the two ends the block: a marker
    must sit against the thing it excuses, or it becomes a comment about
    something else.

    Returns:
        True when a `# nested-mise: <reason>` marker covers it.

    """
    block = itertools.takewhile(
        lambda line: line in comments and comments[line].alone,
        itertools.count(run.command - 1, -1),
    )
    return any(
        line in comments and NESTED_MARKER_RE.match(comments[line].text)
        for line in (run.line, *block)
    )


def parsed(
    bodies: list[TaskBody],
) -> tuple[list[tuple[TaskBody, shell_tree.Script]], list[shell_tree.UnparsedError]]:
    """Read what each task's file runs, each file once however many tasks run it.

    Returns:
        Each task beside its script, and the refusal of each file shfmt
        cannot parse, whose tasks are left out.

    """
    scripts: dict[Path, shell_tree.Script] = {}
    refused: list[shell_tree.UnparsedError] = []
    for file, source in {body.file: body.source for body in bodies}.items():
        try:
            scripts[file] = shell_tree.read(source.encode(), str(file))
        except shell_tree.UnparsedError as err:
            refused.append(err)
    return [(b, scripts[b.file]) for b in bodies if b.file in scripts], refused


def nested(tasks: list[tuple[TaskBody, shell_tree.Script]]) -> list[str]:
    """Name every task file that executes `mise run` without a marker.

    `mise run belt` is not one: that is how a repository's task starts the
    belt's Python (#3459, mise/tasks/belt), one process and no task of the
    tree's.

    The structural form of #82's lesson, which the belt had been carrying
    as a comment while three of its own tasks broke it (#764). A nested
    mise races the parallel `lint:*` fan-out `ci` runs and fails to
    resolve its own lockfile; the task that does it is usually a lint
    reaching for its own `fix:` half, and the red it produces names no
    finding, which is the least debuggable failure a gate can produce.

    The remedy is a derivation both halves invoke — the `belt badges`
    pattern — or mise's own `depends`, which composes tasks without a
    second mise. Where invoking a task BY NAME is genuinely the job, the
    marker says so and stays lintable.

    Returns:
        One finding per unexcused invocation, each carrying the remedy.

    """
    return [
        f"{body.file}:{run.line}: {body.name}: the task executes `mise run` "
        "— a nested mise races the parallel lint fan-out and cannot "
        "resolve its own lockfile, which made `mise run ci` unrunnable "
        "locally (#82). Share the step as a script both tasks invoke, "
        "or compose with `depends = [...]`; if dispatching by name is "
        "the job, answer for it with a `# nested-mise: <why>` comment "
        "on or above the line."
        for body, script in tasks
        for run in mise_runs(script)
        if not run.belt and not excused(run, script.comments)
    ]


def config_env(config: str) -> list[tuple[str, str]]:
    """Read the names a config's `[env]` holds, its own and what it includes.

    `_` is no name: mise keeps its directives there. A file of the belt's is
    said by its path in the belt's tree.

    Returns:
        Each name, beside the file that sets it, as a finding says it.

    """
    own = Path(config)
    files = [(own, config)]
    for file in mise_config.included(own):
        path = file.relative_to(ROOT) if file.is_relative_to(ROOT) else file
        files.append((file, f"{path} (included by {config})"))
    return [
        (name, said)
        for file, said in files
        for name in mise_config.read(file).env
        if name != "_"
    ]


def variables(
    configs: list[str],
) -> tuple[dict[str, list[str]], list[decoded.UndecodableError]]:
    """Read the names the configs' `[env]` set.

    Returns:
        Each name and the files that set it, and the refusal of each config
        whose includes do not read.

    """
    found: dict[str, list[str]] = {}
    refused: list[decoded.UndecodableError] = []
    for config in configs:
        try:
            named = config_env(config)
        except decoded.UndecodableError as err:
            refused.append(err)
            continue
        for name, said in named:
            found.setdefault(name, []).append(said)
    return found, refused


def lost(
    tasks: list[tuple[TaskBody, shell_tree.Script]], env: dict[str, list[str]]
) -> list[str]:
    """Name every variable a task sets and loses at its `mise run` (#3609).

    `env` is what `variables` read.

    Returns:
        One finding per task and variable, each carrying the remedy.

    """
    started = (
        (body, script.exports, runs)
        for body, script in tasks
        if (runs := list(mise_runs(script)))
    )
    return [
        f"{body.file}: {body.name}: the task sets {name} and starts `mise run`, which"
        f" gives its task the {name} of [env] in {', '.join(env[name])}, so the"
        " task's own value is lost. Put it on the command: `mise run belt --"
        f' measured env {name}=<value> <command>` (CONTRIBUTING.md, "Coverage comes'
        ' from the one test run")'
        for body, exports, runs in started
        for name in sorted(
            body.env.union(exports, *(run.names for run in runs)) & env.keys()
        )
    ]


def opens(source: str) -> bool:
    """Say whether a task file opens as every one does (#2189).

    Returns:
        True when line 1 is the shebang, and the first line after it that
        is neither blank nor a comment is strict mode.

    """
    rest = iter(decoded.lines(source))
    return next(rest, None) == SHEBANG and next(filter(counted, rest), None) == STRICT


def unopened(bodies: list[TaskBody]) -> list[str]:
    """Name every task file that opens any other way (#3114).

    Returns:
        One finding per file, however many tasks run it.

    """
    files = {body.file for body in bodies if not opens(body.source)}
    return [
        f"{file}: a task file opens `{SHEBANG}` then `{STRICT}` (#2189)"
        for file in sorted(files)
    ]


def is_toml(text: str) -> bool:
    """Say whether a text is a TOML document.

    Returns:
        True when it decodes.

    """
    try:
        decoded.load_toml(text.encode())
    except decoded.UndecodableError:
        return False
    return True


def directive(lines: list[str]) -> int | None:
    """Count the lines of the directive the first line opens.

    A declaration stands on one. A setting's value may stand on several, each
    opening with the word, as mise reads an array.

    Returns:
        How many; None where the line opens none the canon writes, or no
        line completes its value.

    """
    if lines[0].startswith(DECLARATION):
        return 1
    if not KEYED.match(lines[0]):
        return None
    said = itertools.takewhile(lambda line: line.startswith(WORD), lines)
    texts = itertools.accumulate(
        (line.removeprefix(WORD) for line in said), "{}\n{}".format
    )
    return next((n for n, text in enumerate(texts, 1) if is_toml(text)), None)


def misread(source: str) -> list[int]:
    """Find the lines mise takes for a directive that are not written as one.

    Returns:
        The number of each, from 1.

    """
    lines = decoded.lines(source)
    found: list[int] = []
    at = 0
    while at < len(lines):
        held = directive(lines[at:])
        if held is None and TAKEN.match(lines[at]):
            found.append(at + 1)
        at += held or 1
    return found


def undirected(sources: dict[Path, str]) -> list[str]:
    """Name every line of a task file that mise takes for a directive (#3969).

    `sources` is each file's text.

    Returns:
        One finding per line, however many tasks run the file.

    """
    return [
        f"{file}:{line}: mise reads this line as a directive, by how it opens, and"
        " warns where it is none. Wrap the comment so that no line opens with that"
        f" word; a directive is written `{WORD}<key>=<value>` or"
        f" `{DECLARATION}<declaration>`"
        for file, source in sources.items()
        for line in misread(source)
    ]


def oversized(bodies: list[TaskBody]) -> list[str]:
    """Name every task body over the ceiling.

    Returns:
        One finding per body, naming its config, its task and its count.

    """
    weighed = ((body, task_weight(body.source)) for body in bodies)
    return [
        f"{body.config}: task '{body.name}' holds a body of {n} lines, over the "
        f"{CEILING}-line ceiling — move the logic out (CONTRIBUTING.md)"
        for body, n in weighed
        if n > CEILING
    ]


def task_ceiling(files: list[str]) -> int:
    """Run the task-shell lint.

    Red on a config that cannot be decoded, each on its own file (#2500),
    or whose includes cannot, shell in a `run`, a `file` that names nothing,
    a task file whose header does not read or that shfmt cannot parse
    (#3621), one that opens any other way than the one (#3114), a task that
    executes `mise run` unanswered (#764), a variable a task sets and loses
    at its `mise run` (#3609), a comment mise reads as a directive (#3969),
    and a body over the ceiling.

    Such a comment can be what stops its file's header from being read, so the
    files of the task directories are searched for one whatever was refused.

    Returns:
        The process exit status.

    """
    try:
        tasks, refused = mise_config.task_files(files)
    except decoded.UndecodableError as err:
        tasks, refused = [], [err]
    bodies, shaped = task_bodies(tasks)
    sources = {body.file: body.source for body in bodies} | {
        Path(f): decoded.text_file(Path(f))
        for f in files
        if not f.endswith(".toml") and mise_config.task_name(f)
    }
    unread = {refusal.subject for refusal in refused}
    env, unincluded = variables([
        f for f in files if f.endswith(".toml") and f not in unread
    ])
    scripts, unparsed = parsed(bodies)
    refusals = [*refused, *unincluded, *unparsed]
    found = [
        *shaped,
        *unopened(bodies),
        *nested(scripts),
        *lost(scripts, env),
        *undirected(sources),
        *oversized(bodies),
    ]
    for refusal in refusals:
        refusal.write()
    for line in found:
        findings.finding("", line)
    count = len(refusals) + len(found)
    if count:
        findings.finding(
            "",
            f"{count} finding(s) — task shell lives in a file that opens strict"
            f" and holds at most {CEILING} lines, no task runs `mise run`"
            " unanswered or sets a variable it loses there, and no comment opens"
            " as a directive",
        )
        return 1
    workflow_command.say(f"task-shell: every task body fits {CEILING} lines")
    return 0


def main(argv: list[str]) -> int:
    """Hold every tracked task's shell to its rules and the ceiling.

    Returns:
        The process exit status.

    """
    argparse.ArgumentParser(
        prog="belt task-shell", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = tracked.files(*TASK_SHELL)
    if not files:
        return skipped("no mise config or task file tracked")
    return task_ceiling(files)
