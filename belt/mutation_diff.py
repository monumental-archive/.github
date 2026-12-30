"""What a change touched, for the mutation the gate runs (#2977).

A language's leg in the gate judges the code a change touches: you touch
it, you kill it. Each mutation tool selects from a diff in its own way,
and each leg asks this module for the diff, so no two legs read one
change differently.

THE DIFF IS OF THE TREE THE TOOL MUTATES, the tracked files as they
stand, against the change's base (belt/queue_head.py's `base`): in the
gate that is the head commit, in a clone it holds an uncommitted edit
too. So the lines it names are the lines the tool reads. It is read
five ways, as each leg selects: the diff itself (`patch`,
cargo-mutants), the lines it adds (`added`, the records of the Go leg,
whose gomu reads the change's lines from git itself, #3237), the files it
adds a line to or takes one from, with those lines (`edited`, StrykerJS's
lines and its comments, #3154), the files it changes (`changed`, whether a leg has any
work) and the functions it touches in a Python file (`functions`, mutmut).

A FUNCTION IS TOUCHED WHEN ITS TEXT DIFFERS (#3089) from the text it had
at the base, or it was not there. The two texts are compared, and no
hunk is placed in a function: a hunk that only deletes lines has no line
in the new file.

A SETTING OUTSIDE THE TREE CHANGES NOTHING (DIFF). `diff.noprefix`,
`diff.mnemonicPrefix`, `diff.submodule` and `color.diff` in a user's config
change what a bare `git diff` prints, and a tool handed that diff finds no
file in it, selects nothing and passes. `diff.autoRefreshIndex` off names a
file whose time alone moved, and a user's own attributes say which files
have lines at all. git's own flags pin each, and `-c` one that has no flag.

ONLY WHAT THE CHANGE TOUCHES, WHATEVER IT TOUCHES (#3059). The file that
adopts a language's leg, and the leg's tool in a lockfile, can change
the verdict on a line nobody touched. They are judged as any other file
is, by what of them changed, and the weekly run, which judges every
mutant, judges what they moved. A tool the belt pins (cargo-mutants,
gomu, mutmut) moves with the repository's canon pin, and is the weekly
run's the same way.

What else every leg shares in the gate is here too: how it names itself
(`label`) and where it is measured from (`measured`). So is what a leg that
mutates
the checkout in place holds it to, StrykerJS's always and cargo-mutants'
on a runner (#3158): no tracked change before (`uncommitted`, which the Go
leg's gate asks too, since gomu reads a change from HEAD), and none
left after (`unrestored`), said beside what the run judged and never in
place of it (`beside`). And so is what a leg whose job lists before its
runners start tells that job: which of them to start (`start`, #3175), one
for every SLICE mutants (#3249).

Imported, never run; stdlib only.
"""

import ast
import contextlib
import os
import re
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    decoded,
    findings,
    inputs,
    python_runs,
    queue_head,
    shard,
    tracked,
    typed_std,
    workflow_command,
)

if TYPE_CHECKING:
    from collections.abc import Generator

# How many mutants a leg that shares them out starts another runner for. For Go
# it is the fewest mutants of a package that gomu gives a part of a run. For
# Rust it is where another runner pays for its set-up: 146 s at the least on
# iiif-server, against 2 to 14 s a mutant (#3249).
SLICE = 20
# How every diff here starts: what pins the one git prints, where a user's
# config could change it.
DIFF = (
    *("-c", "diff.autoRefreshIndex=true"),
    *("-c", f"core.attributesFile={os.devnull}"),
    "diff",
    "--default-prefix",
    "--no-color",
    "--no-ext-diff",
    "--no-textconv",
    "--find-renames",
    "--submodule=short",
)
# Where one file's part of a diff begins; no line of a file's text does.
SECTION = re.compile(r"^diff --git ", re.MULTILINE)
# A hunk's new side: its first line, and its count where that is not 1.
HUNK = re.compile(r"^@@ -\S+ \+(?P<start>\d+)(?:,(?P<count>\d+))? @@", re.MULTILINE)


