"""The Python mutation leg: would the suite fail? (#1354, #2177, #2698).

mutmut mutates a copy of the repository's package in `mutants/`, keeps
its own map of which tests reach which function from one whole-suite run,
and judges each mutant by the tests that run the line it changes. A
mutant the tests still pass is a SURVIVOR, and a survivor is a named
function to fix. The measure is no unexplained survivor, never a score
(#1336): delete code it proves redundant, kill it with an assertion, or
(the code must stay and no input can tell) exclude its line with a reason
at the site.

ADOPTION IS MUTMUT'S OWN CONFIGURATION, tracked at the repository's
root: a `[mutmut]` section in `setup.cfg`. Without one the leg skips
clean, by name; `adoption` is the one test of it, and
`lint:test-adoption` and repo-mutants.yml ask it (#2895).
mutmut reads the section itself, and the leg reads only what is
mutated (`source_paths`). The section names the rest, each the
repository's own fact (#2706): the tests that judge the package
(`pytest_add_cli_args_test_selection`), its unit suite, never a row
that tests the repository as a tree; the tracked top-level paths those
rows read beside the package (`also_copy`); and, where it runs them
under xdist, mutmut's two whole-selection passes' arguments
(`pytest_add_cli_args_stats_run`, `pytest_add_cli_args_clean_run`).
mutmut's defaults are its maximum (`mutate_only_covered_lines` false,
`max_stack_depth` -1, nothing excluded, no `type_check_command`). The
org writes every repository's section, so the leg does not police it.

THE BELT ADDS ONE THING, its pytest configuration. mutmut runs as
`python -m mutmut` in the belt's pytest environment, with
`PYTEST_ADDOPTS`, pytest's own variable for extra arguments, holding
the caller's value, if any, then `-c` and the belt's
`mise/pytest.toml`: every pytest run mutmut makes reads it, and the
tree's place, which differs per machine, is never written in a
repository's file. Nothing is added to the import path, and nothing of
mutmut's own is reached into: its copy is `mutants/`, made and run as
mutmut makes and runs it, and a repository's unit rows, run there,
import the mutated package from it.

EVERY EXCLUSION CARRIES ITS REASON, the line form only
(belt/mutation_pragmas.py): a pragma with no reason, or a region form
(`block`, `start`, `end`), is red before anything runs.

A PRAGMA THAT HIDES NO MUTANT IS RED (#3177), in the weekly shard that
mutates its file: `<file>:<line>: removing this pragma alone adds no
mutant`. The question is put to mutmut, never to a line number: mutmut
passes over a node that starts on the pragma's line, and the mutant so
hidden can change a later line of the same statement. mutmut generates
once more in a scratch copy of the files without the pragma, and its
list, read against the run's own, says whether the pragma's function
gained a mutant. One generation asks about one pragma of every function,
so there are as many as the most pragmas any one function holds. A copy
holds no test, so its generation runs none. Two pragmas that hide one
mutant are each red, and deleting either clears the other. The gate asks
nothing: the weekly run judges every pragma.

A RUN STARTS FROM THE `mutants/` IT FINDS (#3310), as mutmut is designed
to: a file whose text is the one its mutants were made from is not
generated again, and the tests are measured again only where a change can
have moved which of them reach what. The leg leaves the directory alone,
and takes what it judges from its own mutants, which mutmut tests afresh
since they are named to it. `build` fills one from nothing: mutmut has no
command that only prepares, so it is given one mutant, for which it
generates the whole package and runs the whole suite for its map. That
mutant's result is not read. ci.yml's `python-mutants-build` runs it on the
push to the default branch and saves the directory, for the gate's runners
and the weekly run's. It starts it as `test:python-mutants build`, the task
the gate's runners start, since the whole suite needs the tools of the
environments a repository gives that task (#3894).

A KEPT MAP IS TRUSTED FOR A KILL ALONE (#3310). mutmut compares functions
and test files itself; of a `conftest.py`, or a file that is not Python, it
knows only that it changed, and warns. Where such a change makes a test
reach a function, the kept map lacks the test, and the function's mutants
read `no tests` or `survived`. It makes no kill of a mutant no test kills: a
kill is a test that fails with the mutant on, after it passed with it off.
So `gate` runs its mutants on the map it finds, and where every one is
killed that is the verdict. Where any is not, it removes the map, for which
mutmut then runs the whole suite again, and runs those alone once more:
they are judged by the second run, and the rest by the first. A map the
first run had to make is of this tree, and so is the weekly run's, which its
own commit's push made: neither has a second run.

THE VERDICT. A timeout is killed, as in the Rust and Go legs (#2672):
the suite noticed, by hanging. mutmut ends a mutant at three limits, each
from the times its tests took in the run that made the map: all of them
together at `(time + 1) * 15 * 2` of CPU time and at half that by the
clock, and each test at `(its time + 1) * 15` by the clock. So neither a
mutant that only slows the code nor a loaded runner ends one before its
tests take fifteen times as long, and fifteen seconds more. A survivor is
red by its module and function; a mutant on a line no test runs in process
(`no tests`) is red by name, since belt logic is tested in process, and a
call in a child is never linked to a mutant (#2177); so is every other
outcome that is not a kill (`suspicious`, `segfault`, `not checked`). The
counts are written for the totals job, a timeout and a mutant the memory
cap killed among the killed; the summary says how many the cap did.

A MUTANT NEITHER KILLED NOR SURVIVED IS NAMED WITH WHAT ENDED IT (#3198):
the exit status or the signal of the process that ran its tests, as mutmut
kept it in `mutants/<source path>.meta`. The status is mutmut's reading of that
code, and stays its word. `exit 35` is mutmut's code for an exception that
left the test run, which the race in pytest's own cleanup is (#2810): that
run is run again. Any other ending is not that race.

A SURVIVOR'S CHANGE AND ITS TESTS ARE SHOWN (#3067, #3177): under the
finding that names it, what `mutmut show` prints, the mutant's diff,
then each test `mutmut tests-for-mutant` names, one `tests ran:` line
each, on the finding's own stream so nothing comes between them. A
survivor alone: a `no tests` mutant's remedy is a row that reaches the
function, whatever the mutant changed. A command of mutmut's that fails
is a finding naming the mutant, and the rest of the verdict is still
written.

MUTMUT'S PROGRESS IS LINES (#3177). It redraws one status in place, with
a carriage return, which a job's log never shows. The leg reads its
output as it runs and writes the latest status as a line once a minute,
and every line of mutmut's own as it is (`Progress`).

NOTHING MUTMUT STARTS OUTLIVES IT OR TAKES THE RUNNER (#3177, #3211): it
runs as the leader of a session (belt/session.py), and on Linux under a cap
on the memory the session uses (belt/limits.py's `whole_session`), since
mutmut runs the tests in children of its own and has no hook to start each
through. At the cap the kernel kills the process that holds the most, the
mutant that grew, and the others run on. mutmut calls that mutant `segfault`
and keeps its code, -9. The kernel does not say which process it killed, so
the match is by signal: where the cap ended anything in the run, a
`segfault` at -9 is a mutant the cap killed, and with nothing ended it stays
red. The time limits on a mutant stay mutmut's own.

SHARDS: MUTANTS_SHARD=k/n, 1 <= k <= n (belt/shard.py, the one reader,
#2199) takes every n-th of the population's units, sorted, from the
k-th, and runs mutmut on them; each shard starts from the kept `mutants/`,
or makes its own. A unit is a module in the weekly run, whose pragma check
asks about the files a shard mutates whole, and a mutant in the gate
(#3829), so there no two shards differ by more than one mutant, and one
function's are shared between them. Unset is 1/1, every unit, and so is the canon's
default count (mise/gate-shards.toml, #2405), which a repository raises
in its GATE_SHARDS variable (#3245). It is not ORG_SHARD: the
repository's tests, which mutmut runs, read that for their own share.

A WEEKLY SHARD'S POPULATION IS ITS MUTANTS, read from mutmut's own list
(`mutmut results --all true`) whatever the run's exit (#2405). A module
with no function has no mutant, and mutmut refuses a run that holds
none; its list still names every mutant it generated. So a list that
names mutants, none of them this shard's, is a shard that holds none:
green, as a shard that holds no module is. A list naming one of this
shard's is judged by the run's exit and then the verdict; a list naming
no mutant at all is red. The totals job holds that the population is not
empty.

TWO USES, ONE VERDICT. `audit:mutants` judges every module, weekly. The
gate (`gate`, `test:python-mutants`, #2698) judges what a change touches,
BY FUNCTION AND NOT BY LINE (#3089): a mutant's name holds its module and
its function and no line, so every mutant of a function the change
touches is judged, and a survivor anywhere in it is red whoever wrote
it. One in an untouched function is the weekly run's. Only the
population differs: the mutants of the functions belt/mutation_diff.py's
`functions` names in the adopted files, in place of every module. The
log names the functions a shard judges, each with its count. mutmut's
limits on a mutant stand in the gate too.

THE GATE'S MUTANTS ARE LISTED WITHOUT A TEST (#3829), as a pragma's are:
mutmut generates a scratch copy of the files that hold a touched
function, and its list names each mutant. Every shard lists them the same
way, and hands mutmut the names of its own. mutmut judges the mutants it
is named and no other, and one it was named and does not list is red.

THE GATE LISTS BEFORE A RUNNER STARTS (#3829). `listing`, a job of its
own, counts that population and starts one runner for every SLICE of it
(belt/mutation_diff.py), and none for none, as Rust's and Go's do. The
gate's plan asks `runners` first, and starts no listing for a change that
touches no function: one to a module's constants, imports or docstring,
where mutmut makes no mutant (#3059).

    belt mutants-python             judge every module of this shard
    belt mutants-python listing <n> say which runners to start, n at most
    belt mutants-python gate        judge this shard of a change's mutants
    belt mutants-python build       fill `mutants/`, and judge nothing
"""

