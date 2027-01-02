"""Hand a test command's share to its runner, in the runner's terms (#2160).

`runner` reads which of four runners a test command runs, or none, and
starts nothing (#3094). `share` and `measured` ask it, and nothing else
says which runner a command runs. A value the task needs on its command
is written there, `env NAME=value … <command>` (#3609): `measured` sets the
values and hands on `<command>` alone (#3620).

`measured` calls `share` whenever ORG_SHARD names a shard other than
1/1 (belt/shard.py), and for 1/1 too where a packed build is named, with
the command the repository's `test` task gave it. `share` lists the
runner's population, deals it (`shard.deal`, longest first by the times
the default branch kept, #2664), hands the runner this shard's share, and
writes the shard's report (what it chose from, what it kept) for the
gate's union check. The listing runs in the environment the command will
run in (#3390). Where the row records (ORG_SHARD_REPORTS), it also asks
the runner for each unit's time, in the report the runner is designed to
write (belt/shard_times.py reads each).

The words the belt adds after a command's own options go where those
options end: before the command's `--`, or at its end where it has none
(`with_words`, #4037). A runner reads what follows `--` as test names,
paths or arguments. `go test` ends its flags with `-args` instead, and
its packages go before that.

Each runner in its own terms:

    vitest    the population is vitest's own `list --filesOnly
              --json`, with the run's own arguments, each file named
              relative to the run's root (the working directory) and
              a file two projects list once; the run is handed
              `--shard=k/n` and the protocol below, which the
              repository's own config keeps: a sequencer
              (`sequence.sequencer`, a class extending vitest's
              `BaseSequencer`) that runs the share in place of vitest's
              own slice, and a reporter (`reporters`) that writes the
              durations. The adapter lists `list --filesOnly --json
              --shard=k/n` with the share set, and a listing that is not
              the share is red by name before anything runs: vitest did
              not keep it. The JSON listing, not the text one, because
              with `test.projects` vitest leads each text line with
              `[<project>] ` (#2739).
    nextest   the population is `cargo nextest list`'s matching tests,
              by binary id, then test name; the run is handed a
              profile, from a tool config the adapter writes, whose
              `default-filter` names each test of its share exactly,
              `binary_id(=<b>) & test(=<t>)`, and whose JUnit report
              records each test's time where the row records. The
              filter is nested in halves, `((a | b) | (c | d))`: nextest
              reads a flat chain of `|` to a depth of one for each test,
              and a few thousand overflow the one megabyte Windows gives
              a program's first thread (#4040). The share
              is in the config and not on the command line, whose length
              Windows bounds, and a `-E` of the command's own narrows it
              (#3303). The profile inherits the repository's default one.
              A command that switches a profile's filter off
              (`--ignore-default-filter`) is refused on several shards.
              A shard dealt none runs `true`: nextest's default
              --no-tests=auto is exit 4.
              The listing is handed the command's words that decide
              which tests there are, and the run all of them: `list`
              refuses the options that say how tests are run and
              reported, which `run` alone takes (RUN_VALUED,
              RUN_SWITCHES; #4033). A short option is read as nextest
              reads it, its value written on (`-pname`) or several in
              one word (`-rpname`), which is handed on as a word for
              each (#4038).
              Where ORG_SHARD_ARCHIVE names a packed build (#3384), the
              listing and the run both read it (`--archive-file`),
              unpacked where it was built, and nothing is compiled. The
              build is the platform's, for every task that runs from it
              (#4014). nextest takes none of cargo's own options beside
              it (CARGO_VALUED, CARGO_SWITCHES): `pack` gave the build
              those of the one command it was handed, and wrote them
              beside it with the values set on that command
              (`build_file`). `measured` has `hold_build` refuse a
              command that differs in either, since it would run a build
              it did not ask for.
    pytest    no shard of its own (#2177): a run is `pytest …`. The
              population is the test files its own arguments collect, on
              the belt's pytest environment (`--collect-only
              --verbosity=-1 -o verbosity_test_cases=-1`, with the
              arguments every belt pytest run carries,
              belt/pytest_run.py, so rooted at the working directory and
              a file is named as the command names it), sorted. Two
              settings shape the listing: the number `--verbosity` sets
              and `-v` and `-q` count on, and `verbosity_test_cases`,
              which outranks it for the test lines. The listing's own
              come after the command's options, so it prints
              `<file>::<test>` whatever the command sets either to
              (#3074). No option of the command is read (#3066), only
              its `--`: the run is the command as given, with an
              xunit1 JUnit report (`--junitxml … -o
              junit_family=xunit1`) and one `--deselect=<file>::` per
              listed file outside the share, which holds for a file the
              command names too. A shard holding none runs `true`:
              pytest's exit for nothing collected is 5.
    go test   no shard of its own, and no way to deselect: the command's
              packages (`go list` over its patterns, `.` where it names
              none; import paths, sorted), listed under every build flag
              the command carries (GO_BUILD), since a build flag decides
              which packages there are (#3066); the patterns are
              replaced by this shard's packages, and `measured` starts
              the reader that times each package from go's own summary
              lines (`belt shard-times go`). A shard holding none runs
              `true` (a bare `go test` would test `.`).

THE VITEST PROTOCOL, here and nowhere else:

    ORG_SHARD_SHARE      a file holding this shard's share, one file to
                         a line, each relative to the run's root, no
                         trailing newline; on every sharded run.
    ORG_SHARD_DURATIONS  where the reporter writes `{file:
                         milliseconds}`, as JSON; only where the row
                         records.

A command with none of the four is refused before it starts (#3094):
every shard would run all of it. The belt's property runners take their
share themselves and never come here: the Python one from the same deal
(`shard.dealt`), the TypeScript one as a share of the runs. The gate's
union check reds a sharded task none of whose shards reported a share,
which is a task that never reached `measured`.

stdlib only.
"""