def label(language: str) -> str:
    """Name a language's leg under the task that runs it.

    Returns:
        `<task>: <language>`, so a finding's subject is the leg.

    """
    return f"{findings.task_name()}: {language}"


def touched(*command: str) -> bytes:
    """Ask git what the change touched.

    Returns:
        What it printed.

    """
    return tracked.answer("say what the change touched", command)


def dirty() -> list[str]:
    """List the tracked files the tree holds changed, as git shows them.

    Returns:
        One `git status --porcelain` line per changed tracked file.

    """
    command = ["status", "--porcelain", "--untracked-files=no"]
    return decoded.lines(os.fsdecode(tracked.answer("read the tree's state", command)))


def uncommitted(language: str) -> list[findings.RefusedError]:
    """Hold the tree clean before a tool that needs it so.

    Returns:
        One refusal per changed tracked file.

    """
    return [
        findings.RefusedError(
            f"uncommitted: {item}",
            ["the leg runs on a clean tree only: commit the change, or restore it"],
            subject=language,
        )
        for item in dirty()
    ]


def unrestored(language: str, tool: str) -> list[findings.RefusedError]:
    """Name each tracked file changed while a tool ran in place.

    The tool can have left it so, or a test it ran: git says which file
    changed, and not who changed it.

    Returns:
        One refusal per changed tracked file.

    """
    return [
        findings.RefusedError(
            f"left changed after the run: {item}",
            [
                (
                    f"a tracked file changed while {tool} ran in place, by the"
                    " tool or by a test; restore it with git"
                )
            ],
            subject=language,
        )
        for item in dirty()
    ]


@contextlib.contextmanager
def beside(language: str, refused: list[findings.RefusedError]) -> Generator[None]:
    """Raise what was refused already with what the body refuses (#2500).

    Yields:
        Nothing: the rest of the leg runs here.

    Raises:
        ExceptionGroup: every refusal, each a `findings.RefusedError`, headed
            by the leg's label.

    """
    every: list[findings.RefusedError | ExceptionGroup[findings.RefusedError]] = [
        *refused
    ]
    try:
        yield
    except* findings.RefusedError as group:
        every.extend(group.exceptions)
    if every:
        raise ExceptionGroup(label(language), every)


def patch(base: str) -> bytes:
    """Diff the tree against the base, as a tool reads a diff.

    Returns:
        The unified diff, `a/` and `b/` before its paths.

    """
    return touched(*DIFF, base, "--")


def parted(listed: bytes) -> list[str]:
    """Name the file of each part of a diff, from its `--raw -z` listing.

    An entry is its modes, objects and status, then its path; a renamed
    file's is its old path and then its new one.

    Returns:
        The path of each part, in order: a file's own twice where its type
        changed.

    """
    named: list[str] = []
    fields = iter(tracked.split(listed))
    for entry in fields:
        status = entry.rpartition(" ")[2][0]
        path = next(fields)
        if status == "R":
            path = next(fields)
        named += [path, path] if status == "T" else [path]
    return named


def edited(base: str) -> dict[str, list[range]]:
    """Read the lines the change leaves in each file it edits.

    A renamed file is its new name, and holds only the lines the rename
    came with; one renamed and nothing else is not in the answer.

    One answer of git's names the files and then prints their parts, in one
    order, so each part is taken with its name and no name is read out of a
    diff. A file that became a link, or a link a file, has two parts: what
    went, then what came.

    Returns:
        Each file's runs of added lines, in the file's order; none for a
        file that only lost lines.

    """
    flags = ("--raw", "-z", "--patch", "--unified=0", "--inter-hunk-context=0")
    listed, _, diff = touched(*DIFF, *flags, base, "--").partition(b"\0\0")
    parts = SECTION.split(diff.decode(errors="replace"))[1:]
    found: dict[str, list[range]] = {}
    for path, part in zip(parted(listed), parts, strict=True):
        for hunk in HUNK.finditer(part):
            runs = found.setdefault(path, [])
            start = int(typed_std.required(hunk, "start"))
            count = int(hunk["count"] or 1)
            if count:
                runs.append(range(start, start + count))
    return found


