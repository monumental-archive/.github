"""Measure statement coverage, one line per language leg (#652, #2191).

`coverage:check` enforces this number, the release path derives the
floor from it, and the badge job uploads the reports written here by
the gate's own run (#1528), so there is ONE measurement with one set of
flags rather than several that agree until they do not. That is not a
hypothetical shape: a second hardcoded `--workspace` beside
coverage:check's drifted from it the instant a repository excluded a
member, and reddened main (#316); and a second `go test -coverprofile`
without `-coverpkg` handed Codecov 94.9% while the gate held the same
tree to a floor derived from 95.4% (#707, measured on stele). The badge
job's own re-measurement, with a smaller toolset than the gate's, hung
on main for a day (#1528).

    belt coverage-measure [<label>] [<selector>]

`<label>` is the caller's name, so a remedy printed here names the task
the session actually ran (default `coverage:measure`); it is the
finding's task where mise named none (#1934). `<selector>`:

- `all` (the default): every leg the tree tracks, each held to a floor
  of its own (#2143). Prints `<leg> <percent>` on stdout, one line per
  leg and nothing else; every tool's own output goes to stderr, so a
  caller may read stdout as data. A tree with no measurable language
  prints nothing and exits 0: measuring is not adoption.
- `reports`: an `all` measurement, then the reports it wrote (below).
- `probe`: the leg names that apply, one per line, measuring nothing:
  how `coverage:adopt` and the release path decide applicability, so
  "which languages does this tree measure" has one answer here.
- `check`: `coverage:check`, whose task's file is this one command
  (#2706). A tree with no `.coverage-floor` skips clean before anything
  is measured, and a floor that does not hold to its law is refused.
  Otherwise a `reports` measurement, each leg held to its floor by
  coverage_floor.py's `hold` in this process, and the upload line
  printed last: the leg lines themselves are the floor's to judge, not
  printed.
- `pgrx`, `pgrx-majors`, `rust-branches`, `rust-export`: below.

Every leg that runs writes the report Codecov parses beside its number:
coverage.txt (go), lcov.info (rust), coverage.xml (python),
lcov-typescript.info (typescript). Never in the working tree (#1628): a
`.gitignore` is the repository's file, so a report left there is one
`git add -A` from a commit. They go into ORG_COVERAGE_REPORTS, which the
gate job names so its artifact step can keep them; unset, into a
scratch directory outside the repository, removed when the measurement
ends.

Measurable, per leg: `go.mod` (go), `Cargo.toml` (rust), and tracked
`*.py` plus a `test` task (python, #1331). Python carries no manifest
that says "there is a suite", so the repository's own `test` task is
that statement: a tree that tracks a helper script and tests nothing
has no corpus to hold a floor over. A tracked root `package.json` whose
lockfile pins vitest measures the typescript leg (#1357); any other
runner is named and skipped, never guessed at.

The python, plpgsql and typescript legs run no suite (#1667, #2105).
The repository's own `test` task runs once, through mise, and its test
command runs through `belt measured`, which measures where the suite
runs and writes into the run's directory, ORG_COVERAGE_RUN
(belt/coverage_run.py). These legs read that directory after `test` has
ended, which the `coverage:*` tasks order by depending on `test`.

`plpgsql` (#1547) measures PL/pgSQL through plpgsql_check, in a database
only the repository's suite has. It makes no search of the tree
(#1666): `measured` sets ORG_PLPGSQL_COVERAGE, naming a directory in
the run's where each of the suite's teardowns writes its database's
report, and a report written means the leg reported. The reading and
the refusals are belt/plpgsql_coverage.py's.

`rust-branches` (#1359) is never part of `all`: branch instrumentation
needs a nightly, and the gate runs none. It measures on the dated
nightly the repository declares as FUZZ_TOOLCHAIN, with a build and a
command of its own: an instrumented nightly build cannot share the
gate's stable run (#1653). It reads the same surface as the `rust` leg,
the llvm-tools assertion and the pgrx extensions held out, and prints
`rust-branches <percent>` for the Monday audit and `coverage:adopt`.

`pgrx` (#1656) is not part of `all` either. A pgrx extension's code
runs inside the Postgres backend, so only its own suite can cover it,
and that suite is `test:pgrx`, which measures each major's run itself
and holds it to the floor in the gate. `all` therefore leaves the
extension crates out of the rust leg (their lines would read as zero)
and names the `pgrx-pgNN` legs `test:pgrx` owns; the `pgrx` selector
runs test:pgrx's measurement (belt/pgrx_test.py's `test`, in this
process) for every declared major and prints
its `pgrx-pgNN <percent>` lines, for `coverage:adopt` and the release
path, which derive the floor. `pgrx-majors` (#1692) prints the majors
it measures, one per line, measuring nothing.

Called directly, never through a nested `mise run`: a nested mise inside
a task races the parallel lint fan-out and fails to resolve its own
lockfile (#82).
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    cargo_workspace,
    coverage_floor,
    coverage_js_runner,
    coverage_merge,
    coverage_run,
    decoded,
    findings,
    gate_cache_key,
    gate_surface,
    mise_tasks,
    pgrx_test,
    plpgsql_coverage,
    pytest_env,
    rust_task,
    tracked,
)
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

SELECTORS = (
    "all",
    "reports",
    "probe",
    "pgrx",
    "pgrx-majors",
    "rust-branches",
    "rust-export",
)
# `coverage:check`: a measurement held to the floor, not a selector of
# lines (`check`).
CHECK = "check"
DEFAULT_LABEL = "coverage:measure"
# The upload reports, one per leg, in the order the badge job lists them
# (#1528).
REPORTS = ("lcov.info", "lcov-typescript.info", "coverage.txt", "coverage.xml")
# The legs with no format Codecov reads (#1547: plpgsql_check numbers
# lines within a function, never within a file). Every leg is in exactly
# one of the two lists.
FORMATLESS = ("plpgsql", "plpgsql-branches")
# The leg lines a `reports` run printed, beside the reports (#1622).
FIGURES = "coverage-figures.txt"
# A run's one Rust report: the rows' merge, or a row's own export (#2160).
MERGED = "rust-lcov.info"
JS_FILES = (
    "package.json",
    "pnpm-lock.yaml",
    "package-lock.json",
    "yarn.lock",
    "bun.lock",
)
# The second line of every refusal of a measurement that read nothing.
READS_NOTHING = "measurement that reads nothing must not become a floor"
NO_TEST = "no suite ran under mise"
MEASURED_START = '"${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}"'
LLVM_WHEN = "(installed with the toolchain, before tasks run — never mid-run)"
# What --ignore-filename-regex reads specially: cargo-llvm-cov reads it in
# Rust's regex syntax, and each is escaped to match itself.
REGEX_META = str.maketrans({c: f"\\{c}" for c in "[]\\.*^$+?(){}|"})
NO_SOURCE = re.compile(r"No source for code: '([^']*)'")
TS_FIGURE = re.compile(r"[0-9.]+")
# `go tool cover -func`'s total line: `total: (statements) <percent>%`,
# the percent its third word, as awk's `$3`.
COVER_TOTAL = 2


def say(line: str) -> None:
    """Print one line to stderr, for the person reading the log."""
    print(line, file=sys.stderr)


def to_stderr(argv: Sequence[str], env: Mapping[str, str] | None = None) -> None:
    """Run a tool, its output on stderr so stdout stays data.

    Raises:
        findings.RefusedError: the tool failed, its own words on stderr
            above, with its status.

    """
    sys.stdout.flush()
    sys.stderr.flush()
    done = subprocess.run(
        argv,
        stdout=sys.stderr,
        env=env,
    )
    if done.returncode != 0:
        raise findings.RefusedError(
            f"{' '.join(argv)} exited {done.returncode}", status=done.returncode
        )


def read(argv: Sequence[str], env: Mapping[str, str] | None = None) -> bytes:
    """Run a tool and read what it prints; its stderr is this process's.

    Returns:
        Its standard output, as the tool wrote it: a report goes to its
        loader as bytes (#2478).

    Raises:
        findings.RefusedError: the tool failed, its own words on stderr
            above, with its status.

    """
    done = subprocess.run(argv, stdout=subprocess.PIPE, env=env)
    if done.returncode != 0:
        raise findings.RefusedError(
            f"{' '.join(argv)} exited {done.returncode}", status=done.returncode
        )
    return done.stdout


def quiet(argv: Sequence[str]) -> str:
    """Run a query whose failure means "no answer", its stderr dropped.

    Returns:
        What it printed; empty when it is missing or failed.

    """
    if shutil.which(argv[0]) is None:
        return ""
    done = subprocess.run(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    return done.stdout if done.returncode == 0 else ""


def test_task() -> bool:
    """Say whether mise defines a `test` task here.

    The belt's one task query (belt/mise_tasks.py, #2360) is read-only,
    not a nested `mise run`, which is the #82 race. A mise that cannot
    answer is red in its own words, never read as "no test task".

    Returns:
        True when mise lists the task.

    Raises:
        findings.RefusedError: mise is missing or could not list the tree's tasks.

    """
    try:
        return "test" in mise_tasks.tasks()
    except mise_tasks.MiseUnanswerableError as err:
        raise findings.RefusedError(str(err)) from err


def number(value: object) -> str:
    """Spell a JSON number as jq prints it; anything else is no number.

    Returns:
        The number's text, or "".

    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        return ""
    return str(value)


def at(document: object, *keys: str | int) -> object:
    """Follow keys into a decoded document, as jq's path does.

    Returns:
        The value there, or None where the path is not.

    """
    here = document
    for key in keys:
        if isinstance(key, int):
            here = here[key] if decoded.is_array(here) and len(here) > key else None
        else:
            here = here.get(key) if decoded.is_object(here) else None
    return here


def report_document(source: bytes, name: str) -> object:
    """Decode a JSON report a leg's tool wrote (#1676).

    Returns:
        The document.

    Raises:
        findings.RefusedError: it does not decode, said with the loader's reason.

    """
    try:
        return decoded.load_json(source)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"{name} could not be read: {err}") from err