import enum
import itertools
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    cargo_workspace,
    decoded,
    findings,
    mise_config,
    pinned,
    pytest_run,
    shard,
    tool_run,
    workflow_command,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

# go test's flags that take a value as the next argument (`go help
# test`, `go help testflag`, `go help build`): the word after one is not
# a package.
GO_VALUED = frozenset({
    "-run",
    "-skip",
    "-bench",
    "-benchtime",
    "-count",
    "-cpu",
    "-list",
    "-parallel",
    "-timeout",
    "-shuffle",
    "-fuzz",
    "-fuzztime",
    "-fuzzminimizetime",
    "-coverpkg",
    "-covermode",
    "-coverprofile",
    "-cpuprofile",
    "-memprofile",
    "-memprofilerate",
    "-blockprofile",
    "-blockprofilerate",
    "-mutexprofile",
    "-mutexprofilefraction",
    "-trace",
    "-outputdir",
    "-o",
    "-exec",
    "-vet",
    "-p",
    "-tags",
    "-mod",
    "-modfile",
    "-ldflags",
    "-gcflags",
    "-asmflags",
    "-pkgdir",
    "-toolexec",
    "-overlay",
    "-pgo",
    "-C",
    "-buildmode",
    "-compiler",
    "-gccgoflags",
    "-installsuffix",
})

# What ends go test's own flags, in go's two spellings: every word after
# it is the test binary's (cmd/go's testFlags).
GO_ARGS = frozenset({"-args", "--args"})

# go's build flags, which `go list` takes as `go test` does (`go help
# build`, go 1.27.5), less `-json`, which `go list` reads as its own
# output format.
GO_BUILD = frozenset({
    "-C",
    "-a",
    "-n",
    "-p",
    "-race",
    "-msan",
    "-asan",
    "-cover",
    "-covermode",
    "-coverpkg",
    "-v",
    "-work",
    "-x",
    "-asmflags",
    "-buildmode",
    "-buildvcs",
    "-compiler",
    "-gccgoflags",
    "-gcflags",
    "-installsuffix",
    "-ldflags",
    "-linkshared",
    "-mod",
    "-modcacherw",
    "-modfile",
    "-overlay",
    "-pgo",
    "-pkgdir",
    "-tags",
    "-trimpath",
    "-toolexec",
})

# What may stand before `vitest` in a run: pnpm's ways of running a
# dependency's binary, or nothing. A path ending in `/vitest`
# (`node_modules/.bin/vitest`) is the binary itself.
LAUNCHERS = (
    (),
    ("pnpm",),
    ("pnpm", "exec"),
)