from __future__ import annotations

import argparse
import codecs
import configparser
import functools
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from contextlib import suppress
from itertools import zip_longest
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import (
    arguments,
    decoded,
    findings,
    limits,
    mutation_diff,
    mutation_pragmas,
    pytest_env,
    pytest_run,
    python_source,
    session,
    shard,
    tracked,
    typed_std,
    workflow_command,
)
from belt.mutation_diff import label
from belt.skipped import Skip, skipped

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

# The leg's language: the subject of its findings, as its label names it.
LANGUAGE = "python"
SHARD = "MUTANTS_SHARD"
SETUP = "setup.cfg"
COPY = "mutants"
# Where mutmut keeps its map, which it makes again where the file is gone.
MAP = Path(COPY, "mutmut-stats.json")
# A mutant the memory cap killed, in this leg's word: mutmut has none.
CAPPED = "ended by the memory cap"
# A mutant the run was named and its list does not hold, in the leg's word.
UNLISTED = "not listed"
KILLED = frozenset({"killed", "timeout", CAPPED})
SURVIVED = "survived"
EXIT_RED = 1
EXIT_USAGE = 2
# One result line of `mutmut results --all true`.
RESULT = re.compile(r"\s*(\S+): (.+)")
# A mutant's name: its module, then mutmut's key for its function
# (`x_<function>`, or `xǁ<class>ǁ<method>`), then its number.
MUTANT = re.compile(r"(?P<module>.+)\.x[_ǁ](?P<function>[^.]+)__mutmut_[0-9]+")
# The least seconds between two of mutmut's statuses in the log.
MINUTE = 60
# A scratch copy's configuration: mutmut's defaults are its maximum, and
# its `tests/` is there and empty.
ASKING = """[mutmut]
source_paths =
    {files}
pytest_add_cli_args_test_selection = tests/
"""
# A pattern no mutant's name matches, and what mutmut says where it has
# generated every mutant and pytest then found no test (its status 5).
NO_MUTANT = "no.mutant"
GENERATED = "failed to collect stats. runner returned 5"
# What the leg says of a package that holds nothing to judge.
EMPTY = "mutmut generated no mutant"


