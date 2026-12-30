"""Hold a repository's cases to the speed of its last release (#3296).

    belt speed

`audit:speed`'s whole body, nightly in the deep tests and never the gate. A
repository adopts it with a tracked root `speed.toml` (FILE), which says what
to build and what to time, and nothing else:

    build = ["cargo", "build", "--release", "--locked", "-p", "x"]

    [serve]
    run = ["target/release/x", "serve", "--bind", "{address}"]

    [[case]]
    name = "validate"
    run = ["target/release/x", "validate"]
    stdin = "tests/fixtures/expressions.txt"

    [[case]]
    name = "a tile"
    get = "/tile/0"

A case is a command (`run`, with an optional `stdin`) or a request (`get`) to
the server `[serve]` starts. The first word of a `run` is a path in the tree
being timed. Every other word, and `stdin`, is read from the repository's
top, where everything is started, so both trees' programs read today's
inputs. The file is decoded strictly: a key it does not hold is refused by
its name.

TWO TREES ON ONE MACHINE. A time says nothing about a machine nobody knows;
the ratio of two taken in one run does. The last release is the nearest tag
`v*` that HEAD descends from, exported to scratch and never checked out. Each
tree is built with its own pins: mise, run from inside the exported release,
reads that release's own `mise.toml` and lock, so no language is named here.
The release is built without the variables this tree's own config sets
(`own_variables`), which a task of the tree is started with: one its `[env]`
has gained since the release reaches this tree's build alone, and a slowdown
it causes shows. What the belt's config or the runner sets, both are given.
A repository with no such tag has nothing to compare with, and is a skip.

A TIME IS THE FASTEST of RUNS runs, after a first that is left out. Only the
fastest repeats from run to run on a busy machine. A command's is from its
start to its exit; a request's from sending it, on a connection already open,
to the last byte of a `200` answer. Both servers run side by side while the
cases are timed, each leading a session that ends with the comparison
(belt/session.py).

A COMMAND IS COUNTED TOO (#3313), since a time cannot show a short command
doing a third more work. Each tree's program is run twice more under Valgrind's
cachegrind, on the case's input, and its count is the instructions it executed
("I refs"): the same number on every run and every machine of one architecture,
where a time is a machine's. A program whose two counts differ, as one that
starts threads can, is said with both and judged by its time alone. So is one
that ends well by itself and otherwise under Valgrind, as a Go program can: its
line says how that run ended, in which tree, and it is never red for it. How a
run ended is read before any count is, since a crash gives one, and crashes
give equal ones. A run that ends well and says no count is a refusal: the
measure itself broke. A request is never counted: its server has no start and
end to count between. Valgrind is the belt's, on Linux. On a machine without it
the run says once that nothing is counted, and times.

THE VERDICT. A case that takes more than LIMIT times as long as in the release
is a finding, and so is one that executes more than COUNT_LIMIT times as many
instructions. LIMIT is four times the widest spread measured between two builds
of the same speed (6%, #3296). COUNT_LIMIT is the owner's figure for how much
work may be added unseen, and no multiple of a spread: a count has none. No
repository sets its own. A case the release's program refuses (an exit status
but 0, an answer but `200`, a program the release did not have) is new since
the release, and is said and neither compared nor counted. The release's server
refuses every request where it exits before it accepts a connection; one that
neither exits nor accepts is a refusal, and so is whatever the tree's own
program or server refuses. Every case's line is printed as it is judged, and
added to the run's summary.

A RUN THAT COMPARED NO CASE IS RED, saying it judged nothing: a release that
cannot run on this machine at all would otherwise pass as a list of new cases
(MAINTENANCE.md, the audit-claims contract).
"""

import argparse
import http.client
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
from contextlib import ExitStack, closing, suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, NoReturn

from belt import (
    archives,
    decoded,
    findings,
    job_summary,
    pinned,
    session,
    tool_run,
    tracked,
    workflow_command,
)
from belt.skipped import Skip, skipped

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