# vitest subcommands other than `run`; a command given one of them is not
# the suite's run. An argument that is none of them is a file filter or
# an option, which `vitest run` takes as it is.
SUBCOMMANDS = frozenset({
    "watch",
    "dev",
    "bench",
    "init",
    "list",
    "related",
    "typecheck",
})

# The vitest protocol's variables (the module's docstring).
SHARE = "ORG_SHARD_SHARE"
DURATIONS = "ORG_SHARD_DURATIONS"


# The profile the nextest adapter's tool config names.
PROFILE = "org"
# nextest's switch that runs a test whatever the profile's filter says.
IGNORING = "--ignore-default-filter"
# cargo's own options of a nextest command (nextest 0.9.154, `cargo nextest
# archive --help`), which say what is built: those that take a value as the
# next argument, and those that take none.
CARGO_VALUED = frozenset({
    "-p",
    "--package",
    "--exclude",
    "--bin",
    "--example",
    "--test",
    "--bench",
    "-F",
    "--features",
    "--build-jobs",
    "--cargo-profile",
    "--target",
    "--target-dir",
    "--manifest-path",
    "--cargo-message-format",
    "--config",
    "-Z",
})
CARGO_SWITCHES = frozenset({
    "--workspace",
    "--all",
    "--lib",
    "--bins",
    "--examples",
    "--tests",
    "--benches",
    "--all-targets",
    "--all-features",
    "--no-default-features",
    "-r",
    "--release",
    "--unit-graph",
    "--timings",
    "--frozen",
    "--locked",
    "--offline",
    "--cargo-quiet",
    "--cargo-verbose",
    "--ignore-rust-version",
    "--future-incompat-report",
})
# The options that say how nextest runs tests and reports them, which its
# `run` takes and its `list` refuses (nextest 0.9.154, the runner, stress
# testing and reporter options of `cargo nextest run --help`, and the older
# spelling `--nocapture`, which it takes and does not name). `-R` is none of
# them: it says which tests are run, so a listing without it would be wrong.
RUN_VALUED = frozenset({
    "-j",
    "--test-threads",
    "--jobs",
    "--retries",
    "--flaky-result",
    "--max-fail",
    "--debugger",
    "--tracer",
    "--no-tests",
    "--stress-count",
    "--stress-duration",
    "--failure-output",
    "--success-output",
    "--status-level",
    "--final-status-level",
    "--max-progress-running",
    "--message-format",
    "--message-format-version",
})
RUN_SWITCHES = frozenset({
    "--no-run",
    "--fail-fast",
    "--ff",
    "--no-fail-fast",
    "--nff",
    "--no-capture",
    "--nocapture",
    "--no-output-indent",
    "--hide-progress-bar",
    "--no-input-handler",
})
# The short switches `list` and `run` both take (nextest 0.9.154, `cargo nextest
# list --help`): `-v` is `--verbose`. Its long spelling decides nothing here, and
# neither does any other option of both: each is left where it stands.
SHARED_SWITCHES = frozenset({"-v"})
# What a Rust test's name is written in, besides letters and digits.
PLAIN = "_:-"


@dataclass(frozen=True)
class Run:
    """A command read as one runner's run."""

    # The runner: `pytest`, `vitest`, `nextest` or `go test`.
    name: str
    # The command's words that start the runner, less its subcommand.
    head: list[str]
    # The run's own arguments, after its subcommand.
    rest: list[str]


def runner(command: Sequence[str]) -> Run | None:
    """Read which runner a test command runs. Nothing is started.

    A pytest run has one spelling, `pytest …`: `measured` puts it on
    the belt's pytest environment. The others may follow what starts
    them: vitest one of the LAUNCHERS alone, cargo and go any words.

    Returns:
        The run, or None where the command runs none of the four.

    """
    words = list(command)
    if words[:1] == ["pytest"]:
        return Run("pytest", words[:1], words[1:])
    for at, word in enumerate(words):
        name, head, rest = Path(word).name, words[: at + 1], words[at + 1 :]
        if (
            name == "vitest"
            and tuple(words[:at]) in LAUNCHERS
            and SUBCOMMANDS.isdisjoint(rest[:1])
        ):
            return Run("vitest", head, rest[1:] if rest[:1] == ["run"] else rest)
        if name == "cargo" and rest[:2] == ["nextest", "run"]:
            return Run("nextest", [*head, "nextest"], rest[2:])
        if name == "go" and rest[:1] == ["test"]:
            return Run("go test", head, rest[1:])
    return None