def json_file(path: Path, name: str) -> object:
    """Read a JSON report a leg's tool wrote; one never written is none.

    A file that does not decode is refused by `report_document`.

    Returns:
        The document, or None where no file could be read.

    """
    try:
        source = path.read_bytes()
    except OSError:
        return None
    return report_document(source, name)


@dataclass
class Tree:
    """What the legs read of the tree: its tests, its runner, its record."""

    python_test: bool
    ts_runner: str
    ts_test: bool
    recorded: tuple[str, ...]
    test_task: bool


def tree_facts() -> Tree:
    """Read which suites the tree has and which legs its floor records.

    Tracked files are read from a work tree; outside one there are none.

    Returns:
        The facts the legs and the probe decide by.

    A tree file that does not read refuses through coverage_js_runner.py.

    """
    in_tree = quiet(["git", "rev-parse", "--is-inside-work-tree"]).strip() == "true"
    python_test = in_tree and bool(tracked.tracked("*.py")) and test_task()
    js = tracked.tracked(*JS_FILES) if in_tree else []
    ts_runner = ""
    if js:
        ts_runner = coverage_js_runner.runner(js) or ""
    # The leg measures the repository's own `test` task (#1357 item 2),
    # so a vitest tree with no `test` task has no suite the gate runs: it
    # skips clean, as a Python tree with no `test` task does.
    ts_test = ts_runner.startswith("vitest ") and (python_test or test_task())
    # The legs the floor's record names (#1666). A floor that cannot be
    # read names none, and its refusal is coverage:check's to say.
    try:
        recorded = coverage_floor.gate_legs(coverage_floor.DEFAULT_PATH)
    except findings.RefusedError:
        recorded = ()
    # Discovery (ORG_COVERAGE_DISCOVER, coverage:adopt) probes plpgsql
    # wherever a `test` task exists: the suite's run is how a PL/pgSQL leg
    # is first found and recorded.
    any_test = python_test or (
        bool(os.environ.get("ORG_COVERAGE_DISCOVER")) and test_task()
    )
    return Tree(python_test, ts_runner, ts_test, recorded, any_test)