class Progress:
    """Mutmut's output, written on as lines while it runs.

    Text a carriage return ends is a status, which mutmut then writes
    over. The latest is written once a minute, the first at once, and
    not where it is what was last written. Text a newline ends is a line,
    and is written as it is.
    """

    def __init__(self, clock: Callable[[], float]) -> None:
        """Start with nothing read; the clock is in seconds."""
        self.clock = clock
        # A read can end inside a character: the decoder keeps its start.
        decoder = codecs.getincrementaldecoder(
            "utf-8",  # pragma: no mutate -- a codec's name is read in any case
        )
        self.decoder = decoder(errors="replace")
        self.text = ""
        self.status = ""
        self.written = ""
        self.due = clock()

    def read(self, output: bytes) -> None:
        """Take what mutmut wrote since the last read, which can be nothing."""
        first, *lines = self.decoder.decode(output).split("\n")
        self.draw(first)
        for line in lines:
            # A return and a newline together leave the status standing.
            workflow_command.say(self.text or self.status)
            self.text = self.status = self.written = ""
            self.draw(line)
        if self.clock() >= self.due:
            self.write()

    def draw(self, text: str) -> None:
        """Add text to the line, each return in it ending a status."""
        first, *over = text.split("\r")
        self.text += first
        for drawn in over:
            self.redrawn()
            self.text = drawn

    def redrawn(self) -> None:
        """Take the text as the status, where there is any."""
        self.status = self.text.rstrip() or self.status

    def write(self) -> None:
        """Write the latest status, unless it was the last thing written."""
        if self.status != self.written:
            workflow_command.say(self.status)
            self.written = self.status
            self.due = self.clock() + MINUTE

    def end(self) -> None:
        """Write the status the run ended on, which nothing overwrote."""
        self.redrawn()
        self.write()


class Pragma(NamedTuple):
    """One pragma's site, and the function of its module that holds it.

    The function is named as mutmut names it, "" where the pragma is in
    none that mutmut mutates.
    """

    path: str
    comment: python_source.Comment
    function: str

    def key(self) -> tuple[str, str]:
        """Name the module and the function, as `function_of` does.

        Returns:
            The two names.

        """
        return module_of(self.path), self.function


def configuration() -> dict[str, str] | Skip:
    """Read the repository's tracked `setup.cfg` [mutmut] section.

    Returns:
        Its keys (each value as text), or the skip where the repository
        tracks no section.

    Raises:
        findings.RefusedError: the file does not parse.

    """
    parser = configparser.ConfigParser()
    if tracked.has(SETUP):
        try:
            parser.read_string(decoded.text_file(Path(SETUP)))
            # A value is interpolated as it is read, and can refuse it.
            if parser.has_section("mutmut"):
                return dict(parser.items("mutmut"))
        except (decoded.UnreadableError, configparser.Error) as bad:
            raise findings.RefusedError(
                f"does not parse: {bad}", subject=SETUP
            ) from bad
    return Skip(f"no mutmut configuration tracked ({SETUP} [mutmut])")


