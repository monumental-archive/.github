"""The gate's install table holds every tool every gate task calls (#1410).

The gate installs only the belt tools `mise/gate-tools.toml` says the
tree needs. The cost of a list is that a lint starts calling a tool the
table does not name, or guards on a file the table's condition misses,
and the tool is absent where the lint runs. These rows move that into the
canon's own gate: for every task `ci` reaches, they read the task body
and every belt script it runs, find each belt tool it calls, find the
guard it skips on, and fail when the table lacks the tool or gives it a
condition narrower than the guard. The reading follows
`tests/repo/release/test_job_installs.py` (#1333), which holds release jobs
to the tools their steps call.

A call is a tool's command at command position (line start, after a
separator, behind `xargs` or the belt's `measured`), with quoted
literals blanked so a message naming a tool is not a call; a Python
helper calls what belt/python_runs.py reads it to call (#2037: a
literal lookup or argv head), what any belt module it imports does,
and what a belt script it hands `belt_scripts.script()` calls (#1911);
any Python helper calls python3.

A GUARD is what a task tests before its first "skipped" exit: the
pathspecs it hands `org_tracked` (mise/tracked.sh, #1986) or a `git
ls-files --error-unmatch` presence check (none at all is every file), `compgen
-G`, and `[[ -f | -d | -e ]]`. A tool called before that exit, or by a
task with no such exit, must be unconditional. A task whose file is
one command skips in the command (#2706): its guard is what the
command's `main` tests before it returns `skipped(...)`, read from its
syntax tree by `support.python_guard`, and every tool the command calls
runs past it. Reading a guard can only widen a condition, never narrow
it: an unreadable guard is "always".

The helper's rows are trees the gate meets: Go only, Rust, pgrx, a
Dockerfile, the canon's own tree, an empty tree.

GIT ENVIRONMENT IS SCRUBBED (#857): git exports `GIT_DIR` and
`GIT_INDEX_FILE` to hooks in a linked worktree, and a planted tree that
inherits them is staged into the caller's real index when the suite runs
from pre-push. Every git here runs without any `GIT_*` variable.
"""

import dataclasses
import re
import subprocess
import sys
import tempfile
from functools import cache, partial
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest

from belt import decoded, gate_tools, launcher, python_runs, selections, typed_std
from belt.release import caller_pins
from belt.tracked import tracked as git_tracked
from tests import support

if TYPE_CHECKING:
    from collections.abc import Mapping


CANON = support.CANON
# A workflow step runs the command outside mise, so its findings carry
# the command's own name, which the launcher sets (findings.task_name,
# #1934).
STEP = "gate-tools"
# A Rust repository's `test`, in the form CONTRIBUTING.md mandates
# ("Coverage comes from the one test run").
MEASURED_NEXTEST = (
    '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}"'
    " measured cargo nextest run --workspace"
)


@dataclasses.dataclass(frozen=True)
class Tree:
    """A belt the readers below read: its `mise/` and its package (#2459).

    Every reader takes the tree first, so a cached answer is keyed by
    the tree it read, and a row that plants a belt reads only that one.
    """

    belt: Path
    # The package a belt command's module is found in (#2177).
    package: Path


# The canon's own belt.
REAL = Tree(CANON / "mise", support.PACKAGE)


# What `ci` runs besides the `lint:*` wildcard (its `depends`), and the
# tasks the gate job's own steps run: the squash-message step's
# commits:check and the declared-break step's break:check (#1906).
ROOTS = (
    "coverage:check",
    "test:pgrx",
    "test:python-properties",
    "test:typescript-properties",
    "commits:check",
    "break:check",
)

# Tasks that run other tasks by a name computed at run time, and the
# prefixes they reach: lint:scaffold-assembly runs every fix:* and lint:*
# task inside a repository assembled from scaffold/. A new dynamic
# dispatch fails the coverage row until it is named here.
DISPATCH = {"lint:scaffold-assembly": ("lint:", "fix:"), "audit": ("audit:",)}

SCRIPT = re.compile(r"(?<![\w.-])([\w-]+\.(?:sh|py))\b")
SKIP = re.compile(r"\bexit 0\b")
SELECTED = re.compile(
    r"\bselections((?:\s+(?:"
    + "|".join(map(re.escape, selections.SELECTIONS))
    + r"))+)"
)


# A task, as the belt's config decodes it; and every task by name.
Task = dict[str, object]
Tasks = dict[str, Task]


def belt(tree: Tree) -> dict[str, object]:
    """Read the belt's config.

    Returns:
        mise/config.toml, decoded.

    """
    return decoded.load_toml((tree.belt / "config.toml").read_bytes())


def belt_tasks(tree: Tree) -> Tasks:
    """Read the belt's tasks.

    Returns:
        Each task of mise/config.toml by name, decoded.

    """
    tasks = decoded.as_object(belt(tree)["tasks"], "the belt's [tasks]")
    return {name: decoded.as_object(task, name) for name, task in tasks.items()}


def belt_tools(tree: Tree) -> dict[str, object]:
    """Read the belt's tool pins.

    Returns:
        mise/config.toml's [tools], decoded.

    """
    return decoded.as_object(belt(tree)["tools"], "the belt's [tools]")


def found(pattern: re.Pattern[str] | str, text: str) -> list[str]:
    """Read every match's first group, as `re.findall` gives one group.

    Returns:
        The group's text per match, "" where it took no part.

    """
    return [typed_std.group(m, 1) or "" for m in re.finditer(pattern, text)]


def body(tree: Tree, task: Task) -> str:
    """Read a task's shell: its file (#2189), or a row's planted `run`.

    Returns:
        The task file's text; else the `run` string, a list's scripts
        joined by lines, where a `{ task }` entry is a reference, not a
        script (#1667).

    """
    file = task.get("file")
    if isinstance(file, str):
        path = file.replace("{{ env.ORG_BELT_DIR }}", str(tree.belt))
        return Path(path).read_text()
    run = task.get("run", "")
    if isinstance(run, str):
        return run
    entries = decoded.as_array(run, "a task's run")
    return "\n".join(entry for entry in entries if isinstance(entry, str))


def reached(tree: Tree, name: str, tasks: Tasks) -> list[str]:
    """Name the tasks a task runs: its `depends`, and `mise run <name>`.

    Returns:
        Task names, wildcards expanded, dynamic dispatch by DISPATCH.

    """
    task = tasks[name]
    out: list[str] = []
    depends = decoded.as_array(task["depends"], name) if "depends" in task else []
    for dep in depends:
        dep_name = (
            dep
            if isinstance(dep, str)
            else decoded.as_str(decoded.as_object(dep, name).get("task", ""), name)
        )
        if dep_name.endswith("*"):
            out += [t for t in tasks if t.startswith(dep_name[:-1])]
        elif dep_name in tasks:
            out.append(dep_name)
    code = "\n".join(
        ln
        for ln in gate_tools.strip_literals(body(tree, task)).splitlines()
        if not re.match(r"\s*#", ln)
    )
    out += [t for t in found(r"mise run ([\w:-]+)", code) if t in tasks]
    return out


def closure(tree: Tree, names: list[str], tasks: Tasks) -> list[str]:
    """Name every task the given tasks reach, themselves included.

    Returns:
        Task names, each once, sorted.

    """
    todo = list(names)
    seen: set[str] = set()
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        todo += reached(tree, name, tasks)
    return sorted(seen)


def gate_tasks(tree: Tree, tasks: Tasks | None = None) -> list[str]:
    """Name every task the gate reaches.

    Returns:
        `lint:*`, ROOTS, and all they run by name, each once, sorted. A
        task a DISPATCH entry runs by a computed name runs in another
        tree, so `derivation` charges its calls to the dispatcher.

    """
    tasks = tasks if tasks is not None else belt_tasks(tree)
    return closure(
        tree, [t for t in tasks if t.startswith("lint:")] + list(ROOTS), tasks
    )


