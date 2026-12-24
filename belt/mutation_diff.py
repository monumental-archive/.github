"""What a change touched, for the mutation the gate runs (#2977).

A language's leg in the gate judges the code a change touches: you touch
it, you kill it. Each mutation tool selects from a diff in its own way,
and each leg asks this module for the diff, so no two legs read one
change differently.

THE DIFF IS OF THE TREE THE TOOL MUTATES, the tracked files as they
stand, against the change's base (belt/queue_head.py's `base`): in the
gate that is the head commit, in a clone it holds an uncommitted edit
too. So the lines it names are the lines the tool reads. It is read
three ways, as each tool selects: the diff itself (`patch`,
cargo-mutants), the lines it adds (`added`, StrykerJS) and the files it
changes (`changed`, gomu and mutmut).

A SETTING OUTSIDE THE TREE CHANGES NOTHING (PINNED). `diff.noprefix`,
`diff.mnemonicPrefix` and `color.diff` in a user's config change what a
bare `git diff` prints, and a tool handed that diff finds no file in it,
selects nothing and passes. git's own flags pin each.

ONLY WHAT THE CHANGE TOUCHES, WHATEVER IT TOUCHES (#3059). The file that
adopts a language's leg, and the leg's tool in a lockfile, can change
the verdict on a line nobody touched. They are judged as any other file
is, by what of them changed, and the weekly run, which judges every
mutant, judges what they moved. A tool the belt pins (cargo-mutants,
gomu, mutmut) moves with the repository's canon pin, and is the weekly
run's the same way.

What else every leg shares in the gate is here too: how it names itself
(`label`), where it is measured from (`measured`) and, for Rust and Go,
how long one mutant's tests get (TIMEOUT).

Imported, never run; stdlib only.
"""

import re

from belt import findings, queue_head, tracked, typed_std

# The seconds one mutant's tests get in the gate, in Rust and in Go,
# however fast the runner ran the unmutated ones (#2977). It is
# cargo-mutants' own figure for a run with nothing to scale from.
# StrykerJS keeps its own timeout, scaled from each mutant's tests: under
# a fixed one, a mutant whose tests take longer reads as killed (#2996).
# mutmut keeps its own too, in CPU time, which a loaded runner does not
# move (#2698).
TIMEOUT = 300
# What pins the diff git prints, where a user's config could change it.
PINNED = (
    "--default-prefix",
    "--no-color",
    "--no-ext-diff",
    "--no-textconv",
    "--find-renames",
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


def patch(base: str) -> bytes:
    """Diff the tree against the base, as a tool reads a diff.

    Returns:
        The unified diff, `a/` and `b/` before its paths.

    """
    return touched("diff", *PINNED, base, "--")


def added(base: str) -> dict[str, list[range]]:
    """Read the lines the change adds to each file, or rewrites.

    A renamed file is its new name, and holds only the lines the rename
    came with. A deletion adds none, so a file that only lost lines is
    not in the answer.

    git prints one part per file, in the order it names the files, so
    each part is taken with its name and no name is read out of a diff.

    Returns:
        Each file's runs of added lines, in the file's order.

    """
    listed = touched("diff", "--name-only", "--find-renames", "-z", base, "--")
    flags = ("--unified=0", "--inter-hunk-context=0")
    diff = touched("diff", *PINNED, *flags, base, "--").decode(errors="replace")
    parts = SECTION.split(diff)[1:]
    found: dict[str, list[range]] = {}
    for path, part in zip(tracked.split(listed), parts, strict=True):
        for hunk in HUNK.finditer(part):
            start = int(typed_std.required(hunk, "start"))
            count = int(hunk["count"] or 1)
            if count:
                found.setdefault(path, []).append(range(start, start + count))
    return found


def changed(base: str) -> list[str]:
    """Name every tracked file that differs from the base.

    Returns:
        The paths, in git's order: a deleted file too, and a renamed one
        under both names.

    """
    return tracked.split(
        touched("diff", "--name-only", "--no-renames", "-z", base, "--")
    )


def measured(language: str) -> str:
    """Say, in the log, what a language's leg judges in the gate.

    Returns:
        The base the change is measured from.

    """
    base = queue_head.base()
    print(f"{label(language)}: judging what changed since {base}")
    return base
