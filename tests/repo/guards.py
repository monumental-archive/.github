"""Read what a belt task tests before it may skip, from its files (#1410, #2706).

Two laws hold something to the guards the tasks carry:
tests/repo/test_audit_legs.py the scheduled jobs' table (#1891), and
tests/repo/test_gate_shard.py the plan's APPLIES (#2160). Both read a
task here:

    tasks = guards.belt_tasks(guards.REAL)
    shell = guards.body(guards.REAL, tasks[name])
    lines = guards.expand(guards.REAL, shell, set())
    paths = guards.guard(guards.REAL, shell, lines).paths

A GUARD is what a task tests before its first "skipped" exit: the
pathspecs it hands `org_tracked` (mise/tracked.sh, #1986) or a `git
ls-files --error-unmatch` presence check (none at all is every file), `compgen
-G`, and `[[ -f | -d | -e ]]`. A task whose file is one command skips
in the command (#2706): its guard is what the command's `main` tests
before it returns `skipped(...)`, read from its syntax tree by
`repo_support.python_guard`.

A shell function is called where its name stands at command position
(line start, after a separator, behind `xargs` or the belt's
`measured`), with quoted literals blanked so a message naming it is
not a call. A belt script a task runs is inlined at the line that runs
it, and so is one that a Python helper, or a belt module it imports,
hands `belt_scripts.script()` (#1911), as belt/python_runs.py reads
it (#2037).

The readers' own rows are tests/repo/test_guards.py's.
"""

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import NamedTuple

from belt import decoded, python_runs, selections, typed_std
from tests.repo import support as repo_support


@dataclass(frozen=True)
class Tree:
    """A belt the readers below read: its `mise/` and its package (#2459).

    Every reader takes the tree first, so a cached answer is keyed by
    the tree it read, and a row that plants a belt reads only that one.
    """

    belt: Path
    # The package a belt command's module is found in (#2177).
    package: Path


# The canon's own belt.
REAL = Tree(repo_support.MISE, repo_support.PACKAGE)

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

# A command stands at the start of a line, after a separator or
# keyword, behind `xargs` and its flags, or behind the belt's
# `measured`, which runs its arguments as a command; with any
# VAR=value prefixes.
_LEAD = (
    r"(?:^|[|;&(!]|\{\s|\$\(|`"
    r"|\b(?:xargs(?:\s+-[-\w=]+)*|then|do|else|if|elif|while|until|exec|time|measured"
    r"|command\s+-v|env(?:\s+-u\s+\w+)*))"
    r"\s*(?:[A-Za-z_]\w*=[^\s(`]*\s+)*"
)


def strip_literals(text: str) -> str:
    """Blank out quoted text that cannot run a command.

    Single-quoted text never runs anything (a jq or awk program, a
    message); double-quoted text runs only inside `$(...)`, so a double
    quote holding none is blanked too. Continued lines are joined.

    Returns:
        The text with those literals emptied, line count preserved.

    """
    text = re.sub(r"\\\n", " \n", text)
    text = re.sub(r"'[^'\n]*'", "''", text)
    return re.sub(r'"(?:[^"\\\n]|\\.)*"', _keep_substitution, text)


def _keep_substitution(m: re.Match[str]) -> str:
    whole = typed_std.required(m)
    return whole if "$(" in whole else '""'


def shell_calls(text: str, commands: list[str]) -> int | None:
    """Find the first line where shell code runs one of the commands.

    A `cargo-<sub>` command also counts as `cargo <sub>`.

    Returns:
        The 0-based line index of the first call, or None.

    """
    pattern = _call_pattern(commands)
    for i, line in enumerate(strip_literals(text).splitlines()):
        if not re.match(r"\s*#", line) and pattern.search(line):
            return i
    return None


def _call_pattern(commands: list[str]) -> re.Pattern[str]:
    forms: list[str] = []
    for cmd in commands:
        forms.append(re.escape(cmd))
        if cmd.startswith("cargo-"):
            forms.append(r"cargo\s+" + re.escape(cmd.removeprefix("cargo-")))
    return re.compile(_LEAD + "(?:" + "|".join(forms) + r")(?![\w./-]|\+?=)")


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
            for name in found(SCRIPT, strip_literals(line) + " " + line)
            if name.endswith(".sh") and (tree.belt / name).is_file()
        ]
        for command in repo_support.launched(line):
            module = repo_support.command_module(command, tree.package)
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
    line = repo_support.config_lines(tree.belt / "config.toml", "env", "BASH_ENV")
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
    return [n for n in delivered(tree) if shell_calls(line, [n]) is not None]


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
    return (home / name).read_text()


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
        for path in repo_support.belt_modules(_source(tree, todo.pop()), tree.package):
            imported = path.relative_to(tree.package).as_posix()
            if imported not in out:
                out.append(imported)
                todo.append(imported)
    return out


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
    `repo_support.python_guard`, following the calls on the way into the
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
                read = repo_support.python_guard(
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