def probe(label: str) -> list[str]:
    """Name the legs that apply, measuring nothing.

    A leg the record names is probed whether or not the tree still shows
    it: the run then measures none of it, and coverage:check reds it by
    name rather than skipping (#1666).

    Returns:
        The leg names, in order.

    """
    facts = tree_facts()
    legs = [
        leg
        for leg, manifest in (("go", "go.mod"), ("rust", "Cargo.toml"))
        if tracked.has(manifest)
    ]
    if facts.python_test:
        legs.append("python")
    if facts.ts_test:
        legs.append("typescript")
    elif facts.ts_runner.startswith("unsupported "):
        runner = facts.ts_runner.removeprefix("unsupported ")
        say(
            f"{label}: typescript: {runner} is not a runner the leg supports"
            " (vitest), skipped"
        )
    if os.environ.get("ORG_COVERAGE_DISCOVER") and facts.test_task:
        legs.append("plpgsql")
    legs.extend(leg.removesuffix("-branches") for leg in facts.recorded)
    return legs


@dataclass
class Surface:
    """The workspace's pgrx extensions, from gate_surface.py (#813)."""

    names: list[str] = field(default_factory=list[str])
    majors: list[str] = field(default_factory=list[str])
    dirs: list[str] = field(default_factory=list[str])
    workspace_root: str = ""
    target_directory: str = ""


def pgrx_surface() -> Surface:
    """Derive the workspace's pgrx extensions, the derivation every pgrx task reads.

    Empty in a workspace with none, which pays for one `cargo metadata`.

    Returns:
        The extensions' crate names, majors (sorted, once each) and
        directories relative to the workspace root, and cargo's roots.

    A read of cargo's account that fails ends the command at the
    launcher (#2444).

    Raises:
        findings.RefusedError: cargo is missing, or its workspace_root or
            target_directory is not a string, named by the reader (#1676).

    """
    if shutil.which("cargo") is None:
        raise findings.RefusedError(rust_task.NO_CARGO)
    document = cargo_workspace.workspace()
    crates = gate_surface.surface(document)
    surface = Surface(
        workspace_root=decoded.as_str(
            document.get("workspace_root"), "cargo metadata's workspace_root"
        ),
        target_directory=decoded.as_str(
            document.get("target_directory"), "cargo metadata's target_directory"
        ),
    )
    majors: set[int] = set()
    for crate in crates:
        if crate.kind != "pgrx":
            continue
        surface.names.append(crate.name)
        majors.update(crate.majors)
        surface.dirs.append(crate.dir)
    surface.majors = [str(m) for m in sorted(majors)]
    return surface


def llvm_tools(toolchain: str | None) -> None:
    """Assert the llvm-tools component on the toolchain a leg runs on.

    None: the repository's stable pin. No task-time rustup, by rule: a
    component installed mid-run races every other task driving the
    toolchain (measured twice on the lab's v0.18.0 release PR, #117).
    llvm-tools is a declared build input, pinned in the repository's
    mise.toml and installed before any task runs; this asserts it with a
    remedy, never installs it.

    Raises:
        findings.RefusedError: the component is missing.

    """
    if rust_task.has(rust_task.installed_components(toolchain), "llvm-tools"):
        return
    if toolchain is None:
        raise findings.RefusedError(
            "llvm-tools component missing — declare it with the",
            [
                (
                    'rust pin in mise.toml: rust = { version = "1.xx.x", components ='
                    ' "llvm-tools" }'
                ),
                LLVM_WHEN,
            ],
        )
    raise findings.RefusedError(
        f"llvm-tools component missing on {toolchain} — declare it with",
        [
            "the nightly's pin in mise.toml:",
            f'  {{ version = "{toolchain}", components = "rust-src,llvm-tools" }}',
            LLVM_WHEN,
        ],
    )