def expand(tree: Tree, text: str, seen: set[str]) -> list[tuple[str, str]]:
    """Inline every belt script a body runs, at the line that runs it.

    A function BASH_ENV delivers (`delivered`) is inlined the same way,
    once, where the command calling it ends (#2391).

    Returns:
        (kind, line) pairs in run order: kind "sh" for shell, or "py:<file>"
        for a line standing for a Python helper run there.

    """
    out: list[tuple[str, str]] = []
    pending: list[str] = []
    for line in text.splitlines():
        if re.match(r"\s*#", line):
            continue
        out.append(("sh", line))
        pending.append(line)
        names = [
            name
            for name in found(SCRIPT, gate_tools.strip_literals(line) + " " + line)
            if name.endswith(".sh") and (tree.belt / name).is_file()
        ]
        for command in support.launched(line):
            module = support.command_module(command, tree.package)
            if module is not None:
                names.append(module.relative_to(tree.package).as_posix())
        for name in names:
            if name in seen:
                continue
            seen.add(name)
            out += ran(tree, name, seen)
        # A delivered function runs where its call's whole command ends,
        # never inside a `\`-continued one, whose words would split.
        if line.endswith("\\"):
            continue
        calls = delivered_calls(tree, " ".join(c.rstrip("\\") for c in pending))
        for function in calls:
            if f"{function}()" in seen:
                continue
            seen.add(f"{function}()")
            out += expand(tree, delivered(tree)[function], seen)
        pending = []
    return out


# A function defined at the start of a line, its body to the `}` that
# closes it at the start of a line, or on one line: `name() { …; }`.
DEFINITION = re.compile(r"(?ms)^(\w+)\(\) \{\n(.*?)^\}|^(\w+)\(\) \{ (.*?); \}$")
SOURCED = re.compile(r"(?m)^\s*\.\s+\S*?([\w-]+\.sh)\b")


@cache
def delivered(tree: Tree) -> dict[str, str]:
    """Read the shell functions BASH_ENV delivers into every task's bash.

    The file `[env].BASH_ENV` names in mise/config.toml, and each belt
    script it sources with `.`, transitively: their `name() { … }`
    definitions, read rather than listed (#2391).

    Returns:
        Function name to its body.

    """
    functions: dict[str, str] = {}
    line = support.config_lines(tree.belt / "config.toml", "env", "BASH_ENV")
    todo = found(r"\{\{ env\.ORG_BELT_DIR \}\}/([\w-]+\.sh)", line["BASH_ENV"])
    read: set[str] = set()
    while todo:
        script = todo.pop()
        if script in read or not (tree.belt / script).is_file():
            continue
        read.add(script)
        text = _source(tree, script)
        todo += found(SOURCED, text)
        for m in DEFINITION.finditer(text):
            name = typed_std.group(m, 1) or typed_std.group(m, 3) or ""
            code = typed_std.group(m, 2) or typed_std.group(m, 4) or ""
            functions[name] = code
    return functions


def delivered_calls(tree: Tree, line: str) -> list[str]:
    """Name the delivered functions a shell line calls as a command.

    Returns:
        Function names, in definition order.

    """
    return [n for n in delivered(tree) if gate_tools.shell_calls(line, [n]) is not None]


def ran(tree: Tree, name: str, seen: set[str]) -> list[tuple[str, str]]:
    """Inline one belt script, already marked seen, as `expand` does.

    A Python helper stands as one "py:<file>" line, then every belt
    script it, or a belt module it imports, hands `script()`
    (belt/python_runs.py, the reader the release job installs share,
    #2037): a `*.sh` is expanded as shell, the way a body's own script
    is, and a `*.py` as a helper.

    Returns:
        (kind, line) pairs, as `expand` returns them.

    """
    if not name.endswith(".py"):
        return expand(tree, _source(tree, name), seen)
    out = [(f"py:{name}", "python3")]
    for module in belt_imports(tree, name):
        for script in python_code(tree, module).scripts:
            if script in seen or not (tree.belt / script).is_file():
                continue
            seen.add(script)
            out += ran(tree, script, seen)
    return out


@cache
def _source(tree: Tree, name: str) -> str:
    home = tree.package if name.endswith(".py") else tree.belt
    return support.source(home / name)


@cache
def python_code(tree: Tree, name: str) -> python_runs.Runs:
    """Read a belt helper through belt/python_runs.py, the one reader.

    Returns:
        What it runs: its commands, its scripts, its subprocess strings.

    """
    return python_runs.python_code(_source(tree, name), name)


@cache
def belt_imports(tree: Tree, name: str) -> list[str]:
    """Name a Python helper and every belt module it imports, transitively.

    A helper calls what a belt module it imports calls: embedded_shell.py
    reads `run:` values through workflow_yaml.py, which runs yq (#1846),
    and lint:task-shell's embedded_shell.py reads task files (#2189).

    Returns:
        File names in the belt, the helper's own first.

    """
    out = [name]
    todo = [name]
    while todo:
        for path in support.belt_modules(_source(tree, todo.pop()), tree.package):
            imported = path.relative_to(tree.package).as_posix()
            if imported not in out:
                out.append(imported)
                todo.append(imported)
    return out


def first_call(tree: Tree, lines: list[tuple[str, str]], cmds: list[str]) -> int | None:
    """Find where an expanded body first calls one of the commands.

    Returns:
        The index into `lines`, or None.

    """
    shell = "\n".join(text for _, text in lines)
    at = gate_tools.shell_calls(shell, cmds)
    for i, (kind, _) in enumerate(lines):
        if at is not None and i >= at:
            break
        if kind.startswith("py:"):
            helper = belt_imports(tree, kind[3:])
            if any(python_code(tree, f).commands & set(cmds) for f in helper):
                return i
            if "python3" in cmds:
                return i
    return at


def first_skip(lines: list[tuple[str, str]]) -> int | None:
    """Find a body's first skip: an `exit 0` a "skipped" line announces.

    Returns:
        The index into `lines`, or None.

    """
    for i, (_, text) in enumerate(lines):
        if SKIP.search(text) and any(
            "skipped" in t for _, t in lines[max(0, i - 3) : i + 1]
        ):
            return i
    return None


class Guarded(NamedTuple):
    """A body's guard: its pathspecs, the first line it holds, what runs first."""

    paths: set[str]
    # The first index into the expanded lines whose calls run only past
    # the guard; None for a body that never skips.
    after: int | None
    # The tools a command starts before its own guard, which run on
    # every tree although its line is past the shell (#2706).
    started: frozenset[str] = frozenset()


def guard(tree: Tree, text: str, lines: list[tuple[str, str]]) -> Guarded:
    """Find a body's guard: its shell's first skip, else its command's (#2706).

    A task whose file is one command skips in the command: its `main`
    tests the tracked files and returns `skipped(...)`, read by
    `support.python_guard`, following the calls on the way into the
    belt's own modules. Every line from that command's on is the
    command's own, so each runs past its guard, but for the tools the
    command starts before it. A body of more than one command is read
    by its shell alone: a command's skip ends the command, never the
    lines after it.

    Returns:
        The guard; no pathspecs and no line where the body never skips.

    """
    skip = first_skip(lines)
    if skip is not None:
        return Guarded(guard_paths(lines[: skip + 1]), skip + 1)
    if len(commands(text)) == 1:
        for at, (kind, _) in enumerate(lines):
            if kind.startswith("py:"):
                read = support.python_guard(
                    _source(tree, kind[3:]), lambda name: module_text(tree, name)
                )
                if read is not None:
                    return Guarded(set(read.paths), at, read.started)
                break
    return Guarded(set(), None)


def module_text(tree: Tree, dotted: str) -> str | None:
    """Read a belt module of the tree by its dotted name, as `_source` reads it.

    Returns:
        Its text; None for a name that is no module file of the tree.

    """
    path = tree.package.joinpath(*dotted.split(".")[1:]).with_suffix(".py")
    if not path.is_file():
        return None
    return _source(tree, path.relative_to(tree.package).as_posix())


def commands(text: str) -> list[str]:
    """List a task file's commands: its lines past the shebang and `set`.

    Returns:
        Each line that is not blank, a comment, the shebang or `set -euo
        pipefail`, in order.

    """
    return [
        line
        for line in text.splitlines()
        if line.strip()
        and not line.lstrip().startswith("#")
        and line.strip() != "set -euo pipefail"
    ]


FUNCTION = re.compile(r"^(\w+)\(\)\s*\{")


