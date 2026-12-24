"""A repository's fast-check properties, under the belt's seed (#1549).

`belt typescript-properties gate|audit|lint` is the body of
`test:typescript-properties` (the gate), `audit:typescript-properties`
(the deep tests) and `lint:typescript-properties`: one command, so
the three tasks find the same files the same way (the TypeScript half
of #1332's shape). The runner (vitest) and fast-check are the
repository's own, read from its lockfile, and the belt pins neither;
what the belt owns is every bound on a property: the seed, the run
count and the time (#2144). A bound is proven from what fast-check
reports it did, never from the belt having set it (#3057).

THE SUBJECT is every tracked `*.prop.test.{ts,tsx,mts,cts}` outside
`vendor/`, run by the repository's own `node_modules/.bin/vitest` with
fast-check's seed and run count set by the belt: a fixed seed in the
gate (1336, the testing standard's issue, and 200 runs), so two runs
execute the same examples; in the audit a fresh one (or
ORG_PROPERTY_SEED, to replay) and 10,000 runs, the seed printed first
so a failure replays. No fast-check in a tracked lockfile skips clean,
by name (the lockfile decides, as for the coverage leg, #1357); so does
no property file. A property file with no vitest in the lockfile, or
none installed, is red.

THE LINT (`lint`) reads the design conditions from the source of every
tracked TypeScript and JavaScript file outside `vendor/`: no fast-check
import outside a property file, and no property restating the seed,
the run count or a time bound (#2144: the belt runs properties with no
per-test limit), so a property that would override the belt's bounds
is red before it runs.

THE GATE'S QUESTION FIRST: the repository's OWN run must not collect a
property file (#1549, ruling of 2026-11-19), or its `test` task would
run the properties a second time, unseeded, inside the same gate.
vitest answers which files it collects from the repository's config as
vitest resolves it (`vitest list --filesOnly` loads the config and runs
no globalSetup), so this reads the evaluated include/exclude, never the
config's text. The audit is not a gate and does not ask.

A SHARD IS A SHARE OF THE RUNS (#3057), in the gate and in the audit: a
file cannot be split, and its runs can. ORG_SHARD=k/n runs every
property file at shard k's share of the profile's runs (`share`), at
the seed k - 1 above the run's, so each draws examples of its own. A
shorter run at one seed is the start of a longer one, so what any shard
finds replays unsharded at the seed it printed. Where the row records
(ORG_SHARD_REPORTS), the shard reports `runs k/n` of `runs 1/n` to
`runs n/n` for the gate's union check (belt/shard.py).
vitest is named every property file as an argument, which it reads as a
substring filter, not a path (#2736): a filter can match only a file
already in the run.

HOW THE SEED REACHES FAST-CHECK (the verdict entry in
docs/tooling-verdicts.md has the measurements). fast-check reads no
environment variable, so the seed has to be set from inside the test
process: `fc.configureGlobal`. vitest's CLI refuses `--setupFiles`
(`CACError: Unknown option`), so the setup file reaches vitest through
a WRAPPER CONFIG this command writes to a scratch directory and hands
vitest with `-c`. The wrapper imports the repository's own vitest
config unchanged and adds, for this run only, to the repository's own
reporters (vitest's "default" where it names none) a JSON report and a
reporter whose `onInit` hands the belt's setup file to every project
vitest resolved, however the config declared it (#2104): a project does
not inherit the root's `setupFiles`. The same hook sets each project's
`exclude` to vitest's default, so a repository that keeps properties
out of its own suite still has them run here, and sets each project's
`testTimeout` to 0, which vitest reads as no per-test limit (#2144):
the audit runs 50 times the gate's examples, so the one limit is the
job's `timeout-minutes`, as `deadline=None` is for Python. Hook
timeouts are untouched. A root `test.testTimeout` alone does not reach
an inline project, so the bound is set where the seed is. Where the
config has no `test.projects`, the wrapper also narrows `include` to
exactly the tracked property files, so a property the repository's own
globs miss still runs; where it has projects, the file filters put each
property file in the project whose `include` matches it, and a file no
project includes does not run. Nothing is written into the repository.
The repository's config is the first of `vitest.config.*` then
`vite.config.*` it tracks, in vitest's own lookup order.

The setup file configures every fast-check instance the repository can
import — `fast-check` itself and the `fc` that `@fast-check/vitest`
re-exports — because a pnpm tree that depends only on
`@fast-check/vitest` cannot import `fast-check` by name.

WHAT PROVES THE RUN (#3057). Into each instance the setup file installs
one plugin, fast-check's own mechanism since 4.10.0. It digests each
example as it runs, keeping none, and as each property ends it appends
one record to the file ORG_PROPERTY_RECORDS names: the test, the runs
and the seed fast-check reports, whether the run was interrupted, the
digest, and a failure's replay path. fast-check still throws its own
report of a failure, after the record is written, so a failure found
survives a process that dies later. The belt holds every record to the
seed and the run count this shard was dealt, and prints each as one
line: two gate runs of one commit print the same lines, which is the
determinism claim made visible. vitest exits 0 for a filter that
matched nothing it could run, or for a file no project includes, so its
JSON report is the proof that each property file ran a test and that no
other file ran; and `onInit` changing a project's config is not a
contract vitest documents, so a file that ran and left no record is red
by name rather than green at fast-check's own random seed.

    belt typescript-properties gate|audit|lint

Exits 0 when clean or skipped, 1 on a finding (or vitest's own status
when it fails), 2 on a usage error or a malformed ORG_PROPERTY_SEED or
ORG_SHARD.
"""