FILE = "speed.toml"
# How many runs a time is the fastest of, and how many times the release's a
# case may take.
RUNS = 15
LIMIT = 1.25
# How many times the release's instructions a command may execute.
COUNT_LIMIT = 1.05
# How cachegrind says a program's count when it ends.
COUNT = re.compile(r"I +refs: +([1-9][0-9]{0,2}(?:,[0-9]{3})*)$", re.MULTILINE)
# Where the servers listen, and the word of `serve.run` that takes it.
HOST = "127.0.0.1"
ADDRESS = "{address}"
# What the tree the command runs in is called beside the release's tag.
HERE = "this tree"
# How long a server is given to accept a connection, in seconds.
PATIENCE = 30


@dataclass(frozen=True)
class Command:
    """A case that runs a program to its end."""

    name: str
    run: list[str]
    stdin: Path


@dataclass(frozen=True)
class Request:
    """A case that asks the server for a path."""

    name: str
    get: str


@dataclass(frozen=True)
class Plan:
    """What `speed.toml` states; `serve` is empty where it starts no server."""

    build: list[str]
    serve: list[str]
    cases: list[Command | Request]


@dataclass(frozen=True)
class Tree:
    """One of the two trees timed, and where its server listens and writes.

    `ended` is the status its server exited with before it accepted a
    connection, None where it did not.
    """

    label: str
    top: Path
    port: int
    log: Path
    ended: int | None = None


class CaseRefusedError(Exception):
    """The program did not do what the case asks: how it ended."""


class StoppedError(Exception):
    """The command was told to stop while the servers were up."""


def known(table: dict[str, object], keys: set[str], where: str) -> None:
    """Refuse each key a table of the file may not hold.

    Raises:
        decoded.UndecodableError: it holds one, named.

    """
    unknown = sorted(set(table) - keys)
    if unknown:
        raise decoded.UndecodableError(f"{where}: unknown key: {', '.join(unknown)}")


def words(value: object, where: str) -> list[str]:
    """Read a command line: a program, then its arguments.

    Returns:
        Its words, at least one.

    Raises:
        decoded.UndecodableError: it is not a list of strings, is empty, or
            holds a NUL, at which the system would end the word.

    """
    if not decoded.is_strings(value) or not value or any("\0" in w for w in value):
        raise decoded.UndecodableError(f"{where} is not a list of words")
    return value


def case_of(entry: object, where: str, *, served: bool) -> Command | Request:
    """Read one case.

    Returns:
        The command or the request it is.

    Raises:
        decoded.UndecodableError: it is neither, or both, or a request with
            no server to ask.

    """
    table = decoded.as_object(entry, where)
    name = decoded.as_str(table.get("name"), f"{where}.name")
    known(table, {"name", "run", "stdin", "get"}, name)
    if ("run" in table) == ("get" in table):
        raise decoded.UndecodableError(f"{name}: a case has one of run and get")
    if "run" in table:
        stdin = decoded.as_path(table.get("stdin", os.devnull), f"{name}: stdin")
        return Command(name, words(table["run"], f"{name}: run"), stdin)
    if "stdin" in table:
        raise decoded.UndecodableError(f"{name}: a get takes no stdin")
    if not served:
        raise decoded.UndecodableError(f"{name}: a get needs a [serve] to ask")
    return Request(name, decoded.as_str(table["get"], f"{name}: get"))


def plan_of(document: dict[str, object]) -> Plan:
    """Read the file's document.

    Returns:
        The plan.

    Raises:
        decoded.UndecodableError: it states no case, or a server that is
            never told where to listen, or a value is not what it must be.

    """
    known(document, {"build", "serve", "case"}, "the document")
    build = words(document.get("build"), "build")
    serve: list[str] = []
    if "serve" in document:
        table = decoded.as_object(document["serve"], "[serve]")
        known(table, {"run"}, "[serve]")
        serve = words(table.get("run"), "[serve] run")
        if not any(ADDRESS in word for word in serve):
            raise decoded.UndecodableError(f"[serve] run holds no {ADDRESS}")
    entries = decoded.as_array(document.get("case"), "[[case]]")
    if not entries:
        raise decoded.UndecodableError("[[case]] is empty")
    cases = [
        case_of(entry, f"[[case]] {number}", served=bool(serve))
        for number, entry in enumerate(entries, 1)
    ]
    return Plan(build, serve, cases)


