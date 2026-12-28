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
command as `[env]` has it, and nothing says so. This is a guard: the shape
is mise's. The value belongs on the command, `mise run belt -- measured
env NAME=value <command>`.

Every mise config by name and every file in a task directory, tracked
only, none under vendor/, read by belt/mise_config.py. None tracked is
a clean skip.
"""

import argparse
import bisect
import re
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import decoded, findings, mise_config, typed_std
from belt.shell_ceiling import CEILING, counted
from belt.skipped import skipped
from belt.tracked import tracked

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
# `mise run` as a command, `mise run belt` aside: that is how a
# repository's task starts the belt's Python (#3459, mise/tasks/belt), one
# process and no task of the tree's. And what may legally stand between it and the
# start of a command. The operators are what ends one command and begins
# the next — `$(` reaches command position through its `(` — and the
# words are the ones a command may follow while still being the command:
# an assignment prefix, and the shell keywords.
MISE_RUN_RE = re.compile(r"\bmise\s+run\b(?!\s+belt\b)")
COMMAND_BREAKS = r";&|(){}`\n"
COMMAND_BREAK_RE = re.compile(f"[{COMMAND_BREAKS}]")
ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
COMMAND_PREFIXES = frozenset(
    {
        "!",
        "if",
        "elif",
        "then",
        "else",
        "do",
        "while",
        "until",
        "exec",
        "command",
        "env",
        "time",
        "nohup",
    },
)
# Any `mise run`, `mise run belt` included: each prepares a task (#3609).
MISE_START_RE = re.compile(r"\bmise\s+run\b")
# `export`, and its arguments: all up to what ends the command.
EXPORT_RE = re.compile(rf"\bexport\b([^{COMMAND_BREAKS}]*)")
# An expansion with none inside it, `${x}` or `$(x)`: part of a word, though
# its brackets are COMMAND_BREAK_RE's.
EXPANSION_RE = re.compile(r"\$(?:\{[^{}]*\}|\([^()]*\))")
# The marker that answers for an invocation, `capability-boundary:`-shaped:
# absolute by default, and every exception a named, lintable reason. An
# empty marker is not a marker — the reason is the whole point.
NESTED_MARKER_RE = re.compile(r"#.*\bnested-mise:\s*\S")
# What may precede a `#` for it to open a comment: nothing, whitespace, or
# an operator. Inside a word (`${x#y}`, `url#frag`) it does not.
COMMENT_OPENERS = frozenset(" \t\n;&|(")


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
    lines = [x for x in source.splitlines() if counted(x)]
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


class Scanned(NamedTuple):
    """A body as bash reads it: what is code, and where its comments are."""

    text: str  # the source, quoted and commented characters blanked
    comments: list[int]  # the offset of each comment's `#`; it ends its line


def scan(source: str) -> Scanned:
    """Read a body as bash does: its quoted spans, escapes and comments.

    Quote state is carried ACROSS lines, because a body's quoted spans
    routinely are: the awk programs in this belt run to fifty lines
    inside one `'…'`. Reading line by line would end each span at the
    newline and read the program text as shell.

    The text is the same length as `source`, so an offset into it is
    an offset into the original. Its newlines are in place except an
    escaped one: a line continuation is blanked, because the two lines
    it joins are one command. So a LINE number is counted in the
    source, never here (#1332).

    Returns:
        The source with quoted and commented characters replaced by
        spaces, and where each comment's `#` is.

    """
    out: list[str] = []
    comments: list[int] = []
    quote: str | None = None
    comment = False  # pragma: no mutate -- None is falsy as False is; every read is a truth test
    chars = enumerate(source)
    for index, char in chars:
        if char == "\n":
            comment = False  # pragma: no mutate -- None is falsy as False is; every read is a truth test
            out.append(char)
        elif comment:
            out.append(" ")
        elif quote is not None:
            # A backslash escapes inside "…" and is literal inside '…'.
            if quote == '"' and char == "\\" and index + 1 < len(source):
                out.append(" ")
                next(chars)
            elif char == quote:
                quote = None
            out.append(" ")
        elif char in {"'", '"'}:
            quote = char
            out.append(" ")
        elif char == "\\" and index + 1 < len(source):
            out.append("  ")
            next(chars)
        elif char == "#" and (index == 0 or source[index - 1] in COMMENT_OPENERS):
            comment = True
            comments.append(index)
            out.append(" ")
        else:
            out.append(char)
    return Scanned("".join(out), comments)


def scrub(source: str) -> str:
    """Blank every quoted span and comment tail, preserving offsets.

    Returns:
        `scan`'s text: the source with quoted and commented characters
        replaced by spaces.

    """
    return scan(source).text


def executed(
    text: str, command: re.Pattern[str]
) -> Iterator[tuple[re.Match[str], list[str]]]:
    """Find a command where a scrubbed text EXECUTES it.

    Judged by position: all that may stand between the start of a command
    and its name is an assignment or one of COMMAND_PREFIXES.

    Yields:
        Each match, and the words in front of it.

    """
    for match in command.finditer(text):
        before = text[: match.start()]
        cut = max(
            (b.end() for b in COMMAND_BREAK_RE.finditer(before)),
            default=0,  # pragma: no mutate -- a None start slices from 0 too
        )
        head = before[cut:].split()
        if all(word in COMMAND_PREFIXES or ASSIGNMENT_RE.match(word) for word in head):
            yield match, head


def nested_runs(source: str) -> Iterator[int]:
    """Find every `mise run` one body EXECUTES, as a 0-based line index.

    Executed, not merely written: a remedy a task echoes to a human MAY
    say "run mise run fix:x", and lint:audit-scheduled greps the workflows
    for that very string. Both are quoted, so `scrub` has already removed
    them; what is left is judged by position, so `echo mise run fix:x`
    is text too and only a command is a command.

    Yields:
        The line index, within `source`, of each executed invocation.

    """
    for match, _ in executed(scrub(source), MISE_RUN_RE):
        # Counted in the source: scrub blanks a continued newline, so
        # counting there put every run after one on the line above.
        yield source[: match.start()].count("\n")


def excused(source: str, index: int) -> bool:
    """Say whether a marker answers for the invocation on line `index`.

    On the line itself, or anywhere in the run of comment lines directly
    above it — which is where a reason long enough to BE a reason fits.
    A blank line or any code between the two ends the block: a marker
    must sit against the thing it excuses, or it becomes a comment about
    something else.

    A run on a continued line is answered for at the line its command
    starts on: the marker sits above the command, not inside it.

    The body is read as `scan` reads it, the one reader of what bash
    continues and what it comments (#1872): a line continues only where
    its newline is escaped, so a line ending in an escaped space or an
    escaped backslash ends its command; and a marker is a comment, never
    text in quotes.

    Returns:
        True when a `# nested-mise: <reason>` marker covers the line.

    """
    scanned = scan(source)
    breaks = [at for at, char in enumerate(source) if char == "\n"]
    # Where each line starts: the text's start, and one past each break.
    starts = [0, *(at + 1 for at in breaks)]
    # Each comment by the line it is on: the breaks before its `#`.
    notes = {bisect.bisect_left(breaks, at): at for at in scanned.comments}

    def marked(line: int) -> bool:
        end = breaks[line] if line < len(breaks) else len(source)
        return line in notes and bool(NESTED_MARKER_RE.match(source, notes[line], end))

    def alone(line: int) -> bool:
        return line in notes and not source[starts[line] : notes[line]].strip()

    if marked(index):
        return True
    # A continued command starts on the line after the last newline bash
    # does not continue (`scan` blanks a continued one), and that is the
    # line a marker sits against (#1332).
    index = bisect.bisect_right(breaks, scanned.text[: starts[index]].rfind("\n"))
    for above in reversed(range(index)):
        if not alone(above):
            return False
        if marked(above):
            return True
    return False


def nested(bodies: list[TaskBody]) -> list[str]:
    """Name every task file that executes `mise run` without a marker.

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
    found: list[str] = []
    for body in bodies:
        for index in nested_runs(body.source):
            if excused(body.source, index):
                continue
            found.append(
                f"{body.file}:{index + 1}: {body.name}: the task executes `mise run` "
                "— a nested mise races the parallel lint fan-out and cannot "
                "resolve its own lockfile, which made `mise run ci` unrunnable "
                "locally (#82). Share the step as a script both tasks invoke, "
                "or compose with `depends = [...]`; if dispatching by name is "
                "the job, answer for it with a `# nested-mise: <why>` comment "
                "on or above the line.",
            )
    return found


def shell_names(text: str) -> set[str]:
    """Name what a scrubbed body exports, or assigns in front of a `mise run`.

    Read as it is, and again with its innermost expansions taken as a part
    of the words they are in, until it has none: so a command inside `$(…)`
    is read, and so is the word that holds it.

    Returns:
        The names, and any option `export` was given.

    """
    in_front = {
        word
        for _, head in executed(text, MISE_START_RE)
        for word in head
        if ASSIGNMENT_RE.match(word)
    }
    exported = {
        word
        for match, _ in executed(text, EXPORT_RE)
        for word in typed_std.required(match, 1).split()
    }
    names = {word.partition("=")[0] for word in in_front | exported}
    outer = EXPANSION_RE.sub(
        "$",  # pragma: no mutate -- any text no variable's name holds reads alike
        text,
    )
    return names if outer == text else names | shell_names(outer)


def variables(configs: list[str]) -> dict[str, list[str]]:
    """Read the names the configs' own `[env]` set.

    `_` is no name: mise keeps its directives there.

    Returns:
        Each name, and the configs that set it.

    """
    found: dict[str, list[str]] = {}
    for config in configs:
        for name in mise_config.read(Path(config)).env:
            if name != "_":
                found.setdefault(name, []).append(config)
    return found


def lost(bodies: list[TaskBody], env: dict[str, list[str]]) -> list[str]:
    """Name every variable a task sets and loses at its `mise run` (#3609).

    `env` is what `variables` read.

    Returns:
        One finding per task and variable, each carrying the remedy.

    """
    texts = ((body, scrub(body.source)) for body in bodies)
    return [
        f"{body.file}: {body.name}: the task sets {name} and starts `mise run`, which"
        f" gives its task the {name} of [env] in {', '.join(env[name])}, so the"
        " task's own value is lost. Put it on the command: `mise run belt --"
        f' measured env {name}=<value> <command>` (CONTRIBUTING.md, "Coverage comes'
        ' from the one test run")'
        for body, text in texts
        if any(executed(text, MISE_START_RE))
        for name in sorted((body.env | shell_names(text)) & env.keys())
    ]


def opens(source: str) -> bool:
    """Say whether a task file opens as every one does (#2189).

    Returns:
        True when line 1 is the shebang, and the first line after it that
        is neither blank nor a comment is strict mode.

    """
    first, *rest = source.split("\n")
    return first == SHEBANG and next(filter(counted, rest), None) == STRICT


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
    shell in a `run`, a `file` that names nothing, a task file that opens
    any other way than the one (#3114), a task that executes `mise run`
    unanswered (#764), a variable a task sets and loses at its `mise run`
    (#3609), and a body over the ceiling.

    Returns:
        The process exit status.

    """
    tasks, refused = mise_config.task_files(files)
    bodies, shaped = task_bodies(tasks)
    unread = {refusal.subject for refusal in refused}
    env = variables([f for f in files if f.endswith(".toml") and f not in unread])
    found = [
        *shaped,
        *unopened(bodies),
        *nested(bodies),
        *lost(bodies, env),
        *oversized(bodies),
    ]
    for refusal in refused:
        refusal.write()
    for line in found:
        findings.finding("", line)
    count = len(refused) + len(found)
    if count:
        findings.finding(
            "",
            f"{count} finding(s) — task shell lives in a file that opens strict"
            f" and holds at most {CEILING} lines, and no task runs `mise run`"
            " unanswered or sets a variable it loses there",
        )
        return 1
    print(f"task-shell: every task body fits {CEILING} lines")
    return 0


def main(argv: list[str]) -> int:
    """Hold every tracked task's shell to its rules and the ceiling.

    Returns:
        The process exit status.

    """
    argparse.ArgumentParser(
        prog="belt task-shell", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    files = tracked(*TASK_SHELL)
    if not files:
        return skipped("no mise config or task file tracked")
    return task_ceiling(files)