def source_paths(keys: dict[str, str]) -> list[str]:
    """Read what the repository mutates, as mutmut reads it.

    The value is a list one path a line: configparser has stripped
    each line, and mutmut drops the empty ones and keeps each other
    line whole.

    Returns:
        Each source path.

    """
    return [line for line in decoded.lines(keys.get("source_paths", "")) if line]


def module_of(path: str) -> str:
    """Name the module a file under a source path is.

    Returns:
        Its dotted name; a package's `__init__` is the package.

    """
    parts = list(Path(path).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def function_of(name: str) -> tuple[str, str]:
    """Split a mutant's name into its module and its function.

    Returns:
        The module and the function, a method behind each class it is in.

    """
    found = MUTANT.fullmatch(name)
    if found is None:
        return name, ""
    module = typed_std.required(found, "module")
    function = typed_std.required(found, "function")
    return module, function.replace("ǁ", ".")


def listed(text: str) -> dict[str, str]:
    """Read `mutmut results --all true`: every mutant mutmut generated.

    Returns:
        Each mutant's status, by name.

    """
    out: dict[str, str] = {}
    for line in decoded.lines(text):
        found = RESULT.fullmatch(line)
        if found:
            out[typed_std.required(found, 1)] = typed_std.required(found, 2).strip()
    return out


def verdict(judged: dict[str, str]) -> list[tuple[str, str, list[str]]]:
    """Judge the shard's mutants.

    Returns:
        One finding per refused outcome: its subject, message and the
        mutants it names, survivors by module and function.

    """
    survivors: dict[str, list[str]] = defaultdict(list)
    others: dict[str, list[str]] = defaultdict(list)
    for name, status in sorted(judged.items()):
        if status in KILLED:
            continue
        if status == SURVIVED:
            module, function = function_of(name)
            survivors[f"{module}.{function}"].append(name)
        else:
            others[status].append(name)
    out = [
        (where, f"{len(names)} mutant(s) survived", names)
        for where, names in sorted(survivors.items())
    ]
    for status, names in sorted(others.items()):
        reason = (
            "no test reaches them in process"
            if status == "no tests"
            else "an outcome that is not a kill"
        )
        out.append(("", f"{len(names)} mutant(s) {status}: {reason}", names))
    return out


def summary(where: str, row: str) -> None:
    """Write the shard's counts for the totals job, where it reads them."""
    folder = os.environ.get("MUTANTS_SUMMARY_DIR")
    if not folder:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / "python.tsv").write_text(f"{where}\t{row}\n")


def environment() -> dict[str, str]:
    """Put every pytest run mutmut makes under the belt's configuration.

    Returns:
        The environment mutmut is started in.

    Raises:
        findings.RefusedError: the caller's `PYTEST_ADDOPTS` is no list of
            words.

    """
    try:
        given = shlex.split(os.environ.get("PYTEST_ADDOPTS", ""))
    except ValueError as bad:
        raise findings.RefusedError(
            f"PYTEST_ADDOPTS does not parse: {bad}", subject=LANGUAGE
        ) from bad
    added = shlex.join([*given, "-c", str(pytest_run.CONFIG)])
    return os.environ | {"PYTEST_ADDOPTS": added}


def mutmut(venv: str, *words: str) -> list[str]:
    """Spell a command of mutmut's, in the pytest environment.

    Returns:
        The command.

    """
    return [venv, "-m", "mutmut", *words]


def mutate(venv: str, tree: Path, named: list[str]) -> tuple[int, int]:
    """Run mutmut on a tree's named mutants, its progress the job's log.

    Each is a mutant's name, or a pattern of several's.

    The status it ended on is written however the run ends, a stop the
    leg was sent included.

    Returns:
        The run's exit status, and 0 where the memory cap ended nothing of
        it (`limits.noted`).

    """
    argv = mutmut(venv, "run", *named)
    progress = Progress(time.monotonic)
    with (
        tempfile.TemporaryDirectory() as scratch,
        tempfile.NamedTemporaryFile() as output,
    ):
        cap = limits.whole_session(Path(scratch, limits.CAPPED))
        try:
            with session.started(
                argv, environment(), tree, cap, Path(output.name)
            ) as tool:
                while tool.running():
                    progress.read(output.read())
                    time.sleep(session.TICK)
        finally:
            progress.read(output.read())
            progress.end()
        return tool.process.returncode, limits.noted(cap.capped)


def listing(venv: str, tree: Path) -> str:
    """Ask mutmut for its list, every mutant it generated in a tree.

    Returns:
        What `mutmut results --all true` prints.

    Raises:
        findings.RefusedError: it is not text.

    """
    argv = mutmut(venv, "results", "--all", "true")
    done = subprocess.run(argv, capture_output=True, cwd=tree)
    try:
        return decoded.load_text(done.stdout)
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(
            f"mutmut's list does not read: {bad}", subject=LANGUAGE
        ) from bad