def adoption() -> tuple[Plan, str] | Skip:
    """Read what to time and the release to time it against: the first step.

    Whether there is a release is asked of the list of tags, which git gives
    empty with status 0: `git describe` answers 128 both to that and to a
    repository it cannot read.

    Returns:
        The plan and the last release's tag, or the skip where the tree
        tracks no `speed.toml` or HEAD descends from no `v*` tag.

    Raises:
        findings.RefusedError: the file does not decode, its subject.

    """
    if not tracked.has(FILE):
        return Skip(f"no {FILE} tracked")
    try:
        plan = plan_of(decoded.toml_file(Path(FILE)))
    except decoded.UndecodableError as err:
        raise findings.RefusedError(str(err), subject=FILE) from err
    merged = ["tag", "--merged", "HEAD", "v*"]
    if not tracked.answer("list the releases", merged):
        return Skip("no v* tag reachable from HEAD, so no release to compare with")
    nearest = ["describe", "--tags", "--abbrev=0", "--match", "v*", "HEAD"]
    named = tracked.answer("name the last release", nearest)
    return plan, decoded.load_text(named).strip()


def ports() -> tuple[int, int]:
    """Find two free loopback ports, both held until both are known.

    Returns:
        The ports, never the same one twice.

    """
    with (
        socket.create_server((HOST, 0)) as one,
        socket.create_server((HOST, 0)) as other,
    ):
        first: tuple[str, int] = one.getsockname()
        second: tuple[str, int] = other.getsockname()
        return first[1], second[1]


def mise(
    label: str, top: Path, arguments: list[str], env: Mapping[str, str] = os.environ
) -> None:
    """Run mise inside a tree, its output the command's own.

    Raises:
        findings.RefusedError: mise, or what it ran, failed.

    """
    status = tool_run.run(["mise", "-C", str(top), *arguments], env)
    if status:
        asked = " ".join(["mise", *arguments])
        raise findings.RefusedError(f"{asked} exited {status}", subject=label)


def export(tag: str, into: Path) -> None:
    """Unpack a release's tree into a new directory."""
    command = ["archive", "--format=tar.gz", f"refs/tags/{tag}"]
    archives.extract(tracked.answer(f"archive {tag}", command), into)


def heading(label: str) -> None:
    """Head what a tree's build writes in the log."""
    workflow_command.say(f"{findings.task_name()}: building {label}")


def source_of(name: str, entry: object) -> str | None:
    """Read which file set a variable, from mise's entry for it.

    Returns:
        The file's path, or None for one no file set, as PATH.

    """
    source = decoded.as_object(entry, name).get("source")
    return None if source is None else decoded.as_str(source, f"{name}'s source")


def own_variables() -> set[str]:
    """Name the variables this tree's own config sets.

    mise names the file that set each. One the repository tracks is the
    tree's; the belt's is not tracked, whether a clone holds it under its top
    or a runner outside it. PATH has no such file.

    Returns:
        Their names.

    Raises:
        findings.RefusedError: mise cannot say.

    """
    top = Path.cwd()
    question = ["env", "--json-extended"]
    asked = " ".join(["mise", *question])
    done = subprocess.run(["mise", "-C", str(top), *question], stdout=subprocess.PIPE)
    if done.returncode:
        raise findings.RefusedError(f"{asked} exited {done.returncode}", subject=HERE)
    files = {str(top / name) for name in tracked.tracked()}
    try:
        variables = decoded.as_object(decoded.load_json(done.stdout), "the answer")
        return {
            name for name, entry in variables.items() if source_of(name, entry) in files
        }
    except decoded.UndecodableError as err:
        raise findings.RefusedError(f"{asked}: {err}", subject=HERE) from err


