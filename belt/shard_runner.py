"""Hand a test command's share to its runner, in the runner's terms (#2160).

    belt shard-runner -- <command> [<argument>…]

`measured` calls `share` whenever ORG_SHARD names a shard other than
1/1 (belt/shard.py); the command prints the command it hands on,
NUL-separated. It reads the command the repository's `test` task gives
`measured`, lists the runner's population, deals it (`shard.deal`,
longest first by the times the default branch kept, #2664), hands the
runner this shard's share, and writes the shard's report (what it
chose from, what it kept) for the gate's union check. Where the row
records (ORG_SHARD_REPORTS), it also asks the runner for each unit's
time, in the report the runner is designed to write
(belt/shard_times.py reads each). Four runners, each in its own terms:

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
              by binary id, then test name; the run is handed one exact
              filterset per test of its share, `-E 'binary_id(=<b>) &
              test(=<t>)'`, and a profile, from a tool config the
              adapter writes, whose JUnit report records each test's
              time. A shard dealt none runs `true`: nextest's default
              --no-tests=auto is exit 4.
    pytest    no shard of its own (#2177): a run is `pytest …` or
              `<python> -m pytest …`. The population is the test files
              its own arguments collect (`--collect-only
              --verbosity=-1 -o verbosity_test_cases=-1`, with the
              arguments every belt pytest run carries,
              belt/pytest_run.py, so rooted at the working directory and
              a file is named as the command names it), sorted. Two
              settings shape the listing: the number `--verbosity` sets
              and `-v` and `-q` count on, and `verbosity_test_cases`,
              which outranks it for the test lines. The listing's own
              come last, so it prints `<file>::<test>` whatever the
              command sets either to (#3074). The command is never
              re-read (#3066): the run is the command as given, with an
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

A command with none of the four goes unchanged: `measured` also runs
a task's setup lines, and the belt's property runners take their share
themselves: the Python one from the same deal (`shard.dealt`), the
TypeScript one as a share of the runs. The plan refuses a count above 1
on a task whose command names no adapter before any runner starts, and
the gate's union check reds a sharded task none of whose shards
reported a share, so a whole suite run on every shard is red either
way.

stdlib only.
"""

import argparse
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings, pytest_run, shard
from belt.coverage_js_runner import LAUNCHERS, SUBCOMMANDS

if TYPE_CHECKING:
    from collections.abc import Sequence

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

# The interpreters a `<python> -m pytest` run may start with.
PYTHONS = re.compile(r"python(3(\.[0-9]+)?)?")
# The vitest protocol's variables (the module's docstring).
SHARE = "ORG_SHARD_SHARE"
DURATIONS = "ORG_SHARD_DURATIONS"


# The profile the nextest adapter's tool config names.
PROFILE = "org"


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


def run_out(argv: list[str], env: dict[str, str] | None = None) -> bytes:
    """Run a listing command for its standard output.

    `env` is what the listing's environment gains.

    Returns:
        Its output.

    Raises:
        findings.RefusedError: it failed, naming the command.

    """
    done = subprocess.run(argv, capture_output=True, env=os.environ | (env or {}))
    if done.returncode != 0:
        # pytest reports a collection error on its standard output.
        sys.stderr.write((done.stdout + done.stderr).decode(errors="replace"))
        raise findings.RefusedError(
            f"`{' '.join(argv)}` failed (exit {done.returncode}),"
            " so the share cannot be listed"
        )
    return done.stdout


def vitest(command: Sequence[str], k: int, n: int) -> Handed | None:
    """Give a vitest run its share, through the repository's sequencer.

    Returns:
        The run with `--shard=k/n` and the share's file named in its
        environment, and the durations' where the row records; None when
        it is not a vitest run.

    Raises:
        findings.RefusedError: vitest's sharded listing is not the share.

    """
    at = next((i for i, w in enumerate(command) if Path(w).name == "vitest"), None)
    if at is None or tuple(command[:at]) not in LAUNCHERS:
        return None
    rest = list(command[at + 1 :])
    if rest and rest[0] in SUBCOMMANDS:
        return None
    if rest and rest[0] == "run":
        rest = rest[1:]
    head = list(command[: at + 1])
    listing = [*head, "list", "--filesOnly", "--json", *rest]
    every = vitest_files(run_out(listing))
    mine = shard.dealt(every, k, n)
    env = handing(mine)
    durations = shard.recording("vitest", ".vitest.json")
    if durations is not None:
        env[DURATIONS] = str(durations)
    sliced = [*listing, f"--shard={k}/{n}"]
    kept = vitest_files(run_out(sliced, env))
    differ = sorted(set(kept) ^ set(mine))
    if differ:
        raise findings.RefusedError(
            "vitest did not keep the share it was handed (its config names no"
            f" sequencer that reads {SHARE}); the files that differ:"
            f" {', '.join(differ)}"
        )
    shard.report("vitest", " ".join(rest), every, mine)
    return Handed([*head, "run", *rest, f"--shard={k}/{n}"], env)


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
            path = Path(decoded.as_str(file, f"{where}.file")).resolve()
            files.add(path.relative_to(root, walk_up=True).as_posix())
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"`vitest list --filesOnly --json` is not vitest's listing: {err}"
        ) from err
    return sorted(files)