@dataclass(frozen=True)
class Handed:
    """The command with its share, and what the run gains beside it."""

    command: list[str]
    # Variables the run's environment gains.
    env: dict[str, str] = field(default_factory=dict)
    # Where `measured`'s go reader writes each package's time, if it starts one.
    reader: Path | None = None


def handing(files: Sequence[str]) -> dict[str, str]:
    """Write a vitest run's share in the protocol's form, for its sequencer.

    One file to a line, no trailing newline, beside the shard's report
    where the row records, else in a scratch directory.

    Returns:
        What the run's environment gains: SHARE, naming the file.

    """
    share = (
        shard.recording("vitest", ".share")
        or Path(
            tempfile.mkdtemp(),
            "share",  # pragma: no mutate -- a scratch file's name; the sequencer reads the path from SHARE
        )
    )
    share.write_text("\n".join(files))
    return {SHARE: str(share)}


def run_out(argv: list[str], env: Mapping[str, str] = os.environ) -> bytes:
    """Run a listing command in `env` for its standard output.

    Returns:
        Its output.

    Raises:
        findings.RefusedError: it failed, naming the command.
            `tool_run.unstarted`'s when it cannot be started.

    """
    try:
        done = subprocess.run(pinned.resolved(argv), capture_output=True, env=env)
    except OSError as err:
        tool_run.unstarted(err, argv[0])
    if done.returncode != 0:
        # pytest reports a collection error on its standard output.
        workflow_command.say_lines(decoded.shown_text(done.stdout), stream=sys.stderr)
        workflow_command.say_lines(decoded.shown_text(done.stderr), stream=sys.stderr)
        raise findings.RefusedError(
            f"`{' '.join(argv)}` failed (exit {done.returncode}),"
            " so the share cannot be listed"
        )
    return done.stdout


def run_text(argv: list[str], env: Mapping[str, str]) -> str:
    """Run a listing command, as `run_out` does, for the text it prints.

    Returns:
        The text.

    Raises:
        findings.RefusedError: what it printed is not UTF-8, naming the
            command.

    """
    printed = run_out(argv, env)
    try:
        return decoded.load_text(printed)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"`{' '.join(argv)}` did not print text: {err}"
        ) from err


def vitest(run: Run, k: int, n: int, env: Mapping[str, str]) -> Handed:
    """Give a vitest run its share, through the repository's sequencer.

    Returns:
        The run with `--shard=k/n` and the share's file named in its
        environment, and the durations' where the row records.

    Raises:
        findings.RefusedError: vitest's sharded listing is not the share.

    """
    lists = [*run.head, "list", "--filesOnly", "--json"]
    every = vitest_files(run_out([*lists, *run.rest], env))
    mine = shard.dealt(every, k, n)
    gains = handing(mine)
    durations = shard.recording("vitest", ".vitest.json")
    if durations is not None:
        gains[DURATIONS] = str(durations)
    sliced = with_words([(Part.TESTS, word) for word in run.rest], [f"--shard={k}/{n}"])
    kept = vitest_files(run_out([*lists, *sliced], {**env, **gains}))
    differ = sorted(set(kept) ^ set(mine))
    if differ:
        raise findings.RefusedError(
            "vitest did not keep the share it was handed (its config names no"
            f" sequencer that reads {SHARE}); the files that differ:"
            f" {', '.join(differ)}"
        )
    shard.report("vitest", " ".join(run.rest), every, mine)
    return Handed([*run.head, "run", *sliced], gains)


