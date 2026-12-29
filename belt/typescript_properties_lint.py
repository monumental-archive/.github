"""The design conditions of a repository's fast-check properties (#1549).

`belt typescript-properties-lint` is the body of
`lint:typescript-properties`. It reads the source of every tracked
TypeScript and JavaScript file outside `vendor/` and runs nothing: no
fast-check import outside a property file, and no property restating the
seed, the run count or a time bound (#2144: the belt runs properties
with no per-test limit), so a property that would override the belt's
bounds is red before it runs. belt/typescript_properties.py runs the
properties, and says which files they are and what the lockfile pins.
No fast-check in a tracked lockfile, or no such source, skips clean, by
name.

    belt typescript-properties-lint

Exits 0 when clean or skipped, 1 on a finding, 2 on a usage error.
"""

import argparse
import os
import re
from pathlib import Path, PurePath

from belt import decoded, findings, tracked, typed_std, workflow_command
from belt import typescript_properties as properties
from belt.skipped import Skip, skipped

LABEL = "lint:typescript-properties"
# Every source an import of fast-check can sit in. A property in a .js
# file is refused as an import outside a property file, since a
# TypeScript repository is TypeScript (#445).
SOURCES = ("*.ts", "*.tsx", "*.mts", "*.cts", "*.js", "*.jsx", "*.mjs", "*.cjs")