def added(base: str) -> dict[str, list[range]]:
    """Read the lines the change adds to each file, or rewrites.

    A deletion adds none, so a file that only lost lines is not in the
    answer.

    Returns:
        Each file's runs of added lines, in the file's order.

    """
    return {path: runs for path, runs in edited(base).items() if runs}


def changed(base: str) -> list[str]:
    """Name every tracked file that differs from the base.

    Returns:
        The paths, in git's order: a deleted file too, and a renamed one
        under both names.

    """
    return tracked.split(
        touched(*DIFF, "--name-only", "--no-renames", "-z", base, "--")
    )


def texts(source: bytes, path: str) -> dict[str, list[list[bytes]]]:
    """Read the text of each function a Python file defines.

    A function is named as mutmut names it: one at the top of the module
    by its name, a method by its class, and by each class that one is in the
    body of (`Outer.Inner.method`). mutmut makes no mutant in any other, the
    methods of a class inside a function among them. Its text is every line
    from its first decorator to its last line, comments included, since a
    pragma is one. A file that does not parse is one of
    `python_runs.UNPARSED`, what `ast.parse` raises.

    Returns:
        Each name's texts, one for each time the file defines it, in the
        file's order.

    """
    # By `ast`'s rule, whose numbers slice them.
    lines = decoded.universal_lines(source)
    found: dict[str, list[list[bytes]]] = defaultdict(list)

    def read(body: list[ast.stmt], owner: str) -> None:
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                first = [*node.decorator_list, node][0].lineno
                found[owner + node.name].append(lines[first - 1 : node.end_lineno])
            elif isinstance(node, ast.ClassDef):
                read(node.body, f"{owner}{node.name}.")

    read(ast.parse(source, filename=path).body, "")
    return found


def texts_before(path: str, base: str) -> dict[str, list[list[bytes]]]:
    """Read the text of each function a Python file defined at the base.

    Returns:
        What `texts` reads; nothing where the base does not hold the file,
        or holds one that does not parse.

    """
    listed = touched("ls-tree", "--object-only", base, "--", path)
    held = decoded.load_text(listed).strip()
    if not held:
        return {}
    try:
        return texts(touched("cat-file", "blob", held), path)
    except python_runs.UNPARSED:
        return {}


def functions(path: str, base: str) -> list[str]:
    """Name the functions the change touches in one Python file.

    A name the file defines twice is touched by any difference in either.

    Returns:
        The names, as `texts` names them, in the file's order.

    Raises:
        findings.RefusedError: the tree's file does not parse.

    """
    try:
        now = texts(Path(path).read_bytes(), path)
    except python_runs.UNPARSED as bad:
        raise findings.RefusedError(f"does not parse: {bad}", subject=path) from bad
    before = texts_before(path, base)
    return [name for name, text in now.items() if before.get(name) != text]


def measured(language: str) -> str:
    """Say, in the log, what a language's leg judges in the gate.

    Returns:
        The base the change is measured from.

    """
    base = queue_head.base()
    workflow_command.say(f"{label(language)}: judging what changed since {base}")
    return base


def start(count: int, largest: int, runners: int) -> None:
    """Write the step's outputs that say which shards to start (#3175).

    A leg can make several runs of its tool, each dealt from shard 1, so a
    shard past the largest run's count is dealt nothing by any of them.
    `count` is every run's mutants, `largest` is that one run's, which starts
    a shard for every SLICE of them and one at the least, and `runners` is
    how many the plan gives the language.
    """
    of = min(max(1, largest // SLICE), runners) if largest else 0
    workflow_command.assign(
        Path(inputs.required("GITHUB_OUTPUT")),
        {
            "count": str(count),
            "shards": shard.numbers(of),
            "of": str(of),
        },
    )