import argparse
import json
import os
import random
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

from belt import (
    coverage_js_runner,
    decoded,
    findings,
    shard,
    tool_run,
    tracked,
    typed_std,
)
from belt.skipped import Skip, skipped

EXIT_USAGE = 2

# The lockfile reader is coverage_js_runner.py's, so the TypeScript
# legs agree on what "the lockfile pins vitest" means (#1357).
ENTRY: str = coverage_js_runner.ENTRY
VITEST: re.Pattern[str] = coverage_js_runner.RUNNER
FAST_CHECK = re.compile(
    ENTRY.format(name=r"fast-check|@fast-check/[\w.-]+"), re.MULTILINE
)

# A property file: `*.prop.test.` and a TypeScript extension. The four
# are the four TypeScript compiles; a property in a .js file is refused
# as an import outside a property file, since a TypeScript repository
# is TypeScript (#445).
PROPERTY = re.compile(r"\.prop\.test\.(?:ts|tsx|mts|cts)$")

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

# vitest's own default exclude (vitest 4: node_modules and .git only).
DEFAULT_EXCLUDE = ["**/node_modules/**", "**/.git/**"]

SETUP = """\
// Written by the belt's typescript_properties.py for one run (#1549).
import { createHash } from "node:crypto";
import { appendFileSync } from "node:fs";
import { expect } from "vitest";

const seed = Number(process.env.ORG_PROPERTY_SEED);
const numRuns = Number(process.env.ORG_PROPERTY_RUNS);
if (!Number.isInteger(seed) || !Number.isInteger(numRuns)) {
  throw new Error(
    "typescript-properties: ORG_PROPERTY_SEED and ORG_PROPERTY_RUNS"
    + " must be integers",
  );
}
const found: any[] = [];
try { found.push(await import("fast-check")); } catch {}
try { found.push((await import("@fast-check/vitest")).fc); } catch {}
if (found.length === 0) {
  throw new Error(
    "typescript-properties: neither fast-check nor @fast-check/vitest"
    + " is importable here",
  );
}
const records = process.env.ORG_PROPERTY_RECORDS;
if (!records) {
  throw new Error("typescript-properties: ORG_PROPERTY_RECORDS is unset");
}
for (const fc of found) {
  if (typeof fc.installGlobalPlugin !== "function") {
    throw new Error(
      "typescript-properties: this fast-check has no installGlobalPlugin:"
      + " the belt needs fast-check 4.10.0 or later",
    );
  }
  // An instance can be met twice: through two imports, and by a worker
  // that sets up more than one file. The belt's seed says it holds the
  // plugin already.
  if (fc.readConfigureGlobal().seed === seed) continue;
  fc.configureGlobal({ seed, numRuns });
  fc.installGlobalPlugin(() => {
    const digest = createHash("sha256");
    return {
      decorateRun: (run: any) => (value: any, ...context: any[]) => {
        digest.update(`${fc.stringify(value)}\\n`);
        return run(value, ...context);
      },
      // Records and never throws: fast-check's own report of a failure
      // follows it.
      onAllRunsComplete: (out: any) => {
        const { testPath, currentTestName } = expect.getState();
        const record = {
          file: testPath,
          test: currentTestName ?? "outside a test",
          runs: out.numRuns,
          seed: out.seed,
          interrupted: out.interrupted,
          examples: digest.digest("hex").slice(0, 16),
          failed: out.failed,
          path: out.counterexamplePath,
        };
        appendFileSync(records, `${JSON.stringify(record)}\\n`);
      },
    };
  });
}
"""