def rust_surface(toolchain: str | None = None) -> Surface:
    """Derive the Rust measurement surface the `rust` and `rust-branches` legs share.

    COVERAGE_EXCLUDE is removed (#1653). The rust leg measures what the
    test task's own command builds, so a member it leaves out is left out
    by that command, where a reviewer reads it; a second list beside it
    is a second statement of the same surface, which drifts. Refused by
    name in both legs, whatever it names.

    A pgrx extension is measured by its own suite, `test:pgrx`, and never
    here (#1656): its functions run in the Postgres backend, which this
    run does not collect from, so every one of its lines read as zero
    (#1652).

    Returns:
        The pgrx surface, whose extensions the legs leave out.

    Raises:
        findings.RefusedError: COVERAGE_EXCLUDE is set, llvm-tools is missing, or the
            surface could not be derived.

    """
    exclude = os.environ.get("COVERAGE_EXCLUDE")
    if exclude:
        raise findings.RefusedError(
            f"COVERAGE_EXCLUDE is set ({exclude}) — it is removed (#1653):",
            [
                (
                    "the rust leg measures what the test task's own command builds, so"
                    " the command"
                ),
                (
                    "says what it leaves out (cargo test --workspace --exclude"
                    " <member>); delete"
                ),
                (
                    "the variable from mise.toml's [env] (a pgrx extension needs no"
                    " line: test:pgrx"
                ),
                "measures it)",
            ],
        )
    llvm_tools(toolchain)
    return pgrx_surface()


def ignored(surface: Surface) -> list[str]:
    """Leave each extension's files out of `cargo llvm-cov report` (#1656).

    `report` takes no `--exclude`, and the command may well have built
    the extension. Each extension's directory under the workspace root,
    every regex metacharacter escaped; the root package's own targets
    where the extension is the root package.

    Returns:
        The `--ignore-filename-regex` arguments.

    """
    out: list[str] = []
    for directory in surface.dirs:
        if not directory:
            continue
        if directory == ".":
            root = surface.workspace_root.translate(REGEX_META)
            regex = f"^{root}/(src|tests|benches|examples)/|^{root}/build\\.rs$"
        else:
            regex = f"^{f'{surface.workspace_root}/{directory}'.translate(REGEX_META)}/"
        out += ["--ignore-filename-regex", regex]
    return out


def profiled(run: Path, env: Mapping[str, str]) -> bool:
    """Say whether this run's `measured` instrumented a cargo that wrote profiles.

    Profiles count only when this run's `measured` made its marker: the
    profiles of an earlier run whose command no longer runs through it
    would otherwise read as this one's.

    Returns:
        True with the marker and at least one profile.

    """
    profile = env.get("LLVM_PROFILE_FILE")
    if not (run / "rust").is_dir() or not profile:
        return False
    return any(Path(profile).parent.glob("*.profraw"))


def lcov_percent(report: Path) -> str:
    """Read the lines found and hit (LF, LH) summed over every file.

    They are the json summary's `.data[0].totals.lines` count and
    covered: measured equal on a two-member workspace, 7/17 whole and
    5/11 with one member excluded.

    Returns:
        The percentage as `%.16g` prints it, or "" with no line found.

    """
    try:
        text = decoded.load_text(report.read_bytes())
    except OSError:
        return ""
    counts = {"LF": 0, "LH": 0}
    for line in text.splitlines():
        match line.split(":"):
            case [("LF" | "LH") as key, value] if value.strip().isdecimal():
                counts[key] += int(value)
            case _:
                continue
    found, hit = counts["LF"], counts["LH"]
    return f"{hit * 100 / found:.16g}" if found > 0 else ""


def run_directory() -> Path | None:
    """Name this run's measurement directory, ORG_COVERAGE_RUN (coverage_run.py).

    Returns:
        The directory; None where no run named one.

    """
    named = os.environ.get("ORG_COVERAGE_RUN")
    return Path(named) if named else None


@dataclass
class Leg:
    """One measurement's context: its label, reports and run directory."""

    label: str
    out: Path
    run: Path | None = field(default_factory=run_directory)


def go_leg(leg: Leg) -> list[str]:
    """Measure Go from the repository's own `test` run (#1651, #1667).

    `measured` appended the cover flags and go-test-exec to the GOFLAGS
    the test command had, so the figure is the run the gate trusts, with
    its -race and its own flags, and the suite runs once. Every test
    process wrote its counters into the run's `go` directory, and `go
    tool covdata` merges them into one profile here.

    -coverpkg=./... (#652). Without it a statement exercised only by a
    NEIGHBOURING package's tests scores uncovered: measured at 0.5 points
    and 51 statements on stele.

    Returns:
        The leg's line.

    Raises:
        findings.RefusedError: go is missing, the run measured no Go, a tool failed,
            or the profile held no total.

    """
    if shutil.which("go") is None:
        raise findings.RefusedError(
            "go.mod present but go missing — pin go in mise.toml"
        )
    profile = leg.out / "coverage.txt"
    if test_task():
        counters = None if leg.run is None else leg.run / "go"
        if counters is None or not any(counters.glob("covcounters.*")):
            raise findings.RefusedError(
                "the test task ran no measured Go — its test command runs",
                [f"through {MEASURED_START} measured (#1651), or {NO_TEST}"],
            )
        to_stderr([
            "go",
            "tool",
            "covdata",
            "textfmt",
            f"-i={counters}",
            f"-o={profile}",
        ])
    else:
        # No `test` task: nothing says what the repository's suite is, so
        # the leg measures `go test ./...` itself, and says so.
        say(f"{leg.label}: go: no test task: measuring `go test ./...`")
        to_stderr([
            "go",
            "test",
            "./...",
            "-coverpkg=./...",
            f"-coverprofile={profile}",
            "-covermode=atomic",
        ])
    totals = [
        words[COVER_TOTAL].removesuffix("%")
        for words in (
            line.split()
            for line in read(["go", "tool", "cover", f"-func={profile}"])
            .decode()
            .splitlines()
        )
        if len(words) > COVER_TOTAL and words[0].startswith("total:")
    ]
    if not totals or not totals[0]:
        raise findings.RefusedError(
            "could not read a total from the Go profile — a", [READS_NOTHING]
        )
    return [f"go {totals[0]}"]