def build(plan: Plan, tag: str, release: Path) -> None:
    """Build the exported release and this tree, each with its own pins.

    The release's tools are installed first, since its pins can be older
    than any this machine holds. Its directory joins the ones mise trusts.
    A tree that pins no toolchain for a build that starts one is refused
    before it is built (belt/pinned.py, #3568): `mise exec` would start
    whatever the machine has.
    """
    own = own_variables()
    building = ["exec", "--", *plan.build]
    before = os.environ.get("MISE_TRUSTED_CONFIG_PATHS")
    trusted = os.pathsep.join([str(release), *([before] if before else [])])
    env = {name: value for name, value in os.environ.items() if name not in own}
    env["MISE_TRUSTED_CONFIG_PATHS"] = trusted
    program = plan.build[0]
    heading(tag)
    mise(tag, release, ["install"], env)
    pinned.held(program, release, env, tag)
    mise(tag, release, building, env)
    heading(HERE)
    pinned.held(program, Path.cwd(), os.environ, HERE)
    mise(HERE, Path.cwd(), building)


def server(plan: Plan, tree: Tree) -> list[str]:
    """Spell the command that starts a tree's server on its port.

    Returns:
        The tree's own program, then its arguments.

    """
    address = f"{HOST}:{tree.port}"
    program, *arguments = [word.replace(ADDRESS, address) for word in plan.serve]
    return [str(tree.top / program), *arguments]


def heeded(tools: list[session.Tool]) -> None:
    """End the comparison where the command has been told to stop.

    The servers' sessions hold the signal back, and the last one started is
    told of it.

    Raises:
        StoppedError: it has.

    """
    if any(tool.stops for tool in tools):
        raise StoppedError


def unserved(tree: Tree, why: str) -> NoReturn:
    """Refuse a server that cannot be asked, what it wrote the detail.

    Raises:
        findings.RefusedError: always.

    """
    wrote = decoded.lines(decoded.shown_text(tree.log.read_bytes()))
    raise findings.RefusedError(f"the server {why}", wrote, subject=tree.label)


def accepted(tree: Tree, tool: session.Tool, tools: list[session.Tool]) -> int | None:
    """Wait for a tree's server, one of `tools`, to accept a connection.

    Returns:
        None when it has; the status it exited with where it ended first.
        One that does neither within PATIENCE is `unserved`'s refusal.

    """
    until = time.perf_counter() + PATIENCE
    while True:
        heeded(tools)
        with suppress(OSError):
            socket.create_connection((HOST, tree.port)).close()
            return None
        status = tool.process.poll()
        if status is not None:
            return status
        if time.perf_counter() >= until:
            unserved(tree, f"accepted no connection in {PATIENCE} seconds")
        time.sleep(session.TICK)