WRAPPER = """\
// Written by the belt's typescript_properties.py for one run (#1549).
{import_line}
const files = {files};
const setup = {setup};
const exclude = {exclude};
// Every project vitest resolved, however the config declared it (an
// inline object, a string, a glob), takes the belt's seed (#2104). A
// project does not inherit the root's setupFiles, and onInit runs once
// after vitest has resolved them all, the root project included.
const seeder = {{
  onInit(vitest: any) {{
    for (const project of vitest.projects) {{
      project.config.setupFiles = [...project.config.setupFiles, setup];
      project.config.exclude = [...exclude];
      // No per-test limit (#2144): the job's timeout-minutes bounds the
      // run, at 200 examples or 10,000. 0 is vitest's "no limit";
      // hookTimeout stays the repository's.
      project.config.testTimeout = 0;
    }}
  }},
}};
export default async (env: any) => {{
  let config: any = {config_expr};
  if (typeof config === "function") config = await config(env);
  config = (await config) ?? {{}};
  const test = config.test ?? {{}};
  // Without projects the root's include is narrowed to exactly the
  // tracked property files; with them, the file filters pick each
  // file's project, and a file no project includes does not run.
  const narrowed = test.projects === undefined ? {{ include: files, exclude }} : {{}};
  return {{
    ...config,
    test: {{
      ...test,
      ...narrowed,
      // The repository's own reporters kept: they print the run.
      reporters: [...(test.reporters ?? ["default"]), "json", seeder],
      outputFile: {{ json: process.env.ORG_PROPERTY_REPORT }},
    }},
  }};
}};
"""


# The tracked files each part reads, outside vendor/ (the belt's walk
# rule: vendored code is upstream's).
LOCKFILES = ("pnpm-lock.yaml", "package-lock.json", "yarn.lock", "bun.lock")
PROPERTY_FILES = (
    "*.prop.test.ts",
    "*.prop.test.tsx",
    "*.prop.test.mts",
    "*.prop.test.cts",
)
SOURCES = ("*.ts", "*.tsx", "*.mts", "*.cts", "*.js", "*.jsx", "*.mjs", "*.cjs")
NOT_VENDORED = ":!vendor/**"
# Where the repository's own vitest is, and its config, in vitest's
# own lookup order.
RUNNER = "node_modules/.bin/vitest"
CONFIGS = tuple(
    f"{base}.{ext}"
    for base in ("vitest.config", "vite.config")
    for ext in ("ts", "mts", "cts", "js", "mjs", "cjs")
)
# The runner a shard's report names.
REPORTED = "typescript-properties"
# Every seed is below this: fast-check takes a 32-bit signed integer.
SEED_BOUND = 2**31