class RustRun(NamedTuple):
    """What the test run left of Rust, and how `cargo llvm-cov report` renders it."""

    surface: Surface
    env: dict[str, str]
    # Where the row's own export goes: the run's one report, or None
    # where the run left no profiles of its own.
    export: Path | None

    def report(self, path: Path) -> list[str]:
        """Name the report of the run's profiles, written to `path`.

        Returns:
            The command.

        """
        return [
            "cargo",
            "llvm-cov",
            "report",
            *ignored(self.surface),
            "--lcov",
            "--output-path",
            str(path),
        ]


def rust_run(label: str, run: Path | None) -> RustRun:
    """Read what the test run left of Rust, under the run's environment (#1653).

    Returns:
        The run's surface, environment and, where it measured, its report.

    A surface or environment that cannot be derived refuses through
    its own reader.

    """
    surface = rust_surface()
    derived = coverage_run.rust_env(label)
    env = os.environ | derived
    export = run / MERGED if run is not None and profiled(run, env) else None
    return RustRun(surface, env, export)


def rust_export(label: str, run: Path | None) -> None:
    """Render this row's own report into the run directory it keeps (#2160).

    A SPLIT TEST LEG measures Rust on every row that ran a cargo, and a
    row's profiles need that row's own instrumented binaries to be read.
    So each such row renders its own report into its run directory
    (`rust-lcov.info`; a row that built no Rust writes none and says
    so), and the coverage job's merge (coverage_merge.py) adds the rows'
    reports into one, which the rust leg then reads.

    """
    rust = rust_run(label, run)
    if rust.export is None:
        say(f"{label}: rust-export: this row ran no measured Rust, nothing to keep")
        return
    to_stderr(rust.report(rust.export), rust.env)
    say(f"{label}: rust-export: kept {rust.export}")


def rust_leg(leg: Leg) -> list[str]:
    """Report the repository's own `test` run, measured where it ran (#1653).

    Its test command ran through `measured`, which instrumented every
    cargo it started into the directory coverage_run.py derives, so the
    figure is the build the gate tests, its features and doctests
    counted, and the suite runs once. This leg builds and runs nothing:
    under the same environment, `cargo llvm-cov report` renders what
    that run wrote. coverage:check depends on `test`, so a suite that
    failed never reaches here: `report` itself exits 0 after a failed run
    (probed), and a lower figure from a failed suite could become a
    floor. Where the rows' exports were merged (`rust_export`, #2160),
    the leg reads that report in place of a report of profiles.

    Returns:
        The leg's line.

    Raises:
        findings.RefusedError: the surface or environment could not be derived, the
            run measured no Rust, the report failed or held no total.

    """
    rust = rust_run(leg.label, leg.run)
    merged = None if leg.run is None else leg.run / MERGED
    lcov = leg.out / "lcov.info"
    if merged is not None and merged.is_file():
        shutil.copyfile(merged, lcov)
    elif rust.export is not None:
        to_stderr(rust.report(lcov), rust.env)
    else:
        raise findings.RefusedError(
            "the test task ran no measured Rust — its test command runs",
            [f"through {MEASURED_START} measured (#1653), or {NO_TEST}"],
        )
    # The number is read out of lcov.info, the report Codecov receives
    # (#1528): one run is both the floor's measurement and the badge's
    # upload.
    pct = lcov_percent(lcov)
    if not pct:
        raise findings.RefusedError(
            "could not read a total from the Rust report — a", [READS_NOTHING]
        )
    # The legs the gate holds elsewhere, named so a reader of this run
    # sees the extension is measured, not missing.
    for major in rust.surface.majors:
        say(f"{leg.label}: pgrx-pg{major}: measured and held by test:pgrx")
    return [f"rust {pct}"]


def pgrx_leg() -> list[str]:
    """Call test:pgrx's own measurement of every declared major (belt/pgrx_test.py).

    In this process, with no major asked for. Its leg lines are its
    value; everything it prints goes to stderr, so stdout stays data.

    Returns:
        The `pgrx-pgNN <percent>` lines.

    A refusal of the measurement ends the command at the launcher,
    with its status.

    """
    with (
        coverage_run.overriding({"ORG_PGRX_MAJOR": ""}),
        contextlib.redirect_stdout(sys.stderr),
    ):
        return pgrx_test.measure(dict(os.environ))