# An import of fast-check or any @fast-check/* package, in every form
# a module can take it: `from`, side-effect `import "…"`, dynamic
# `import(…)` and `require(…)`, subpaths included.
IMPORT = re.compile(
    r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)"""
    r"""["'](fast-check|@fast-check/[\w.-]+)(?:/[^"']*)?["']"""
)

# A property restating what the belt owns (#2144: the seed, the run
# count and the time): a `seed` or `numRuns` parameter (shorthand
# `{ seed }` included); fast-check's time limits, as keys and, for
# `interruptAfterTimeLimit` and `timeout`, as the plugins that are their
# only form in 5 (#3057); a key that turns off the plugins that record
# and report the run; or a call that adds such a plugin or replaces the
# global configuration the setup file installs (fast-check's, or
# vitest's `vi.setConfig`, which can set the test timeout). A `timeout`
# key is TIMEOUT's, as it belongs to whichever call holds it.
RESTATED = re.compile(
    r"\b(seed|numRuns|interruptAfterTimeLimit|skipAllAfterTimeLimit"
    r"|noGlobalPlugins|noDefaultPlugins)\b\s*[:,}]"
    r"|\b(configureGlobal|installGlobalPlugin|interruptAfterTimeLimit"
    r"|fc\s*\.\s*timeout|vi\s*\.\s*setConfig)\s*\("
)
# A `timeout` key, shorthand included: vitest's per-test option where
# it sits in an object argument of a `test`/`it` call, fast-check's
# everywhere else (`fc.assert`'s parameters, `test.prop`'s first call).
TIMEOUT = re.compile(r"\btimeout\b\s*[:,}]")

# A vitest test by its name, `test` or `it`, and the next call of the
# chain on it: its members, its type arguments, a tagged template, and
# the parenthesis (`test.prop([...])(`, `it.concurrent(`,
# `test.each<Row>(rows)(`, `` test.each`...`( ``). Read on the masked
# source, for structure only: a quote in a regex literal masks to the
# end of a line.
TEST = re.compile(r"(?<![\w$.])(?:test|it)(?![\w$])")
CALL = re.compile(
    r"(?:\s*\.\s*[A-Za-z_$][\w$]*)*"
    r"(?:\s*<.*?(?<!=)>(?=\s*[(`]))?"
    r"(?:\s*`.*?`(?=\s*\())?"
    r"\s*\(",
    re.DOTALL,
)
# vitest's third argument: a test's timeout, or its options.
TEST_ARGS_TIMEOUT = 2

# What `masked` blanks, each read from its opening character: a line
# comment to its newline, a block comment through `*/` (or the end), a
# quoted string's body to its closing quote (unclosed at a newline or
# the end, a backslash escaping the next character), and a template's
# text up to its closing backtick or a `${`.
COMMENT = re.compile(r"//[^\n]*|/\*.*?(?:\*/|\Z)", re.DOTALL)
STRING = re.compile(r"""(["'])((?:\\.?|(?!\1)[^\\\n])*)\1?""", re.DOTALL)
TEMPLATE_TEXT = re.compile(r"(?:\\.?|\$(?!\{)|[^`\\$])+", re.DOTALL)


def _template_step(text: str, i: int, stack: list[int]) -> tuple[int, int, int]:
    """Take one step inside a template literal.

    Returns:
        The next offset, and the span to blank: the template's text, or
        none at a `${` or the closing backtick.

    """
    if part := TEMPLATE_TEXT.match(text, i):
        return part.end(), *part.span()
    if text.startswith("${", i):
        stack[-1] = 1
        return i + 2, i, i
    stack.pop()  # the closing backtick
    return i + 1, i, i


def _code_step(text: str, i: int, stack: list[int]) -> tuple[int, int, int]:
    """Take one step in code: a comment, a string, or one character.

    Returns:
        The next offset, and the span to blank: the comment whole, the
        string's body, or none.

    """
    if comment := COMMENT.match(text, i):
        return comment.end(), *comment.span()
    if string := STRING.match(text, i):
        return string.end(), *string.span(2)
    if text[i] == "`":
        stack.append(0)
    elif text[i] == "{" and stack:
        stack[-1] += 1
    elif text[i] == "}" and stack:
        stack[-1] -= 1
    return i + 1, i, i


def masked(text: str) -> str:
    """Blank every comment and string body, keeping offsets and newlines.

    Quotes and template delimiters stay; a template's `${...}` stays
    code. A regex literal is read as code, which a property file's
    test calls do not depend on.

    Returns:
        `text` of the same length, with those characters as spaces.

    """
    out = list(text)
    # One entry per open template: how many braces are open inside its
    # current `${`, 0 in the template's own text. Empty is plain code.
    stack: list[int] = []
    i = 0
    while i < len(text):
        step = _template_step if stack and stack[-1] == 0 else _code_step
        i, start, end = step(text, i, stack)
        for k in range(start, end):
            if out[k] != "\n":
                out[k] = " "
    return "".join(out)


def arguments_of(code: str, start: int) -> tuple[list[tuple[int, int]], int]:
    """Split the bracketed group opening at `start` into its arguments.

    Returns:
        Each top-level argument's (start, end) span, and the offset just
        past the group's closing bracket (len(code) when unclosed).

    """
    args: list[tuple[int, int]] = []
    depth, begin = 0, start + 1
    for i, c in enumerate(code[start:], start):
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                args.append((begin, i))
                return args, i + 1
        elif c == "," and depth == 1:
            args.append((begin, i))
            begin = i + 1
    args.append((begin, len(code)))
    return args, len(code)


def test_calls(code: str) -> list[list[tuple[int, int]]]:
    """Find each vitest test call's own arguments in the masked source.

    A chain can call more than once before the test itself
    (`test.prop([...])(name, fn)`, `test.skipIf(ci)(name, fn)`): the
    test's arguments are the last call's.

    Returns:
        Each test's argument spans, none for a name nothing calls.

    """
    tests: list[list[tuple[int, int]]] = []
    for name in TEST.finditer(code):
        calls: list[list[tuple[int, int]]] = []
        after = name.end()
        while call := CALL.match(code, after):
            args, after = arguments_of(code, call.end() - 1)
            calls.append(args)
        tests += calls[-1:]
    return tests


def restates(name: str, number: int, what: str) -> str:
    """Say that a property file sets a bound the belt owns.

    Returns:
        The finding, at its line.

    """
    return (
        f"{name}:{number}: restates {what}; the belt's seed, run count and"
        " time bound own every property"
    )


def time_bounds(name: str, text: str) -> list[str]:
    """Name each time a property file sets itself (#2144).

    A `timeout` key is matched on the raw text, as RESTATED is; the
    masked code only finds the test calls, their third argument and
    which object arguments are a test's options, for the wording.

    Returns:
        One finding per vitest per-test timeout (a third argument, or a
        `timeout` in a test's options) and per fast-check `timeout`.

    """
    code = masked(text)
    found: list[tuple[int, str]] = []
    options: list[tuple[int, int]] = []
    for args in test_calls(code):
        objects = [
            (start, end)
            for start, end in args[1:]
            if code[start:end].lstrip().startswith("{")
        ]
        options += objects
        # `test(name, fn, timeout)`; in `test(name, options, fn)` the
        # third is the body, and the options' `timeout` is TIMEOUT's.
        if len(args) > TEST_ARGS_TIMEOUT and args[1] not in objects:
            start, end = args[TEST_ARGS_TIMEOUT]
            third = code[start:end]
            if third.strip() and args[TEST_ARGS_TIMEOUT] not in objects:
                at = start + len(third) - len(third.lstrip())
                found.append((at, "a per-test timeout (test()'s third argument)"))
    for match in TIMEOUT.finditer(text):
        at = match.start()
        vitest = any(at in range(start, end) for start, end in options)
        what = "vitest's timeout option" if vitest else "fast-check's timeout"
        found.append((at, what))
    return [
        # The text to the match's first character ends in the match's line.
        restates(name, len(decoded.lines(text[: at + 1])), what)
        for at, what in sorted(found)
    ]


def restated(name: str, text: str) -> list[str]:
    """Name each bound a property file restates.

    Every bound is matched on the raw text, a comment or string
    included: a loud false positive, never a silent pass. The masked
    code only gives time_bounds the structure of a call.

    Returns:
        One finding per restatement; empty when it restates none.

    """
    found = []
    for number, line in enumerate(decoded.lines(text), 1):
        for match in RESTATED.finditer(line):
            what = typed_std.group(match, 1) or (
                re.sub(r"\s+", "", typed_std.required(match, 2)) + "()"
            )
            found.append(restates(name, number, what))
    return found + time_bounds(name, text)


def imported(name: str, text: str) -> list[str]:
    """Name each import of fast-check in a file that is no property file.

    Returns:
        One finding per import; empty when it imports none.

    """
    return [
        f"{name}:{number}: imports {typed_std.required(match, 1)}"
        " but is not a *.prop.test.{ts,tsx,mts,cts} file"
        for number, line in enumerate(decoded.lines(text), 1)
        for match in IMPORT.finditer(line)
    ]


def lint_findings(files: list[str]) -> list[str]:
    """Name each import outside a property file and each restatement.

    Returns:
        One line per finding; empty when clean.

    """
    found = []
    for name in files:
        try:
            text = decoded.text_file(Path(name))
        except (OSError, decoded.UndecodableError) as err:
            found.append(f"{name}: {err}")
            continue
        path = PurePath(name)
        if any(path.match(pattern) for pattern in properties.PROPERTY_FILES):
            found += restated(name, text)
        else:
            found += imported(name, text)
    return found


def sources() -> list[str] | Skip:
    """Find what the lint reads: the command's first step.

    Returns:
        The tracked sources; the skip where no tracked lockfile carries
        fast-check or no source is tracked.

    """
    if "fast-check" not in properties.lock_pins():
        return Skip("no fast-check in a tracked lockfile")
    return tracked.tracked(properties.NOT_VENDORED, *SOURCES) or Skip(
        "no TypeScript or JavaScript tracked"
    )


def lint(files: list[str]) -> int:
    """Hold every tracked source to the design conditions.

    Returns:
        0 when clean.

    Raises:
        findings.RefusedError: a source breaks a condition, each named.

    """
    found = lint_findings(files)
    if found:
        raise findings.RefusedError(
            "properties live in *.prop.test.* files and take the belt's bounds:",
            found,
        )
    workflow_command.say(f"{LABEL}: {len(files)} file(s) clean")
    return 0


def main(argv: list[str]) -> int:
    """Lint the tracked sources, where the repository has fast-check.

    Returns:
        0 when clean or skipped; argparse's 2 on a usage error.

    """
    argparse.ArgumentParser(
        prog="belt typescript-properties-lint", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    # The task this command reports for, where mise named none (#1934).
    os.environ.setdefault("MISE_TASK_NAME", LABEL)
    found = sources()
    if isinstance(found, Skip):
        return skipped(found.why)
    return lint(found)