@dataclass(frozen=True)
class Profile:
    """What a task runs the properties with."""

    label: str
    # None for the audit, which draws one or is given it.
    seed: int | None
    # The whole run's, dealt over its shards.
    runs: int


PROFILES = {
    # Fixed: the gate is deterministic. The number is the testing
    # standard's issue (#1336), and nothing else about it matters.
    "gate": Profile("test:typescript-properties", 1336, 200),
    "audit": Profile("audit:typescript-properties", None, 10000),
}
LINT = "lint:typescript-properties"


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

    def line(offset: int) -> int:
        return text[:offset].count("\n") + 1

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
        f"{name}:{line(at)}: restates {what}; the belt's seed, run count and"
        " time bound own every property"
        for at, what in sorted(found)
    ]


def carried(lockfiles: list[str]) -> set[str]:
    """Read what the lockfiles carry of fast-check and vitest.

    Returns:
        `fast-check` and/or `vitest`, for what any lockfile pins.

    """
    texts = [decoded.load_text(Path(f).read_bytes()) for f in lockfiles]
    return {
        name
        for name, pattern in (("fast-check", FAST_CHECK), ("vitest", VITEST))
        if any(pattern.search(text) for text in texts)
    }


def lint_findings(files: list[str]) -> list[str]:
    """Name each import outside a property file and each restatement.

    Returns:
        One line per finding; empty when clean.

    """
    found = []
    for name in files:
        try:
            text = decoded.load_text(Path(name).read_bytes())
        except (OSError, decoded.UndecodableError) as err:
            found.append(f"{name}: {err}")
            continue
        if not PROPERTY.search(name):
            for number, line in enumerate(text.splitlines(), 1):
                found.extend(
                    f"{name}:{number}: imports {typed_std.required(match, 1)}"
                    " but is not a *.prop.test.{ts,tsx,mts,cts} file"
                    for match in IMPORT.finditer(line)
                )
            continue
        # Every bound is matched on the raw text, a comment or string
        # included: a loud false positive, never a silent pass. The
        # masked code only gives time_bounds the structure of a call.
        for number, line in enumerate(text.splitlines(), 1):
            for match in RESTATED.finditer(line):
                what = typed_std.group(match, 1) or (
                    re.sub(r"\s+", "", typed_std.required(match, 2)) + "()"
                )
                found.append(
                    f"{name}:{number}: restates {what}; the belt's seed, run"
                    " count and time bound own every property"
                )
        found.extend(time_bounds(name, text))
    return found


def stage(scratch: Path, config: str | None, files: list[str]) -> Path:
    """Write the wrapper config and the setup file into `scratch`.

    Returns:
        The wrapper config's path.

    """
    setup = scratch / "org-property-setup.mts"
    setup.write_text(SETUP)
    if config:
        target = json.dumps(str(Path(config).resolve()))
        import_line = f"import * as repo from {target};"
        config_expr = "repo.default"
    else:
        import_line = "// The repository has no vitest config."
        config_expr = "{}"
    wrapper = scratch / "org-property.config.mts"
    wrapper.write_text(
        WRAPPER.format(
            import_line=import_line,
            config_expr=config_expr,
            files=json.dumps(files),
            exclude=json.dumps(DEFAULT_EXCLUDE),
            setup=json.dumps(str(setup)),
        )
    )
    return wrapper


def relative(path: str) -> str:
    """Name a file as the tracked files are named, from the working directory.

    Returns:
        Its path from there, `..` included.

    """
    return str(Path(path).resolve().relative_to(Path.cwd(), walk_up=True))