def vitest_files(listing: bytes) -> list[str]:
    """Read `vitest list --filesOnly --json`: each file, by its root-relative path.

    Returns:
        Each file once, relative to the run's root (the working
        directory), sorted: a file two projects list is one unit.

    Raises:
        findings.RefusedError: the listing is not vitest's, naming what is
            wrong.

    """
    root = Path.cwd().resolve()
    files: set[str] = set()
    try:
        entries = decoded.as_array(decoded.load_json(listing), "the listing")
        for index, entry in enumerate(entries):
            where = f"listing[{index}]"
            file = decoded.as_object(entry, where).get("file")
            path = decoded.as_path(file, f"{where}.file").resolve()
            files.add(path.relative_to(root, walk_up=True).as_posix())
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"`vitest list --filesOnly --json` is not vitest's listing: {err}"
        ) from err
    return sorted(files)


def nextest(run: Run, k: int, n: int, env: Mapping[str, str]) -> Handed:
    """Give a `cargo nextest run` its share, as the profile it runs under.

    Its listing builds every test, so in `env`, the one the command will
    run in, that build is the run's own (#3390). Where `env` names a
    packed build, both read that one and build nothing (#3384).

    Returns:
        The command with the profile that selects this shard's tests;
        `true` for a shard dealt no test.

    Raises:
        findings.RefusedError: the command switches the profile's filter
            off, and there are other shards.

    """
    if n > 1 and IGNORING in run.rest:
        raise findings.RefusedError(
            f"shard {k}/{n}: `{' '.join([*run.head, 'run', *run.rest])}` passes"
            f" {IGNORING}, and a shard's tests are that filter, so every shard"
            " would run all of them"
        )
    words = nextest_parted(run.rest)
    build: list[str] = []
    if archive := env.get(shard.ARCHIVE):
        build = unpacked(archive, env)
        words = [(part, word) for part, word in words if part is not Part.BUILD]
    chosen = [(part, word) for part, word in words if part is not Part.RUN]
    listing = with_words(chosen, ["--message-format", "json"])
    every = matching(run_out([*run.head, "list", *build, *listing], env))
    mine = shard.dealt(every, k, n)
    shard.report("nextest", " ".join(run.rest), every, mine)
    if not mine:
        return Handed(["true"])
    return Handed([*run.head, "run", *build, *with_words(words, profile(mine))])


class Part(enum.Enum):
    """What a word of a nextest command decides, and so which commands take it."""

    # cargo's own: what is built.
    BUILD = enum.auto()
    # Which tests there are: `cargo nextest list` and `run` both take it.
    TESTS = enum.auto()
    # How they are run and reported: `run` alone takes it.
    RUN = enum.auto()


# The word that ends a command's options, as `with_words` reads it.
ENDING = (Part.TESTS, "--")


def with_words(given: Sequence[tuple[Part, str]], added: Sequence[str]) -> list[str]:
    """Add the belt's words to a command's, where the command's options end.

    That is before its `--`, or at its end where it has none (#4037). A
    `--` of another part than TESTS is an option's value, and ends nothing.
    No option of pytest's or vitest's takes `--` as its value, so every word
    of theirs is given as TESTS.

    Returns:
        The words, the command's own in their order.

    """
    end = given.index(ENDING) if ENDING in given else len(given)
    words = [word for _, word in given]
    return [*words[:end], *added, *words[end:]]


def nextest_parted(words: Sequence[str]) -> list[tuple[Part, str]]:
    """Say of each word of a nextest command what it decides.

    An option's value goes with its option. What follows `--` names tests,
    whatever it is spelled like.

    Returns:
        Every word with its part, in the command's order, a word of several
        short options as a word for each.

    """
    parted: list[tuple[Part, str]] = []
    rest = iter(words)
    for word in rest:
        *switches, last = short_options(word)
        parted += [(option_part(switch), switch) for switch in switches]
        taken = [last]
        if last == "--":
            taken += rest
        elif last in CARGO_VALUED or last in RUN_VALUED:
            taken += itertools.islice(rest, 1)
        part = option_part(last)
        parted += [(part, each) for each in taken]
    return parted


def short_options(word: str) -> list[str]:
    """Write a word of several short options as a word for each (#4038).

    It is read letter by letter, as nextest's own parser reads it: a switch
    is an option alone, and any other letter has the rest of the word. No
    option's letter is a dash, so a word with one after a switch is left for
    nextest to refuse: written apart, `-r-release` would be `--release`.

    Returns:
        The words, or the one word where it is no such word.

    """
    switches = CARGO_SWITCHES | RUN_SWITCHES | SHARED_SWITCHES
    apart: list[str] = []
    while word[:2] in switches and word[2:3] not in {"", "-"}:
        apart.append(word[:2])
        word = f"-{word[2:]}"
    return [*apart, word]