def rust_branches_leg() -> list[str]:
    """Measure Rust branches on the nightly the repository declares (#1359).

    The nightly is DECLARED by the repository, never discovered: the
    audit:fuzz rule, and the same pin. A leg that used whatever nightly a
    machine happened to have would vary its figure by machine.

    RUSTUP_TOOLCHAIN is the command's own: mise exports the stable pin's
    value into the task env, and only a command-scoped value beats it
    (the lint:msrv shape). The nightly measures into its own directory
    (#1877): unset, cargo-llvm-cov falls back to
    `target/llvm-cov-target`, where the stable leg's executables are,
    and reports both. Named for the nightly's `rustc -vV` as the stable
    leg's is for its own (coverage_run.py), so the two never meet.

    Returns:
        The leg's line.

    Raises:
        findings.RefusedError: the nightly is not declared or not installed, the
            surface could not be derived, cargo failed, or the report
            counted no branches.

    """
    toolchain = os.environ.get("FUZZ_TOOLCHAIN")
    if not toolchain:
        raise findings.RefusedError(
            "FUZZ_TOOLCHAIN is not declared — Rust branch coverage needs a nightly",
            [
                (
                    "(cargo llvm-cov --branch passes -Z flags stable refuses). Declare"
                    " the dated"
                ),
                "nightly in this repo's mise.toml, both toolchains under one rust pin:",
                (
                    '  rust = ["1.xx.x", { version = "nightly-YYYY-MM-DD", components ='
                    ' "rust-src,llvm-tools" }]'
                ),
                '  [env] FUZZ_TOOLCHAIN = "nightly-YYYY-MM-DD"',
            ],
        )
    installed = quiet(["rustup", "toolchain", "list"]).splitlines()
    if not any(line.startswith(toolchain) for line in installed):
        raise findings.RefusedError(
            f"FUZZ_TOOLCHAIN='{toolchain}' is declared but not installed",
            [
                (
                    "it rides the rust pin in mise.toml so it installs before tasks"
                    " run, never mid-run"
                )
            ],
        )
    surface = rust_surface(toolchain)
    nightly = os.environ | {"RUSTUP_TOOLCHAIN": toolchain}
    try:
        compiler = gate_cache_key.directory_digest(
            gate_cache_key.rustc_verbose(nightly)
        )
    except (OSError, ValueError) as err:
        raise findings.RefusedError(str(err)) from err
    if not surface.target_directory:
        raise findings.RefusedError(
            "cargo metadata named no target_directory — nowhere to measure Rust into"
        )
    excludes = [word for name in surface.names for word in ("--exclude", name)]
    target = f"{surface.target_directory}/llvm-cov-target-{compiler}"
    report = read(
        [
            "cargo",
            "llvm-cov",
            "--workspace",
            "--locked",
            *excludes,
            "--branch",
            "--json",
            "--summary-only",
        ],
        nightly | {"CARGO_TARGET_DIR": target},
    )
    branches = at(
        report_document(report, "the Rust report"), "data", 0, "totals", "branches"
    )
    count, pct = number(at(branches, "count")), number(at(branches, "percent"))
    # A count of 0 is refused, never floored: an uninstrumented run
    # reports `branches` as count 0, percent 0 (measured on stable 1.97.1
    # without --branch), so a zero count is the shape of a run that
    # measured no branches rather than one that covered none.
    if not count or not pct or count == "0":
        raise findings.RefusedError(
            f"the Rust report counted no branches (count '{count or 'absent'}') — a",
            [READS_NOTHING],
        )
    return [f"rust-branches {pct}"]