def report_runs(data: object) -> dict[str, int]:
    """Read vitest's JSON report: how many tests each file ran.

    A missing or empty `testResults`, `name` or `assertionResults`
    reads as none, as vitest leaves them out: an entry with no name is
    no file's. A field of another shape is refused by name, through
    `decoded`'s readers.

    Returns:
        Each test file, as the tracked files are named, and its test count.

    """
    out: dict[str, int] = {}
    results = decoded.as_object(data, "the report").get("testResults") or []
    for index, item in enumerate(decoded.as_array(results, "testResults")):
        where = f"testResults[{index}]"
        result = decoded.as_object(item, where)
        name = result.get("name")
        if not name:
            continue
        tests = result.get("assertionResults") or []
        out[relative(decoded.as_str(name, f"{where}.name"))] = len(
            decoded.as_array(tests, f"{where}.assertionResults")
        )
    return out


def listed_files(data: object) -> set[str]:
    """Read `vitest list --filesOnly --json`: the files it collects.

    An entry of another shape is refused by name, through `decoded`'s
    readers.

    Returns:
        Each file's resolved path.

    """
    out: set[str] = set()
    for index, item in enumerate(decoded.as_array(data, "the listing")):
        where = f"listing[{index}]"
        entry = decoded.as_object(item, where)
        file = decoded.as_str(entry.get("file"), f"{where}.file")
        out.add(str(Path(file).resolve()))
    return out


def reported(report: Path) -> dict[str, int]:
    """Read the JSON report vitest wrote of its run.

    Returns:
        Each test file, as the tracked files are named, and its test count.

    Raises:
        findings.RefusedError: vitest left no report, or not one of its
            own shape.

    """
    try:
        return report_runs(decoded.load_json(report.read_bytes()))
    except OSError as err:
        raise findings.RefusedError(
            f"no vitest JSON report at {report} ({err.__class__.__name__})"
        ) from err
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"no vitest JSON report at {report} ({err})"
        ) from err


@dataclass(frozen=True, kw_only=True)
class Record:
    """What fast-check reported of one property, as the setup file wrote it."""

    # Relative to the working directory, as the tracked files are named.
    file: str
    test: str
    runs: int
    seed: int
    interrupted: bool
    # The digest of every example, in the order they ran.
    examples: str
    failed: bool
    # A failure's replay path; None where the property held, or failed
    # with no counterexample (too many of its examples were skipped).
    path: str | None

    def line(self) -> str:
        """Say what ran.

        Returns:
            The property's one line in the log.

        """
        return (
            f"fast-check: {self.test}: {self.runs} runs, seed {self.seed},"
            f" examples {self.examples}"
        )

    def replay(self) -> str:
        """Say how to run a failure again, in fast-check's own parameters.

        Returns:
            The failure's one line in the log.

        """
        path = "" if self.path is None else f", path: {json.dumps(self.path)}"
        return (
            f"failed: {self.file}: {self.test}: replay with"
            f" {{ seed: {self.seed}{path} }}"
        )


def by_file(record: Record) -> str:
    """Order the records by the file each is of.

    Returns:
        The file.

    """
    return record.file


def recorded(source: bytes) -> list[Record]:
    """Read the records the setup file appended, a JSON object to a line.

    A line of another shape is refused by its number, through `decoded`'s
    readers.

    Returns:
        Each property's record, file by file, a file's own in the order
        they ended: which file ends first is the machine's to say.

    """
    out: list[Record] = []
    for number, line in enumerate(source.splitlines(), 1):
        where = f"property record {number}"
        fields = decoded.as_object(decoded.load_json(line), where)
        path = fields.get("path")
        out.append(
            Record(
                file=relative(decoded.as_str(fields.get("file"), f"{where}: file")),
                test=decoded.as_str(fields.get("test"), f"{where}: test"),
                runs=decoded.as_int(fields.get("runs"), f"{where}: runs"),
                seed=decoded.as_int(fields.get("seed"), f"{where}: seed"),
                interrupted=decoded.as_bool(
                    fields.get("interrupted"), f"{where}: interrupted"
                ),
                examples=decoded.as_str(fields.get("examples"), f"{where}: examples"),
                failed=decoded.as_bool(fields.get("failed"), f"{where}: failed"),
                path=None if path is None else decoded.as_str(path, f"{where}: path"),
            )
        )
    return sorted(out, key=by_file)