def called_only(text: str) -> str:
    """Drop the shell functions a body defines but never calls.

    A sourced library (mise/fuzz-measure-lib.sh) defines functions
    that select files; a task calls the ones it means. Read whole,
    every function's pathspecs would join every caller's guard (#2007:
    the workflow templates became a condition of lint:zizmor). A
    function counts when it is named outside every definition, or inside
    one that counts.

    Returns:
        The text with each uncalled function's definition removed.

    """
    lines = text.split("\n")
    spans: dict[str, tuple[int, int]] = {}
    for start, line in enumerate(lines):
        match = FUNCTION.match(line)
        if match is None:
            continue
        stop = start
        if not line.rstrip().endswith("}"):
            ends = [n for n in range(start + 1, len(lines)) if lines[n].rstrip() == "}"]
            stop = ends[0] if ends else len(lines) - 1
        spans[typed_std.group(match, 1) or ""] = (start, stop)
    inside = {n for start, stop in spans.values() for n in range(start, stop + 1)}
    called = {
        name
        for name in spans
        for n, line in enumerate(lines)
        if n not in inside and re.search(rf"\b{name}\b", line)
    }
    grew = True
    while grew:
        bodies = [
            line
            for name in called
            for line in lines[spans[name][0] + 1 : spans[name][1] + 1]
        ]
        more = {
            name
            for name in spans
            if name not in called and any(re.search(rf"\b{name}\b", b) for b in bodies)
        }
        called |= more
        grew = bool(more)
    dropped = {
        n
        for name, (start, stop) in spans.items()
        if name not in called
        for n in range(start, stop + 1)
    }
    return "\n".join(line for n, line in enumerate(lines) if n not in dropped)


def guard_paths(lines: list[tuple[str, str]]) -> set[str]:
    """Read the pathspecs a body tests before it may skip.

    Returns:
        The literal pathspecs; "*" where `org_tracked` lists every file.

    """
    paths: set[str] = set()
    # A `\`-continued command is one command: lint:biome's selection runs
    # onto a second line, and reading line by line lost `*.json` and the
    # rest of it (#1410: biome disabled on stele, which tracks JSON only).
    joined = re.sub(r"\\\n", " ", "\n".join(text for _, text in lines))
    joined = called_only(joined)
    for text in joined.splitlines():
        # `org_tracked() {` is the producer's definition, not a call, and
        # `org_tracked_read`'s first word is the array it fills.
        for seg in found(
            r"(?:\bgit ls-files|\borg_tracked_has\b(?!\(\))|\borg_tracked_read\s+\S+"
            r"|\borg_tracked\b(?!\(\)))"
            r"([^|)>;&]*)",
            text,
        ):
            words = [
                typed_std.group(m, 1)
                or typed_std.group(m, 2)
                or typed_std.group(m, 3)
                or ""
                for m in re.finditer(r'"([^"]*)"|\'([^\']*)\'|(\S+)', seg)
            ]
            dynamic = any("$" in w for w in words)
            kept = [w for w in words if not w.startswith(("-", ":!", "$")) and w]
            kept = [w for w in kept if "$" not in w and w != "\\"]
            every: list[str] = ["*"]
            paths.update(kept or ([] if dynamic else every))
        # A selection read through `belt selections` (#2191, #2295)
        # guards on the pathspecs belt/selections.py names for it, its
        # exclusions left out as the literal reads' are.
        for named in found(SELECTED, text):
            for selection in named.split():
                paths.update(
                    p
                    for p in selections.SELECTIONS[selection]
                    if not p.startswith(":!")
                )
        paths.update(found(r'compgen -G "([^"$]+)"', text))
        paths.update(found(r"-[fde] ([\w./-]+)", text))
    return paths


def derivation(
    tree: Tree, tasks: Tasks | None = None
) -> dict[str, list[tuple[str, str]]]:
    """Find, for every belt tool, each gate task that calls it and its guard.

    Returns:
        Belt key to (task, guard) pairs; the guard is "always" where the
        call comes before any skip, else its pathspecs joined by spaces.

    """
    tasks = tasks if tasks is not None else belt_tasks(tree)
    table = gate_tools.load_table()
    tools = belt_tools(tree)
    out: dict[str, list[tuple[str, str]]] = {key: [] for key in tools}
    gate = gate_tasks(tree, tasks)
    for name in gate:
        text = body(tree, tasks[name])
        lines = expand(tree, text, set())
        guarded = guard(tree, text, lines)
        inner: list[list[tuple[str, str]]] = []
        if name in DISPATCH:
            prefixes = DISPATCH[name]
            dispatched = closure(
                tree, [t for t in tasks if t.startswith(prefixes)], tasks
            )
            inner = [expand(tree, body(tree, tasks[t]), set()) for t in dispatched]
        for key in tools:
            cmds = gate_tools.commands(key, table.get(key, gate_tools.Row()))
            at = first_call(tree, lines, cmds)
            if at is None and any(first_call(tree, x, cmds) is not None for x in inner):
                at = len(lines)
            if at is None:
                continue
            first = at < (guarded.after or 0) or bool(set(cmds) & guarded.started)
            if guarded.after is None or first or not guarded.paths:
                out[key].append((name, "always"))
            else:
                out[key].append((name, " ".join(sorted(guarded.paths))))
    return out


def drift(
    table: dict[str, gate_tools.Row], found: dict[str, list[tuple[str, str]]]
) -> list[str]:
    """Hold the table to the derivation.

    Returns:
        One line per tool a gate task calls that the table lacks, per
        task the row does not record, and per guard its condition misses.

    """
    out = []
    for key, uses in sorted(found.items()):
        row = table.get(key)
        if row is None:
            out += [
                f"{task} calls {key}; mise/gate-tools.toml has no row"
                for task, _ in uses
            ]
            continue
        when = row.when
        for task, guard in uses:
            if task not in row.tasks:
                out.append(f"{task} calls {key}; its row does not list the task")
            if when is None:
                continue
            if guard == "always":
                out.append(
                    f"{task} calls {key} before any guard; its row must carry no `when`"
                )
                continue
            missing = sorted(set(guard.split()) - set(when))
            if missing:
                out.append(
                    f"{task} runs {key} on a tree tracking {' '.join(missing)};"
                    " its row's `when` does not install it there"
                )
    for key, row in sorted(table.items()):
        stale = sorted(set(row.tasks) - {t for t, _ in found.get(key, [])})
        out += [f"{key}: its row lists {t}, which does not call it" for t in stale]
        if row.when == () and found.get(key):
            out.append(f"{key}: its row says no gate task calls it")
    return out


# The table covers every tool every gate task calls.
def test_table_names_every_belt_tool() -> None:
    """One row per [tools] key, no more, no fewer."""
    tools = sorted(belt_tools(REAL))
    rows = sorted(gate_tools.load_table())
    assert tools == rows


def test_table_holds_the_tasks() -> None:
    """The real table against the real task bodies."""
    none: list[str] = []
    assert none == drift(gate_tools.load_table(), derivation(REAL))


# A computed task name, run by a body's shell (`mise run "$task"`) or by
# a belt module the body starts (`[mise, "run", task]`, #2191).
SHELL_DISPATCH = re.compile(r'mise run "\$\{?\w+\}?"')
PYTHON_DISPATCH = re.compile(r'"run", (?!")[\w.]+\]')


def dispatches(tree: Tree, task: Task) -> bool:
    """Say whether a task runs a task name computed at run time.

    Returns:
        True when its body, or a belt module its body runs, does.

    """
    for kind, text in expand(tree, body(tree, task), set()):
        source = _source(tree, kind.removeprefix("py:")) if kind != "sh" else text
        pattern = SHELL_DISPATCH if kind == "sh" else PYTHON_DISPATCH
        if pattern.search(source):
            return True
    return False


def test_every_dynamic_dispatch_is_named() -> None:
    """A task that runs a computed task name is in DISPATCH."""
    tasks = belt_tasks(REAL)
    dynamic = sorted(t for t in tasks if dispatches(REAL, tasks[t]))
    named = sorted(DISPATCH)
    assert named == dynamic


def test_a_new_tool_call_is_named() -> None:
    """Planted: a lint starts calling a tool the table has no row for."""
    table = gate_tools.load_table()
    del table["aqua:hadolint/hadolint"]
    assert (
        "lint:hadolint calls aqua:hadolint/hadolint; mise/gate-tools.toml has no row"
    ) in drift(table, derivation(REAL))


def test_a_narrow_condition_is_named() -> None:
    """Planted: hadolint's row forgets the `*.Dockerfile` form."""
    table = gate_tools.load_table()
    row = table["aqua:hadolint/hadolint"]
    when = tuple(w for w in row.when or () if w != "*.Dockerfile")
    table["aqua:hadolint/hadolint"] = dataclasses.replace(row, when=when)
    assert (
        "lint:hadolint runs aqua:hadolint/hadolint on a tree tracking"
        " *.Dockerfile; its row's `when` does not install it there"
    ) in drift(table, derivation(REAL))