def py_report(python: str, *args: str) -> None:
    """Render one coverage.py report, naming its one failure the leg can name (#1528).

    A file recorded under a path no tracked file has: `relative_files`
    records a file relative to the directory its process ran in, so a
    test that starts a Python child from a subdirectory leaves a path the
    report cannot open, and coverage stops on a raw `No source for code`.
    The file is not dropped from the report: a measurement that silently
    loses a file would hold a floor over less than it says.

    Raises:
        findings.RefusedError: coverage failed; named when it named the file.

    """
    argv = [python, "-m", "coverage", *args]
    done = subprocess.run(
        argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    out = done.stdout.removesuffix("\n")
    if done.returncode == 0:
        if out:
            say(out)
        return
    missing = next(
        (m.group(1) for m in map(NO_SOURCE.match, out.splitlines()) if m), None
    )
    if missing is None:
        say(out)
        raise findings.RefusedError(f"{' '.join(argv)} exited {done.returncode}")
    raise findings.RefusedError(
        f"coverage recorded '{missing}', which no file in the tree matches —",
        [
            (
                "a test ran a Python child under measurement from a directory other"
                " than the"
            ),
            "repository root, and its files were recorded relative to that directory;",
            "start the child from the repository root",
        ],
    )


def python_leg(leg: Leg) -> list[str]:
    """Read coverage.py's data from the repository's own `test` run (#1331, #1667).

    The pytest run `measured` rewrote ran under coverage and wrote into
    the run's directory. The discovery roots stay where the repository
    wrote them; the belt never restates them. coverage is read from the
    belt's pytest environment (pytest_env.py).
    The rc file `measured` wrote is the run's: its data file, source,
    branch and omit settings are the ones the suite ran under.

    Returns:
        The leg's two lines; none when the run measured no Python, and
        the floor's record decides whether that is red (#1666).

    Raises:
        findings.RefusedError: the environment cannot be built, or
            coverage could not read a total.

    """
    python = pytest_env.python(f"{leg.label}: python")
    run = leg.run
    if (
        run is None
        or not (run / "coverage.rc").is_file()
        or not any((run / "python").glob(".coverage*"))
    ):
        say(
            f"{leg.label}: python: the test run measured no Python — its test"
            " command runs"
        )
        say(
            f"  pytest through {MEASURED_START} measured (#1667, #2177): `measured"
            " pytest …` or\n  `measured python3 -m pytest …`; any other Python"
            f" command is not measured,\n  or {NO_TEST}"
        )
        return []
    rc = f"--rcfile={run / 'coverage.rc'}"
    # --keep: the run's data stays for any other reader in the same run.
    try:
        to_stderr([python, "-m", "coverage", "combine", "--keep", rc, "--quiet"])
    except findings.RefusedError as err:
        raise findings.RefusedError(
            "the test task ran no measured Python — a measurement",
            ["that reads nothing must not become a floor"],
        ) from err
    summary = leg.out / "coverage.json"  # pragma: no mutate -- only coverage reads it
    py_report(python, "json", rc, "--quiet", "-o", str(summary))
    totals = at(json_file(summary, "the Python report"), "totals")
    summary.unlink(missing_ok=True)
    lines = number(at(totals, "percent_statements_covered"))
    branches = number(at(totals, "percent_branches_covered"))
    if not lines or not branches:
        raise findings.RefusedError(
            "could not read a total from the Python report — a", [READS_NOTHING]
        )
    # The report Codecov receives is rendered from this measurement's own
    # data, so the badge and the floor read one run (#707's law).
    py_report(python, "xml", rc, "--quiet", "-o", str(leg.out / "coverage.xml"))
    return [f"python {lines}", f"python-branches {branches}"]


def typescript_leg(leg: Leg, runner: str) -> list[str]:
    """Read the run `measured` made of the repository's own vitest (#1357, #2105).

    The provider is the one its lockfile pins. The belt pins neither,
    adds no second instrumentation, and runs nothing. Each vitest task
    left its reports in a directory of its own under the run's
    `typescript` (#2407), and every one is read: one figure, over the
    tasks together.

    Returns:
        The leg's two lines; none when the run measured no TypeScript,
        and the floor's record decides whether that is red (#1666).

    Raises:
        findings.RefusedError: no provider or both, or the report held no total or no
            lcov.info.

    """
    provider = runner.removeprefix("vitest ")
    if provider == "none":
        raise findings.RefusedError(
            "vitest runs the suite but the lockfile pins no coverage provider —",
            [
                "add @vitest/coverage-v8 to devDependencies at vitest's own version",
                "(the belt pins no provider: the repository's lockfile owns it, #1357)",
            ],
        )
    if provider == "both":
        raise findings.RefusedError(
            (
                "the lockfile pins both @vitest/coverage-v8 and"
                " @vitest/coverage-istanbul —"
            ),
            ["the leg does not choose between them; keep the one the suite uses"],
        )
    ts_dir = None if leg.run is None else leg.run / "typescript"
    found = sorted(
        task
        for task in (ts_dir.iterdir() if ts_dir is not None and ts_dir.is_dir() else [])
        if task.is_dir()
    )
    tasks = [task for task in found if (task / "coverage-summary.json").is_file()]
    if not tasks:
        say(f"{leg.label}: typescript: the test run measured no TypeScript —")
        say(
            "  name vitest on the measured command line:"
            ' "measured pnpm exec vitest run"'
        )
        return []
    # `measured` makes a task's directory only for a vitest run: one
    # with no summary beside one with a summary is a task that left no
    # report, and the figure would be the others' alone.
    silent = [str(task) for task in found if task not in tasks]
    if silent:
        raise findings.RefusedError(
            "the vitest task directories below left no coverage-summary.json —",
            [
                *silent,
                "every vitest task's report is the figure's, so one missing is red",
            ],
        )
    if any(not (task / "lcov.info").is_file() for task in tasks):
        raise findings.RefusedError(
            "the vitest run wrote a summary and no lcov.info — the",
            ["upload is the measured run's own report"],
        )
    # The upload is this run's own lcov (#707's law), under a name of its
    # own: lcov.info is the Rust leg's. One task's figure is its vitest's
    # own; several tasks' (#2407) are their reports merged, totalled as
    # coverage-merge totals the gate's rows.
    upload = leg.out / "lcov-typescript.info"
    if len(tasks) == 1:
        summary = json_file(tasks[0] / "coverage-summary.json", "the vitest report")
        shutil.copyfile(tasks[0] / "lcov.info", upload)
    else:
        data = coverage_merge.merged_files([task / "lcov.info" for task in tasks])
        summary = coverage_merge.summary(data)
        upload.write_text(coverage_merge.write_lcov(data))
    lines = number(at(summary, "total", "lines", "pct"))
    branches = number(at(summary, "total", "branches", "pct"))
    # A total over nothing reads "Unknown", not a number.
    if not TS_FIGURE.fullmatch(lines) or not TS_FIGURE.fullmatch(branches):
        raise findings.RefusedError(
            "could not read a total from the vitest report — a", [READS_NOTHING]
        )
    return [f"typescript {lines}", f"typescript-branches {branches}"]


def plpgsql_leg(label: str, reports: Path) -> list[str]:
    """Total the reports the test run's teardowns wrote, one per database.

    The merge, the reading and every refusal are plpgsql_coverage.py's.

    Returns:
        Its leg lines.

    Its refusal ends the command at the launcher.

    """
    return plpgsql_coverage.leg_lines(label, str(reports))


def measure(leg: Leg) -> list[str]:
    """Measure EVERY tracked language's leg, each held to its own floor (#2143).

    A leg not measured is held to nothing: a mixed repository that
    measured Rust alone once reported "floor held" over a language
    nothing had measured (#392).

    Returns:
        The leg lines, in order.

    """
    facts = tree_facts()
    lines = go_leg(leg) if tracked.has("go.mod") else []
    if tracked.has("Cargo.toml"):
        lines += rust_leg(leg)
    if facts.python_test:
        lines += python_leg(leg)
    if facts.ts_test:
        lines += typescript_leg(leg, facts.ts_runner)
    reports = None if leg.run is None else leg.run / "plpgsql-coverage"
    if reports is not None and reports.is_dir():
        lines += plpgsql_leg(leg.label, reports)
    return lines


@contextlib.contextmanager
def reports_dir() -> Generator[Path]:
    """Name the directory the reports go into, for the measurement's life.

    ORG_COVERAGE_REPORTS when the gate names it, made if absent; else a
    scratch directory outside the repository, removed when this ends.

    Yields:
        The directory, absolute.

    """
    named = os.environ.get("ORG_COVERAGE_REPORTS", "")
    if named:
        Path(named).mkdir(parents=True, exist_ok=True)
        yield Path(named).absolute()
        return
    with tempfile.TemporaryDirectory() as scratch:
        yield Path(scratch)


def upload(leg: Leg) -> list[str]:
    """Measure every leg, then name the reports it wrote (#1528).

    The directory is the belt's by definition, so a report an earlier
    run left in a named one is cleared: the list is this run's. It
    refuses a run that measured nothing, and one that wrote no report. A
    leg with no upload format is named and never counted as a writer:
    where every leg measured is formatless the step says so and passes,
    and the badge job finds no artifact and skips.

    Returns:
        The leg lines, then `<label>: upload <paths>` (or `upload none`).

    Raises:
        findings.RefusedError: nothing was measured, or nothing written.

    """
    label, out = leg.label, leg.out
    for name in (*REPORTS, FIGURES):
        (out / name).unlink(missing_ok=True)
    # A reader sweeps the run directories earlier runs left (coverage_run.py).
    if leg.run is not None:
        coverage_run.sweep(str(leg.run))
    measured = measure(leg)
    if not measured:
        # A floor that records its legs names each one this run lost
        # (#1666), which is the case a repository most needs named; the
        # generic line is for a floor with no record.
        coverage_floor.hold(
            coverage_floor.DEFAULT_PATH,
            label,  # pragma: no mutate -- hold says its label only on a measured leg's line, and none was measured
            "",
            frozenset({coverage_floor.GATE_JOB}),
        )
        raise findings.RefusedError(
            "no leg was measured — a check that reads nothing must not pass"
        )
    # The leg lines themselves, beside the reports (#1622): the gate keeps
    # them for the release job, which derives the floor from this
    # measurement instead of measuring the same commit again.
    (out / FIGURES).write_text("".join(f"{line}\n" for line in measured))
    files = [str(out / name) for name in REPORTS if (out / name).is_file()]
    legs = [words[0] for words in map(str.split, measured) if words]
    named = [leg for leg in legs if leg in FORMATLESS]
    writers = any(leg not in FORMATLESS for leg in legs)
    if named:
        say(
            f"{label}: {', '.join(named)}: no upload format, not counted as a"
            " report writer"
        )
    if not files and not writers:
        return [
            *measured,
            (
                f"{label}: upload none — every leg measured has no upload format"
                f" ({', '.join(named)})"
            ),
        ]
    if not files:
        raise findings.RefusedError(
            "the legs measured wrote no report — nothing for the badge to upload"
        )
    return [*measured, f"{label}: upload {','.join(files)}"]


def selected(label: str, selector: str) -> list[str]:
    """Run one selector.

    Returns:
        The lines it prints on stdout.

    """
    if selector == "probe":
        return probe(label)
    if selector == "pgrx-majors":
        return pgrx_surface().majors if tracked.has("Cargo.toml") else []
    if selector in {"all", "reports"}:
        with reports_dir() as out:
            leg = Leg(label, out)
            return upload(leg) if selector == "reports" else measure(leg)
    # The rest read a Rust workspace, and print nothing without one.
    if not tracked.has("Cargo.toml"):
        return []
    if selector == "rust-export":
        rust_export(label, run_directory())
        return []
    return pgrx_leg() if selector == "pgrx" else rust_branches_leg()


def task_named(label: str) -> contextlib.AbstractContextManager[None]:
    """Name the task this command reports for, where mise named none (#1934).

    Returns:
        The naming, put back after the measurement.

    """
    return coverage_run.overriding({
        "MISE_TASK_NAME": os.environ.get("MISE_TASK_NAME") or label
    })


def lines(label: str, selector: str) -> list[str]:
    """Measure the selected legs, as the task named `label` (#2444).

    What `main` prints, for a belt module that needs the measurement in
    this process.

    Returns:
        The selector's lines.

    A refusal is raised inside the naming, so it is written under the
    label wherever it is written (#1934, #2690).

    """
    with task_named(label):
        return selected(label, selector)


def check(label: str) -> int:
    """Hold this run's measurement to the committed floor: coverage:check (#652).

    Returns:
        0 when every leg holds, or the tree has adopted no floor.

    A floor that does not hold to its law, a measurement refused, or a
    leg that does not hold its floor ends the command at the launcher.

    """
    with task_named(label):
        if coverage_floor.load(coverage_floor.DEFAULT_PATH) is None:
            return skipped(f"no {coverage_floor.DEFAULT_PATH}")
        *measured, sent = selected(label, "reports")
        coverage_floor.hold(
            coverage_floor.DEFAULT_PATH,
            label,
            "\n".join(measured),
            frozenset({coverage_floor.GATE_JOB}),
        )
    print(sent)
    return 0


class Args(argparse.Namespace):
    """The arguments, typed as parsed."""

    label: str
    selector: str


def main(argv: list[str]) -> int:
    """Measure the selected legs and print their lines.

    Returns:
        0. A refusal ends the command at the launcher: 1, or a tool's
        own status when it failed.

    """
    parser = argparse.ArgumentParser(
        prog="belt coverage-measure", description=__doc__.splitlines()[0]
    )
    parser.add_argument(
        "label", nargs="?", default=DEFAULT_LABEL, help="the caller's name"
    )
    parser.add_argument(
        "selector", nargs="?", default="all", choices=(*SELECTORS, CHECK)
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    if args.selector == CHECK:
        return check(args.label)
    for line in lines(args.label, args.selector):
        print(line)
    return 0