def show(venv: str, name: str) -> None:
    """Print one mutant's diff as mutmut prints it, where findings go.

    Raises:
        findings.RefusedError: mutmut cannot show the mutant, its own
            words above.

    """
    argv = mutmut(venv, "show", name)
    status = subprocess.run(argv, stdout=sys.stderr).returncode
    if status != 0:
        raise findings.RefusedError(
            f"mutmut show {name} exited {status}; see above", subject=LANGUAGE
        )


def tests_ran(venv: str, name: str) -> None:
    """Print the tests that ran against one mutant, where findings go.

    Raises:
        findings.RefusedError: mutmut cannot name them, with its words.

    """
    argv = mutmut(venv, "tests-for-mutant", name)
    done = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    said = decoded.lines(decoded.shown_text(done.stdout))
    if done.returncode != 0:
        raise findings.RefusedError(
            f"mutmut tests-for-mutant {name} exited {done.returncode}:",
            said,
            subject=LANGUAGE,
        )
    for test in said or ["none recorded"]:
        workflow_command.say(f"    tests ran: {test}", stream=sys.stderr)


def survivor(venv: str, name: str) -> None:
    """Tell a survivor's change and the tests that ran against it.

    What mutmut cannot tell is refused where it stands, and hides no
    other finding.
    """
    for tell in (show, tests_ran):
        try:
            tell(venv, name)
        except findings.RefusedError as refused:
            refused.write()


def codes(meta: Path) -> dict[str, object]:
    """Read the code mutmut kept for each mutant of one source file.

    Returns:
        Each code, by the mutant's name.

    """
    state = decoded.as_object(decoded.json_file(meta), "the state")
    return decoded.as_object(state.get("exit_code_by_key"), "exit_code_by_key")


def ending(name: str, kept: dict[str, object]) -> str:
    """Say what ended a mutant's tests, by the code mutmut kept.

    Returns:
        The exit status or the signal, or that mutmut kept neither.

    Raises:
        decoded.UndecodableError: the mutant is not in what mutmut kept,
            or its code is not a number.

    """
    if name not in kept:
        raise decoded.UndecodableError("exit_code_by_key does not name it")
    if kept[name] is None:
        return "no ending kept"
    code = decoded.as_int(kept[name], "its code")
    if code >= 0:
        return f"exit {code}"
    try:
        return f"signal {signal.Signals(-code).name}"
    except ValueError:
        return f"signal {-code}"


def kept_for(name: str, paths: dict[str, str]) -> Path:
    """Name the file mutmut keeps a mutant's code in.

    Returns:
        Its path, by the source file of the mutant's module.

    """
    module, _ = function_of(name)
    return Path(COPY) / f"{paths[module]}.meta"


def at_cap(judged: dict[str, str], paths: dict[str, str]) -> dict[str, str]:
    """Tell the mutants the memory cap killed, in a run it ended part of.

    mutmut calls the end by any of several signals `segfault`, and the
    kernel's own is a kill. A code that does not read tells nothing here,
    and is refused by `endings` with the mutant.

    Returns:
        Each mutant's status, by name, CAPPED where the cap killed it.

    """
    read = functools.cache(codes)
    told = dict(judged)
    for name, status in judged.items():
        with suppress(decoded.UndecodableError):
            if (
                status == "segfault"
                and read(kept_for(name, paths)).get(name) == -signal.SIGKILL
            ):
                told[name] = CAPPED
    return told


def endings(names: list[str], paths: dict[str, str]) -> list[str]:
    """Put beside each mutant what ended its tests.

    An ending that does not read is refused where it stands, by the
    mutant's name, and hides no other finding.

    Returns:
        One line per mutant, its name alone where its ending is refused.

    """
    read = functools.cache(codes)
    lines = []
    for name in names:
        meta = kept_for(name, paths)
        try:
            lines.append(f"{name}: {ending(name, read(meta))}")
        except decoded.UndecodableError as bad:
            findings.finding(str(meta), f"the ending of {name} does not read: {bad}")
            lines.append(name)
    return lines


def report(venv: str, judged: dict[str, str], paths: dict[str, str]) -> bool:
    """Write the verdict's findings, with what mutmut knows of each mutant.

    A survivor's diff and tests are under its finding; any other mutant
    has its ending beside its name.

    Returns:
        Whether the shard is red.

    """
    red = verdict(judged)
    for subject, message, names in red:
        if judged[names[0]] == SURVIVED:
            findings.finding(subject, message, names)
            for name in names:
                survivor(venv, name)
        else:
            findings.finding(subject, message, endings(names, paths))
    return bool(red)


def held(path: str) -> list[Pragma]:
    """Find a file's pragmas, each with the function that holds it.

    That is the one whose text changes when the pragma goes.

    Returns:
        The pragmas, in the file's order.

    """
    source = decoded.text_file(Path(path))
    now = mutation_diff.texts(source.encode(), path)
    found = []
    for comment in mutation_pragmas.pragmas(Path(path)):
        bare = mutation_pragmas.without(source, [comment])
        gone = mutation_diff.texts(bare.encode(), path)
        holder = next((name for name in now if gone[name] != now[name]), "")
        found.append(Pragma(path, comment, holder))
    return found