def option_part(word: str) -> Part:
    """Say what one option decides, a value written into its word or not.

    Returns:
        The part of the option it is, or TESTS where it is none the belt
        knows: a filter, or an option `list` and `run` both take.

    """
    # A short option's value may follow its letter at once, as in `-j2`.
    name = word.partition("=")[0] if word.startswith("--") else word[:2]
    if name in CARGO_VALUED or name in CARGO_SWITCHES:
        return Part.BUILD
    if name in RUN_VALUED or name in RUN_SWITCHES:
        return Part.RUN
    return Part.TESTS


def packable(command: Sequence[str]) -> Run:
    """Read a command that packs a build, or runs from one (#3384).

    Returns:
        The nextest run.

    Raises:
        findings.RefusedError: the command is no nextest run.

    """
    run = runner(command)
    if run is None or run.name != "nextest":
        raise findings.RefusedError(
            f"`{' '.join(command)}` is no `cargo nextest run`, whose build is the"
            " only one the belt can pack, for a test task whose file says"
            f" `{mise_config.PLATFORM_BUILD}` or that has several shards"
        )
    return run


class Build(NamedTuple):
    """What a nextest command asks to have built (#4014)."""

    # cargo's own options, as `nextest_parted` gives them.
    cargo: list[str]
    # Every value set on the command, read by cargo or not: a build script
    # may read any name, so no list says which decide a build.
    values: dict[str, str]

    def shown(self) -> str:
        """Write it for a refusal.

        Returns:
            Each `NAME=value`, then cargo's options.

        """
        return " ".join([*(f"{n}={v}" for n, v in self.values.items()), *self.cargo])


def build_of(run: Run, values: dict[str, str]) -> Build:
    """Read the build a nextest run asks for, `values` the ones set on it.

    Returns:
        The build.

    """
    parted = nextest_parted(run.rest)
    return Build([word for part, word in parted if part is Part.BUILD], values)


def build_file(archive: str) -> Path:
    """Name the file that says what a packed build is a build of (#4014).

    Returns:
        The file beside the archive: a Build, as a JSON object.

    """
    return Path(f"{archive}.json")


def pack(command: Sequence[str], values: dict[str, str], archive: str) -> list[str]:
    """Make a nextest run the build its platform's test tasks run from (#3384).

    What is built is written beside the archive, for `hold_build`.

    Returns:
        The command that builds what the run would and packs it in
        `archive`.

    """
    run = packable(command)
    build = build_of(run, values)
    build_file(archive).write_text(json.dumps(build._asdict()))
    return [*run.head, "archive", *build.cargo, "--archive-file", archive]


def hold_build(command: Sequence[str], values: dict[str, str], archive: str) -> None:
    """Hold what a command asks to have built to what its packed build is.

    Raises:
        findings.RefusedError: they differ, naming both (#4014).

    """
    asked = build_of(packable(command), values)
    path = build_file(archive)
    where = str(path)
    written = decoded.as_object(decoded.json_file(path), where)
    cargo = decoded.as_array(written.get("cargo"), f"{where}: cargo")
    named = decoded.as_object(written.get("values"), f"{where}: values")
    built = Build(
        [decoded.as_str(word, f"{where}: cargo") for word in cargo],
        {n: decoded.as_str(v, f"{where}: {n}") for n, v in named.items()},
    )
    if asked != built:
        raise findings.RefusedError(
            f"the command asks for the build `{asked.shown()}`, and the one it is"
            f" handed was made with `{built.shown()}`",
            [
                (
                    "the test tasks that run from a platform's build set the same"
                    " values on their commands and name the same cargo options, in"
                    " the same order, and choose their tests by nextest's own -E; a"
                    " task that needs another build drops"
                    f" `{mise_config.PLATFORM_BUILD}`"
                )
            ],
        )


