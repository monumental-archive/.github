"""mutants_python.py's readers, on what mutmut never wrote for a test (#3661).

The properties of `test_mutants_python.py`'s fixed rows, over generated
output, lists, codes, names, settings and exits:

- Reading (R): a list, a code, a name and a section read back as what
  they were written from, however the output was cut into writes.
- Decision (D): each command's exit, each setting of the environment and
  each argument leads where the leg says, for every one drawn.
- Refusal (E): a document of another shape, a value that does not parse
  and bytes that are not text are the belt's refusal, never a traceback.

A command the leg runs to its end is a program that prints a file and exits
as another says; a session is `prop_session`'s.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import codecs
import contextlib
import fnmatch
import io
import itertools
import json
import os
import shlex
import signal
import tempfile
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import (
    decoded,
    findings,
    mutants_python,
    pytest_run,
    session,
)
from belt.skipped import Skip
from tests.support import refusals
from tests.support.prop_json import JSON
from tests.support.prop_session import PLAYED, Played, playing

if TYPE_CHECKING:
    from tests.support import standins

# A name of Python's, some of mutmut's own mangling's characters in it.
NAME = st.from_regex(r"[a-zé_][a-z0-9_]{0,5}", fullmatch=True)
MODULE = st.lists(NAME, min_size=1, max_size=3).map(".".join)
# A function as the leg names one: a method behind its class.
FUNCTION = NAME | st.tuples(NAME, NAME).map(".".join)
# A mutant: its module, its function and its number.
MUTANT = st.tuples(MODULE, FUNCTION, st.integers(1, 30))
STATUS = st.sampled_from([
    "killed",
    "timeout",
    "survived",
    "no tests",
    "segfault",
    "not checked",
])
# Text an environment variable can hold.
VALUE = st.text(
    st.characters(exclude_characters="\0", exclude_categories=["Cs"]), max_size=12
)


def mangled(module: str, function: str, number: int) -> str:
    """Name a mutant as mutmut does (3.10.0).

    Returns:
        The name.

    """
    owner, _, name = function.rpartition(".")
    key = f"xǁ{owner}ǁ{name}" if owner else f"x_{name}"
    return f"{module}.{key}__mutmut_{number}"


# What mutmut writes on one line of a terminal: a status it will write over,
# or a line, each after a return.
DRAWN = st.lists(st.tuples(st.booleans(), st.integers(0, 99)), max_size=12)


@given(
    drawn=DRAWN,
    cuts=st.lists(st.integers(0, 200), max_size=8),
    waits=st.lists(st.integers(0, 90), min_size=9, max_size=9),
)
def test_every_line_passes_and_a_status_a_minute(
    drawn: list[tuple[bool, int]], cuts: list[int], waits: list[int]
) -> None:
    """Whole lines in order; between them statuses, the last one always."""
    text = "".join(f"\rline {n}\n" if ends else f"\r⠋ {n}/99  " for ends, n in drawn)
    output = text.encode()
    now = 0
    progress = mutants_python.Progress(lambda: now)
    out = io.StringIO()
    # When each status was written while mutmut ran.
    written: list[int] = []
    ends = [0, *sorted(min(cut, len(output)) for cut in cuts), len(output)]
    with contextlib.redirect_stdout(out):
        for (start, end), wait in zip(itertools.pairwise(ends), waits, strict=False):
            now += wait
            before = out.getvalue().count("⠋")
            progress.read(output[start:end])
            written += [now] * (out.getvalue().count("⠋") - before)
        progress.end()
    said = out.getvalue().splitlines()
    assert [x for x in said if "⠋" not in x] == [f"line {n}" for e, n in drawn if e]
    statuses = iter([f"⠋ {n}/99" for ends, n in drawn if not ends])
    assert all(x in statuses for x in said if "⠋" in x)
    assert all(b - a >= mutants_python.MINUTE for a, b in itertools.pairwise(written))
    if drawn and not drawn[-1][0]:
        assert said[-1] == f"⠋ {drawn[-1][1]}/99"


def shown(line: str) -> str:
    """Read a line as a terminal leaves it, each return starting it again.

    Returns:
        What was written last, or the last status that was not blank.

    """
    *over, last = line.split("\r")
    return last or next((x.rstrip() for x in reversed(over) if x.rstrip()), "")


@given(PLAYED)
@example(Played([b"\r1/9\r", b"\n"], 0, 0))
def test_any_output_reads_as_a_terminal_shows_it(run: Played) -> None:
    """Within the first minute: however it is cut, and whatever its bytes."""
    clock = itertools.chain([1.0], itertools.repeat(0.0))
    progress = mutants_python.Progress(lambda: next(clock))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        for write in run.writes:
            progress.read(write)
        progress.end()
    # A character the output ends inside was never whole.
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    *lines, last = decoder.decode(b"".join(run.writes)).split("\n")
    want = "".join(f"{shown(line)}\n" for line in lines)
    ended = shown(f"{last}\r")
    assert out.getvalue() == want + (f"{ended}\n" if ended else "")


@given(run=PLAYED, units=st.lists(MODULE, max_size=3))
def test_a_run_is_its_status_and_what_the_cap_ended(
    run: Played, units: list[str]
) -> None:
    """Whatever it writes, and a pattern of its own for each unit."""
    out = io.StringIO()
    with playing(run) as commands, contextlib.redirect_stdout(out):
        done = mutants_python.mutate("python", Path.cwd(), units)
    assert done == (run.status, run.ended)
    assert commands == [
        ["python", "-m", "mutmut", "run", *(f"{unit}.x*" for unit in units)]
    ]
    assert out.getvalue().count("\n") >= b"".join(run.writes).count(b"\n")


SETTING = st.text(
    st.characters(exclude_characters="%", exclude_categories=["C", "Z"]),
    min_size=1,
    max_size=8,
).filter(lambda line: line[0] not in "#;")


@given(st.none() | st.lists(SETTING | st.just(""), max_size=5))
def test_source_paths_are_the_lines_that_hold_one(lines: list[str] | None) -> None:
    """Each line whole, blank ones dropped, none where the key is not there."""
    section = "[mutmut]\n"
    if lines is not None:
        section += "source_paths =\n" + "".join(f"    {line}\n" for line in lines)
    keys = configured(section.encode())
    assert not isinstance(keys, Skip)
    assert mutants_python.source_paths(keys) == [line for line in lines or [] if line]


def configured(setup: bytes) -> dict[str, str] | Skip:
    """Read a tracked `setup.cfg` that holds these bytes.

    Returns:
        What the leg makes of it.

    """
    with (
        tempfile.TemporaryDirectory() as tree,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.chdir(tree)
        patched.setattr(mutants_python, "has", lambda path: path == "setup.cfg")
        Path("setup.cfg").write_bytes(setup)
        return mutants_python.configuration()


CFG = st.lists(
    st.sampled_from([
        "[mutmut]",
        "[metadata]",
        "[DEFAULT]",
        "source_paths = pkg/",
        "source_paths = %(root)s/pkg",
        "root = 50%",
        "    more",
        "nothing",
        "",
    ])
    | st.text(max_size=8),
    max_size=6,
).map(lambda lines: "\n".join(lines).encode())


@given(CFG | st.binary())
@example(b"[mutmut]\nsource_paths = 50%/\n")
def test_any_setup_cfg_is_read_skipped_or_refused_by_name(setup: bytes) -> None:
    """The section's keys, its skip, or the refusal that names the file."""
    keys = refusals.outcome(lambda: configured(setup))
    if isinstance(keys, findings.RefusedError):
        assert keys.subject == "setup.cfg"
    else:
        assert isinstance(keys, Skip) == (b"[mutmut]" not in setup.splitlines())