def test_a_call_before_the_guard_is_named() -> None:
    """Planted: a task calls a conditional tool before it can skip."""
    tasks = belt_tasks(REAL)
    tasks["lint:hadolint"] = {
        "run": "hadolint --version\n" + body(REAL, tasks["lint:hadolint"])
    }
    assert (
        "lint:hadolint calls aqua:hadolint/hadolint before any guard;"
        " its row must carry no `when`"
    ) in drift(gate_tools.load_table(), derivation(REAL, tasks))


# A task file of one command (#2706), and planted commands for it.
LAUNCH = '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}"'
GUARDED = """import subprocess
from belt import selections
from belt.skipped import skipped


def main(argv: list[str]) -> int:
    files = selections.selected("dockerfiles")
    if not files:
        return skipped("no Dockerfile tracked")
    return subprocess.run(["hadolint", *files]).returncode
"""
UNGUARDED = GUARDED.replace(
    "    files =", '    subprocess.run(["hadolint", "--version"])\n    files =', 1
)
DISPATCHING = """import subprocess
from belt import tracked
from belt.skipped import skipped

SCAFFOLD = "scaffold/"


def main(argv: list[str]) -> int:
    if not tracked.tracked(SCAFFOLD):
        return skipped("no tracked scaffold/, not the canon")
    for task in argv:
        subprocess.run(["mise", "run", task])
    return 0
"""


def planted(tmp_path: Path, command: str, module: str) -> tuple[Tree, Task]:
    """Plant a command's module beside the canon's belt, and its task file.

    Returns:
        The tree, its package the planted one, and the task.

    """
    package = tmp_path / "belt"
    package.mkdir()
    (package / f"{command.replace('-', '_')}.py").write_text(module)
    text = f"#!/usr/bin/env bash\nset -euo pipefail\n{LAUNCH} {command}\n"
    return Tree(CANON / "mise", package), {"run": text}


def test_a_commands_guard_is_read_from_its_python(tmp_path: Path) -> None:
    """A task of one command skips in it: its pathspecs and its line (#2706)."""
    tree, task = planted(tmp_path, "lint-planted", GUARDED)
    text = body(tree, task)
    lines = expand(tree, text, set())
    dockerfiles = set(selections.SELECTIONS["dockerfiles"])
    assert guard(tree, text, lines) == Guarded(dockerfiles, 2)


def test_a_tool_behind_a_commands_guard_is_held_to_it(tmp_path: Path) -> None:
    """A tool started past the command's guard: no drift (#2706)."""
    tree, task = planted(tmp_path, "lint-planted", GUARDED)
    tasks = belt_tasks(REAL)
    tasks["lint:hadolint"] = task
    found = drift(gate_tools.load_table(), derivation(tree, tasks))
    assert [line for line in found if line.startswith("lint:hadolint ")] == []


def test_a_tool_before_a_commands_guard_is_named(tmp_path: Path) -> None:
    """A tool started before the command can skip: always (#2706)."""
    tree, task = planted(tmp_path, "lint-planted", UNGUARDED)
    tasks = belt_tasks(REAL)
    tasks["lint:hadolint"] = task
    assert (
        "lint:hadolint calls aqua:hadolint/hadolint before any guard;"
        " its row must carry no `when`"
    ) in drift(gate_tools.load_table(), derivation(tree, tasks))


def test_a_dispatch_behind_a_commands_guard_is_held_to_it(tmp_path: Path) -> None:
    """The tasks lint:scaffold-assembly runs are past its guard (#2706)."""
    tree, task = planted(tmp_path, "scaffold-planted", DISPATCHING)
    tasks = belt_tasks(REAL)
    tasks["lint:scaffold-assembly"] = task
    found = drift(gate_tools.load_table(), derivation(tree, tasks))
    held = [line for line in found if line.startswith("lint:scaffold-assembly ")]
    assert held == []


def test_a_body_of_two_commands_is_read_by_its_shell(tmp_path: Path) -> None:
    """A command's skip ends the command, never the line after it."""
    tree, task = planted(tmp_path, "lint-planted", GUARDED)
    text = f"{body(tree, task)}hadolint --version\n"
    assert guard(tree, text, expand(tree, text, set())) == Guarded(set(), None)


# What a holder module and a never-returning helper say, for the rows
# that follow a call into another belt module (#2706).
HOLDER = """from belt import tracked
from belt.skipped import skipped


def audited(leg, manifest, measure):
    if not tracked.has(manifest):
        return skipped(f"no {manifest}")
    return measure()
"""
NEVER = """from typing import Never


def unknown(name: str, why: str) -> Never:
    raise SystemExit(why)
"""
STARTER = """import subprocess


def version() -> str:
    return subprocess.run(["yq", "--version"], check=True).stdout
"""
MODULES = {
    "belt.coverage_floor": HOLDER,
    "belt.fuzz_search": NEVER,
    "belt.yq_version": STARTER,
}
SKIPS = '        return skipped("none")\n'
FUZZ = (
    "        named = os.environ.get('FUZZ_TARGET')\n"
    "        if not named:\n"
    '            return skipped("no fuzz/")\n'
    "        fuzz_search.unknown(named, 'not here')\n"
)