def unpacked(archive: str, env: Mapping[str, str]) -> list[str]:
    """Name a packed build, unpacked where it was built.

    nextest unpacks a build as a directory `target`, so into the parent of
    the target directory cargo names in `env`: a test starts a program of
    its package by the path its build wrote into it.

    Returns:
        The arguments `cargo nextest list` and `run` take for it.

    """
    target = decoded.as_path(
        cargo_workspace.workspace(env=env).get("target_directory"),
        "cargo metadata's target_directory",
    )
    where = ["--extract-to", str(target.parent), "--extract-overwrite"]
    return ["--archive-file", archive, *where]


def profile(share: list[str]) -> list[str]:
    """Write the tool config whose profile is this shard's share.

    It records each test's time where the row records. With no reports
    directory it is written in a scratch one.

    Returns:
        The arguments that name it.

    """
    lines = [f"[profile.{PROFILE}]", f"default-filter = {quoted(filterset(share))}"]
    config = shard.recording("nextest", ".nextest.toml")
    if config is None:
        config = Path(
            tempfile.mkdtemp(),
            "nextest.toml",  # pragma: no mutate -- a scratch file's name; nextest reads the path from its argument
        )
    else:
        report = quoted(str(config.with_suffix(".xml")))
        lines += [f"[profile.{PROFILE}.junit]", f"path = {report}"]
    config.write_text("".join(f"{line}\n" for line in lines))
    return ["--tool-config-file", f"{PROFILE}:{config}", "--profile", PROFILE]


def quoted(text: str) -> str:
    """Write a text as a TOML basic string.

    JSON's own form is one, but for a character past the BMP, which JSON
    escapes as two halves that TOML refuses: so it is written as it is.

    Returns:
        The string, its quotes included.

    """
    return json.dumps(
        text,
        ensure_ascii=False,  # pragma: no mutate -- json reads it for its truth, and None is false; the row past the BMP holds it
    )


def filterset(share: list[str]) -> str:
    """Spell the filterset that selects exactly these tests, one at least.

    Its depth is the logarithm of their number, not the number: nextest
    reads it by recursion (#4040).

    Returns:
        One test's exact pair of binary and test; for more, either half of
        them, each written the same way.

    """
    if len(share) == 1:
        binary, _, test = share[0].partition(" ")
        return f"(binary_id(={escaped(binary)}) & test(={escaped(test)}))"
    half = len(share) // 2
    return f"({filterset(share[:half])} | {filterset(share[half:])})"


def escaped(name: str) -> str:
    """Escape a name for a filterset's exact matcher.

    A backslash starts an escape there, a comma or a closing parenthesis
    ends the name, and a space at either end is dropped.

    Returns:
        The name, each character that is no letter, digit or one of
        PLAIN written by its code point.

    """
    return "".join(
        char if char.isalnum() or char in PLAIN else f"\\u{{{ord(char):x}}}"
        for char in name
    )


def matched(binary: str, suite: object) -> list[str]:
    """Read the tests one binary of a nextest listing selects.

    Returns:
        `<binary-id> <test>` for every test whose filter matches, by name.
        A shape that is not nextest's is the decoder's refusal.

    """
    held = decoded.as_object(suite, binary)
    cases = decoded.as_object(held.get("testcases"), "testcases")
    out: list[str] = []
    for name, case in sorted(cases.items()):
        match = decoded.as_object(
            decoded.as_object(case, name).get("filter-match"), "filter-match"
        )
        if match.get("status") == "matches":
            out.append(f"{binary} {name}")
    return out


def matching(listing: bytes) -> list[str]:
    """Read the tests a `cargo nextest list --message-format json` selects.

    Returns:
        Each binary's `matched`, by binary id: the order nextest deals in.

    Raises:
        findings.RefusedError: the listing is not nextest's, naming what is
            wrong.

    """
    try:
        doc = decoded.as_object(decoded.load_json(listing), "the listing")
        suites = decoded.as_object(doc.get("rust-suites"), "rust-suites")
        shares = [*itertools.starmap(matched, sorted(suites.items()))]
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            "`cargo nextest list --message-format json` is not nextest's listing:"
            f" {err}"
        ) from err
    return [*itertools.chain(*shares)]