def ran(words: list[str], given: BinaryIO) -> float:
    """Run a program to its end on an open input, its output discarded.

    Returns:
        The seconds from its start to its exit.

    Raises:
        CaseRefusedError: it could not be started, exited with any status
            but 0, or was ended by a signal.

    """
    began = time.perf_counter()
    try:
        done = subprocess.run(
            words, stdin=given, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    except OSError as err:
        raise CaseRefusedError(f"not started: {err.strerror}") from err
    took = time.perf_counter() - began
    if done.returncode < 0:
        raise CaseRefusedError(f"ended by signal {-done.returncode}")
    if done.returncode:
        raise CaseRefusedError(f"exited {done.returncode}")
    return took


def command(case: Command, tree: Tree, under: Sequence[str] = ()) -> float:
    """Run a case's program once, under another where one is given.

    Returns:
        The seconds it took.

    Raises:
        findings.RefusedError: its input cannot be read.

    """
    program, *arguments = case.run
    try:
        with case.stdin.open("rb") as given:
            return ran([*under, str(tree.top / program), *arguments], given)
    except OSError as err:
        raise findings.RefusedError(str(err.strerror), subject=str(case.stdin)) from err


def count(case: Command, tree: Tree, valgrind: str) -> int:
    """Count the instructions a case's program executes in one run.

    What Valgrind says goes to a file, apart from what the program writes. A
    process the program forks says nothing there.

    Returns:
        The count.

    Raises:
        CaseRefusedError: the program, which ends well by itself, did not
            under Valgrind.
        findings.RefusedError: it did, and Valgrind said no count.

    """
    with tempfile.NamedTemporaryFile() as file:
        log = Path(file.name)
        under = [
            valgrind,
            "--tool=cachegrind",
            "--cache-sim=no",
            f"--cachegrind-out-file={os.devnull}",
            "--child-silent-after-fork=yes",
            f"--log-file={log}",
        ]
        try:
            command(case, tree, under)
        except CaseRefusedError as refused:
            why = f"{refused} under Valgrind in {tree.label}"
            raise CaseRefusedError(why) from refused
        # The program's own words are in it, in any bytes; the count's line is
        # Valgrind's.
        said = decoded.shown_text(log.read_bytes())
    found = COUNT.search(said)
    if found is None:
        raise findings.RefusedError(
            f"Valgrind said no count in {tree.label}",
            decoded.lines(said),
            subject=case.name,
        )
    return int(str(found[1]).replace(",", ""))


def answered(port: int, path: str) -> tuple[int, float]:
    """Ask a server for a path, on a connection opened before the clock starts.

    Returns:
        The answer's status, and the seconds from sending the request to the
        answer's last byte.

    """
    with closing(http.client.HTTPConnection(HOST, port)) as connection:
        connection.connect()
        began = time.perf_counter()
        connection.request("GET", path)
        answer = connection.getresponse()
        answer.read()
        return answer.status, time.perf_counter() - began


def request(case: Request, tree: Tree) -> float:
    """Ask a tree's server for a case's path once.

    Returns:
        The seconds it took.

    Raises:
        findings.RefusedError: the server gave no whole answer.
        CaseRefusedError: it answered with any status but 200, or ended
            before it could be asked.

    """
    if tree.ended is not None:
        raise CaseRefusedError(f"its server exited {tree.ended}")
    try:
        status, took = answered(tree.port, case.get)
    except (OSError, http.client.HTTPException, UnicodeEncodeError) as err:
        raise findings.RefusedError(
            f"{tree.label}: no answer to {case.get}: {err!r}", subject=case.name
        ) from err
    if status != http.client.OK:
        raise CaseRefusedError(f"answered {status}")
    return took


def fastest(case: Command | Request, tree: Tree, tools: list[session.Tool]) -> float:
    """Time a case on a tree.

    Returns:
        The seconds its fastest run took, the first left out.

    """
    times: list[float] = []
    for _ in range(1 + RUNS):
        heeded(tools)
        times.append(
            command(case, tree) if isinstance(case, Command) else request(case, tree)
        )
    return min(times[1:])


def counts(
    case: Command, tree: Tree, tools: list[session.Tool], valgrind: str
) -> tuple[int, int]:
    """Count a case on a tree twice, so that a count that repeats is known.

    Returns:
        Both counts.

    """
    heeded(tools)
    first = count(case, tree, valgrind)
    heeded(tools)
    return first, count(case, tree, valgrind)


def milliseconds(seconds: float) -> str:
    """Write a time as it is read.

    Returns:
        It in milliseconds, to one place.

    """
    return f"{seconds * 1000:.1f} ms"


def compare_counts(
    case: Command, release: Tree, tree: Tree, tools: list[session.Tool], valgrind: str
) -> tuple[str, list[str]]:
    """Count a case on both trees, and set this tree's count against the other.

    Returns:
        What the case's line says of it, and what is found: nothing where
        the tree executes no more than it may, where a count did not repeat,
        or where a program did not end well under Valgrind.

    """
    alone = "so time alone judges"
    try:
        older, older_again = counts(case, release, tools, valgrind)
        newer, newer_again = counts(case, tree, tools, valgrind)
    except CaseRefusedError as refused:
        return f"not counted, {alone}: {refused}", []
    if (older, newer) != (older_again, newer_again):
        both = (
            f"{newer:,} then {newer_again:,} in {tree.label},"
            f" {older:,} then {older_again:,} in {release.label}"
        )
        return f"instructions do not repeat, {alone}: {both}", []
    ratio = f"x{newer / older:.3f}"
    said = (
        f"{newer:,} instructions in {tree.label}, {older:,} in {release.label}, {ratio}"
    )
    if newer <= COUNT_LIMIT * older:
        return said, []
    more = (
        f"executes {newer:,} instructions, more than {COUNT_LIMIT} times the"
        f" {older:,} it executed in {release.label} ({ratio})"
    )
    return said, [more]


def compare(
    case: Command | Request,
    release: Tree,
    tree: Tree,
    tools: list[session.Tool],
    valgrind: str | None,
) -> bool:
    """Time a case on both trees, count a command, and say its line.

    A case that is slower, or executes more, is a finding for each.

    Returns:
        Whether it was compared: False for a case new since the release.

    Raises:
        findings.RefusedError: the tree's own program refuses the case.

    """
    before: float | CaseRefusedError
    try:
        before = fastest(case, release, tools)
    except CaseRefusedError as refused:
        before = refused
    try:
        now = fastest(case, tree, tools)
    except CaseRefusedError as refused:
        raise findings.RefusedError(
            f"{tree.label} refuses it: {refused}", subject=case.name
        ) from refused
    took = f"{case.name}: {milliseconds(now)} in {tree.label}"
    if isinstance(before, CaseRefusedError):
        new = f"new since {release.label} ({before}), not compared"
        job_summary.say(f"{took}, {new}")
        return False
    line = f"{took}, {milliseconds(before)} in {release.label}, x{now / before:.2f}"
    found: list[str] = []
    if now > LIMIT * before:
        found.append(
            f"takes {milliseconds(now)}, more than {LIMIT} times the"
            f" {milliseconds(before)} it took in {release.label}"
        )
    if valgrind is not None and isinstance(case, Command):
        counted, more = compare_counts(case, release, tree, tools, valgrind)
        line = f"{line}; {counted}"
        found += more
    job_summary.say(line)
    for message in found:
        findings.finding(case.name, message)
    return True


def judge(plan: Plan, release: Tree, tree: Tree, tools: list[session.Tool]) -> None:
    """Compare every case on both trees, once both servers can be asked.

    `tools` are the release's server and the tree's, or none. A server of
    the tree's that ended before it accepted is `unserved`'s refusal.

    Raises:
        findings.RefusedError: no case could be compared.

    """
    if tools:
        older, newer = tools
        release = replace(release, ended=accepted(release, older, tools))
        status = accepted(tree, newer, tools)
        if status is not None:
            unserved(tree, f"exited {status} before it accepted a connection")
    valgrind = shutil.which("valgrind")
    if valgrind is None:
        job_summary.say("Valgrind is not installed here, so nothing is counted")
    compared = [compare(case, release, tree, tools, valgrind) for case in plan.cases]
    if not any(compared):
        raise findings.RefusedError(
            f"judged nothing: every case is new since {release.label}"
        )


def main(argv: list[str]) -> int:
    """Build the last release and the tree, and compare every case on both.

    Returns:
        0; a case that is slower, or executes more, is a finding, which the
        launcher ends 1.

    """
    argparse.ArgumentParser(
        prog="belt speed", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    found = adoption()
    if isinstance(found, Skip):
        return skipped(found.why)
    plan, tag = found
    with (
        tempfile.TemporaryDirectory() as scratch,
        tempfile.NamedTemporaryFile() as older,
        tempfile.NamedTemporaryFile() as newer,
        ExitStack() as running,
    ):
        exported = Path(scratch).resolve() / "release"
        export(tag, exported)
        build(plan, tag, exported)
        one, other = ports()
        release = Tree(tag, exported, one, Path(older.name))
        tree = Tree(HERE, Path.cwd(), other, Path(newer.name))
        tools = [
            running.enter_context(
                session.started(
                    server(plan, each), dict(os.environ), None, None, each.log
                )
            )
            for each in ([release, tree] if plan.serve else [])
        ]
        # Told to stop, the comparison ends here, and the sessions exit for it.
        with suppress(StoppedError):
            judge(plan, release, tree, tools)
    return 0
