"""mutants_python.py's readers, on what mutmut never wrote for a test (#3661).

The properties of `test_mutants_python.py`'s fixed rows, over generated
output, lists, codes, names, settings and exits:

- Reading (R): a list, a code, a name and a section read back as what
  they were written from, however the output was cut into writes.
- Decision (D): each command's exit, each setting of the environment and
  each argument leads where the leg says, for every one drawn.
- Refusal (E): a document of another shape, a value that does not parse
  and bytes that are not text are the belt's refusal, never a traceback.

A command the leg runs to its end is answered in process; a session is
`prop_session`'s.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import codecs
import contextlib
import io
import itertools
import json
import os
import shlex
import signal
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import (
    decoded,
    findings,
    mutants_python,
    mutation_diff,
    pytest_env,
    pytest_run,
    session,
)
from belt.python_source import Comment
from belt.skipped import Skip
from tests.support import trees
from tests.support.answering import Answer, answering
from tests.support.outcome import outcome
from tests.support.prop_json import JSON
from tests.support.prop_session import PLAYED, Played, playing
from tests.support.workflow_command import printed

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
    said = decoded.lines(out.getvalue())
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


@given(run=PLAYED, named=st.lists(MUTANT, max_size=3))
def test_a_run_is_its_status_and_what_the_cap_ended(
    run: Played, named: list[tuple[str, str, int]]
) -> None:
    """Whatever it writes, and mutmut handed each name as it is."""
    names = [*itertools.starmap(mangled, named)]
    out = io.StringIO()
    with playing(run) as commands, contextlib.redirect_stdout(out):
        done = mutants_python.mutate("python", Path.cwd(), names)
    assert done == (run.status, run.ended)
    assert commands == [["python", "-m", "mutmut", "run", *names]]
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
    with trees.standing({"setup.cfg": setup}):
        return mutants_python.configuration()


@given(st.lists(st.sampled_from(["pkg", "a b", "c\0d", "é"]), min_size=1, unique=True))
def test_the_files_are_those_of_paths_a_path_can_hold(paths: list[str]) -> None:
    """Each source path's Python, or the refusal of one git could not be given."""
    files = {f"{path}/m.py": "" for path in paths if "\0" not in path}
    setup = "[mutmut]\nsource_paths =\n" + "".join(f"    {path}\n" for path in paths)
    with trees.standing(files | {"setup.cfg": setup, "other/m.py": ""}):
        found = outcome(mutants_python.adoption)
    if len(files) < len(paths):
        assert isinstance(found, findings.RefusedError)
        assert str(found).endswith("source_paths is not a path")
    else:
        assert found == sorted(files)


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
    keys = outcome(lambda: configured(setup))
    if isinstance(keys, findings.RefusedError):
        assert keys.subject == "setup.cfg"
    else:
        assert isinstance(keys, Skip) == (
            b"[mutmut]" not in decoded.universal_lines(setup)
        )


@given(MUTANT)
def test_a_mutants_name_is_its_function(mutant: tuple[str, str, int]) -> None:
    """Read back as the module and the function it was made from."""
    assert mutants_python.function_of(mangled(*mutant)) == mutant[:2]


@given(
    every=st.lists(st.tuples(MUTANT, st.booleans()), max_size=12),
    n=st.integers(1, 5),
)
def test_the_gates_shards_share_the_touched_functions_mutants(
    every: list[tuple[tuple[str, str, int], bool]], n: int
) -> None:
    """Each on one shard, no other on any, and no two apart by more than one."""
    touched: dict[str, list[str]] = {}
    for (module, function, _), touches in every:
        if touches:
            touched.setdefault(f"{module.replace('.', '/')}.py", []).append(function)
    functions = {mutant[:2] for mutant, touches in every if touches}
    names = {mangled(*mutant): mutant[:2] for mutant, _ in every}
    shares: list[list[str]] = []

    def ran(_venv: str, named: list[str]) -> mutants_python.Ran:
        shares.append(named)
        return mutants_python.Ran(0, 0, dict.fromkeys(names, "killed"))

    with (
        tempfile.TemporaryDirectory() as tree,
        pytest.MonkeyPatch.context() as patched,
        contextlib.redirect_stdout(io.StringIO()),
    ):
        patched.chdir(tree)
        patched.delenv("MUTANTS_SUMMARY_DIR", raising=False)
        for path in touched:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text("")
        patched.setattr(mutation_diff, "measured", lambda _language: "the base")
        patched.setattr(mutants_python, "touched", lambda _files, _base: touched)
        patched.setattr(mutants_python, "generated", lambda _venv, _sources: [*names])
        patched.setattr(mutants_python, "ran", ran)
        assert {mutants_python.gate("python", k, n, []) for k in range(1, n + 1)} == {0}
    want = sorted(name for name, function in names.items() if function in functions)
    assert sorted(name for share in shares for name in share) == want
    sizes = sorted([*map(len, shares), *[0] * (n - len(shares))])
    assert sizes[-1] - sizes[0] <= 1