@dataclass(frozen=True)
class Share:
    """What one shard runs of every property: this many runs, from this seed."""

    runs: int
    seed: int


def share(total: int, base: int, k: int, n: int) -> Share:
    """Deal shard k of n its share of a run (#3057).

    The first shards take one more where `n` does not divide the total,
    and each its own seed. 1/1 is the whole run at the base seed.

    Returns:
        The runs and the seed.

    """
    runs = total // n + (1 if k <= total % n else 0)
    return Share(runs, (base + k - 1) % SEED_BOUND)


def unproven(
    ran: dict[str, int], records: list[Record], files: list[str], dealt: Share
) -> list[str]:
    """Hold the run to what it was dealt, from what vitest and fast-check report.

    Returns:
        One line per property file that ran no test or left no record,
        per file that ran and is no property file, and per bound a
        record shows broken; empty when the run was its share.

    """
    left = {record.file for record in records}
    found = []
    for name in files:
        if ran.get(relative(name), 0) == 0:
            found.append(f"{name}: did not run, or ran no test")
        elif relative(name) not in left:
            found.append(f"{name}: ran, and fast-check recorded no property")
    found.extend(
        f"{name}: ran, and is not one of the run's property files"
        for name in sorted(set(ran) - {relative(file) for file in files})
    )
    for record in records:
        where = f"{record.file}: {record.test}"
        if record.seed != dealt.seed:
            found.append(f"{where}: ran at seed {record.seed}, not {dealt.seed}")
        if record.runs != dealt.runs:
            found.append(f"{where}: ran {record.runs} of its {dealt.runs} runs")
        if record.interrupted:
            found.append(f"{where}: was interrupted")
    return found


def leaked(listing: Path, files: list[str]) -> list[str]:
    """Name each property file the repository's own vitest run collects.

    A listing that cannot be read raises OSError, and one that is not
    vitest's raises `decoded.UndecodableError`, each for the caller to
    name.

    Returns:
        Those files, in the order given.

    """
    found = listed_files(decoded.load_json(listing.read_bytes()))
    return [f for f in files if str(Path(f).resolve()) in found]


def seed_of(profile: Profile) -> int:
    """Name the seed the whole run takes: the gate's, or the audit's.

    Returns:
        The gate's fixed seed; for the audit ORG_PROPERTY_SEED, or a
        fresh one when it is unset or empty.

    Raises:
        findings.RefusedError: ORG_PROPERTY_SEED is no seed, a usage
            error.

    """
    if profile.seed is not None:
        return profile.seed
    given = os.environ.get("ORG_PROPERTY_SEED")
    if not given:
        return random.randrange(SEED_BOUND)
    if not re.fullmatch(r"[0-9]+", given):
        raise findings.RefusedError(
            f"ORG_PROPERTY_SEED must be a non-negative integer, got '{given}'",
            status=EXIT_USAGE,
        )
    return int(given)


@dataclass(frozen=True)
class Population:
    """What a task works on: the lockfiles' pins, and the task's files."""

    pins: set[str]
    files: list[str]


def population(name: str) -> Population | Skip:
    """Find what one task works on: the command's first step.

    Returns:
        The pins and the lint's sources, or the pins and the property
        files; the skip where no lockfile carries fast-check or no such
        file is tracked.

    """
    pins = carried(tracked.tracked(*LOCKFILES))
    if "fast-check" not in pins:
        return Skip("no fast-check in a tracked lockfile")
    if name == "lint":
        sources = tracked.tracked(NOT_VENDORED, *SOURCES)
        if not sources:
            return Skip("no TypeScript or JavaScript tracked")
        return Population(pins, sources)
    files = tracked.tracked(NOT_VENDORED, *PROPERTY_FILES)
    if not files:
        return Skip("no *.prop.test.{ts,tsx,mts,cts} tracked")
    return Population(pins, files)