@given(MUTANT, MUTANT)
def test_a_mutants_name_is_its_function_and_its_pattern_reaches_it(
    mutant: tuple[str, str, int], other: tuple[str, str, int]
) -> None:
    """Read back, matched by its function's and its module's, kept for both alone."""
    module, function, _ = mutant
    unit = f"{module}:{function}"
    name, another = mangled(*mutant), mangled(*other)
    assert mutants_python.function_of(name) == (module, function)
    assert fnmatch.fnmatchcase(name, mutants_python.pattern(unit))
    assert fnmatch.fnmatchcase(name, mutants_python.pattern(module))
    if other[:2] != mutant[:2]:
        assert not fnmatch.fnmatchcase(another, mutants_python.pattern(unit))
    every = {name: "killed", another: "killed"}
    assert mutants_python.results(every, [unit]) == {
        mangled(*one): "killed" for one in (mutant, other) if one[:2] == mutant[:2]
    }
    assert mutants_python.results(every, [module]) == {
        mangled(*one): "killed" for one in (mutant, other) if one[0] == module
    }


@given(st.text())
def test_any_name_is_a_mutants_or_itself(name: str) -> None:
    """One mutmut never wrote is its own module, of no function."""
    module, function = mutants_python.function_of(name)
    assert name.startswith(module)
    assert bool(function) == (module != name)