RUN = st.tuples(st.sampled_from([0, 0, 0, 1]), st.lists(STATUS, min_size=3, max_size=3))


@given(first=RUN, second=RUN, kept=st.booleans())
def test_the_gate_takes_each_mutant_from_the_run_that_judged_it(
    first: tuple[int, list[str]], second: tuple[int, list[str]], *, kept: bool
) -> None:
    """A second run of what a kept map did not kill, and of nothing else."""
    names = [mangled("pkg.a", "f", n) for n in (1, 2, 3)]
    runs = iter([first, second])
    asked: list[list[str]] = []
    told: list[dict[str, str]] = []

    def ran(_venv: str, named: list[str]) -> mutants_python.Ran:
        asked.append(named)
        status, statuses = next(runs)
        return mutants_python.Ran(status, 0, dict(zip(names, statuses, strict=True)))

    def judge(_venv: str, judged: dict[str, str], _where: str, _paths: object) -> int:
        told.append(judged)
        return 0

    with (
        trees.standing({str(mutants_python.MAP): "{}"} if kept else {}),
        pytest.MonkeyPatch.context() as patched,
        contextlib.redirect_stdout(io.StringIO()),
    ):
        patched.setattr(mutants_python, "population", lambda _venv, _files: names)
        patched.setattr(mutants_python, "ran", ran)
        patched.setattr(mutants_python, "judge", judge)
        got = outcome(lambda: mutants_python.gate("python", 1, 1, []))
    listed = dict(zip(names, first[1], strict=True))
    left = [name for name in names if listed[name] not in mutants_python.KILLED]
    again = kept and bool(left) and not first[0]
    assert asked == ([names, left] if again else [names])
    if first[0] or (again and second[0]):
        assert isinstance(got, mutants_python.RunFailedError)
        assert told == []
        return
    if again:
        later = dict(zip(names, second[1], strict=True))
        listed |= {name: later[name] for name in left}
    assert told == [listed]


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


SAID = st.binary(max_size=20) | st.lists(
    st.sampled_from(["tests/a.py::test_a", "    pkg.x_a__mutmut_1: killed"]), max_size=3
).map(lambda lines: "".join(f"{line}\n" for line in lines).encode())
EXIT = st.just(0) | st.integers(0, 255)


@given(said=SAID, status=EXIT)
@example(said=b"\xff", status=0)
def test_the_list_is_what_was_printed_or_is_refused(said: bytes, status: int) -> None:
    """Whatever the exit; bytes that are not text are refused by name."""
    with answering(lambda _: Answer(status, said)) as tools:
        found = outcome(lambda: mutants_python.listing("python", Path.cwd()))
    assert [call.argv[3:] for call in tools.calls] == [["results", "--all", "true"]]
    want = outcome(lambda: decoded.load_text(said))
    if isinstance(want, findings.RefusedError):
        assert isinstance(found, findings.RefusedError)
        assert str(found) == f"mutmut's list does not read: {want}"
    else:
        assert found == want