def rounds(pragmas: list[Pragma]) -> list[list[Pragma]]:
    """Share the pragmas out, one of every function to a round.

    Returns:
        As many rounds as the most pragmas any one function holds.

    """
    functions: dict[tuple[str, str], list[Pragma]] = defaultdict(list)
    for pragma in pragmas:
        functions[pragma.key()].append(pragma)
    return [
        [pragma for pragma in dealt if pragma is not None]
        for dealt in zip_longest(*functions.values())
    ]


def counted(every: Iterable[str]) -> Counter[tuple[str, str]]:
    """Count each function's mutants among some names.

    Returns:
        The count by module and function.

    """
    return Counter(map(function_of, every))


def generated(venv: str, sources: dict[str, str]) -> list[str]:
    """Have mutmut generate some files' mutants, running no test.

    Each file is given by its path, with the text to mutate.

    Returns:
        Each mutant's name.

    Raises:
        findings.RefusedError: mutmut did not generate them, with its
            words.

    """
    with tempfile.TemporaryDirectory() as scratch:
        copy = Path(scratch)
        for path, source in sources.items():
            (copy / path).parent.mkdir(parents=True, exist_ok=True)
            (copy / path).write_text(source)
        (copy / "tests").mkdir()
        (copy / SETUP).write_text(ASKING.format(files="\n    ".join(sources)))
        cap = limits.whole_session(copy / limits.CAPPED)
        status, said = session.in_session(
            mutmut(venv, "run", NO_MUTANT), environment(), copy, cap
        )
        if GENERATED not in said:
            raise findings.RefusedError(
                f"mutmut run exited {status} before it had generated the mutants"
                f"{limits.blame(limits.noted(cap.capped))}:",
                decoded.lines(said),
                subject=LANGUAGE,
            )
        return [*listed(listing(venv, copy))]


def bared(dropped: list[Pragma]) -> dict[str, str]:
    """Read the pragmas' files as they would be without them.

    Returns:
        Each file's text, by its path.

    """
    comments: dict[str, list[python_source.Comment]] = defaultdict(list)
    for pragma in dropped:
        comments[pragma.path].append(pragma.comment)
    return {
        path: mutation_pragmas.without(decoded.text_file(Path(path)), held)
        for path, held in comments.items()
    }


def stale(venv: str, files: list[str]) -> bool:
    """Refuse each pragma in these files that hides no mutant.

    Read against mutmut's list of the tree as written, which the leg's
    run has just made.

    Returns:
        Whether there is one.

    """
    pragmas = [pragma for path in files for pragma in held(path)]
    if not pragmas:
        return False
    written = counted(listed(listing(venv, Path.cwd())))
    found = []
    for dropped in rounds(pragmas):
        without = counted(generated(venv, bared(dropped)))
        found += [p for p in dropped if without[p.key()] == written[p.key()]]
    for pragma in sorted(found):
        findings.finding(
            f"{pragma.path}:{pragma.comment.line}",
            "removing this pragma alone adds no mutant",
        )
    return bool(found)


def adoption() -> list[str] | Skip:
    """Read what the repository adopts: the leg's first step (#2895).

    Returns:
        The tracked Python files under the source paths, or the skip
        where the repository adopts nothing.

    Raises:
        findings.RefusedError: the configuration does not parse, or
            names nothing to mutate.

    """
    keys = configuration()
    if isinstance(keys, Skip):
        return keys
    sources = source_paths(keys)
    if not sources:
        raise findings.RefusedError(
            f"{SETUP} [mutmut] names no source_paths", subject=LANGUAGE
        )
    where = f"a line of {SETUP} [mutmut] source_paths"
    return tracked.files(*(str(decoded.as_path(s, where) / "*.py") for s in sources))


def prepare() -> list[str] | Skip:
    """Read the adoption and hold it to the leg's rules, before anything runs.

    A refused tree still says the tool it lacks (#2500): every refusal
    is said at once, the pytest environment's last.

    Returns:
        The tracked Python files under the source paths, or the skip
        where the repository adopts nothing.

    Raises:
        ExceptionGroup: each refusal, a `findings.RefusedError`, in the
            order found.

    """
    refused: list[findings.RefusedError] = []
    try:
        files = adoption()
    except findings.RefusedError as refusal:
        refused.append(refusal)
    else:
        if isinstance(files, Skip):
            return files
        try:
            status = mutation_pragmas.main(files)
        except findings.RefusedError as unread:
            refused.append(unread)
        else:
            if status != 0:
                refused.append(
                    findings.RefusedError(
                        "a pragma above is refused; nothing was mutated",
                        subject=LANGUAGE,
                    )
                )
        if tracked.tracked(f"{COPY}/"):
            refused.append(
                findings.RefusedError(
                    f"{COPY}/ is tracked; mutmut writes its copy there",
                    subject=LANGUAGE,
                )
            )
        if not refused:
            return files
    try:
        pytest_env.python(subject=LANGUAGE)
    except findings.RefusedError as missing:
        refused.append(missing)
    raise ExceptionGroup(label(LANGUAGE), refused)