def nextest(command: Sequence[str], k: int, n: int) -> Handed | None:
    """Give a `cargo nextest run` its share, one exact filterset per test.

    Returns:
        The command with this shard's filtersets, and the profile whose
        JUnit report records each test's time where the row records;
        `true` for a shard dealt no test; None when it is not one.

    """
    words = list(command)
    at = next(
        (
            i
            for i, word in enumerate(words)
            if Path(word).name == "cargo" and words[i + 1 : i + 3] == ["nextest", "run"]
        ),
        None,
    )
    if at is None:
        return None
    head, rest = words[: at + 2], words[at + 3 :]
    listing = [*head, "list", *rest, "--message-format", "json"]
    every = matching(run_out(listing))
    mine = shard.dealt(every, k, n)
    shard.report("nextest", " ".join(rest), every, mine)
    if not mine:
        return Handed(["true"])
    chosen = [
        ["-E", f"binary_id(={binary}) & test(={test})"]
        for binary, _, test in (unit.partition(" ") for unit in mine)
    ]
    return Handed([*head, "run", *rest, *junit(), *itertools.chain(*chosen)])


def junit() -> list[str]:
    """Write the tool config whose profile records each test's time.

    Returns:
        The arguments that name it, or none where the row does not record.

    """
    config = shard.recording("nextest", ".nextest.toml")
    if config is None:
        return []
    report = config.with_suffix(".xml")
    config.write_text(f"[profile.{PROFILE}.junit]\npath = {json.dumps(str(report))}\n")
    return ["--tool-config-file", f"{PROFILE}:{config}", "--profile", PROFILE]


def matching(listing: bytes) -> list[str]:
    """Read the tests a `cargo nextest list --message-format json` selects.

    Returns:
        `<binary-id> <test>` for every test whose filter matches, by
        binary id, then test name: the order nextest deals in.

    """
    doc = decoded.as_object(decoded.load_json(listing), "nextest list")
    suites = decoded.as_object(doc.get("rust-suites"), "rust-suites")
    out = []
    for binary, suite in sorted(suites.items()):
        cases = decoded.as_object(
            decoded.as_object(suite, binary).get("testcases"), "testcases"
        )
        for name, case in sorted(cases.items()):
            match = decoded.as_object(
                decoded.as_object(case, name).get("filter-match"), "filter-match"
            )
            if match.get("status") == "matches":
                out.append(f"{binary} {name}")
    return out


def go_test(command: Sequence[str], k: int, n: int) -> Handed | None:
    """Give a `go test` its share of its packages.

    Returns:
        The command with its patterns replaced by this shard's packages,
        and where the go reader writes their times where the row
        records; `true` for a shard that holds none; None when it is not
        one.

    """
    words = list(command)
    at = next(
        (
            i
            for i, word in enumerate(words)
            if Path(word).name == "go" and words[i + 1 : i + 2] == ["test"]
        ),
        None,
    )
    if at is None:
        return None
    rest = words[at + 2 :]
    end = next((i for i, w in enumerate(rest) if w in GO_ARGS), len(rest))
    flags, patterns = go_parted(rest[:end])
    build = [w for flag in flags if go_name(flag[0]) in GO_BUILD for w in flag]
    listing = [*words[: at + 1], "list", *build, *(patterns or ["."])]
    every = sorted(run_out(listing).decode().split())
    mine = shard.dealt(every, k, n)
    shard.report("go test", " ".join(patterns or ["."]), every, mine)
    if not mine:
        return Handed(["true"])
    return Handed(
        [*words[: at + 2], *itertools.chain(*flags), *mine, *rest[end:]],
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


def pytest_given(command: Sequence[str]) -> list[str] | None:
    """Read the arguments a command gives pytest, in either way of starting it.

    Returns:
        Every word after `pytest` or `<python> -m pytest`; None when the
        command is neither.

    """
    match command:
        case [program, *given] if Path(program).name == "pytest":
            return given
        case [program, "-m", "pytest", *given] if PYTHONS.fullmatch(Path(program).name):
            return given
        case _:
            return None


def pytest(command: Sequence[str], k: int, n: int) -> Handed | None:
    """Give a pytest run its share of its test files.

    Returns:
        The command as given, with an xunit1 JUnit report where the row
        records and every file outside this shard's share deselected;
        `true` for a shard that holds none; None when it is not one.

    """
    given = pytest_given(command)
    if given is None:
        return None
    listing = [
        *command,
        "--collect-only",
        "--verbosity=-1",
        *("-o", "verbosity_test_cases=-1"),
        *pytest_run.arguments(),
    ]
    files = {listed(line) for line in run_out(listing).decode().splitlines()} - {""}
    every = sorted(files)
    mine = shard.dealt(every, k, n)
    shard.report("pytest", " ".join(given), every, mine)
    if not mine:
        return Handed(["true"])
    report = shard.recording("pytest", ".pytest.xml")
    recorded = (
        []
        if report is None
        else ["--junitxml", str(report), "-o", "junit_family=xunit1"]
    )
    others = [f"--deselect={file}::" for file in every if file not in mine]
    return Handed([*command, *recorded, *others])


def share(command: Sequence[str], k: int, n: int) -> Handed:
    """Hand the command's runner this shard.

    Returns:
        The command with its share, or as given when no adapter names it.

    """
    for adapt in (vitest, nextest, pytest, go_test):
        got = adapt(command, k, n)
        if got is not None:
            return got
    return Handed(list(command))


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    command: list[str]


def main(argv: list[str]) -> int:
    """Print the command with this shard's share, NUL-separated.

    A malformed shard, or a runner's share that could not be listed
    or was not kept, is refused where it is found, status 1.

    Returns:
        0, or 2 for a bad command line.

    """
    parser = argparse.ArgumentParser(
        prog="belt shard-runner",
        description="Print the command with this shard's share, NUL-separated",
    )
    parser.add_argument(
        "command",
        nargs="+",
        metavar="COMMAND",
        help="after --: the command and its arguments",
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    command = args.command
    named = shard.read()
    out = command if named is None else share(command, *named).command
    sys.stdout.write("".join(f"{w}\0" for w in out))
    return 0