@pytest.mark.parametrize(
    ("source", "paths", "started"),
    [
        pytest.param(
            'X = ("a.yml", "*.yaml")\ndef main(argv):\n'
            "    if not tracked.tracked(selections.VENDOR, *X):\n" + SKIPS,
            {"a.yml", "*.yaml"},
            set(),
            id="a constant, starred, its exclusion left out",
        ),
        pytest.param(
            "def main(argv):\n    if not identity.is_canon():\n" + SKIPS,
            {"security/identity.toml"},
            set(),
            id="the canon's own declaration",
        ),
        pytest.param(
            "def main(argv):\n    if not tracked.tracked():\n" + SKIPS,
            {"*"},
            set(),
            id="every file",
        ),
        pytest.param(
            "def main(argv):\n    if not tracked.has(argv[0]):\n" + SKIPS,
            {"*"},
            set(),
            id="a pathspec computed at run time",
        ),
        pytest.param(
            "def main(argv):\n    if not selections.selected(argv[0]):\n" + SKIPS,
            {"*"},
            set(),
            id="a selection computed at run time",
        ),
        pytest.param(
            "def main(argv):\n    if not is_repository():\n" + SKIPS,
            set(),
            set(),
            id="a guard that reads no tracked file",
        ),
        pytest.param(
            "def main(argv):\n"
            "    argparse.ArgumentParser(description=__doc__.splitlines()[0])"
            ".parse_args(argv)\n"
            '    if not tracked.has("release.yml"):\n' + SKIPS,
            {"release.yml"},
            set(),
            id="slice 6: a description from __doc__",
        ),
        pytest.param(
            "def main(argv):\n"
            "    args = parser.parse_args(argv, namespace=Args())\n"
            "    os.environ.setdefault('X', '1')\n"
            "    print(findings.task_name())\n"
            '    if not tracked.has("release.yml"):\n' + SKIPS,
            {"release.yml"},
            set(),
            id="slice 10: a namespace, the environment, the task's name",
        ),
        pytest.param(
            "def main(argv):\n"
            "    args, rest = parser.parse_known_args(argv)\n"
            '    workflows = selections.selected("workflows")\n'
            "    if not workflows:\n" + SKIPS,
            {".github/workflows/*.y*ml"},
            set(),
            id="slice 2: parse_known_args, then a selection",
        ),
        pytest.param(
            'TASK_SHELL = ("*mise-tasks/*", "*mise/tasks/*")\n'
            "def selected(mode):\n"
            '    if mode == "tasks":\n'
            "        return tracked.tracked(*TASK_SHELL)\n"
            '    if mode == "all":\n'
            '        return selections.selected("actions")'
            ' + selections.selected("templates")\n'
            '    return selections.selected("actions")\n'
            "def main(argv):\n"
            "    files = selected(argv[0])\n"
            "    if not files:\n"
            "        if fix:\n"
            '            print("fixed nothing")\n'
            "            return 0\n" + SKIPS,
            {
                "*mise-tasks/*",
                "*mise/tasks/*",
                *selections.SELECTIONS["actions"],
                *selections.SELECTIONS["templates"],
            },
            set(),
            id="slice 2: a same-module helper choosing by mode, a fixer's branch",
        ),
        pytest.param(
            'def main(argv):\n    if not Path(".coverage-floor").is_file():\n' + SKIPS,
            {".coverage-floor"},
            set(),
            id="slice 8: a literal path's existence",
        ),
        pytest.param(
            "from belt import coverage_floor\n"
            "def main(argv):\n"
            '    return coverage_floor.audited(LEG, "Cargo.toml", measure)\n',
            {"Cargo.toml"},
            set(),
            id="slice 8: a guard in a belt module, its pathspec handed in",
        ),
        pytest.param(
            "from belt import fuzz_search\n"
            "def main(argv):\n"
            '    if not tracked.has("fuzz/Cargo.toml"):\n' + FUZZ,
            {"fuzz/Cargo.toml"},
            set(),
            id="slice 9: rust fuzz, a skip or a Never call",
        ),
        pytest.param(
            "from belt import fuzz_search\n"
            "def main(argv):\n"
            '    modules = selections.selected("go-modules")\n'
            "    if not modules:\n" + FUZZ,
            {"go.mod", "*/go.mod"},
            set(),
            id="slice 9: go fuzz, the same shape on a selection",
        ),
        pytest.param(
            "def main(argv):\n"
            '    files = [f for f in tracked.tracked("*.py") if is_property(f)]\n'
            "    if not files:\n" + SKIPS,
            {"*.py"},
            set(),
            id="slice 10: a filter over the tracked files",
        ),
        pytest.param(
            "def run(args):\n"
            '    if not tracked.has("Cargo.toml"):\n' + SKIPS + "    return 0\n"
            "def main(argv):\n    return run(argv)\n",
            {"Cargo.toml"},
            set(),
            id="slice 10: the guard in a helper main calls",
        ),
        pytest.param(
            "def main(argv):\n"
            '    locks = tracked.tracked("Cargo.lock", "*/Cargo.lock")\n'
            '    if not any("pgrx" in Path(f).read_text() for f in locks):\n' + SKIPS,
            {"Cargo.lock", "*/Cargo.lock"},
            set(),
            id="slice 10: a guard on a lockfile's content",
        ),
        pytest.param(
            "import subprocess\n"
            "def main(argv):\n"
            '    subprocess.run(["hadolint", "--version"])\n'
            '    if not tracked.has("Dockerfile"):\n' + SKIPS,
            {"Dockerfile"},
            {"hadolint"},
            id="a tool started before the guard",
        ),
        pytest.param(
            "from belt import yq_version\n"
            "def main(argv):\n"
            "    yq_version.version()\n"
            '    if not tracked.has("a.yml"):\n' + SKIPS,
            {"a.yml"},
            {"yq"},
            id="a tool a belt module starts before the guard",
        ),
        pytest.param(
            "def main(argv):\n    if argv:\n        print(argv)\n"
            + SKIPS.replace("        ", "    ", 1),
            None,
            None,
            id="a branch that may fall through",
        ),
        pytest.param("def main(argv):\n    return 0\n", None, None, id="no skip"),
        pytest.param("X = 1\n", None, None, id="no main"),
    ],
)
def test_a_commands_guard_is_read_by_its_shape(
    source: str, paths: set[str] | None, started: set[str] | None
) -> None:
    """Each shape `support.python_guard` reads, or finds no guard in (#2706)."""
    got = support.python_guard(source, MODULES.get)
    want = None if paths is None else (paths, started)
    assert (None if got is None else (set(got.paths), set(got.started))) == want


def test_a_planted_task_call_is_named() -> None:
    """Planted: a new lint calls golangci-lint behind no guard."""
    tasks = belt_tasks(REAL)
    tasks["lint:planted"] = {"run": "golangci-lint run ./..."}
    assert (
        "lint:planted calls aqua:golangci/golangci-lint; its row does not list the task"
    ) in drift(gate_tools.load_table(), derivation(REAL, tasks))


def test_a_message_is_not_a_call() -> None:
    """A tool named in a quoted message or a comment is not called."""
    lines = expand(
        REAL,
        '# hadolint would\necho "run hadolint first"\nbad="${bad} (hadolint)"\n'
        "hadolint=$(state hadolint)\nif [[ ${hadolint} == x ]]; then :; fi\n",
        set(),
    )
    assert first_call(REAL, lines, ["hadolint"]) is None


def test_a_continued_selection_is_read_whole() -> None:
    """A backslash-continued `org_tracked` is one guard (#1410, lint:biome)."""
    lines = expand(
        REAL,
        "files=() && while IFS= read -r -d '' f; do files+=(\"${f}\"); done"
        ' < <(org_tracked ":!vendor/**" "*.js" \\\n  "*.json" "*.css")\n'
        '[[ -n ${files[0]+set} ]] || {\n  echo "x: skipped"\n  exit 0\n}\n',
        set(),
    )
    skip = first_skip(lines)
    if skip is None:
        pytest.fail("the planted body never skips")
    selected: set[str] = {"*.js", "*.json", "*.css"}
    assert selected == guard_paths(lines[: skip + 1])


@pytest.mark.parametrize(
    ("selections", "want"),
    [
        ("workflows", {".github/workflows/*.y*ml"}),
        ("templates", {"workflow-templates/*.y*ml"}),
        (
            "actions",
            {
                ".github/workflows/*.y*ml",
                "action.yml",
                "action.yaml",
                "*/action.yml",
                "*/action.yaml",
            },
        ),
        (
            "workflows templates",
            {".github/workflows/*.y*ml", "workflow-templates/*.y*ml"},
        ),
        ("go-modules", {"go.mod", "*/go.mod"}),
    ],
)
def test_a_selection_guards_with_its_own_pathspec(
    selections: str, want: set[str]
) -> None:
    """A body reading `belt selections` is guarded on what it selects (#2007).

    belt/selections.py names each selection; a task reading the
    workflows is guarded on the workflows alone, and one reading the
    templates on the templates alone.
    """
    skip = '[[ -n ${f[0]+set} ]] || {\n  echo "x: skipped"\n  exit 0\n}\n'
    launch = '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}"'
    read = f"f=() && org_nul_read f {launch} selections {selections}\n"
    lines = expand(REAL, read + skip, set())
    at = first_skip(lines)
    if at is None:
        pytest.fail("the planted body never skips")
    assert want == guard_paths(lines[: at + 1])


def test_an_uncalled_function_is_dropped_and_a_nested_one_kept() -> None:
    """A function counts when called, or called by one that is."""
    text = (
        'a() { org_tracked_read "$1" one; }\n'
        'b() {\n  a "$1"\n}\n'
        'c() { org_tracked_read "$1" three; }\n'
        "f=() && b f\n"
    )
    assert (
        called_only(text)
        == 'a() { org_tracked_read "$1" one; }\nb() {\n  a "$1"\n}\nf=() && b f\n'
    )


@pytest.mark.parametrize(
    ("text", "cmd"),
    [
        ('xargs -0 hadolint "$f"', "hadolint"),
        ("cargo deny check bans", "cargo-deny"),
        ("out=$(jq -r .x f)", "jq"),
        ("FOO=1 stele verify", "stele"),
        (MEASURED_NEXTEST, "cargo-nextest"),
    ],
)
def test_xargs_and_cargo_subcommands_are_calls(text: str, cmd: str) -> None:
    """`xargs -0 tool`, `cargo deny` and a `measured` command are calls."""
    assert first_call(REAL, expand(REAL, text, set()), [cmd]) == 0


@pytest.mark.parametrize(
    ("text", "reaches"),
    [
        ('org_finding "" "a finding"', True),
        ("org_tracked_has deny.toml || exit 0", True),
        ('org_finding_annotated "" \\\n  "a finding"', True),
        ('org_say "no record"', False),
        ('# org_finding "" "commented out"', False),
        ("echo 'org_finding \"\" quoted'", False),
        ("declare -F org_finding > /dev/null", False),
    ],
)
def test_a_delivered_function_is_inlined_where_called(
    text: str, *, reaches: bool
) -> None:
    """A function BASH_ENV delivers runs its body at the call (#2391).

    org_finding reaches jq through org__finding_record, and
    org_tracked_has through org_finding; org_say records nothing, and a
    name in a comment, a single-quoted literal or as an argument is no
    call.
    """
    assert (first_call(REAL, expand(REAL, text, set()), ["jq"]) is not None) == reaches


