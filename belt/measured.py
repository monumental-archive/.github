"""Run a repository's test command, measured where it runs (#1667).

    mise run belt -- measured <command> [<argument>…]

The repository's `test` task names its command through this command,
and nothing else interposes: the measurement is applied by the command
line that runs the suite, in whatever task, shell, file task or script
that line sits in. It ends in `tool_run.become`, as the shell it
replaced ended in `exec` (#2313): this process becomes the command, so
the exit status and the signals are the command's.

A VALUE FOR THE COMMAND IS ON THE COMMAND (#3609): `measured env
CGO_ENABLED=1 go test ./...`. `mise run belt` is a mise of its own, which
gives its task the repository's `[env]` afresh, so a variable the calling
task set is lost wherever `[env]` sets it too. The values are set in this
process's environment before anything reads it, and the command goes on
alone (#3620). So there is one environment, wherever a value was written:
the shard, the measurement, the toolchain and every helper see what the
command will, a value is merged or refused as one already set there is,
and none is applied after the merge. An `env` with an option decides more
than values, and is refused by name.

A SHARD FIRST (#2160): with ORG_SHARD naming one other than 1/1, the
command's runner is handed this shard's share in its own terms (vitest
through the repository's own sequencer, nextest through a profile, a
share of pytest's files or of `go test`'s packages), dealt by the times
the default branch kept (#2664), and the shard's report is written for the
gate's union check; a command that runs none of them is refused, since
every shard would run all of it (#3094). shard_runner.py reads the
command. Before the floor's switch: a share is not coverage. Rust's
measurement alone is set up before the shard (#3390): a nextest run is
listed by building every test, and the run then finds them built. A sharded
`go test` whose row records gets a reader beside it, started just
before this process becomes go: it copies go's output to this
process's standard output byte for byte and times each package from
go's own summary lines (`belt shard-times go`).

A BUILD PACKED FOR ITS PLATFORM'S TEST TASKS (#3384, #4014): with
ORG_SHARD_ARCHIVE naming a file and ORG_SHARD no shard, a nextest run is
not run: `cargo nextest archive` builds it, measured as the run would be,
and packs it there, and what it was built with is written beside it: the
command's cargo options, and every value set on it by `env`, whatever its
name, since a build script may read any. A run handed both variables, 1/1
included, runs its share from that file and builds nothing, once its own
options and values are found to be those. Any command but a nextest run is
refused in either place, since there is no build of it to pack.

A PYTEST RUN'S ENVIRONMENT LAST (#2498): a pytest run (`pytest …`),
floor or none, stays as the repository wrote it until it is run, then
runs as `-m pytest` on the belt's pytest environment's interpreter
(belt/pytest_env.py), the pytest a shard lists the run's files with. It
has the arguments every belt pytest run carries (belt/pytest_run.py,
#2401) appended after its own: the belt's `pytest.toml` with `-c`, the
last one pytest reads, and the working directory as its root. A
repository's `test` names only its own arguments.

NO DEBUGGING INFORMATION, EVER (#3399), AND INCREMENTAL (#3477): every
command, measured or not, is run with belt/cargo_env.py's settings, so
whatever cargo it starts builds with them, its doc tests included. A
command that starts no cargo reads nothing of them.

NO REPOSITORY IN GIT'S VARIABLES, EVER (#3943): every command, and every
listing of its tests, is run with belt/no_repository.py's `GIT_DIR` and
`GIT_INDEX_FILE`, over any it inherited, so a test's git call that hands
them on ends there and reaches no repository.

With no `.coverage-floor` at the repository root, on a gate row of any
platform but Linux x64 (belt/coverage_run.py's `measures`, #3952), or
outside a run that has a measurement directory (the same module's: one for
every task of one `mise run`), it execs the command and measures nothing. The floor
file's EXISTENCE is the switch, whatever it holds: coverage:adopt
measures a tree adopting for the first time by creating it empty before
the suite runs. It is asked first, so a repository with none is never
asked which run it is in. Git names the root, and a git that cannot ends
the command as git's one finding, status 1 (#3063): a floor nobody could
look for is never read as no floor.

Where it measures, it first EXTENDS the environment the command really has,
merging and never replacing (#1667 item 2), because a variable the
command's task set is the repository's:

    python   a pytest run (`pytest …`) is rewritten to run under
             coverage, from the belt's pytest environment, into the
             run's directory; any other command measures no Python
             (#2177).
    plpgsql  ORG_PLPGSQL_COVERAGE names the directory, in the run's,
             where each of the suite's teardowns writes its database's
             report, one file per database (#2163).
    go       in a tree with go.mod, GOFLAGS gains the cover flags and
             `-exec=<the belt's Python> -I <tree> go-test-exec`, and
             GOCOVERDIR names the run's directory, so every test binary
             writes its counters there (#1651).
    rust     in a tree with Cargo.toml, a nextest run (`cargo nextest
             run …`) has CARGO_TARGET_DIR name a directory of the
             measurement's own, and what `cargo llvm-cov show-env`
             prints for it is added (coverage_run.py), so the run is
             instrumented there; the first one in the run removes the
             workspace's own artifacts and the profiles earlier runs
             left (#1653, #2061). Any other command measures no Rust, a
             doc-test run included (#3145).

Then, where the tree's lockfile pins vitest, it READS its own arguments
(#2105): vitest's coverage has no environment switch, so the
measurement is a few flags on the run's own command line.

    typescript  in a tree with a tracked root lockfile that pins vitest
             and exactly one coverage provider, a vitest run, with
             nothing or only pnpm (`pnpm`, `pnpm exec`) before it
             (shard_runner.py reads the command): `run` is inserted
             where it has no subcommand, and the provider, the
             json-summary and lcov reporters and a reports directory in
             the run's directory are appended (coverage_js_runner.py).
             Any other command goes unchanged. A `--coverage` argument
             of the command's own is refused by name. The reports
             directory is the task's own, under the run's `typescript`
             (#2407), so a repository's vitest suites may be tasks of
             their own in one run: coverage:check reads every one into
             one figure. A second vitest run inside one task is refused
             by name: one task is one suite.

go.mod, Cargo.toml and the lockfile are asked of git, as every belt
task asks whether a file is the repository's (#2013): a file on disk
that git does not track is no answer. The floor is not: coverage:adopt
creates it untracked on purpose.

coverage:check reads the run directory after `test` ends. A
repository whose suite does not run through this command leaves no
data there, and its floor's record names the leg that measured
nothing (#1666).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    coverage_js_runner,
    coverage_owner,
    coverage_run,
    findings,
    inputs,
    once,
    pinned,
    pnpm_lock,
    pytest_run,
    shard,
    shard_runner,
    tool_run,
    tracked,
)
from belt.cargo_env import INCREMENTAL, NO_DEBUG
from belt.no_repository import NO_REPOSITORY
from belt.tree import ROOT

if TYPE_CHECKING:
    from typing import NoReturn

# This process's standard output: the go reader's pipe goes in its place.
STDOUT = 1
# The run's rc file (#1336 property 2, #2177). Branches from the start.
# Test files are omitted: a suite executes itself completely by
# construction, and counting it would raise the number without one more
# line of the code under test being run. So are property files: the
# properties leg runs them and this run never does, and a test directory
# that is a package (tests/__init__.py, #2177) has coverage report each
# file it never ran as 0%. relative_files, so the report's paths are the
# repository's own and Codecov maps them without a fix-up. `patch =
# subprocess` measures the suite's own Python workers (pytest-xdist's),
# which run the environment's interpreter; coverage_measure.py reads the run
# with the same file.
RC = """\
[run]
branch = true
parallel = true
patch = subprocess
source = {root}
data_file = {run}/python/.coverage
relative_files = true
omit =
    */test_*.py
    */prop_*.py