def lint(label: str, sources: list[str]) -> int:
    """Hold every tracked source to the design conditions.

    Returns:
        0 when clean.

    Raises:
        findings.RefusedError: a source breaks a condition, each named.

    """
    found = lint_findings(sources)
    if found:
        raise findings.RefusedError(
            "properties live in *.prop.test.* files and take the belt's bounds:",
            found,
        )
    print(f"{label}: {len(sources)} file(s) clean")
    return 0


def runner(pins: set[str]) -> Path:
    """Find the repository's own vitest, refusing by name where there is none.

    Returns:
        Its path.

    Raises:
        findings.RefusedError: the lockfile pins no vitest, or none is
            installed.

    """
    if "vitest" not in pins:
        raise findings.RefusedError(
            "*.prop.test.* tracked but the lockfile pins no vitest —",
            ["the leg runs properties with the repository's own vitest (#1549)"],
        )
    vitest = Path.cwd() / RUNNER
    if not os.access(vitest, os.X_OK):
        raise findings.RefusedError(
            "vitest is in the lockfile but not installed — install from the",
            ["lockfile first (pnpm install --frozen-lockfile, or npm ci)"],
        )
    return vitest


def collects_none(
    vitest: Path, scratch: Path, files: list[str], config: str | None
) -> None:
    """Hold the repository's own run to collecting no property file.

    Raises:
        findings.RefusedError: vitest cannot list what the run collects,
            its list cannot be read, or the run collects a property file.

    """
    listing = scratch / "collected.json"
    listed = subprocess.run(
        [vitest, "list", "--filesOnly", f"--json={listing}", "--root", Path.cwd()],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        errors="replace",
    )
    if listed.returncode != 0:
        raise findings.RefusedError(
            "vitest could not list the files the repository's own config collects:",
            listed.stdout.splitlines(),
        )
    try:
        found = leaked(listing, files)
    except OSError as err:
        raise findings.RefusedError(
            f"no readable vitest file list at {listing} ({err.__class__.__name__})"
        ) from err
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"no readable vitest file list at {listing} ({err})"
        ) from err
    if found:
        raise findings.RefusedError(
            "the repository's own vitest run collects these property files,",
            [
                "so its test task runs them a second time with no seed:",
                *(f"  {name}" for name in found),
                (
                    "add the property pattern to test.exclude in"
                    f" {config or 'a vitest.config.ts'}, beside vitest's"
                ),
                "defaults (configDefaults from vitest/config):",
                '  exclude: [...configDefaults.exclude, "**/*.prop.test.*"],',
            ],
        )


def shard_named() -> tuple[int, int]:
    """Read which share of the run this is, from ORG_SHARD.

    Returns:
        (k, n); 1/1, the whole run, where no shard is named.

    Raises:
        findings.RefusedError: ORG_SHARD is not k/n, a usage error.

    """
    try:
        return shard.parse(os.environ.get(shard.VARIABLE, "")) or (1, 1)
    except findings.RefusedError as err:
        raise findings.RefusedError(str(err), status=EXIT_USAGE) from err


def run(name: str) -> int:
    """Run one task's properties, or its lint.

    Returns:
        0 when clean or skipped, vitest's status when it fails; a
        finding, or a malformed seed or shard, is a refusal.

    """
    label = LINT if name == "lint" else PROFILES[name].label
    # The task this command reports for, where mise named none (#1934).
    os.environ.setdefault("MISE_TASK_NAME", label)
    found = population(name)
    if isinstance(found, Skip):
        return skipped(found.why)
    if name == "lint":
        return lint(label, found.files)
    return properties(name, found)


@dataclass(frozen=True)
class Ran:
    """One run of the property files: what vitest is handed."""

    label: str
    dealt: Share
    files: list[str]
    config: str | None
    vitest: Path
    wrapper: Path
    scratch: Path