def test_a_helper_calls_what_its_belt_import_spawns() -> None:
    """embedded_shell.py runs yq through workflow_yaml.py (#1846).

    Read alone, the helper names no yq; the table's yq row would be
    stale and a consumer's gate would lack the parser.
    """
    text = (
        '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}"'
        " embedded-shell ${files}"
    )
    assert "workflow_yaml.py" in belt_imports(REAL, "embedded_shell.py")
    assert first_call(REAL, expand(REAL, text, set()), ["yq"]) == 1


# A planted belt's config: its BASH_ENV delivers no function, so
# `delivered` reads the planted belt and finds nothing (#2459).
PLANTED_CONFIG = '[env]\nBASH_ENV = ""\n'


def planted_belt(
    plant: support.Plant, tmp_path: Path, files: Mapping[str, str]
) -> Tree:
    """Plant a belt of a row's own under its `tmp_path`, by conftest's `plant`.

    Returns:
        The Tree: each file (a path from the tree's top, `x.sh` in the
        belt, `belt/x.py` in its package) beside `PLANTED_CONFIG` as
        `config.toml`.

    """
    top = plant(tmp_path, [], {"config.toml": PLANTED_CONFIG, **files})
    return Tree(top, top / "belt")


def test_a_helper_calls_what_a_belt_script_it_runs_calls(
    plant: support.Plant, tmp_path: Path
) -> None:
    """Planted: a helper sources a script it hands `script()`; its tool is called.

    mutants.py runs mutants-go.sh the same way (#2037). A script only
    named in a string or a docstring is not run, whether or not the
    helper spawns.
    """
    tree = planted_belt(
        plant,
        tmp_path,
        {
            "planted.sh": "f() {\n  hadolint Dockerfile\n}\n",
            "named.sh": "shfmt -d x\n",
            "belt/runs.py": (
                '"""Runs planted.sh, never named.sh."""\n'
                "import subprocess\n"
                "from pathlib import Path\n"
                "from belt.belt_scripts import script\n"
                'HERE = script(support.MISE, "planted.sh")\n'
                'NAMED = "named.sh"\n'
                'subprocess.run(["bash", "-c", f". {HERE}; f"], check=True)\n'
            ),
        },
    )
    planted: list[str] = ["planted.sh"]
    assert planted == python_code(tree, "runs.py").scripts
    runs = expand(
        tree,
        '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}" runs',
        set(),
    )
    assert first_call(tree, runs, ["hadolint"]) == 3
    assert first_call(tree, runs, ["shfmt"]) is None


def test_a_name_in_a_message_is_charged_nothing(
    plant: support.Plant, tmp_path: Path
) -> None:
    """Planted: a tool and a script named only in a message (#1903).

    The helper spawns git; hadolint and planted.sh are prose.
    """
    tree = planted_belt(
        plant,
        tmp_path,
        {
            "planted.sh": "hadolint Dockerfile\n",
            "belt/says.py": (
                "import subprocess\n"
                'print("run hadolint, or planted.sh, by hand")\n'
                'subprocess.run(["git", "status"], check=True)\n'
            ),
        },
    )
    says = expand(
        tree,
        '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}" says',
        set(),
    )
    assert first_call(tree, says, ["hadolint"]) is None
    assert first_call(tree, says, ["git"]) == 1


def test_a_list_a_wrapper_runs_is_a_call(plant: support.Plant, tmp_path: Path) -> None:
    """Planted: an argv literal handed to the helper's own wrapper (#2037)."""
    tree = planted_belt(
        plant,
        tmp_path,
        {
            "belt/wraps.py": (
                "import subprocess\n\n\n"
                "def go(argv):\n    return subprocess.run(argv)\n\n\n"
                'go(["hadolint", "x"])\n'
            ),
        },
    )
    wraps = expand(
        tree,
        '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}" wraps',
        set(),
    )
    assert first_call(tree, wraps, ["hadolint"]) == 1


def test_the_belt_helpers_that_run_no_belt_script() -> None:
    """The belt's real helpers that name no script run none.

    rust_lint.py and pg_clippy.py reach the clippy ladder and the pgrx
    provisioning in process (#2191); testing_adoption.py names the
    mutation scripts and runs none.
    """
    for helper in ("rust_lint.py", "pg_clippy.py"):
        reached: set[str] = {
            name
            for module in belt_imports(REAL, helper)
            for name in python_code(REAL, module).scripts
        }
        assert not reached
    none: list[str] = []
    assert none == python_code(REAL, "testing_adoption.py").scripts
    adoption = expand(
        REAL,
        '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}" testing-adoption',
        set(),
    )
    assert first_call(REAL, adoption, ["cargo-mutants", "mutmut"]) is None


def test_jq_is_installed_in_every_repository() -> None:
    """No gate task calls jq, and the gate still installs the pinned one (#390).

    Its row carries no `when`: an empty `when` would read as "no gate
    task calls it" and leave jq out of the gate's belt.
    """
    table = gate_tools.load_table()
    assert table["jq"] == gate_tools.Row()
    reasons = gate_tools.needed(table, [], "", set())
    assert reasons["jq"] == "needed: every repository"


def test_jq_the_gate_calls_is_a_pinned_belt_tool() -> None:
    """Jq was a gate dependency that was never pinned (#390).

    The runner image happens to carry a jq, so nothing reddened. Since
    #2706 no gate task and no gate step past the install calls it, and
    the gate still installs it (test_jq_is_installed_in_every_repository):
    the one key that provides jq is a pinned belt tool.
    """
    table = gate_tools.load_table()
    providers = [
        key
        for key in belt_tools(REAL)
        if "jq" in gate_tools.commands(key, table.get(key, gate_tools.Row()))
    ]
    assert providers == ["jq"]


def git_tree(files: dict[str, str], *, env: support.Env) -> Path:
    """Plant a git tree with the files tracked.

    Returns:
        The tree's root, removed at process exit by tempfile.

    """
    root = Path(tempfile.mkdtemp(prefix="gate-tools-"))
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, env=env())
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, env=env())
    return root


def install(root: Path) -> set[str]:
    """Run the helper against a tree.

    Returns:
        The belt keys it names.

    """
    tracked = git_tracked(root=root)
    reasons = gate_tools.needed(
        gate_tools.load_table(),
        tracked,
        gate_tools.caller_text(root, tracked),
        caller_pins.pinned_names(root),
    )
    return {k for k, why in reasons.items() if why.startswith("needed")}


def always(*, env: support.Env) -> set[str]:
    """Name the tools every tree gets.

    Returns:
        Each key whose row carries no `when`, and what they install.

    """
    return install(git_tree({}, env=env))


WORKFLOW = {".github/workflows/ci.yml": "on: push\n", "README.md": "# x\n"}


# The helper's list for the trees the gate meets.
def test_an_empty_tree_gets_the_unconditional_tools_only(env: support.Env) -> None:
    """Nothing tracked: no conditional row fires."""
    table = gate_tools.load_table()
    unconditional = {k for k, r in table.items() if r.when is None}
    assert unconditional <= always(env=env)
    assert "aqua:hadolint/hadolint" not in always(env=env)
    assert "aqua:golangci/golangci-lint" not in always(env=env)


def test_a_go_tree(env: support.Env) -> None:
    """go.mod brings golangci-lint and nothing Rust."""
    got = install(git_tree({**WORKFLOW, "go.mod": "module x\n"}, env=env))
    assert "aqua:golangci/golangci-lint" in got
    assert "github:bnjbvr/cargo-machete" not in got
    assert "aqua:EmbarkStudios/cargo-deny" not in got


def test_a_rust_tree(env: support.Env) -> None:
    """Cargo.toml and Cargo.lock bring the Rust lints' tools."""
    got = install(
        git_tree({**WORKFLOW, "Cargo.toml": "[package]\n", "Cargo.lock": ""}, env=env)
    )
    assert "github:bnjbvr/cargo-machete" in got
    assert "aqua:EmbarkStudios/cargo-deny" in got
    assert "aqua:golangci/golangci-lint" not in got


def test_a_pgrx_tree(env: support.Env) -> None:
    """A pgrx crate with SQL brings the SQL linter."""
    got = install(
        git_tree(
            {
                **WORKFLOW,
                "Cargo.toml": "[workspace]\n",
                "crates/x-pg/Cargo.toml": "[package]\n",
                "crates/x-pg/sql/x--1.0.sql": "select 1;\n",
            },
            env=env,
        )
    )
    assert "pipx:sqlfluff" in got
    assert "aqua:astral-sh/uv" in got
    assert "github:bnjbvr/cargo-machete" in got


