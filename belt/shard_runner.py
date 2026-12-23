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
              its own arguments collect (`--collect-only -q`, with the
              arguments every belt pytest run carries, belt/pytest_run.py,
              so rooted at the working directory and a file is named as
              the command names it), sorted; the share is passed as the
              run's paths in place of the ones it named, with an xunit1
              JUnit report (`--junitxml … -o junit_family=xunit1`). A
              shard holding none runs `true`: pytest's exit for nothing
              collected is 5.
    go test   no shard of its own: the command's packages (`go list`
              over its patterns, `.` where it names none; import paths,
              sorted); the patterns are replaced by this shard's
              packages, and `measured` starts the reader that times each
              package from go's own summary lines (`belt shard-times
              go`). A shard holding none runs `true` (a bare `go test`
              would test `.`).

THE VITEST PROTOCOL, here and nowhere else:

    ORG_SHARD_SHARE      a file holding this shard's share, one file to
                         a line, each relative to the run's root, no
                         trailing newline; on every sharded run.
    ORG_SHARD_DURATIONS  where the reporter writes `{file:
                         milliseconds}`, as JSON; only where the row
                         records.

A command with none of the four goes unchanged: `measured` also runs
a task's setup lines, and the belt's property runners take their share
from the same deal themselves (`shard.dealt`). The plan refuses a
count above 1 on a task whose command names no adapter before any
runner starts, and the gate's union check reds a sharded task none of
whose shards reported a share, so a whole suite run on every shard is
red either way.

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
    from collections.abc import Callable, Sequence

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

# pytest's options that take a value as the next argument (`pytest
# --help`, 9.2.0, with the belt's pytest-xdist and Hypothesis): the word
# after one is not a path.
PYTEST_VALUED = frozenset({
    "-c",
    "-k",
    "-m",
    "-n",
    "-o",
    "-p",
    "-r",
    "-W",
    "--assert",
    "--basetemp",
    "--capture",
    "--code-highlight",
    "--color",
    "--confcutdir",
    "--config-file",
    "--deselect",
    "--dist",
    "--doctest-glob",
    "--doctest-report",
    "--durations",
    "--durations-min",
    "--hypothesis-profile",
    "--hypothesis-seed",
    "--hypothesis-verbosity",
    "--ignore",
    "--ignore-glob",
    "--import-mode",
    "--junit-prefix",
    "--junit-xml",
    "--junitprefix",
    "--junitxml",
    "--last-failed-no-failures",
    "--lfnf",
    "--log-auto-indent",
    "--log-cli-date-format",
    "--log-cli-format",
    "--log-cli-level",
    "--log-date-format",
    "--log-disable",
    "--log-file",
    "--log-file-date-format",
    "--log-file-format",
    "--log-file-level",
    "--log-file-mode",
    "--log-format",
    "--log-level",
    "--max-warnings",
    "--max-worker-restart",
    "--maxfail",
    "--maxprocesses",
    "--maxschedchunk",
    "--numprocesses",
    "--override-ini",
    "--pastebin",
    "--pdbcls",
    "--px",
    "--pythonwarnings",
    "--ramp",
    "--report-chars",
    "--rootdir",
    "--rsyncdir",
    "--rsyncignore",
    "--show-capture",
    "--tb",
    "--testrunuid",
    "--tx",
    "--verbosity",
})
# A file's line in pytest's `-qq` collection listing: `<file>: <count>`.
COUNTED = re.compile(r"(.+\.py): [0-9]+")
# `<python> -m pytest`: the interpreter, the flag and the module.
PYTHON_M_PYTEST = 3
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


def handing(runner: str, files: Sequence[str]) -> dict[str, str]:
    """Write a vitest run's share in the protocol's form, for its sequencer.

    One file to a line, no trailing newline, beside the shard's report
    where the row records, else in a scratch directory.

    Returns:
        What the run's environment gains: SHARE, naming the file.

    """
    share = (
        shard.recording(runner, ".share")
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
    env = handing("vitest", mine)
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
    flags, patterns = parted(rest[:end], go_valued)
    tags = [
        w for flag in flags if flag[0].startswith(("-tags", "--tags")) for w in flag
    ]
    every = sorted(
        run_out([*words[: at + 1], "list", *tags, *(patterns or ["."])])
        .decode()
        .split()
    )
    mine = shard.dealt(every, k, n)
    shard.report("go test", " ".join(patterns or ["."]), every, mine)
    if not mine:
        return Handed(["true"])
    return Handed(
        [*words[: at + 2], *itertools.chain(*flags), *mine, *rest[end:]],
        reader=shard.recording("go test", ".go.json"),
    )


def go_valued(flag: str) -> bool:
    """Say whether a go test flag takes the next word as its value.

    Returns:
        True for a flag GO_VALUED names, by one dash or two.

    """
    return flag in GO_VALUED or flag[1:] in GO_VALUED


def parted(
    words: Sequence[str], valued: Callable[[str], bool]
) -> tuple[list[list[str]], list[str]]:
    """Split a command's words into its options and the rest.

    An option `valued` names takes the next word as its value; one
    written `-o=value` is one word, which `valued` does not name.

    Returns:
        Each option with its value, if it takes one, and the other
        words, each in order.

    """
    options: list[list[str]] = []
    operands: list[str] = []
    rest = iter(words)
    for word in rest:
        if not word.startswith("-"):
            operands.append(word)
        elif valued(word):
            options.append([word, *itertools.islice(rest, 1)])
        else:
            options.append([word])
    return options, operands


def listed(line: str) -> str:
    """Read the test file one line of pytest's `--collect-only` listing names.

    The listing is `<file>::<test>` per test, or `<file>: <count>` per
    file once the run's own `-q` makes it `-qq` (pytest 9.2.0).

    Returns:
        The file, or "" for a line that names none.

    """
    if line.startswith(" "):
        return ""
    file, sep, _ = line.partition("::")
    if sep:
        return file
    counted = COUNTED.fullmatch(line)
    return counted.group(1) if counted else ""


def pytest(command: Sequence[str], k: int, n: int) -> Handed | None:
    """Give a pytest run its share of its test files.

    Returns:
        The command with its paths replaced by this shard's files, and
        an xunit1 JUnit report where the row records; `true` for a shard
        that holds none; None when it is not one.

    """
    words = list(command)
    if words and Path(words[0]).name == "pytest":
        head, rest = words[:1], words[1:]
    elif (
        len(words) >= PYTHON_M_PYTEST
        and PYTHONS.fullmatch(Path(words[0]).name)
        and words[1:3] == ["-m", "pytest"]
    ):
        head, rest = words[:3], words[3:]
    else:
        return None
    parts, paths = parted(rest, PYTEST_VALUED.__contains__)
    options = list(itertools.chain(*parts))
    belt = pytest_run.arguments()
    listing = [*head, *options, *paths, "--collect-only", "-q", *belt]
    files = {listed(line) for line in run_out(listing).decode().splitlines()} - {""}
    every = sorted(files)
    mine = shard.dealt(every, k, n)
    shard.report("pytest", " ".join(paths), every, mine)
    if not mine:
        return Handed(["true"])
    report = shard.recording("pytest", ".pytest.xml")
    recorded = (
        []
        if report is None
        else ["--junitxml", str(report), "-o", "junit_family=xunit1"]
    )
    return Handed([*head, *options, *recorded, *mine])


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