@given(
    st.lists(st.tuples(MUTANT, STATUS), max_size=6),
    st.sampled_from(["", "    ", "nothing here", "To apply: run"]),
)
def test_a_list_is_every_mutants_status(
    every: list[tuple[tuple[str, str, int], str]], beside: str
) -> None:
    """By name, whatever else mutmut prints between them."""
    lines = [f"    {mangled(*mutant)}: {status}\n{beside}" for mutant, status in every]
    want = {mangled(*mutant): status for mutant, status in every}
    assert mutants_python.listed("\n".join(lines)) == want


@given(
    folder=st.sampled_from([None, "", "there", "a/b"]),
    where=st.sampled_from(["1/1", "2/3"]),
    row=st.sampled_from(["skipped", "0\t0\t0\t0\tshard"]),
)
def test_counts_are_written_where_a_directory_is_named(
    folder: str | None, where: str, row: str
) -> None:
    """Made where it is not there, and nothing where none is named."""
    with (
        tempfile.TemporaryDirectory() as tree,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.chdir(tree)
        Path("there").mkdir()
        if folder is not None:
            patched.setenv("MUTANTS_SUMMARY_DIR", folder)
        mutants_python.summary(where, row)
        found = [(str(p), p.read_text()) for p in Path().rglob("*") if p.is_file()]
    assert found == ([(f"{folder}/python.tsv", f"{where}\t{row}\n")] if folder else [])


@given(st.lists(VALUE, max_size=4).map(shlex.join) | VALUE | st.none())
@example("'")
def test_the_callers_pytest_words_come_first_or_are_refused(given_: str | None) -> None:
    """Then the belt's own; a value no shell could split is refused by its name."""
    with pytest.MonkeyPatch.context() as patched:
        if given_ is not None:
            patched.setenv("PYTEST_ADDOPTS", given_)
        try:
            words = shlex.split(given_ or "")
        except ValueError:
            with pytest.raises(findings.RefusedError, match=r"^PYTEST_ADDOPTS "):
                mutants_python.environment()
            return
        got = mutants_python.environment()
        others = {**os.environ}
    assert shlex.split(got.pop("PYTEST_ADDOPTS")) == [
        *words,
        "-c",
        str(pytest_run.CONFIG),
    ]
    others.pop("PYTEST_ADDOPTS", None)
    assert got == others


# A command of mutmut's: it prints one file beside it, and exits as another says.
ANSWERS = """#!/bin/sh
cat "${0%/*}/said"
exit "$(cat "${0%/*}/status")"
"""
SAID = st.binary(max_size=20) | st.lists(
    st.sampled_from(["tests/a.py::test_a", "    pkg.x_a__mutmut_1: killed"]), max_size=3
).map(lambda lines: "".join(f"{line}\n" for line in lines).encode())
EXIT = st.just(0) | st.integers(0, 255)


@pytest.fixture(scope="module")
def answers(tmp_path_factory: pytest.TempPathFactory, store: standins.Store) -> Path:
    """Plant the interpreter whose mutmut answers so.

    Returns:
        Its path.

    """
    return store.plant(tmp_path_factory.mktemp("mutmut") / "python", ANSWERS)


def saying(python: Path, said: bytes, status: int) -> str:
    """Set what the next command prints and exits with.

    Returns:
        The interpreter, as the leg is given it.

    """
    python.with_name("said").write_bytes(said)
    python.with_name("status").write_text(str(status))
    return str(python)


@given(said=SAID, status=EXIT)
@example(said=b"\xff", status=0)
def test_the_list_is_what_was_printed_or_is_refused(
    answers: Path, said: bytes, status: int
) -> None:
    """Whatever the exit; bytes that are not text are refused by name."""
    python = saying(answers, said, status)
    try:
        want = decoded.load_text(said)
    except decoded.UndecodableError:
        with pytest.raises(findings.RefusedError, match=r"^mutmut's list "):
            mutants_python.listing(python, Path.cwd())
    else:
        assert mutants_python.listing(python, Path.cwd()) == want


@given(said=SAID, status=EXIT)
def test_a_diff_is_shown_whole_and_a_failure_refused(
    answers: Path, said: bytes, status: int
) -> None:
    """Its bytes as they are, where findings go, then the exit that is not 0."""
    python = saying(answers, said, status)
    refused = (
        pytest.raises(findings.RefusedError, match=rf"^mutmut show m exited {status};")
        if status
        else contextlib.nullcontext()
    )
    with tempfile.TemporaryFile("w+") as err:
        with contextlib.redirect_stderr(err), refused:
            mutants_python.show(python, "m")
        err.seek(0)
        assert err.buffer.read() == said


@given(said=SAID, status=EXIT)
@example(said=b"tests/\xff.py::test_a\n", status=0)
def test_the_tests_that_ran_are_named_or_a_failure_refused(
    answers: Path, said: bytes, status: int
) -> None:
    """A line each, `none recorded` for none, or mutmut's words in the refusal."""
    python = saying(answers, said, status)
    text = io.StringIO(said.decode(errors="replace"), newline=None).read()
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        if status:
            with pytest.raises(findings.RefusedError) as raised:
                mutants_python.tests_ran(python, "m")
            assert raised.value.detail == tuple(text.splitlines())
        else:
            mutants_python.tests_ran(python, "m")
    named = [] if status else text.splitlines() or ["none recorded"]
    assert err.getvalue() == "".join(f"    tests ran: {test}\n" for test in named)


CODE = st.none() | st.integers(-70, 255) | JSON
CODES = st.dictionaries(st.sampled_from(["a", "b"]) | st.text(max_size=3), CODE)


@given(st.fixed_dictionaries({"exit_code_by_key": CODES | JSON}) | JSON)
def test_the_codes_are_the_states_or_refused(state: object) -> None:
    """An object of the state's, or the field that is not one."""
    with tempfile.TemporaryDirectory() as scratch:
        meta = Path(scratch, "m.py.meta")
        meta.write_text(json.dumps(state))
        if isinstance(state, dict) and isinstance(state.get("exit_code_by_key"), dict):
            assert mutants_python.codes(meta) == state["exit_code_by_key"]
        else:
            with pytest.raises(decoded.UndecodableError, match=r" is not an object$"):
                mutants_python.codes(meta)


@given(st.sampled_from(["a", "b"]), CODES)
def test_an_ending_is_an_exit_a_signal_or_a_refusal(
    name: str, kept: dict[str, object]
) -> None:
    """A code is a number: at least 0 an exit, below it a signal's."""
    code = kept.get(name)
    if name not in kept or (
        code is not None and (isinstance(code, bool) or not isinstance(code, int))
    ):
        with pytest.raises(decoded.UndecodableError):
            mutants_python.ending(name, kept)
        return
    said = mutants_python.ending(name, kept)
    if code is None:
        assert said == "no ending kept"
    elif code >= 0:
        assert said == f"exit {code}"
    else:
        known = {number.value: number.name for number in signal.Signals}
        assert said == f"signal {known.get(-code, -code)}"


COMMENT = "# pragma: no mutate -- why"


@given(
    held=st.dictionaries(
        st.sampled_from(["pkg/a.py", "pkg/deep/b.py", "c.py"]),
        st.lists(st.booleans(), min_size=1, max_size=4),
        min_size=1,
    ),
    list_=st.lists(MUTANT, max_size=5),
    done=st.tuples(st.integers(0, 3), st.booleans(), VALUE),
)
def test_a_generation_counts_the_files_without_the_pragmas_dropped(
    held: dict[str, list[bool]],
    list_: list[tuple[str, str, int]],
    done: tuple[int, bool, str],
) -> None:
    """The pragmas asked about are gone from the copy, and no other line is.

    mutmut's list counts where it said it had generated the mutants; where it
    did not, its exit and its words are the refusal.
    """
    status, generates, words = done
    said = f"{words}\n{mutants_python.GENERATED}" if generates else words
    sources = {
        path: [f"x{n} = {n}  {COMMENT}" for n in range(len(drops))]
        for path, drops in held.items()
    }
    dropped = [
        mutants_python.Pragma(path, line, COMMENT, "")
        for path, drops in held.items()
        for line, drop in enumerate(drops, 1)
        if drop
    ]
    asked = {path for path, drops in held.items() if any(drops)}

    def in_session(
        _argv: list[str], _env: dict[str, str], copy: Path, _cap: object
    ) -> tuple[int, str]:
        for path in asked:
            assert (copy / path).read_text().split("\n") == [
                line.removesuffix(COMMENT) if drop else line
                for line, drop in zip(sources[path], held[path], strict=True)
            ]
        assert {str(p.relative_to(copy)) for p in copy.rglob("*.py")} == asked
        return status, said

    with (
        tempfile.TemporaryDirectory() as tree,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.chdir(tree)
        patched.setattr(session, "in_session", in_session)
        listing = "".join(f"    {mangled(*one)}: not checked\n" for one in list_)
        patched.setattr(mutants_python, "listing", lambda _venv, _tree: listing)
        for path, lines in sources.items():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text("\n".join(lines))
        if generates:
            assert mutants_python.generated("python", dropped) == Counter(
                (module, function) for module, function, _ in {*list_}
            )
        else:
            with pytest.raises(findings.RefusedError) as raised:
                mutants_python.generated("python", dropped)
            assert str(raised.value).startswith(f"mutmut run exited {status} before")
            assert raised.value.detail == tuple(said.splitlines())


SHARD = (
    st.tuples(st.integers(0, 4), st.integers(0, 4)).map(
        lambda one: f"{one[0]}/{one[1]}"
    )
    | st.sampled_from(["", " ", " 1/2\n", "1", "a/b"])
    | VALUE
)


@given(
    argv=st.lists(st.sampled_from(["gate", "whole", "--all"]), max_size=2),
    named=st.none() | SHARD,
    status=st.integers(0, 1),
)
def test_the_command_runs_the_shard_and_the_mode_it_is_given(
    argv: list[str], named: str | None, status: int
) -> None:
    """A usage error is status 2, of an argument or of a shard that is none."""
    ran: list[tuple[int, int, bool]] = []

    def run(k: int, n: int, *, gating: bool) -> int:
        ran.append((k, n, gating))
        return status

    err = io.StringIO()
    with pytest.MonkeyPatch.context() as patched, contextlib.redirect_stderr(err):
        patched.setattr(mutants_python, "run", run)
        if named is not None:
            patched.setenv("MUTANTS_SHARD", named)
        if argv not in ([], ["gate"]):
            with pytest.raises(SystemExit) as ended:
                mutants_python.main(argv)
            assert (ended.value.code, ran) == (2, [])
            return
        done = refusals.outcome(lambda: mutants_python.main(argv))
    if isinstance(done, findings.RefusedError):
        assert (done.status, done.subject, ran) == (2, "python", [])
        assert str(done).startswith(f"MUTANTS_SHARD={named!r} is not a shard")
        return
    assert done == status
    ((k, n, gating),) = ran
    assert 1 <= k <= n
    assert gating == (argv == ["gate"])
    text = (named or "").strip()
    assert (k, n) == (tuple(map(int, text.split("/"))) if text else (1, 1))