def properties(name: str, found: Population) -> int:
    """Run the property files: the gate's question first, then the run.

    Returns:
        0 when every file held, vitest's status when it fails; a finding,
        or a malformed seed or shard, is a refusal.

    """
    profile = PROFILES[name]
    label, files = profile.label, found.files
    base = seed_of(profile)
    k, n = shard_named()
    dealt = share(profile.runs, base, k, n)
    vitest = runner(found.pins)
    config = next((c for c in CONFIGS if tracked.has(c)), None)
    with tempfile.TemporaryDirectory() as named:
        scratch = Path(named)
        wrapper = stage(scratch, config, files)
        if name == "gate":
            collects_none(vitest, scratch, files, config)
        if name == "audit":
            print(
                f"{label}: seed {dealt.seed}"
                f" (reproduce: ORG_PROPERTY_SEED={dealt.seed})"
            )
        if n > 1:
            print(f"{label}: shard {k}/{n}, {dealt.runs} of {profile.runs} runs")
        shard.report(
            REPORTED, "", [f"runs {i}/{n}" for i in range(1, n + 1)], [f"runs {k}/{n}"]
        )
        return held(
            Ran(label, dealt, files, config, vitest, wrapper, scratch),
            audit=name == "audit",
        )


def held(ran: Ran, *, audit: bool) -> int:
    """Run the property files as dealt, and prove from the records they were.

    Returns:
        0 when every file held, the gate's vitest status when it fails;
        the audit's is `refuse`'s to say.

    Raises:
        findings.RefusedError: the run is not proven to be what it was
            dealt.

    """
    print(
        f"{ran.label}: seed {ran.dealt.seed}, {ran.dealt.runs} runs per property,"
        f" {ran.config or 'no vitest config'}",
        flush=True,
    )
    report = ran.scratch / "report.json"
    left = ran.scratch.joinpath(
        "records",  # pragma: no mutate -- a scratch file's name; the setup file reads the path from ORG_PROPERTY_RECORDS
    )
    left.touch()
    # A vitest killed by a signal reads as a shell reads it.
    status = tool_run.status(
        subprocess.run(
            [ran.vitest, "run", "--root", Path.cwd(), "-c", ran.wrapper, *ran.files],
            env=os.environ
            | {
                "ORG_PROPERTY_SEED": str(ran.dealt.seed),
                "ORG_PROPERTY_RUNS": str(ran.dealt.runs),
                "ORG_PROPERTY_REPORT": str(report),
                "ORG_PROPERTY_RECORDS": str(left),
            },
        ).returncode
    )
    records = recorded(left.read_bytes())
    replays = [record.replay() for record in records if record.failed]
    # Out before a refusal, which is on stderr and speaks of the lines above it.
    for line in [*(record.line() for record in records), *replays]:
        print(line, flush=True)
    if status != 0:
        if audit:
            refuse(status, report, ran.dealt.seed)
        return status
    found = unproven(reported(report), records, ran.files, ran.dealt)
    if found:
        raise findings.RefusedError("the run is not what it was dealt:", found)
    print(f"{ran.label}: every property file held")
    return 0


def refuse(status: int, report: Path, seed: int) -> NoReturn:
    """Say what the audit's failed vitest means: a counterexample, or no end.

    vitest writes its report as the run ends, so a run with none did not
    finish, and its status says nothing of the properties (#3057).

    Raises:
        findings.RefusedError: which of the two, at vitest's status.

    """
    try:
        reported(report)
    except findings.RefusedError as err:
        raise findings.RefusedError(
            f"vitest ended with status {status} and left no report:"
            " the run did not finish",
            status=status,
        ) from err
    raise findings.RefusedError(
        f"seed {seed} — commit each counterexample above as a fixed",
        ["example of its property, with its fix, and the gate replays it"],
        status=status,
    )


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    profile: str


def main(argv: list[str]) -> int:
    """Run the named task's properties, or its lint.

    Returns:
        The run's status; argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt typescript-properties", description=__doc__.splitlines()[0]
    )
    parser.add_argument("profile", choices=("audit", "gate", "lint"))
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- Args only types the fields the parser sets; a bare Namespace holds the same
    )
    return run(args.profile)
