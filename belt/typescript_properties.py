"""A repository's fast-check properties, under the belt's seed (#1549).

`belt typescript-properties gate|audit` is the body of
`test:typescript-properties` (the gate) and
`audit:typescript-properties` (the deep tests): one command, so the two
tasks find the same files the same way (the TypeScript half of #1332's
shape). belt/typescript_properties_lint.py reads the properties' source
and runs none. The runner (vitest) and fast-check are the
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
job's, as `deadline=None` is for Python: the gate's job has a
`timeout-minutes`, and a scheduled one has GitHub's six hours (#3161).
Hook timeouts are untouched. A root `test.testTimeout` alone does not
reach an inline project, so the bound is set where the seed is. Where the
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
digest, and a failure's replay path. The test is the one the property
ran in, kept in an AsyncLocalStorage that vitest's `aroundEach` enters
around each test (#3107): `expect`'s `currentTestName` is one value for
the whole worker, so with tests side by side it names the last started.
The store is one per worker, since an instance keeps the plugin of the
first file a worker sets up. A property run in a hook, or as its file
loads, is `outside a test`.
fast-check still throws its own report of a failure, after the record is
written, so a failure found survives a process that dies later. The belt
holds every record to the seed and the run count this shard was dealt,
and prints each as one line, ordered by file, test and digest, whichever
ended first: two gate runs of one commit print the same lines, which is
the determinism claim made visible. vitest exits 0 for a filter that
matched nothing it could run, or for a file no project includes, so its
JSON report is the proof that each property file ran a test and that no
other file ran; and `onInit` changing a project's config is not a
contract vitest documents, so a file that ran and left no record is red
by name rather than green at fast-check's own random seed.

    belt typescript-properties gate|audit

Exits 0 when clean or skipped, 1 on a finding (or vitest's own status
when it fails), 2 on a usage error or a malformed ORG_PROPERTY_SEED or
ORG_SHARD, 127 or 126 where vitest cannot be started
(belt/tool_run.py).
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
    decoded,
    findings,
    pinned,
    pnpm_lock,
    shard,
    tool_run,
    tracked,
    workflow_command,
)
from belt.skipped import Skip, skipped

EXIT_USAGE = 2

# What the lockfile pins, as pnpm_lock.py spells an entry.
VITEST = re.compile(pnpm_lock.ENTRY.format(name="vitest"))
FAST_CHECK = re.compile(
    pnpm_lock.ENTRY.format(name=r"(?:fast-check|@fast-check/[\w.-]+)")
)

# vitest's own default exclude (vitest 4: node_modules and .git only).
DEFAULT_EXCLUDE = ["**/node_modules/**", "**/.git/**"]

SETUP = """\
// Written by the belt's typescript_properties.py for one run (#1549).
import { AsyncLocalStorage } from "node:async_hooks";
import { createHash } from "node:crypto";
import { appendFileSync } from "node:fs";
import { aroundEach, expect } from "vitest";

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
// The test each property runs in, however many run side by side:
// vitest's own currentTestName is the worker's, the last test started.
// The store is made once per worker: with `isolate: false` this file runs
// again for each test file, while a fast-check instance keeps the first
// run's plugin, which must read the store every later run enters.
const running: AsyncLocalStorage<any> = (
  (globalThis as any)[Symbol.for("org.property.test")] ??= new AsyncLocalStorage()
);
aroundEach((runTest, { task }) => running.run(task, runTest));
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
        const record = {
          file: expect.getState().testPath,
          test: running.getStore()?.fullTestName ?? "outside a test",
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
      // No per-test limit (#2144): the gate's job bounds its 200
      // examples with a time limit, and GitHub's six hours the scheduled
      // 10,000 (#3161). 0 is vitest's "no limit"; hookTimeout stays the
      // repository's.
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


# The property files, by name, and the pathspec that leaves vendor/ out
# (the belt's walk rule: vendored code is upstream's).
PROPERTY_FILES = (
    "*.prop.test.ts",
    "*.prop.test.tsx",
    "*.prop.test.mts",
    "*.prop.test.cts",
)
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


def lock_pins() -> set[str]:
    """Read what the tracked lockfile pins of fast-check and vitest.

    Returns:
        `fast-check` and/or `vitest`; neither where no lockfile is
        tracked.

    """
    lock = pnpm_lock.read()
    return set() if lock is None else carried(lock)


def carried(lock: str) -> set[str]:
    """Read what the lockfile carries of fast-check and vitest.

    Returns:
        `fast-check` and/or `vitest`, for what it pins.

    """
    return {
        name
        for name, pattern in (("fast-check", FAST_CHECK), ("vitest", VITEST))
        if pattern.search(lock)
    }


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


def relative(path: Path) -> str:
    """Name a file as the tracked files are named, from the working directory.

    Returns:
        Its path from there, `..` included.

    """
    return str(path.resolve().relative_to(Path.cwd(), walk_up=True))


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
        out[relative(decoded.as_path(name, f"{where}.name"))] = len(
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
        file = decoded.as_path(entry.get("file"), f"{where}.file")
        out.add(str(file.resolve()))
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
        return report_runs(decoded.json_file(report))
    except decoded.UnreadableError as err:
        raise findings.RefusedError(
            f"no vitest JSON report ({err.why.__class__.__name__})", subject=str(report)
        ) from err
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"no vitest JSON report ({err})", subject=str(report)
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


def recorded(source: bytes) -> list[Record]:
    """Read the records the setup file appended, a JSON object to a line.

    A line of another shape is refused by its number, through `decoded`'s
    readers.

    Returns:
        Each property's record, by file, then test, then examples: which
        property ends first is the machine's to say.

    Raises:
        decoded.UndecodableError: a line is no JSON, by its number.

    """
    out: list[Record] = []
    for number, line in enumerate(decoded.lines(source), 1):
        where = f"property record {number}"
        try:
            record = decoded.load_json(line)
        except decoded.UndecodableError as err:
            raise decoded.UndecodableError(f"{where}: {err}") from err
        fields = decoded.as_object(record, where)
        path = fields.get("path")
        out.append(
            Record(
                file=relative(decoded.as_path(fields.get("file"), f"{where}: file")),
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
    out.sort(key=lambda record: (record.file, record.test, record.examples))
    return out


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
    named = {name: relative(Path(name)) for name in files}
    found = []
    for name, file in named.items():
        if ran.get(file, 0) == 0:
            found.append(f"{name}: did not run, or ran no test")
        elif file not in left:
            found.append(f"{name}: ran, and fast-check recorded no property")
    found.extend(
        f"{name}: ran, and is not one of the run's property files"
        for name in sorted(set(ran) - set(named.values()))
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

    A listing that cannot be read raises `decoded.UnreadableError`, and one
    that is not vitest's `decoded.UndecodableError`, each for the caller to
    name.

    Returns:
        Those files, in the order given.

    """
    found = listed_files(decoded.json_file(listing))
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
    seed = shard.number(given) if given.isascii() else None
    if seed is None:
        raise findings.RefusedError(
            f"ORG_PROPERTY_SEED must be a non-negative integer, got '{given}'",
            status=EXIT_USAGE,
        )
    return seed


@dataclass(frozen=True)
class Population:
    """What a run works on: the lockfile's pins, and the property files."""

    pins: set[str]
    files: list[str]


def population() -> Population | Skip:
    """Find what the gate and the audit both run: the command's first step.

    Returns:
        The pins and the property files; the skip where no tracked
        lockfile carries fast-check or no such file is tracked.

    """
    pins = lock_pins()
    if "fast-check" not in pins:
        return Skip("no fast-check in a tracked lockfile")
    files = tracked.files(NOT_VENDORED, *PROPERTY_FILES)
    if not files:
        return Skip("no *.prop.test.{ts,tsx,mts,cts} tracked")
    return Population(pins, files)


def runner(pins: set[str]) -> Path:
    """Find the repository's own vitest, refusing by name where there is none.

    It is JavaScript, which starts on the `node` first on PATH: one the
    repository does not pin is belt/pinned.py's refusal.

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
            ["lockfile first (pnpm install --frozen-lockfile)"],
        )
    pinned.toolchain("node")
    return vitest


def collects_none(
    vitest: Path, scratch: Path, files: list[str], config: str | None
) -> None:
    """Hold the repository's own run to collecting no property file.

    Raises:
        findings.RefusedError: vitest cannot list what the run collects,
            its list cannot be read, or the run collects a property file.
            `tool_run.unstarted`'s when vitest cannot be started.

    """
    listing = scratch / "collected.json"
    try:
        listed = subprocess.run(
            [vitest, "list", "--filesOnly", f"--json={listing}", "--root", Path.cwd()],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
    except OSError as err:
        tool_run.unstarted(err, str(vitest))
    if listed.returncode != 0:
        raise findings.RefusedError(
            "vitest could not list the files the repository's own config collects:",
            decoded.lines(decoded.shown_text(listed.stdout)),
        )
    try:
        found = leaked(listing, files)
    except decoded.UnreadableError as err:
        raise findings.RefusedError(
            f"no readable vitest file list ({err.why.__class__.__name__})",
            subject=str(listing),
        ) from err
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"no readable vitest file list ({err})", subject=str(listing)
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
    """Run one task's properties, where the repository has any.

    Returns:
        0 when clean or skipped, vitest's status when it fails; a
        finding, or a malformed seed or shard, is a refusal.

    """
    # The task this command reports for, where mise named none (#1934).
    os.environ.setdefault("MISE_TASK_NAME", PROFILES[name].label)
    found = population()
    if isinstance(found, Skip):
        return skipped(found.why)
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
            workflow_command.say(
                f"{label}: seed {dealt.seed}"
                f" (reproduce: ORG_PROPERTY_SEED={dealt.seed})"
            )
        if n > 1:
            workflow_command.say(
                f"{label}: shard {k}/{n}, {dealt.runs} of {profile.runs} runs"
            )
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
            dealt. `tool_run.run`'s when vitest cannot be started.

    """
    workflow_command.say(
        f"{ran.label}: seed {ran.dealt.seed}, {ran.dealt.runs} runs per property,"
        f" {ran.config or 'no vitest config'}"
    )
    report = ran.scratch / "report.json"
    left = ran.scratch.joinpath(
        "records",  # pragma: no mutate -- a scratch file's name; the setup file reads the path from ORG_PROPERTY_RECORDS
    )
    left.touch()
    status = tool_run.run(
        [
            str(ran.vitest),
            "run",
            "--root",
            str(Path.cwd()),
            "-c",
            str(ran.wrapper),
            *ran.files,
        ],
        os.environ
        | {
            "ORG_PROPERTY_SEED": str(ran.dealt.seed),
            "ORG_PROPERTY_RUNS": str(ran.dealt.runs),
            "ORG_PROPERTY_REPORT": str(report),
            "ORG_PROPERTY_RECORDS": str(left),
        },
    )
    records = recorded(left.read_bytes())
    replays = [record.replay() for record in records if record.failed]
    # Out before a refusal, which is on stderr and speaks of the lines above it.
    for line in [*(record.line() for record in records), *replays]:
        workflow_command.say(line)
    if status != 0:
        if audit:
            refuse(status, report, ran.dealt.seed)
        return status
    found = unproven(reported(report), records, ran.files, ran.dealt)
    if found:
        raise findings.RefusedError("the run is not what it was dealt:", found)
    workflow_command.say(f"{ran.label}: every property file held")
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
    """Run the named task's properties.

    Returns:
        The run's status; argparse's 2 on a usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt typescript-properties", description=__doc__.splitlines()[0]
    )
    parser.add_argument("profile", choices=("audit", "gate"))
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- Args only types the fields the parser sets; a bare Namespace holds the same
    )
    return run(args.profile)