def test_a_json_only_tree_needs_biome(env: support.Env) -> None:
    """lint:biome lints JSON: renovate.json alone brings biome (#1410)."""
    assert "github:biomejs/biome" in install(
        git_tree({"renovate.json": "{}\n"}, env=env)
    )


@pytest.mark.parametrize(
    "name",
    [
        "Dockerfile",
        "docker/Dockerfile",
        "x.Dockerfile",
        "Dockerfile.ci",
    ],
)
def test_a_dockerfile_tree(name: str, env: support.Env) -> None:
    """Each Dockerfile form brings hadolint."""
    got = install(git_tree({**WORKFLOW, name: "FROM x\n"}, env=env))
    assert "aqua:hadolint/hadolint" in got


def test_the_canon_tree() -> None:
    """The canon runs lint:scaffold-assembly, which runs every task."""
    table = gate_tools.load_table()
    reached = {k for k, r in table.items() if r.when != ()}
    assert reached == install(CANON) & reached


def test_a_caller_task_brings_a_belt_tool(env: support.Env) -> None:
    """A repository's own task calling hadolint gets it installed."""
    tree = {
        **WORKFLOW,
        "mise.toml": '[tasks.test]\nrun = "scripts/t.sh"\n',
        "scripts/t.sh": "#!/bin/sh\nhadolint --version\n",
    }
    assert "aqua:hadolint/hadolint" in install(git_tree(tree, env=env))
    tree["scripts/t.sh"] = "#!/bin/sh\necho hadolint\n"
    assert "aqua:hadolint/hadolint" not in install(git_tree(tree, env=env))


def test_a_measured_test_brings_nextest(env: support.Env) -> None:
    """The mandated `measured cargo nextest run` installs nextest (#2717)."""
    tree = {
        **WORKFLOW,
        "Cargo.toml": "[workspace]\n",
        "mise.toml": '[tasks.test]\nfile = "mise-tasks/test"\n',
        "mise-tasks/test": f"#!/usr/bin/env bash\n{MEASURED_NEXTEST}\n",
    }
    assert "github:nextest-rs/nextest" in install(git_tree(tree, env=env))
    tree["mise-tasks/test"] = f"#!/usr/bin/env bash\necho '{MEASURED_NEXTEST}'\n"
    assert "github:nextest-rs/nextest" not in install(git_tree(tree, env=env))


def test_a_caller_pin_is_never_disabled(env: support.Env) -> None:
    """Mise disables by name: the repository's own pin would go too."""
    tree = {**WORKFLOW, "mise.toml": '[tools]\n"github:hadolint/hadolint" = "1"\n'}
    assert "aqua:hadolint/hadolint" in install(git_tree(tree, env=env))
    tree["mise.toml"] = '[tools]\ngo = "1.27.4"\n'
    assert "aqua:hadolint/hadolint" not in install(git_tree(tree, env=env))


def test_the_canon_pins_no_tool_of_its_own() -> None:
    """The canon's own mise.toml declares no [tools] (#1733).

    A tool the canon's own config pinned is never disabled, so the
    gate would install it for this repository alone; the belt pins
    no language, and the canon pins none either.
    """
    config = decoded.load_toml((CANON / "mise.toml").read_bytes())
    none: dict[str, object] = {}
    assert none == config.get("tools", none), "the canon's mise.toml pins"


def test_the_disable_env() -> None:
    """The left-out keys, sorted, and their digest; nothing for none."""
    assert not gate_tools.disable_env([])
    out = gate_tools.disable_env(["zizmor", "aqua:hadolint/hadolint"])
    lines = out.splitlines()
    assert lines[0] == "MISE_DISABLE_TOOLS=aqua:hadolint/hadolint,zizmor"
    assert re.search(r"^ORG_GATE_BELT_DIGEST=[0-9a-f]{12}$", lines[1])
    assert out == gate_tools.disable_env(["aqua:hadolint/hadolint", "zizmor"])