class RunFailedError(findings.RefusedError):
    """A run of mutmut's that did not end well, or that the memory cap cut."""

    def __init__(self, status: int, capped: int) -> None:
        """Say its exit, and whether the cap ended part of it."""
        super().__init__(
            f"mutmut run exited {status}{limits.blame(capped)}; see above",
            subject=LANGUAGE,
        )


class Ran(NamedTuple):
    """A run of mutmut's: its exit, what the memory cap ended, and its list.

    `capped` is 0 where the cap ended nothing of it, and `every` is each
    mutant's status, by name.
    """

    status: int
    capped: int
    every: dict[str, str]


def ran(venv: str, named: list[str]) -> Ran:
    """Run mutmut on the checkout's named mutants, and read its list.

    mutmut starts from the `mutants/` that is there, whose list holds what
    earlier runs found of the mutants not named here.

    Returns:
        The run, its list read whatever its exit.

    """
    tree = Path.cwd()
    status, capped = mutate(venv, tree, named)
    return Ran(status, capped, listed(listing(venv, tree)))


def nothing(where: str, held: str) -> int:
    """Say that a shard holds nothing of what there is to judge.

    Returns:
        0: it is green.

    """
    workflow_command.say(f"{label(LANGUAGE)}: shard {where} holds none of the {held}")
    summary(where, "0\t0\t0\t0\tshard")
    return 0


def found(done: Ran, named: Iterable[str], paths: dict[str, str]) -> dict[str, str]:
    """Read what a run found of some mutants.

    `paths` is each module's source file. What the memory cap ended is read
    before another run writes over it.

    Returns:
        Each mutant's status, by name.

    Raises:
        RunFailedError: mutmut's run failed.

    """
    if done.status != 0:
        raise RunFailedError(done.status, done.capped)
    judged = {name: done.every.get(name, UNLISTED) for name in named}
    return at_cap(judged, paths) if done.capped else judged


def judge(venv: str, judged: dict[str, str], where: str, paths: dict[str, str]) -> int:
    """Judge this shard's mutants by what was found of each.

    `paths` is each module's source file.

    Returns:
        0 when every mutant was killed, 1 otherwise.

    Raises:
        findings.RefusedError: there is none.

    """
    if not judged:
        raise findings.RefusedError(EMPTY, subject=LANGUAGE)
    counts = Counter(judged.values())
    killed = sum(counts[status] for status in KILLED)
    summary(where, f"{len(judged)}\t{killed}\t{len(judged) - killed}\t0\tshard")
    red = report(venv, judged, paths)
    workflow_command.say(
        f"{label(LANGUAGE)}: {len(judged)} mutant(s), {killed} killed"
        f" ({counts[CAPPED]} by the memory cap), shard {where}"
    )
    return EXIT_RED if red else 0


def weekly(venv: str, k: int, n: int, files: list[str]) -> int:
    """Judge shard k of n of every module, and its files' pragmas.

    A module's pattern reaches its functions, and a submodule's only
    where that is named with a leading `x`, so what is judged is read
    from each mutant's own module.

    mutmut's list is read before the run's exit: the one place the leg
    looks past mutmut's status, and only to tell a shard with no mutant
    from a run that failed (#2405).

    Returns:
        0 when every mutant was killed and every pragma hides one, or
        the shard holds no mutant, 1 otherwise.

    """
    where = f"{k}/{n}"
    every = sorted({module_of(path) for path in files})
    mine = every[k - 1 :: n]
    if not mine:
        return nothing(where, f"{len(every)} module(s)")
    done = ran(venv, [f"{module}.x*" for module in mine])
    held = [name for name in done.every if function_of(name)[0] in mine]
    if done.every and not held:
        status = nothing(where, f"{len(done.every)} mutant(s)")
    else:
        paths = {module_of(path): path for path in files}
        status = judge(venv, found(done, held, paths), where, paths)
    if stale(venv, [path for path in files if module_of(path) in mine]):
        return EXIT_RED
    return status


def touched(files: list[str], base: str) -> dict[str, list[str]]:
    """Name the functions a change touches in the adopted files.

    Returns:
        The names, by the file that holds them, each file with one.

    """
    changed = set(mutation_diff.changed(base))
    named = {
        path: mutation_diff.functions(path, base) for path in files if path in changed
    }
    return {path: names for path, names in named.items() if names}


def population(venv: str, files: list[str]) -> list[str]:
    """List the mutants of the functions the change touches, running no test.

    Returns:
        Each mutant's name, sorted.

    """
    named = touched(files, mutation_diff.measured(LANGUAGE))
    if not named:
        return []
    every = generated(venv, {path: decoded.text_file(Path(path)) for path in named})
    functions = {(module_of(path), name) for path in named for name in named[path]}
    return sorted(name for name in every if function_of(name) in functions)