@given(said=SAID, status=EXIT)
def test_a_diff_is_shown_whole_and_a_failure_refused(said: bytes, status: int) -> None:
    """Its bytes as they are, where findings go, then the exit that is not 0."""
    with answering(lambda _: Answer(status, said)) as tools:
        found = outcome(lambda: mutants_python.show("python", "m"))
    assert (tools.out, tools.err) == ("", said.decode(errors="backslashreplace"))
    if status:
        assert str(found) == f"mutmut show m exited {status}; see above"
    else:
        assert found is None


@given(said=SAID, status=EXIT)
@example(said=b"tests/\xff.py::test_a\n", status=0)
def test_the_tests_that_ran_are_named_or_a_failure_refused(
    said: bytes, status: int
) -> None:
    """A line each, `none recorded` for none, or mutmut's words in the refusal."""
    with answering(lambda _: Answer(status, said)) as tools:
        found = outcome(lambda: mutants_python.tests_ran("python", "m"))
    lines = decoded.lines(decoded.shown_text(said))
    if status:
        assert isinstance(found, findings.RefusedError)
        assert (found.detail, tools.err) == (tuple(lines), "")
    else:
        named = lines or ["none recorded"]
        ran = "\n".join(f"    tests ran: {test}" for test in named)
        assert tools.err == printed(ran)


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
def test_a_generation_lists_the_files_without_the_pragmas_dropped(
    held: dict[str, list[bool]],
    list_: list[tuple[str, str, int]],
    done: tuple[int, bool, str],
) -> None:
    """The pragmas asked about are gone from the copy, and no other line is.

    mutmut's list is read where it said it had generated the mutants; where it
    did not, its exit and its words are the refusal.
    """
    status, generates, words = done
    said = f"{words}\n{mutants_python.GENERATED}" if generates else words
    sources = {
        path: [f"x{n} = {n}  {COMMENT}" for n in range(len(drops))]
        for path, drops in held.items()
    }
    dropped = [
        mutants_python.Pragma(
            path,
            Comment(line, "\n".join(sources[path][:line]).rindex(COMMENT), COMMENT),
            "",
        )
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
        bare = mutants_python.bared(dropped)
        if generates:
            names = {mangled(*one): None for one in list_}
            assert mutants_python.generated("python", bare) == [*names]
        else:
            with pytest.raises(findings.RefusedError) as raised:
                mutants_python.generated("python", bare)
            assert str(raised.value).startswith(f"mutmut run exited {status} before")
            assert raised.value.detail == tuple(decoded.lines(said))


SHARD = (
    st.tuples(st.integers(0, 4), st.integers(0, 4)).map(
        lambda one: f"{one[0]}/{one[1]}"
    )
    | st.sampled_from(["", " ", " 1/2\n", "1", "a/b"])
    | VALUE
)


@given(
    made=st.dictionaries(
        st.sampled_from(["pkg/a.py", "pkg/b.py", "pkg/c.py"]),
        st.lists(MUTANT.map(lambda one: mangled(*one)), max_size=2),
        max_size=3,
    ),
    done=st.tuples(st.integers(0, 2), st.integers(0, 2)),
)
def test_a_build_is_of_the_first_mutant_or_refused(
    made: dict[str, list[str]], done: tuple[int, int]
) -> None:
    """The first of the first file with one; and no run that did not end well."""
    ran: list[list[str]] = []

    def mutate(_venv: str, _tree: Path, named: list[str]) -> tuple[int, int]:
        ran.append(named)
        return done

    def generated(_venv: str, sources: dict[str, str]) -> list[str]:
        (path,) = sources
        return made[path]

    with (
        trees.standing(dict.fromkeys(made, "")),
        pytest.MonkeyPatch.context() as patched,
        contextlib.redirect_stdout(io.StringIO()),
    ):
        patched.setattr(mutants_python, "prepare", lambda: [*made])
        patched.setattr(pytest_env, "python", lambda subject: subject)
        patched.setattr(mutants_python, "generated", generated)
        patched.setattr(mutants_python, "mutate", mutate)
        got = outcome(lambda: mutants_python.main(["build"]))
    every = [name for names in made.values() for name in names]
    assert ran == [every[:1]][: len(every)]
    if every and done == (0, 0):
        assert got == 0
    else:
        assert isinstance(got, findings.RefusedError)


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
        done = outcome(lambda: mutants_python.main(argv))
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