@pytest.mark.parametrize("tree", ["go", "canon"])
def test_the_disable_mode(
    tree: str,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A Go tree leaves hadolint out; the canon leaves nothing out."""
    root = (
        git_tree({**WORKFLOW, "go.mod": "module x\n"}, env=env)
        if tree == "go"
        else CANON
    )
    env_file = tmp_path / "env"
    env_file.write_text("")
    for name, value in (env() | {"GITHUB_ENV": str(env_file)}).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "argv", [STEP])
    status = gate_tools.main(["--root", str(root), "disable"])
    out, err = capfd.readouterr()
    assert status == 0, err
    written = env_file.read_text()
    assert "gate-tools: aqua:golangci/golangci-lint: needed" in out
    if tree == "go":
        assert "aqua:hadolint/hadolint" in written
        assert "golangci" not in written
    else:
        assert not written


def test_the_helper_refuses_a_table_out_of_step(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    belt: support.Belt,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A belt key with no row is refused by name, not left out."""
    text = (REAL.belt / "gate-tools.toml").read_text()
    stub = text.replace('[tools."aqua:hadolint/hadolint"]', "[x]")
    table = belt(tmp_path, stubs={"gate-tools.toml": stub}) / "gate-tools.toml"
    for name, value in (env()).items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(CANON)
    monkeypatch.setattr(sys, "argv", [STEP])
    status = launcher.ended(lambda: gate_tools.main(["--table", str(table), "list"]))
    _out, err = capfd.readouterr()
    assert status == 1
    assert err == (
        f"::error::{STEP}: aqua:hadolint/hadolint is in one of mise/config.toml's"
        " [tools] and mise/gate-tools.toml but not the other\n"
    )


class Refusals:
    """A table or belt config of the wrong shape is refused by name."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def enter(
        self, monkeypatch: pytest.MonkeyPatch, table_text: str, config_text: str
    ) -> Path:
        """Write a table and config here, and run as the gate's step does.

        Returns:
            The table's path.

        """
        tmp = tempfile.mkdtemp(dir=self.tmp)
        table = Path(tmp) / "gate-tools.toml"
        table.write_text(table_text)
        (Path(tmp) / "config.toml").write_text(config_text)
        monkeypatch.setenv("MISE_TASK_NAME", "")
        monkeypatch.setenv("ORG_FINDINGS", "")
        monkeypatch.setattr(sys, "argv", [STEP])
        return table


@pytest.fixture
def refusals(tmp_path: Path) -> Refusals:
    """Give each row its own Refusals.

    Returns:
        The row's Refusals.

    """
    return Refusals(tmp_path)


def test_wrong_shapes_in_the_table(
    refusals: Refusals,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Each shape the decoder refuses, with the field it names."""
    rows = [
        ("[tools\n", "Expected ']'"),
        ("tools = 1\n", "[tools] is not an object"),
        ("[tools]\nx = 1\n", "tools.x is not an object"),
        ('[tools.x]\ntasks = "lint:a"\n', "tools.x.tasks is not a list of strings"),
        ("[tools.x]\nwhen = [1]\n", "tools.x.when is not a list of strings"),
        ("[tools.x]\nfor = {}\n", "tools.x.for is not a list of strings"),
        ('[tools.x]\nrun = [""," ", 2]\n', "tools.x.run is not a list of strings"),
    ]
    for text, message in rows:
        table = refusals.enter(monkeypatch, text, "[tools]\n")
        argv = ["--table", str(table), "list"]
        status = launcher.ended(partial(gate_tools.main, argv))
        err = capfd.readouterr().err
        assert status == 1
        assert err.startswith(f"::error::{STEP}: {table}: "), err
        assert message in err


def test_belt_tools_not_a_table(
    refusals: Refusals,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The belt config's [tools] is read through the same decoder."""
    table = refusals.enter(monkeypatch, "[tools]\n", "tools = []\n")
    status = launcher.ended(lambda: gate_tools.main(["--table", str(table), "list"]))
    err = capfd.readouterr().err
    assert status == 1
    assert (
        f"::error::{STEP}: {table.parent / 'config.toml'}: [tools] is not an object\n"
    ) == err


def test_a_bad_table_and_a_bad_config_are_both_named(
    refusals: Refusals,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Neither read waits on the other: one run names both (#2500)."""
    table = refusals.enter(monkeypatch, "tools = 1\n", "tools = []\n")
    status = launcher.ended(lambda: gate_tools.main(["--table", str(table), "list"]))
    err = capfd.readouterr().err
    assert status == 1
    assert err == (
        f"::error::{STEP}: {table}: [tools] is not an object\n"
        f"::error::{STEP}: {table.parent / 'config.toml'}: [tools] is not an object\n"
    )


@pytest.mark.usefixtures("refusals")
def test_a_well_formed_row_decodes() -> None:
    """Absent fields take their defaults; `for` is the row's needs."""
    with tempfile.TemporaryDirectory() as d:
        table = Path(d) / "t.toml"
        table.write_text(
            '[tools.a]\ntasks = ["lint:a"]\nwhen = []\nfor = ["b"]\n'
            '[tools.b]\nrun = ["b1"]\n',
        )
        got = gate_tools.load_table(table)
    rows: dict[str, gate_tools.Row] = {
        "a": gate_tools.Row(tasks=("lint:a",), when=(), needs=("b",)),
        "b": gate_tools.Row(run=("b1",)),
    }
    assert rows == got
    b1: list[str] = ["b1"]
    assert b1 == gate_tools.commands("b", got["b"])
    a: list[str] = ["a"]
    assert a == gate_tools.commands("a", got["a"])


def test_quoted_literals_are_blanked_and_a_substitution_kept() -> None:
    """Single quotes and a plain double quote empty; `"$(...)"` stays."""
    text = 'a \'b c\' "d" "$(e f)" \\\ng'
    assert gate_tools.strip_literals(text) == 'a \'\' "" "$(e f)"  \ng'


def test_a_call_inside_a_quoted_substitution_is_a_call() -> None:
    """`"$(jq ...)"` runs jq; a comment naming it after `then` does not."""
    assert gate_tools.shell_calls('x="$(jq -r .a f)"\n', ["jq"]) == 0
    assert gate_tools.shell_calls("# lint, then jq\n", ["jq"]) is None


@pytest.mark.parametrize(
    ("pattern", "path", "hit"),
    [
        ("vendor/libX/", "vendor/libX/a.c", True),
        ("vendor/libX", "vendor/libXY/a.c", False),
        ("*.Dockerfile", "docker/x.Dockerfile", True),
    ],
)
def test_a_pathspec_matches_as_git_reads_it(
    pattern: str, path: str, *, hit: bool
) -> None:
    """A literal names itself and what is under it; a glob's `*` crosses `/`."""
    assert gate_tools.matches(pattern, path) is hit


def test_every_reason_a_tool_is_or_is_not_needed() -> None:
    """Each branch of `needed`, word for word, on a planted table."""
    row = gate_tools.Row
    table: dict[str, gate_tools.Row] = {
        "every": row(),
        "lints": row(when=("*.x",)),
        "untracked": row(when=("*.q",)),
        "nothing": row(when=()),
        "called": row(when=("*.y",), run=("called",)),
        "pinned": row(when=("*.z",)),
        "installer": row(when=(), needs=("lints",)),
        "own": row(when=("*.x",), needs=("every",)),
    }
    reasons = gate_tools.needed(table, ["a.x"], "called --go\n", {"pinned"})
    assert reasons == {
        "every": "needed: every repository",
        "lints": "needed: a.x is tracked",
        "untracked": "not needed: nothing it lints is tracked",
        "nothing": "not needed: no gate task calls it",
        "called": "needed: this repository's own tasks call it",
        "pinned": "needed: this repository pins pinned itself",
        "installer": "needed: installs lints",
        "own": "needed: a.x is tracked",
    }


def test_the_callers_own_task_code_is_read_once_each(tmp_path: Path) -> None:
    """Task bodies, task files, and each file they name, once (#2189).

    A tracked file no task names is not read, nor one that is gone.
    """
    files = {
        "mise.toml": (
            '[env]\nX = "hadolint"\n[tasks]\nd = "echo d"\n'
            '[tasks.a]\nrun = "./scripts/a.sh"\n'
            '[tasks.b]\nrun = ["scripts/b.sh", "echo b"]\n'
            '[tasks.c]\nfile = "scripts/c.sh"\n'
        ),
        "mise-tasks/t": "t ./scripts/gone.sh\n",
        "scripts/a.sh": "a\n",
        "scripts/b.sh": "b\n",
        "scripts/c.sh": "c scripts/b.sh\n",
        "scripts/unnamed.sh": "never\n",
    }
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    tracked = [*files, "scripts/gone.sh"]
    assert gate_tools.caller_text(tmp_path, tracked) == (
        "t ./scripts/gone.sh\n"
        "\necho d\n./scripts/a.sh\nscripts/b.sh\necho b\nscripts/c.sh"
        "\nc scripts/b.sh\n"
        "\nb\n"
        "\na\n"
    )


@pytest.mark.parametrize(
    ("path", "data", "text"),
    [
        pytest.param("mise-tasks/x", b"\xff jq\n", "� jq\n", id="a script"),
        pytest.param(
            "mise-tasks/x", b'x = "jq"\n', 'x = "jq"\n', id="a script that is TOML"
        ),
        pytest.param(
            "mise.toml",
            b'[tasks.a]\nrun = "\xff"\n',
            '[tasks.a]\nrun = "�"\n',
            id="a config that is not UTF-8",
        ),
        pytest.param("mise.toml", b"[tasks\n", "[tasks\n", id="not TOML"),
        pytest.param("mise.toml", b"tasks = 1\n", "tasks = 1\n", id="no task table"),
        pytest.param("mise.toml", b'[env]\nX = "jq"\n', "", id="no tasks"),
    ],
)
def test_what_cannot_be_read_as_tasks_is_searched_as_text(
    tmp_path: Path, path: str, data: bytes, text: str
) -> None:
    """Bytes that are not UTF-8 are replaced; only a task table is narrowed."""
    (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / path).write_bytes(data)
    assert gate_tools.caller_text(tmp_path, [path]) == text


def test_list_names_the_needed_keys_and_says_why_on_stderr(
    capfd: pytest.CaptureFixture[str],
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """From the tree it stands in: a pin and the caller's own task count."""
    root = git_tree(
        {
            **WORKFLOW,
            "go.mod": "module x\n",
            "mise.toml": (
                '[tools]\n"github:hadolint/hadolint" = "1"\n'
                '[tasks.machete]\nrun = "cargo machete"\n'
            ),
        },
        env=env,
    )
    for name, value in env().items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(root)
    monkeypatch.setattr(sys, "argv", [STEP])
    status = gate_tools.main(["list"])
    out, err = capfd.readouterr()
    assert status == 0, err
    reasons = err.splitlines()
    assert (
        "gate-tools: aqua:hadolint/hadolint: needed: this repository pins"
        " hadolint itself"
    ) in reasons
    assert (
        "gate-tools: github:bnjbvr/cargo-machete: needed: this repository's own"
        " tasks call it"
    ) in reasons
    needed = [
        line.removeprefix("gate-tools: ").split(": needed")[0]
        for line in reasons
        if ": needed: " in line
    ]
    assert out == "\n".join(needed) + "\n"
    table = gate_tools.load_table()
    assert reasons == [
        *reasons[: len(table)],
        f"gate-tools: {len(needed)} of {len(table)} belt tools needed",
    ]


def test_help_names_the_command_and_its_modes(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--help` names the command, its options and its two modes."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        gate_tools.main(["--help"])
    assert ended.value.code == 0
    assert capfd.readouterr() == (
        (
            "usage: belt gate-tools [-h] [--root ROOT] [--table TABLE]"
            " {list,disable}\n\n"
            "positional arguments:\n"
            "  {list,disable}\n\n"
            "options:\n"
            "  -h, --help      show this help message and exit\n"
            "  --root ROOT\n"
            "  --table TABLE\n"
        ),
        "",
    )


def test_a_mode_it_does_not_have_is_a_usage_error(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Argparse's own refusal, its status and its words."""
    monkeypatch.setenv("COLUMNS", "200")
    with pytest.raises(SystemExit) as ended:
        gate_tools.main(["x"])
    out, err = capfd.readouterr()
    assert (ended.value.code, out) == (2, "")
    assert err == (
        "usage: belt gate-tools [-h] [--root ROOT] [--table TABLE] {list,disable}\n"
        "belt gate-tools: error: argument mode: invalid choice: 'x'"
        " (choose from 'list', 'disable')\n"
    )