def go_test(run: Run, k: int, n: int, env: Mapping[str, str]) -> Handed:
    """Give a `go test` its share of its packages.

    Returns:
        The command with its patterns replaced by this shard's packages,
        and where the go reader writes their times where the row
        records; `true` for a shard that holds none.

    """
    end = next((i for i, w in enumerate(run.rest) if w in GO_ARGS), len(run.rest))
    flags, patterns = go_parted(run.rest[:end])
    build = [w for flag in flags if go_name(flag[0]) in GO_BUILD for w in flag]
    listing = [*run.head, "list", *build, *(patterns or ["."])]
    every = sorted(run_text(listing, env).split())
    mine = shard.dealt(every, k, n)
    shard.report("go test", " ".join(patterns or ["."]), every, mine)
    if not mine:
        return Handed(["true"])
    return Handed(
        [*run.head, "test", *itertools.chain(*flags), *mine, *run.rest[end:]],
        reader=shard.recording("go test", ".go.json"),
    )


def go_name(flag: str) -> str:
    """Name a flag as go's help does.

    Returns:
        The flag by one dash, though go takes two, without its `=value`.

    """
    name = flag.partition("=")[0]
    return name[1:] if name.startswith("--") else name


def go_parted(words: Sequence[str]) -> tuple[list[list[str]], list[str]]:
    """Split `go test`'s words into its flags and its package patterns.

    A flag GO_VALUED names takes the next word as its value, unless it
    is written `-flag=value`, one word.

    Returns:
        Each flag with its value, if it takes one, and the patterns,
        each in order.

    """
    flags: list[list[str]] = []
    patterns: list[str] = []
    rest = iter(words)
    for word in rest:
        if not word.startswith("-"):
            patterns.append(word)
        elif "=" not in word and go_name(word) in GO_VALUED:
            flags.append([word, *itertools.islice(rest, 1)])
        else:
            flags.append([word])
    return flags, patterns


def listed(line: str) -> str:
    """Read the test file one line of pytest's `--collect-only` listing names.

    The listing is `<file>::<test>` per test (pytest 9.2.0).

    Returns:
        The file, or "" for a line that names none.

    """
    if line.startswith(" "):
        return ""
    file, sep, _ = line.partition("::")
    return file if sep else ""


def pytest(run: Run, k: int, n: int, env: Mapping[str, str]) -> Handed:
    """Give a pytest run its share of its test files.

    Returns:
        The command as given, with an xunit1 JUnit report where the row
        records and every file outside this shard's share deselected;
        `true` for a shard that holds none.

    """
    given = [(Part.TESTS, word) for word in run.rest]
    collecting = ["--collect-only", "--verbosity=-1", "-o", "verbosity_test_cases=-1"]
    listing = pytest_run.command([*run.head, *with_words(given, collecting)])
    lines = decoded.lines(run_text(listing, env))
    every = sorted({listed(line) for line in lines} - {""})
    mine = shard.dealt(every, k, n)
    shard.report("pytest", " ".join(run.rest), every, mine)
    if not mine:
        return Handed(["true"])
    report = shard.recording("pytest", ".pytest.xml")
    recorded = (
        []
        if report is None
        else ["--junitxml", str(report), "-o", "junit_family=xunit1"]
    )
    others = [f"--deselect={file}::" for file in every if file not in mine]
    return Handed([*run.head, *with_words(given, [*recorded, *others])])


# What hands each runner its share, by the name `runner` gives it.
ADAPTERS = {"pytest": pytest, "vitest": vitest, "nextest": nextest, "go test": go_test}


def share(
    command: Sequence[str], k: int, n: int, env: Mapping[str, str] = os.environ
) -> Handed:
    """Hand the command's runner this shard.

    `env` is the environment the command will run in, and its listing runs
    in it.

    Returns:
        The command with its share, in the spelling it was given.

    Raises:
        findings.RefusedError: the command runs none of the four runners.

    """
    run = runner(command)
    if run is None:
        raise findings.RefusedError(
            f"shard {k}/{n}: `{' '.join(command)}` runs no runner the belt can"
            " take a share of (pytest, vitest, nextest or go test), so every"
            " shard would run all of it"
        )
    return ADAPTERS[run.name](run, k, n, env)