def gate(venv: str, k: int, n: int, files: list[str]) -> int:
    """Judge shard k of n of the mutants of the functions a change touches.

    One that a kept map does not kill is run once more, on a map of this tree.

    Returns:
        0 when every mutant was killed or the shard holds none, 1
        otherwise.

    """
    where = f"{k}/{n}"
    every = population(venv, files)
    mine = every[k - 1 :: n]
    held = f"{len(every)} mutant(s)"
    if not mine:
        return nothing(where, held)
    workflow_command.say(
        f"{label(LANGUAGE)}: shard {where} judges {len(mine)} of {held}:"
    )
    for (module, function), count in counted(mine).items():
        workflow_command.say(f"  {module}:{function}: {count}")
    paths = {module_of(path): path for path in files}
    kept = MAP.exists()
    judged = found(ran(venv, mine), mine, paths)
    left = [name for name in mine if judged[name] not in KILLED]
    if kept and left:
        workflow_command.say(
            f"{label(LANGUAGE)}: {len(left)} not killed on the kept map: running"
            " them on a new one"
        )
        MAP.unlink()
        judged |= found(ran(venv, left), left, paths)
    return judge(venv, judged, where, paths)


def list_mutants(most: int) -> int:
    """Count the mutants the gate judges, and say which shards to start.

    They go to the step's output, no more than `most`.

    Returns:
        0: they are written, or the leg skips.

    """
    files = prepare()
    if isinstance(files, Skip):
        return skipped(files.why, subject=LANGUAGE)
    count = len(population(pytest_env.python(subject=LANGUAGE), files))
    workflow_command.say(f"{label(LANGUAGE)}: {count} mutant(s) listed")
    mutation_diff.start(count, count, most)
    return 0


def build() -> int:
    """Fill `mutants/` for the leg's runs to start from, and judge nothing (#3310).

    mutmut is given the first mutant of the first adopted file that has one.

    Returns:
        0 when it is filled, or the leg skips.

    Raises:
        RunFailedError: the run failed, or the memory cap ended part of it,
            whose result would be kept.
        findings.RefusedError: the package has no mutant.

    """
    files = prepare()
    if isinstance(files, Skip):
        return skipped(files.why, subject=LANGUAGE)
    venv = pytest_env.python(subject=LANGUAGE)
    first = next(
        (
            name
            for path in files
            for name in generated(venv, {path: decoded.text_file(Path(path))})
        ),
        None,
    )
    if first is None:
        raise findings.RefusedError(EMPTY, subject=LANGUAGE)
    status, capped = mutate(venv, Path.cwd(), [first])
    if status != 0 or capped:
        raise RunFailedError(status, capped)
    workflow_command.say(f"{label(LANGUAGE)}: {COPY}/ is filled")
    return 0


def runners(base: str, count: int) -> int:
    """Say how many of the leg's runners a change needs (#3059).

    Returns:
        `count`, or 0 where the leg would skip or the change touches no
        function.

    """
    files = adoption()
    if isinstance(files, Skip):
        return 0
    return count if touched(files, base) else 0


def run(k: int, n: int, *, gating: bool) -> int:
    """Run the leg on shard k of n, whole or in the gate.

    Returns:
        0 when the shard is green or the leg skips, 1 otherwise.

    """
    files = prepare()
    if isinstance(files, Skip):
        summary(f"{k}/{n}", "skipped")
        return skipped(files.why, subject=LANGUAGE)
    judging = gate if gating else weekly
    return judging(pytest_env.python(subject=LANGUAGE), k, n, files)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    mode: str | None
    runners: int


def main(argv: list[str]) -> int:
    """Run the leg on the shard MUTANTS_SHARD names, or list or build for it.

    Returns:
        The leg's status.

    Raises:
        findings.RefusedError: MUTANTS_SHARD names no shard, a usage
            error's status.

    """
    parser = argparse.ArgumentParser(
        prog="belt mutants-python", description="Run this shard's Python mutants"
    )
    modes = parser.add_subparsers(dest="mode")
    modes.add_parser("gate", help="judge the functions the change touches")
    lists = modes.add_parser(
        "listing", help="count the mutants the gate judges, for GITHUB_OUTPUT"
    )
    lists.add_argument(
        "runners", type=arguments.count, help="the most runners it may start"
    )
    modes.add_parser(
        "build", help="fill the directory the runs start from, and judge nothing"
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if args.mode == "listing":
        return list_mutants(args.runners)
    if args.mode == "build":
        return build()
    try:
        named = shard.parse(os.environ.get(SHARD, ""), SHARD)
    except findings.RefusedError as bad:
        raise findings.RefusedError(
            str(bad), bad.detail, subject=LANGUAGE, status=EXIT_USAGE
        ) from bad
    k, n = named or (1, 1)
    return run(k, n, gating=args.mode == "gate")
