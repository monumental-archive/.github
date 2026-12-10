"""Run a repository's test command, measured where it runs (#1667).

    "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}/belt"
        measured <command> [<argument>…]

(one line in a task).

The repository's `test` task names its command through this command,
and nothing else interposes: the measurement is applied by the command
line that runs the suite, in whatever task, shell, file task or script
that line sits in. It ends in `os.execvpe`, as the shell it replaced
ended in `exec` (#2313): this process becomes the command, so the exit
status and the signals are the command's.

A PYTEST RUN'S INTERPRETER FIRST (#2498): a pytest run (`pytest …` or
`<python> -m pytest …`), floor or none, runs as `-m pytest` on the
belt's pytest environment's interpreter (belt/pytest_env.py), before
anything else reads the command, so a shard lists the run's files with
the same pytest.

THEN A SHARD (#2160): with ORG_SHARD naming one other than 1/1, the
command's runner is handed this shard's share in its own terms (vitest
through the repository's own sequencer, nextest's exact filtersets, a
share of pytest's files or of `go test`'s packages), dealt by the times
the default branch kept (#2664), and the shard's report is written for the
gate's union check; any other command goes as it is (a setup line, or a
belt runner that reads ORG_SHARD itself). shard_runner.py reads the
command. Before the floor's switch: a share is not coverage. A sharded
`go test` whose row records gets a reader beside it, started just
before this process becomes go: it copies go's output to this
process's standard output byte for byte and times each package from
go's own summary lines (`belt shard-times go`).

THEN A PYTEST RUN'S ARGUMENTS (#2401): a pytest run has the arguments
every belt pytest run carries (belt/pytest_run.py) appended after its
own: the belt's `pytest.toml` with `-c`, the last one pytest reads,
the working directory as its root and the tree the belt package sits
in on its path. A repository's `test` names only its own arguments.

With no `.coverage-floor` at the repository root, or outside a run
that has a measurement directory (ORG_COVERAGE_RUN, set by the belt's
`[env]` for every task of one `mise run`), it execs the command and
measures nothing: the environment reaches the command unchanged. The
floor file's EXISTENCE is the switch, whatever it holds: coverage:adopt
measures a tree adopting for the first time by creating it empty
before the suite runs.

With both, it first EXTENDS the environment the command really has,
merging and never replacing (#1667 item 2), because a variable the
command's task set is the repository's:

    python   a pytest run (`pytest …` or `<python> -m pytest …`) is
             rewritten to run under coverage, from the belt's pytest
             environment, into the run's directory; any other command
             measures no Python (#2177).
    plpgsql  ORG_PLPGSQL_COVERAGE names the directory, in the run's,
             where each of the suite's teardowns writes its database's
             report, one file per database (#2163).
    go       in a tree with go.mod, GOFLAGS gains the cover flags and
             `-exec=<the belt's Python> -I <belt> go-test-exec`, and
             GOCOVERDIR names the run's directory, so every test binary
             writes its counters there (#1651).
    rust     in a tree with Cargo.toml, CARGO_TARGET_DIR names a
             directory of the measurement's own and what `cargo
             llvm-cov show-env` prints for it is added (coverage_run.py),
             so every cargo the command starts is instrumented there;
             the first call in the run removes the workspace's own
             artifacts and the profiles earlier runs left (#1653, #2061).

Then, where vitest is the tree's runner, it READS its own arguments
(#2105): vitest's coverage has no environment switch, so the
measurement is a few flags on the run's own command line.

    typescript  in a tree with a tracked root lockfile that pins vitest
             and exactly one coverage provider, the first argument whose
             basename is `vitest`, with only a package manager's
             launcher before it, is the run: `run` is inserted where it
             has no subcommand, and the provider, the json-summary and
             lcov reporters and a reports directory in the run's
             directory are appended (coverage_js_runner.py reads the
             command). A vitest subcommand other than `run`, or no
             vitest argument, leaves the command unchanged. A
             `--coverage` argument of the command's own is refused by
             name. The reports directory is the task's own, under the
             run's `typescript` (#2407), so a repository's vitest suites
             may be tasks of their own in one run: coverage:check reads
             every one into one figure. A second vitest run inside one
             task is refused by name: one task is one suite.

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
import contextlib
import os
import subprocess
import sys
import urllib.parse
from pathlib import Path

from belt import (
    coverage_js_runner,
    coverage_owner,
    coverage_run,
    findings,
    once,
    pytest_env,
    pytest_run,
    shard,
    shard_runner,
    tracked,
)
from belt.tree import PACKAGE

USAGE = (
    'measured: no command — usage: "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I'
    ' "${ORG_CANON_DIR:?}/belt" measured <test command> [<argument>…]\n'
)
# The belt package this command runs from: go-test-exec and the Rust
# clean start from the same tree.
BELT = PACKAGE
# This process's standard output: the go reader's pipe goes in its place.
STDOUT = 1
# A Python, by the name a pytest run's command starts it with.
PYTHONS = ("python", "python3")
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
GO_SPAN_ENDS = frozenset({";", "&&", "||", "|", "-args"})
# What the Rust measurement rests on, in the environment.
RUST_OWN = ("CARGO_TARGET_DIR", "RUSTC_WRAPPER", "LLVM_PROFILE_FILE")
# The tree's JavaScript files, the manifest first, then the lockfiles.
JS_FILES = (
    "package.json",
    "pnpm-lock.yaml",
    "package-lock.json",
    "yarn.lock",
    "bun.lock",
)
JS_RUNS = frozenset({"vitest v8", "vitest istanbul"})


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
                    "drop it: the rust leg measures every cargo the test command"
                    " starts, instrumented into a target directory of its own"
                )
            ],
        )


def toplevel() -> str:
    """Ask git for the repository's root.

    Returns:
        The root, or "" outside a repository, where git prints the
        root nowhere and its refusal on stderr.

    """
    done = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True
    )
    return done.stdout.strip()


def words(command: list[str]) -> list[str]:
    """Split each argument the way a shell would split its words.

    Returns:
        Every word of every argument, in order.

    """
    return [word for argument in command for word in argument.split()]


def pytest_skip(command: list[str]) -> int:
    """Count the words that start a pytest run.

    Returns:
        1 for `pytest …`, 3 for `<python> -m pytest …`, 0 for any other.

    """
    first = Path(command[0]).name
    if first == "pytest":
        return 1
    python = first in PYTHONS or first.startswith("python3.")
    return 3 if python and command[1:3] == ["-m", "pytest"] else 0


def pytest_command(command: list[str]) -> list[str]:
    """Run a pytest run on the belt's pytest environment (#2498).

    `pytest …` and `<python> -m pytest …` alike become the
    environment's interpreter running `-m pytest` with the command's
    own arguments, before anything else reads the command: a shard's
    listing of the run's files is the environment's pytest too.

    Returns:
        The command, rewritten, or as given when it is no pytest run.

    An environment that cannot be built refuses through pytest_env.py.

    """
    skip = pytest_skip(command)
    if not skip:
        return command
    python = pytest_env.python("measured")
    return [python, "-m", "pytest", *command[skip:]]


def pytest_arguments(command: list[str]) -> list[str]:
    """Give a pytest run the arguments every belt pytest run carries (#2401).

    They go after the command's own, so the belt's `-c` is the one
    pytest reads (the last) whatever the command names, and the tree
    the belt package sits in is on the run's path: a repository's test
    file imports the belt's typed helpers with one line. No argument of
    the command's is read or refused.

    Returns:
        The command with belt/pytest_run.py's arguments appended, or
        as given when it is no pytest run.

    """
    if not pytest_skip(command):
        return command
    return [*command, *pytest_run.arguments()]


def measure_python(command: list[str], run: Path, root: str) -> list[str]:
    """Rewrite a pytest run to run under coverage (#2177).

    The belt keeps no start-up hook: belt logic is tested in the suite's
    own process, and a child that starts the belt runs the repository's
    tracked belt under ORG_PYTHON, unmeasured (#2199), so the run that
    holds the suite is the measurement. The command is pytest_command's,
    on the environment's interpreter, whose coverage runs it: the tracer
    is a compiled extension, and the environment is built on the suite's
    Python (pytest_env.py).

    The rc file is written once per run, whole and renamed into place,
    so a call beside the first reads a complete file or writes its own
    identical one.

    Returns:
        The command, rewritten, or as given when it is no pytest run.

    """
    skip = pytest_skip(command)
    if not skip:
        return command
    rc = run / "coverage.rc"
    if not rc.is_file():
        (run / "python").mkdir(exist_ok=True)
        partial = run / f"coverage.rc.{os.getpid()}"
        partial.write_text(RC.format(root=root, run=run))
        partial.replace(rc)
    return [
        command[0],
        "-m",
        "coverage",
        "run",
        f"--rcfile={rc}",
        "-m",
        "pytest",
        *command[skip:],
    ]


def check_cover_flag(where: str, word: str) -> None:
    """Refuse a measuring flag, in either of go's spellings.

    Raises:
        GoRefusedError: the word is one of GO_MEASURING.

    """
    name = "-" + word.removeprefix("-").removeprefix("-")
    if name.partition("=")[0] in GO_MEASURING:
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
            check_cover_flag("on its go test", word)
        starts = word == "test" and after_go
        ends = word in GO_SPAN_ENDS or word.endswith(";")
        in_test = (in_test or starts) and not ends
        after_go = Path(word).name == "go"
    # GOFLAGS splits on spaces and takes one level of quoting (go help
    # environment), and `-exec` splits its value the same way: the
    # program's words are quoted, so a quote in one cannot be carried.
    program = [sys.executable, str(BELT)]
    quoted = next((w for w in program if "'" in w or '"' in w), None)
    if quoted is not None:
        msg = f"'{quoted}' holds a quote, which GOFLAGS cannot carry"
        raise findings.RefusedError(msg)
    (run / "go").mkdir(exist_ok=True)
    env["GOCOVERDIR"] = str(run / "go")
    exec_flag = f"\"-exec='{sys.executable}' -I '{BELT}' go-test-exec\""
    cover = f"{GO_COVER} {exec_flag}"
    env["GOFLAGS"] = f"{goflags} {cover}" if goflags else cover


def measure_rust(command: list[str], env: dict[str, str], run: Path) -> None:
    """Instrument the repository's own command (#1653).

    CARGO_TARGET_DIR names `<target_directory>/llvm-cov-target-<digest
    of rustc -vV>` (#1877) and what `cargo llvm-cov show-env` prints for
    it is added, in that order (coverage_run.py, shared with the rust
    leg, says why): every cargo the command starts builds instrumented
    into that directory and writes its profiles there, from any number
    of cargo runs, features, doctests and all. The rust leg renders them
    with `cargo llvm-cov report` and builds nothing.

    The instrumentation rides RUSTC_WRAPPER and LLVM_PROFILE_FILE, in a
    target directory of its own. A test command that sets any of the
    three would replace what this rests on, and one that runs `cargo
    llvm-cov` measures itself a second way: each is refused here by
    name, before anything runs.

    The build directory is the checkout's, the run is this process's:
    two runs measuring at once in one checkout would clean and read each
    other's directory (#2062). Every call claims it before anything is
    cleaned or built, and a live other run's claim ends this one, by
    name. The workspace's own artifacts and old profiles go once per
    run, by its first call (#2061): `report` reads every workspace
    executable in the directory, so one an earlier build left and this
    run did not overwrite (a version bump renames them all) joins the
    figure with zero hits, and a restored cache or an earlier run cannot
    add its profiles. Dependencies stay built. once.py runs the clean,
    in this process, under a lock on the run's marker, so a second call
    in the same run keeps the first one's work, and a call starting
    beside the first waits for its clean to finish rather than building
    into a directory the clean is emptying. A clean cargo refused is red by name:
    cargo-llvm-cov reports it as a warning (#2070).

    A step of the measurement that fails refuses through its own
    helper (coverage_run.py, coverage_owner.py), named (#2675).

    Raises:
        RustRefusedError: the command measures Rust itself.

    """
    for name in RUST_OWN:
        if env.get(name):
            what = f"the environment's {name} is set ({name}={env[name]})"
            raise RustRefusedError(what)
    after_cargo = False  # pragma: no mutate -- None is false in the `and` reading it
    for word in words(command):
        base = Path(word).name
        if base == "cargo-llvm-cov":
            what = f"{word} is in the test command"
            raise RustRefusedError(what)
        if base == "llvm-cov" and after_cargo:
            what = "cargo llvm-cov is in the test command"
            raise RustRefusedError(what)
        if not word.startswith("+"):
            after_cargo = base == "cargo"
    env.update(coverage_run.rust_env("measured"))
    target = env["CARGO_TARGET_DIR"]
    coverage_owner.main(["claim", target, str(run)])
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

    The runner and the provider are the tracked root lockfile's, read by
    coverage_js_runner.py, which also reads the command: the vitest run
    with the leg's flags, or None when the command is not one, and a
    coverage flag of the command's own refused. The reports go to a
    directory of the task's own under the run's `typescript` (#2407),
    made exclusively: each of a repository's vitest tasks has its own,
    and coverage:check reads every one into one figure. One there
    already is a second vitest run inside this task, refused by name:
    one task is one suite. A run no task names is refused too, since
    its reports would have no directory of their own.

    Returns:
        The command, measured, or as given.

    A tree file that does not read refuses through coverage_js_runner.py,
    naming it (#2667).

    Raises:
        findings.RefusedError: refused by name.

    """
    js = [name for name in JS_FILES if tracked.has(name, root=Path(root))]
    if js[:1] != ["package.json"] or not js[1:]:
        return command
    with contextlib.chdir(root):
        line = coverage_js_runner.runner(js)
    if line not in JS_RUNS:
        return command
    directory = run / "typescript" / task_directory(task)
    try:
        measured = coverage_js_runner.measured_run(
            line.removeprefix("vitest "), str(directory), command
        )
    except coverage_js_runner.RefusedError as err:
        raise findings.RefusedError(str(err)) from err
    if measured is None:
        return command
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
    """Extend the environment, then read the command, for every leg.

    The first call in a run clears what earlier runs left: the sweep
    and why it is needed are coverage_run.py's.

    Returns:
        The command to run, its environment extended in `env`.

    """
    if not run.is_dir():
        coverage_run.sweep(str(run))
    run.mkdir(parents=True, exist_ok=True)
    command = measure_python(command, run, root)
    if tracked.has("go.mod", root=Path(root)):
        measure_go(command, env, run)
    if tracked.has("Cargo.toml", root=Path(root)):
        measure_rust(command, env, run)
    # plpgsql: one directory per run, one report in it per database the
    # suite tears down (#2163); a value already set is kept. The
    # teardown's collect creates it, so a run that collected nothing
    # leaves none.
    if not env.get("ORG_PLPGSQL_COVERAGE"):
        env["ORG_PLPGSQL_COVERAGE"] = str(run / "plpgsql-coverage")
    return measure_typescript(command, run, root, env.get("MISE_TASK_NAME", ""))


def prepared(command: list[str], env: dict[str, str]) -> tuple[list[str], Path | None]:
    """Read the command, in order: interpreter, shard, arguments, measurement.

    Returns:
        The command to run, its environment extended in `env` where the
        shard's runner or the floor and the run need it; and where the go
        reader writes, for a sharded `go test` whose row records.

    """
    command = pytest_command(command)
    named = shard.read()
    reader = None
    if named is not None:
        handed = shard_runner.share(command, *named)
        command, reader = handed.command, handed.reader
        env |= handed.env
    command = pytest_arguments(command)
    run = env.get("ORG_COVERAGE_RUN")
    if run and (root := toplevel()) and Path(root, ".coverage-floor").is_file():
        command = measure(command, env, Path(run), root)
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
        [sys.executable, "-I", str(BELT), "shard-times", "go", str(out)], stdin=read
    )
    os.dup2(write, STDOUT)
    os.close(read)
    os.close(write)


class Args(argparse.Namespace):
    """The arguments, typed as parsed."""

    command: list[str]


def main(argv: list[str]) -> int:
    """Run the test command, measured where the run and the floor say so.

    A command refused, or a measurement that failed, ends at the
    launcher in its own words (#2675).

    Returns:
        2 with no command, 1 when no shard adapter runs it, 127 or 126
        as a shell's `exec` when it cannot be run; otherwise it does not
        return: this process becomes the command.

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
        sys.stderr.write(USAGE)
        return 2
    env = dict(os.environ)
    try:
        command, times = prepared(command, env)
    except shard_runner.NoAdapterError as err:
        findings.finding("", str(err))
        return 1
    sys.stdout.flush()
    sys.stderr.flush()
    if times is not None:
        follow_go(times)
    try:
        os.execvpe(command[0], command, env)
    except OSError as err:
        sys.stderr.write(f"measured: {command[0]}: {err.strerror}\n")
        return 127 if isinstance(err, FileNotFoundError) else 126