disable_warnings = no-data-collected, module-not-measured

[report]
precision = 2
"""
# A measuring flag of go's own, by the name go takes it under.
GO_MEASURING = frozenset({
    "-cover",
    "-coverprofile",
    "-coverpkg",
    "-covermode",
    "-exec",
})
GO_COVER = "-cover -coverpkg=./... -covermode=atomic"
# What separates one command from the next in a shell line, and what
# ends `go test`'s own flags.
GO_SPAN_ENDS = frozenset({";", "&&", "||", "|"}) | shard_runner.GO_ARGS
# What the Rust measurement rests on, in the environment.
RUST_OWN = ("CARGO_TARGET_DIR", "RUSTC_WRAPPER", "LLVM_PROFILE_FILE")
# The providers whose run the leg measures; coverage_measure.py refuses
# the other answers.
JS_MEASURED = frozenset({"v8", "istanbul"})


class GoRefusedError(findings.RefusedError):
    """A second measurement of Go, named, with the remedy (#1651, #2675)."""

    def __init__(self, what: str, where: str) -> None:
        """Name what measures Go and where it stands."""
        super().__init__(
            f"{what} {where}, which would measure Go a second way or replace"
            " the measurement's own (#1651)",
            [
                (
                    "drop it: the go leg measures every go test with -cover"
                    " -coverpkg=./... -covermode=atomic into the run"
                )
            ],
        )


class RustRefusedError(findings.RefusedError):
    """A second measurement of Rust, named, with the remedy (#1653, #2675)."""

    def __init__(self, what: str) -> None:
        """Name what measures Rust."""
        super().__init__(
            f"{what}, which would measure Rust a second way or replace the"
            " measurement's own (#1653)",
            [
                (
                    "drop it: the rust leg measures the command's nextest run,"
                    " instrumented into a target directory of its own"
                )
            ],
        )


def toplevel() -> str:
    """Ask git for the repository's root, which the run may stand below.

    A file at the root is asked about by its path from the working
    directory, never with the root as another tree's (belt/tracked.py).

    Returns:
        The root.

    """
    named = tracked.answer("name the tree", ["rev-parse", "--show-toplevel"])
    return os.fsdecode(named).removesuffix("\n")


def words(command: list[str]) -> list[str]:
    """Split each argument the way a shell would split its words.

    Returns:
        Every word of every argument, in order.

    """
    return [word for argument in command for word in argument.split()]


def run_of(name: str, command: list[str]) -> shard_runner.Run | None:
    """Read a command as one named runner's run.

    Returns:
        The run, or None where the command runs another runner or none.

    """
    run = shard_runner.runner(command)
    return run if run is not None and run.name == name else None


def measure_python(command: list[str], run: Path, root: str) -> list[str]:
    """Rewrite a pytest run to run under coverage (#2177).

    The belt keeps no start-up hook: belt logic is tested in the suite's
    own process, and a child that starts the belt runs the repository's
    tracked belt under the belt's Python, unmeasured (#2199), so the run that
    holds the suite is the measurement. The environment's own coverage
    runs the command pytest_run.command puts there: the tracer
    is a compiled extension, and the environment is built on the suite's
    Python (pytest_env.py).

    The rc file is written once per run, whole and renamed into place,
    so a call beside the first reads a complete file or writes its own
    identical one.

    Returns:
        The command, rewritten, or as given when it is no pytest run.

    """
    if run_of("pytest", command) is None:
        return command
    rc = run / "coverage.rc"
    coverage = ("-m", "coverage", "run", f"--rcfile={rc}")
    rewritten = pytest_run.command(command, *coverage)
    if not rc.is_file():
        (run / "python").mkdir(exist_ok=True)
        partial = run / f"coverage.rc.{os.getpid()}"
        partial.write_text(RC.format(root=root, run=run))
        partial.replace(rc)
    return rewritten


def check_cover_flag(where: str, word: str) -> None:
    """Refuse a measuring flag, in either of go's spellings.

    A word with no dash is no flag: a package, or another flag's value.

    Raises:
        GoRefusedError: the word is one of GO_MEASURING, one dash or two.

    """
    name = word.partition("=")[0]
    if name in GO_MEASURING or name.removeprefix("-") in GO_MEASURING:
        raise GoRefusedError(word, where)


def measure_go(command: list[str], env: dict[str, str], run: Path) -> None:
    """Merge the Go measurement into the command's own environment (#1651).

    GOFLAGS gains `-cover -coverpkg=./... -covermode=atomic` and the
    `-exec` that starts go-test-exec, and GOCOVERDIR names the run's
    `go` directory: every test binary `go test` starts writes its
    counters there through go-test-exec, from any number of `go test`
    runs, and the go leg merges them with `go tool covdata`.
    -coverpkg=./... (#652): a statement only a neighbouring package's
    tests run is still covered. -covermode=atomic: Go refuses `set`
    under -race. Commands that are not `go test` ignore the flags
    (measured: go build, vet and list exit 0).

    A test command that measures itself another way would replace what
    this rests on: a flag on the command line wins over GOFLAGS
    (measured), and a GOCOVERDIR of its own would take the counters
    elsewhere. So its own -cover, -coverprofile, -coverpkg, -covermode
    or -exec, on a `go test` in this command or already in GOFLAGS, and
    a GOCOVERDIR already set, are refused here by name, before anything
    runs.

    Raises:
        GoRefusedError: the command measures Go itself.
        findings.RefusedError: the program's path holds a quote.

    """
    if env.get("GOCOVERDIR"):
        where = f"is set (GOCOVERDIR={env['GOCOVERDIR']})"
        what = "the environment's GOCOVERDIR"
        raise GoRefusedError(what, where)
    goflags = env.get("GOFLAGS", "")
    for word in goflags.split():
        check_cover_flag("is in GOFLAGS", word)
    # A go test starts a span that ends at `-args` (the test's own
    # arguments follow) or at a command separator.
    in_test, after_go = False, False
    for word in words(command):
        if in_test:
            check_cover_flag("on its go test", word.removesuffix(";"))
        starts = word == "test" and after_go
        ends = word in GO_SPAN_ENDS or word.endswith(";")
        in_test = (in_test or starts) and not ends
        after_go = Path(word).name == "go"
    # GOFLAGS splits on spaces and takes one level of quoting (go help
    # environment), and `-exec` splits its value the same way: the
    # program's words are quoted, so a quote in one cannot be carried.
    program = [sys.executable, str(ROOT)]
    quoted = next((w for w in program if "'" in w or '"' in w), None)
    if quoted is not None:
        msg = f"'{quoted}' holds a quote, which GOFLAGS cannot carry"
        raise findings.RefusedError(msg)
    (run / "go").mkdir(exist_ok=True)
    env["GOCOVERDIR"] = str(run / "go")
    exec_flag = f"\"-exec='{sys.executable}' -I '{ROOT}' go-test-exec\""
    cover = f"{GO_COVER} {exec_flag}"
    env["GOFLAGS"] = f"{goflags} {cover}" if goflags else cover


def measure_rust(command: list[str], env: dict[str, str], run: Path) -> None:
    """Instrument the command's nextest run (#1653).

    Any other command measures no Rust, and its environment is left as
    it is. A doc-test run is one: rustdoc builds its binaries and keeps
    none, so no report can read the profiles they write (#3145).

    CARGO_TARGET_DIR names `<target_directory>/llvm-cov-target-<digest
    of rustc -vV>/target` (#1877) and what `cargo llvm-cov show-env` prints for
    it is added, in that order (coverage_run.py, shared with the rust
    leg, says why): the run builds instrumented into that directory,
    with its own features, and writes its profiles there, beside those
    of any other nextest run of the same `mise run`. The rust leg
    renders them with `cargo llvm-cov report` and builds nothing.

    The instrumentation rides RUSTC_WRAPPER and LLVM_PROFILE_FILE, in a
    target directory of its own. An environment that already sets any
    of the three would replace what this rests on, so each is refused
    here by name, before anything runs.

    The build directory is the checkout's, the run is this process's:
    two runs measuring at once in one checkout would clean and read each
    other's directory (#2062). Every call claims it before anything is
    cleaned or built, and a live other run's claim ends this one, by
    name. The workspace's own artifacts and old profiles go once per
    run, by its first call (#2061): `report` reads every workspace
    executable in the directory, so one an earlier build left and this
    run did not overwrite (a version bump renames them all) joins the
    figure with zero hits, and a restored cache or an earlier run cannot
    add its profiles. Dependencies stay built, and the incremental data the
    workspace's own crates are rebuilt from stays (#3477). once.py runs the
    clean, in this process, under a lock on the run's marker, so a second
    call in the same run keeps the first one's work, and a call starting
    beside the first waits for its clean to finish rather than building
    into a directory the clean is emptying. A clean cargo refused is red by
    name: cargo-llvm-cov reports it as a warning (#2070).

    A step of the measurement that fails refuses through its own
    helper (coverage_run.py, coverage_owner.py), named (#2675).

    Raises:
        RustRefusedError: the environment sets one of RUST_OWN.

    """
    if run_of("nextest", command) is None:
        return
    for name in RUST_OWN:
        if env.get(name):
            what = f"the environment's {name} is set ({name}={env[name]})"
            raise RustRefusedError(what)
    env.update(coverage_run.rust_env())
    target = inputs.required("CARGO_TARGET_DIR", env=env)
    coverage_owner.claim(Path(target), str(run))
    once.once(run / "rust", lambda: coverage_owner.clean(Path(target), env))


def task_directory(task: str) -> str:
    """Name a task's reports directory under the run's `typescript`.

    The task's name, percent-encoded: a gate row's run directory is an
    artifact, and an artifact's path takes no colon, so `test:unit` is
    `test%3Aunit`. The encoding is one-to-one, so two tasks are never
    one directory.

    Returns:
        The directory's name.

    """
    return urllib.parse.quote(
        task,
        safe="",  # pragma: no mutate -- quote never escapes a letter: "XXXX" is ""
    )


def measure_typescript(
    command: list[str], run: Path, root: str, task: str
) -> list[str]:
    """Hand the run's own vitest the leg's flags (#2105).

    vitest and its provider are the tracked root lockfile's, read by
    coverage_js_runner.py, which also writes the run with the leg's
    flags and refuses a coverage flag of the command's own. A command
    that is no vitest run goes as it is. The reports go to a
    directory of the task's own under the run's `typescript` (#2407),
    made exclusively: each of a repository's vitest tasks has its own,
    and coverage:check reads every one into one figure. One there
    already is a second vitest run inside this task, refused by name:
    one task is one suite. A run no task names is refused too, since
    its reports would have no directory of their own.

    Returns:
        The command, measured, or as given.

    A lockfile that does not read refuses through pnpm_lock.py, naming
    it (#2667).

    Raises:
        findings.RefusedError: refused by name.

    """
    provider = coverage_js_runner.provider(
        os.path.relpath(Path(root, pnpm_lock.LOCKFILE))
    )
    if provider not in JS_MEASURED:
        return command
    vitest = run_of("vitest", command)
    if vitest is None:
        return command
    directory = run / "typescript" / task_directory(task)
    measured = coverage_js_runner.measured_run(provider, str(directory), vitest)
    if not task:
        msg = "no task names this vitest run (MISE_TASK_NAME is unset):"
        raise findings.RefusedError(
            msg, ["its reports go to a directory of the task's own; run it in a task"]
        )
    try:
        directory.mkdir(parents=True)
    except FileExistsError as err:
        msg = f"a second vitest run in the task {task} ({directory} exists):"
        raise findings.RefusedError(
            msg,
            [
                (
                    "one task is one suite; make the second a task of its own"
                    " or a vitest project"
                )
            ],
        ) from err
    return measured


def measure(command: list[str], env: dict[str, str], run: Path, root: str) -> list[str]:
    """Extend the environment, then read the command, for every leg but Rust.

    Returns:
        The command to run, its environment extended in `env`.

    """
    command = measure_python(command, run, root)
    if tracked.has(os.path.relpath(Path(root, "go.mod"))):
        measure_go(command, env, run)
    # plpgsql: one directory per run, one report in it per database the
    # suite tears down (#2163); a value already set is kept. The
    # teardown's collect creates it, so a run that collected nothing
    # leaves none.
    if not env.get("ORG_PLPGSQL_COVERAGE"):
        env["ORG_PLPGSQL_COVERAGE"] = str(run / "plpgsql-coverage")
    return measure_typescript(command, run, root, env.get("MISE_TASK_NAME", ""))


def measuring(env: dict[str, str]) -> tuple[Path, str] | None:
    """Ready the run's directory, where floor, platform and run say to measure.

    The first call in a run clears what earlier runs left: the sweep
    and why it is needed are coverage_run.py's.

    Returns:
        The directory and the repository's root, or None where nothing
        is measured.

    """
    if not Path(root := toplevel(), ".coverage-floor").is_file():
        return None
    if not coverage_run.measures(env):
        return None
    named = coverage_run.directory(env)
    if named is None:
        return None
    run = Path(named)
    if not run.is_dir():
        coverage_run.sweep(named)
    run.mkdir(parents=True, exist_ok=True)
    # The command's children read it there: go-test-exec, a teardown.
    env[coverage_run.VARIABLE] = named
    return run, root


def alone(command: list[str]) -> tuple[list[str], dict[str, str]]:
    """Part a command from the values it is written behind (#3620).

    `env` is read by its name, whatever path it is written with.

    Returns:
        The command, no `env` in front of it, and each value by its name,
        the last one where a name is set twice. An `env` with no command
        starts nothing, and is the command itself.

    Raises:
        findings.RefusedError: its `env` has an option.

    """
    if Path(command[0]).name != "env":
        return command, {}
    values: dict[str, str] = {}
    for at, word in enumerate(command[1:], 1):
        if word.startswith("-"):
            msg = f"{word} is an option of the test command's env"
            raise findings.RefusedError(
                msg, ["`measured env` takes NAME=value words alone, then the command"]
            )
        name, given, value = word.partition("=")
        if not given:
            inner, within = alone(command[at:])
            return inner, values | within
        values[name] = value
    return command, values


def prepared(
    command: list[str], values: dict[str, str], env: dict[str, str]
) -> tuple[list[str], Path | None]:
    """Read the command, in order: Rust, shard, measurement, pytest's environment.

    `values` are the ones set on the command, which `env` holds already: a
    packed build is told from another by them too (#4014).

    Rust's measurement is before the shard: dealing a nextest run lists
    it, which builds every test, and the run then finds them built (#3390).
    The other measurements read the command the shard hands back.

    Returns:
        The command to run, its environment extended in `env` where the
        shard's runner or the floor and the run need it; and where the go
        reader writes, for a sharded `go test` whose row records.

    """
    archive = env.get(shard.ARCHIVE)
    named = shard.given() if archive else shard.read()
    into = measuring(env)
    if into is not None and tracked.has(os.path.relpath(Path(into[1], "Cargo.toml"))):
        measure_rust(command, env, into[0])
    reader = None
    if named is not None:
        if archive:
            shard_runner.hold_build(command, values, archive)
        handed = shard_runner.share(command, *named, env)
        command, reader = handed.command, handed.reader
        env |= handed.env
    elif archive:
        command = shard_runner.pack(command, values, archive)
    if into is not None:
        command = measure(command, env, *into)
    elif run_of("pytest", command) is not None:
        command = pytest_run.command(command)
    return command, reader


def follow_go(out: Path) -> None:
    """Start the go reader beside this process, on this process's output.

    The reader (`belt shard-times go`) takes over the standard output
    this process has, and this process's becomes the pipe into it, so
    `go test`, which this process becomes, writes through it: go stays
    this process, and a signal sent to it reaches `go test` (#2313).
    The reader ends at the end of go's output, when the last process
    holding the pipe exits.

    """
    read, write = os.pipe()
    subprocess.Popen(
        [sys.executable, "-I", str(ROOT), "shard-times", "go", str(out)], stdin=read
    )
    os.dup2(write, STDOUT)
    os.close(read)
    os.close(write)


class Args(argparse.Namespace):
    """The arguments, typed as parsed."""

    command: list[str]


def main(argv: list[str]) -> NoReturn:
    """Run the test command, measured where the run and the floor say so.

    It does not return: this process becomes the command, or ends in
    argparse's 2 with no command or in a refusal. A command refused, a
    measurement that failed, or a command that cannot be run
    (`tool_run.unstarted`) ends at the launcher in its own words (#2675).

    """
    parser = argparse.ArgumentParser(
        prog="belt measured", description=__doc__.splitlines()[0]
    )
    parser.add_argument("command", nargs=argparse.REMAINDER, help="the test command")
    command = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike; mypy needs Args
    ).command
    if not command:
        parser.error("no command")
    command, values = alone(command)
    os.environ.update(values)
    env = os.environ | NO_DEBUG | INCREMENTAL | NO_REPOSITORY
    command, times = prepared(command, values, env)
    command = pinned.resolved(command)
    if times is not None:
        follow_go(times)
    tool_run.become(command, env)
