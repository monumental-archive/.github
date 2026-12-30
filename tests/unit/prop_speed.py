"""speed.py's plan, its measures and its verdict, on inputs nobody wrote.

The properties of `test_speed.py`'s fixed rows (.github#3659), over
generated `speed.toml` documents, environments, answers of mise, git, a
server and Valgrind, and times and counts of the programs themselves:

- Round trip (T): a plan written in the file's grammar is read whole; any
  other document is refused by name, and a plan that is read holds only
  what can be started and asked.
- Invariance (V): the release's build is given every variable but this
  tree's own; a variable is this tree's exactly where a file it tracks set
  it.
- Refusal (R): however a program ends, whatever a server answers and
  whatever Valgrind says is a figure, a case refused, or the belt's own
  refusal.
- Invariance (V): a case is a finding exactly where its fastest run passes
  the limit, or its count does, and a run that compared none is red.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import os
import shutil
import signal
import socket
import subprocess
import threading
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, pinned, session, speed, tool_run
from belt.skipped import Skip
from tests.support import checkouts, prop_json, prop_toml, trees
from tests.support.answering import Answer, Call, Tools, answering
from tests.support.ended import ended
from tests.support.outcome import outcome

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping

TASK = "audit:speed"
TAG = "v1.0.0"
WORD = st.text(max_size=6).filter(lambda word: "\0" not in word)
WORDS = st.lists(WORD, min_size=1, max_size=3)
NAME = st.text(max_size=6)


def tried[T](
    call: Callable[[], T],
) -> T | findings.RefusedError | speed.CaseRefusedError:
    """Take what a measure gives: a figure, a case refused, or a refusal.

    Returns:
        What it returned or raised.

    """
    try:
        return outcome(call)
    except speed.CaseRefusedError as refused:
        return refused


# The plan. Each case as the file writes it, and as it is read.
Read = tuple[dict[str, object], speed.Command | speed.Request]


def commanded(name: str, run: list[str], stdin: str | None) -> Read:
    """Write a command.

    Returns:
        Its table, and the case.

    """
    given_ = {} if stdin is None else {"stdin": stdin}
    read = speed.Command(name, run, Path(os.devnull if stdin is None else stdin))
    return {"name": name, "run": run, **given_}, read


COMMANDS = st.builds(commanded, NAME, WORDS, st.none() | WORD)
REQUESTS: st.SearchStrategy[Read] = st.tuples(NAME, NAME).map(
    lambda drawn: ({"name": drawn[0], "get": drawn[1]}, speed.Request(*drawn))
)
SERVE = st.tuples(WORDS, WORD).map(lambda d: [*d[0], f"{d[1]}{speed.ADDRESS}"])


@given(
    WORDS,
    st.none() | SERVE,
    st.lists(COMMANDS, min_size=1, max_size=3),
    st.lists(REQUESTS, max_size=2),
)
def test_a_plan_is_read_whole(
    build: list[str], serve: list[str] | None, commands: list[Read], asks: list[Read]
) -> None:
    """Every word of every table; a request needs a server to ask."""
    cases = [*asks, *commands]
    document: dict[str, object] = {"build": build, "case": [each for each, _ in cases]}
    if serve is not None:
        document["serve"] = {"run": serve}
    text = prop_toml.written(document).encode()
    plan = outcome(lambda: speed.plan_of(decoded.load_toml(text)))
    if isinstance(plan, findings.RefusedError):
        assert serve is None
        assert str(plan) == f"{asks[0][0]['name']}: a get needs a [serve] to ask"
    else:
        assert serve is not None or not asks
        assert plan == speed.Plan(build, serve or [], [read for _, read in cases])


VALUE = st.one_of(prop_json.JSON, st.lists(WORD | st.just("x\0"), max_size=3))
ENTRY = st.dictionaries(
    st.sampled_from(["name", "run", "stdin", "get", "limit"]),
    VALUE | WORD | st.just("x\0"),
)
DOCUMENT = st.fixed_dictionaries(
    {"build": st.just(["make"]) | VALUE},
    optional={
        "serve": st.fixed_dictionaries({"run": st.just([speed.ADDRESS]) | VALUE})
        | VALUE,
        "case": st.lists(ENTRY, max_size=3) | VALUE,
        "other": VALUE,
    },
)


def startable(words: list[str]) -> bool:
    """Say whether the system can be handed a command line.

    Returns:
        True for a program, and no word it would cut short.

    """
    return bool(words) and not any("\0" in word for word in words)


@given(DOCUMENT)
@example({"build": ["make"], "case": [{"name": "x", "run": ["a"], "stdin": "\0"}]})
@example({"build": ["make"], "case": [{"name": "x", "run": ["a\0b"]}]})
@example({"build": ["make"], "serve": {"run": ["a"]}, "case": []})
@example({"build": ["make"], "serve": {"run": [speed.ADDRESS]}, "case": []})
def test_any_document_is_a_plan_or_a_refusal(document: dict[str, object]) -> None:
    """What is read can be started: words, and a server for each request."""
    plan = outcome(lambda: speed.plan_of(document))
    if isinstance(plan, findings.RefusedError):
        assert str(plan)
        return
    assert set(document) <= {"build", "serve", "case"}
    assert plan.cases
    assert startable(plan.build)
    for case in plan.cases:
        if isinstance(case, speed.Command):
            assert startable([*case.run, str(case.stdin)])
        else:
            assert any(speed.ADDRESS in word for word in plan.serve)


@given(entry=ENTRY, served=st.booleans())
@example(entry={"name": "x"}, served=True)
@example(entry={"name": "x", "run": ["a"], "get": "/"}, served=True)
@example(entry={"name": "x", "get": "/", "stdin": "a"}, served=True)
def test_a_case_is_one_of_its_two_kinds(
    *, entry: dict[str, object], served: bool
) -> None:
    """A command has a `run` and a request a `get`; one with neither or both is none."""
    case = outcome(lambda: speed.case_of(entry, "[[case]] 1", served=served))
    if isinstance(case, findings.RefusedError):
        return
    assert ("run" in entry) != ("get" in entry)
    assert isinstance(case, speed.Command) == ("run" in entry)
    assert served or "run" in entry
    assert case.name == entry["name"]
    assert "limit" not in entry


TAGS = st.lists(
    st.sampled_from(["v1.0.0", "v1.2.0", "v2.0.0-rc.1", "nightly"]),
    max_size=3,
    unique=True,
)


def released(tags: list[str]) -> str | None:
    """Name the nearest release, apart from the module.

    Returns:
        The last tag that is one, None for none.

    """
    return next((each for each in reversed(tags) if each.startswith("v")), None)


PLAN = 'build = ["make"]\ncase = [{name = "x", run = ["a"]}]\n'


@given(
    st.sampled_from(["tracked", "tracked", "untracked", "gone"]),
    st.just(PLAN.encode())
    | st.binary()
    | DOCUMENT.map(lambda d: prop_toml.written(cleaned(d)).encode()),
    TAGS,
)
@example("gone", b"", ["v1.0.0"])
def test_what_is_adopted_is_a_plan_and_the_nearest_release(
    how: str, content: bytes, tags: list[str]
) -> None:
    """A skip for no file and for no release; the file's own refusal before."""
    held = content if how == "tracked" else None
    files: dict[str, str | bytes | None] = (
        {} if how == "untracked" else {speed.FILE: held}
    )
    beside = {speed.FILE: content} if how == "untracked" else {}
    with checkouts.standing(files, untracked=beside, tags=tags):
        found = outcome(speed.adoption)
    if isinstance(found, findings.RefusedError):
        assert found.subject == speed.FILE
        assert how != "untracked"
        assert content != PLAN.encode() or how == "gone"
        return
    assert how != "gone"
    if how == "untracked":
        assert found == Skip(f"no {speed.FILE} tracked")
    elif isinstance(found, Skip):
        assert released(tags) is None
        assert found.why.startswith("no v* tag reachable")
    else:
        assert found[1] == released(tags)


def cleaned(value: object) -> dict[str, object]:
    """Leave the nulls out of a document, which TOML has none of.

    Returns:
        The document, each null the word for it.

    """

    def swapped(inner: object) -> object:
        if inner is None:
            return "null"
        if isinstance(inner, dict):
            return {key: swapped(held) for key, held in inner.items()}
        if isinstance(inner, list):
            return [swapped(held) for held in inner]
        return inner

    return decoded.as_object(swapped(value), "the document")


@given(st.integers(0, 255), st.lists(NAME, max_size=3))
def test_a_mise_that_fails_is_refused_with_its_status(
    status: int, arguments: list[str]
) -> None:
    """On the tree it ran in, with what it was asked."""
    asked: list[list[str]] = []

    def run(argv: list[str], env: Mapping[str, str]) -> int:
        assert env == {}
        asked.append(argv)
        return status

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(tool_run, "run", run)
        found = outcome(lambda: speed.mise("a tree", Path("/top"), arguments, {}))
    if isinstance(found, findings.RefusedError):
        assert status != 0
        assert found.subject == "a tree"
        said = " ".join(["mise", *arguments])
        assert str(found) == f"{said} exited {status}"
    else:
        assert status == 0
    assert asked == [["mise", "-C", "/top", *arguments]]


SOURCE = st.sampled_from(["mise.toml", "a/mise.toml", "belt.toml", "/etc/mise.toml"])
VARIABLES = st.dictionaries(
    st.from_regex(r"[A-Z]{1,4}", fullmatch=True), st.none() | SOURCE
)


@given(VARIABLES, st.integers(0, 2))
def test_a_variable_is_the_trees_where_a_tracked_file_set_it(
    variables: dict[str, str | None], status: int
) -> None:
    """And no other's: one no file set, one of a file git does not track."""
    ours = {"mise.toml": "", "a/mise.toml": ""}
    with trees.standing(ours):
        entries = {
            name: {"value": "x"} | ({"source": str(Path.cwd() / file)} if file else {})
            for name, file in variables.items()
        }
        with mise_saying(json.dumps(entries).encode(), status):
            found = outcome(speed.own_variables)
        if isinstance(found, findings.RefusedError):
            assert status != 0
            assert str(found) == f"mise env --json-extended exited {status}"
        else:
            assert status == 0
            assert found == {name for name, file in variables.items() if file in ours}


@given(
    st.binary()
    | prop_json.JSON.map(lambda value: json.dumps(value).encode())
    | st.dictionaries(
        st.text(max_size=4), st.dictionaries(st.just("source"), prop_json.JSON)
    ).map(lambda value: json.dumps(value).encode())
)
@example(b'{"A": {"source": []}}')
def test_any_answer_of_mise_is_read_or_refused(answer: bytes) -> None:
    """Never read as a config that sets none."""
    with trees.standing({"mise.toml": ""}), mise_saying(answer, 0):
        found = outcome(speed.own_variables)
        if isinstance(found, findings.RefusedError):
            assert found.subject == speed.HERE
            assert str(found).startswith("mise env --json-extended: ")
        else:
            assert found == set()


def mise_saying(output: bytes, status: int) -> AbstractContextManager[Tools]:
    """Have mise print this and exit so, and git answer for itself.

    Returns:
        The block's stand-in.

    """

    def answer(call: Call) -> Answer:
        assert call.argv[3:] == ["env", "--json-extended"]
        return Answer(status, output)

    return answering(answer, real=["git"])


@given(
    st.sampled_from(["make", "cargo"]),
    st.tuples(st.booleans(), st.booleans()),
    st.none() | st.sampled_from(["", "/a", "/a:/b"]),
    st.sets(st.sampled_from(["OWN", "ELSE", "MISE_TRUSTED_CONFIG_PATHS"])),
)
def test_each_tree_is_built_with_its_own(
    program: str, pins: tuple[bool, bool], trusted: str | None, own: set[str]
) -> None:
    """The release without this tree's variables, trusted; a pin is needed first."""
    started: list[tuple[str, str, dict[str, str]]] = []
    release = Path("/release")

    def run(argv: list[str], env: Mapping[str, str]) -> int:
        started.append((argv[2], " ".join(argv[3:]), dict(env)))
        return 0

    def which(
        command: str, _env: Mapping[str, str], *at: str
    ) -> subprocess.CompletedProcess[bytes]:
        assert command == "cargo"
        named = pins[0] if at[1] == str(release) else pins[1]
        path = b"/pin/cargo\n" if named else b""
        return subprocess.CompletedProcess([], int(not named), path, b"")

    with trees.standing({}), pytest.MonkeyPatch.context() as patched:
        patched.setenv("OWN", "1")
        patched.setenv("ELSE", "1")
        patched.delenv("MISE_TRUSTED_CONFIG_PATHS", raising=False)
        if trusted is not None:
            patched.setenv("MISE_TRUSTED_CONFIG_PATHS", trusted)
        patched.setattr(speed, "own_variables", lambda: own)
        patched.setattr(tool_run, "run", run)
        patched.setattr(pinned, "which", which)
        patched.setenv("MISE_TASK_NAME", TASK)
        patched.setenv("ORG_FINDINGS", "")
        here, whole = str(Path.cwd()), dict(os.environ)
        done = ended(
            TASK, lambda: speed.build(speed.Plan([program, "x"], [], []), TAG, release)
        )
    released = {name: value for name, value in whole.items() if name not in own}
    released["MISE_TRUSTED_CONFIG_PATHS"] = (
        f"/release:{trusted}" if trusted else "/release"
    )
    every = [
        ("/release", "install", released),
        ("/release", f"exec -- {program} x", released),
        (here, f"exec -- {program} x", whole),
    ]
    refused = None if program == "make" or all(pins) else pins.index(False)
    assert started == every[: 3 if refused is None else refused + 1]
    assert done.status == int(refused is not None)
    label = [TAG, speed.HERE][refused or 0]
    assert (f"{TASK}: {label}: " in done.err) == (refused is not None)


@given(st.binary(), st.text())
def test_what_a_server_wrote_is_the_refusals_detail(wrote: bytes, why: str) -> None:
    """Any bytes, one that is no text escaped."""
    with tempfile_holding(wrote) as log, pytest.raises(findings.RefusedError) as said:
        speed.unserved(speed.Tree("a tree", Path("/"), 1, log), why)
    assert (said.value.subject, str(said.value)) == ("a tree", f"the server {why}")
    assert list(said.value.detail) == decoded.lines(decoded.shown_text(wrote))


@contextmanager
def tempfile_holding(content: bytes) -> Generator[Path]:
    """Hold these bytes in a file.

    Yields:
        Its path.

    """
    with trees.standing({}, untracked={"log": content}):
        yield Path("log")


# A program ends by a status, or by one of the signals that end one.
ENDING = st.integers(0, 255) | st.sampled_from([
    -signal.SIGTERM,
    -signal.SIGKILL,
    -signal.SIGUSR1,
])
SHELL = "/bin/sh"


def ending(how: int) -> list[str]:
    """Spell a program that ends so.

    Returns:
        Its words.

    """
    return [SHELL, "-c", f"exit {how}" if how >= 0 else f"kill -{-how} $$"]


@given(how=ENDING, there=st.booleans())
def test_a_program_that_ends_well_took_its_time(*, how: int, there: bool) -> None:
    """Any other ending is the case refused, said as it ended."""
    program = ending(how) if there else ["/nonexistent/program"]
    with Path(os.devnull).open("rb") as given_:
        took = tried(lambda: speed.ran(program, given_))
        assert not isinstance(took, findings.RefusedError)
        if isinstance(took, speed.CaseRefusedError):
            why = f"exited {how}" if how > 0 else f"ended by signal {-how}"
            assert str(took) == (
                why if there else "not started: No such file or directory"
            )
            assert how != 0 or not there
        else:
            assert (there, how) == (True, 0)
            assert took > 0


@given(WORDS, st.lists(WORD, max_size=2), st.sampled_from(["there", "gone", "dir"]))
def test_a_command_is_its_trees_program_on_todays_input(
    run: list[str], under: list[str], stdin: str
) -> None:
    """Under what is given; an input that cannot be read is the refusal."""
    asked: list[tuple[list[str], bytes]] = []

    def ran(words: list[str], given_: BinaryIO) -> float:
        asked.append((words, given_.read()))
        return 0.5

    tree = speed.Tree("a tree", Path("/top"), 1, Path())
    with (
        trees.standing({}, untracked={"there": b"in\xff", "dir/x": ""}),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(speed, "ran", ran)
        took = outcome(
            lambda: speed.command(speed.Command("x", run, Path(stdin)), tree, under)
        )
        if isinstance(took, findings.RefusedError):
            assert stdin != "there"
            assert took.subject == stdin
            assert asked == []
            return
    assert (took, stdin) == (0.5, "there")
    program, *arguments = run
    assert asked == [([*under, str(Path("/top") / program), *arguments], b"in\xff")]


REFS = st.integers(1, 10**9).map(lambda n: (f"==7== I   refs:      {n:,}\n", n))
SAID = st.sampled_from(["", "==7== Command: \\xff\n", "==7== I refs: 0\n"])


@given(
    st.none() | st.just("exited 5"),
    st.tuples(SAID, st.none() | REFS, SAID),
    st.text(),
)
@example(None, ("==7== I refs: ,\n", None, ""), "")
def test_a_count_is_what_valgrind_says_of_a_run_that_ended_well(
    ends: str | None, said: tuple[str, tuple[str, int] | None, str], noise: str
) -> None:
    """How it ended is read first; no count is a refusal of its own."""
    before, refs, after = said
    log = f"{before}{refs[0] if refs else ''}{after}"

    def ran(words: list[str], _given: BinaryIO) -> float:
        assert words[0] == "/valgrind"
        path = next(w for w in words if w.startswith("--log-file=")).partition("=")[2]
        Path(path).write_text(log)
        if ends is not None:
            raise speed.CaseRefusedError(ends)
        return 0.5

    case = speed.Command("x", ["a", noise], Path(os.devnull))
    tree = speed.Tree("a tree", Path("/top"), 1, Path())
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(speed, "ran", ran)
        found = tried(lambda: speed.count(case, tree, "/valgrind"))
        if isinstance(found, speed.CaseRefusedError):
            assert ends is not None
            assert str(found) == f"{ends} under Valgrind in a tree"
        elif isinstance(found, findings.RefusedError):
            assert (ends, refs) == (None, None)
            assert str(found) == "Valgrind said no count in a tree"
            assert list(found.detail) == decoded.lines(log)
        else:
            assert ends is None
            assert refs is not None
            assert found == refs[1]


@contextmanager
def serving(answer: bytes) -> Generator[int]:
    """Serve one connection: read what is asked, write this, and close.

    Yields:
        The port.

    """
    with socket.create_server((speed.HOST, 0)) as listening:

        def serve() -> None:
            connection, _ = listening.accept()
            with connection:
                asked = b""
                while b"\r\n\r\n" not in asked and (more := connection.recv(4096)):
                    asked += more
                if asked:
                    connection.sendall(answer)

        thread = threading.Thread(target=serve)
        thread.start()
        try:
            address: tuple[str, int] = listening.getsockname()
            yield address[1]
        finally:
            thread.join()


BODY = st.binary(max_size=20)


@given(st.integers(200, 599), BODY, st.integers(0, 3))
def test_an_answer_is_its_status_once_it_is_whole(
    status: int, body: bytes, short: int
) -> None:
    """One cut off before its last byte is no answer."""
    head = f"HTTP/1.1 {status} x\r\nContent-Length: {len(body) + short}\r\n\r\n"
    case = speed.Request("a tile", "/tile")
    bodiless = status in {204, 304}
    with serving(head.encode() + body) as port:
        took = tried(
            lambda: speed.request(case, speed.Tree("a tree", Path("/"), port, Path()))
        )
        if isinstance(took, speed.CaseRefusedError):
            assert str(took) == f"answered {status}"
            assert status != 200
            assert bodiless or not short
        elif isinstance(took, findings.RefusedError):
            assert took.subject == "a tile"
            assert short
            assert not bodiless
        else:
            assert (status, short) == (200, 0)
            assert took > 0


@given(NAME, st.integers(0, 255))
def test_a_server_that_ended_refuses_every_request(get: str, status: int) -> None:
    """With the status it ended with, and it is not asked."""
    tree = speed.Tree("a tree", Path("/"), 1, Path(), ended=status)
    took = tried(lambda: speed.request(speed.Request("a tile", get), tree))
    assert isinstance(took, speed.CaseRefusedError)
    assert str(took) == f"its server exited {status}"


@given(st.binary() | st.binary().map(lambda rest: b"HTTP/1.1 200 " + rest), NAME)
@example(b"HTTP/1.1 200 OK\r\n\r\n", "/\u00e9")
@example(b"HTTP/1.1 200 OK\r\n\r\n", "/a b")
def test_any_answer_to_any_path_is_a_time_or_a_refusal(answer: bytes, get: str) -> None:
    """A path no request can be written for is refused as one unanswered."""
    case = speed.Request("a tile", get)
    with serving(answer) as port:
        took = tried(
            lambda: speed.request(case, speed.Tree("a tree", Path("/"), port, Path()))
        )
        if isinstance(took, speed.CaseRefusedError):
            assert str(took).startswith("answered ")
        elif isinstance(took, findings.RefusedError):
            assert str(took).startswith(f"a tree: no answer to {get}: ")
        else:
            assert answer.startswith(b"HTTP/")
            assert took > 0


# A whole run. Each figure is a program's in one tree: its times, then its
# counts, None where the program refuses the case.
TIME = st.sampled_from([0.25, 0.5, 0.625, 0.75, 4.0]) | st.floats(0.001, 100)
FIGURE = st.none() | st.tuples(
    st.lists(TIME, min_size=1 + speed.RUNS, max_size=1 + speed.RUNS),
    st.tuples(st.integers(1, 200), st.integers(0, 9).map(lambda n: max(0, n - 7))),
)
Figure = tuple[list[float], tuple[int, int]] | None


class Case(NamedTuple):
    """A case, and what each tree's program or server gives for it."""

    asks: bool
    release: Figure
    tree: Figure


class Run(NamedTuple):
    """What one run is given."""

    adopted: bool
    tags: list[str]
    cases: list[Case]
    ended: tuple[int | None, int | None]
    valgrind: bool
    stopped: bool


RUN = st.builds(
    Run,
    st.sampled_from([True, True, True, False]),
    TAGS,
    st.lists(st.builds(Case, st.booleans(), FIGURE, FIGURE), min_size=1, max_size=3),
    st.tuples(st.none() | st.integers(0, 2), st.sampled_from([None, None, None, 2])),
    st.booleans(),
    st.sampled_from([False, False, False, True]),
)


class Machine:
    """The programs and servers of a run, giving their figures in turn."""

    def __init__(self, drawn: Run) -> None:
        """Start with every figure still to give."""
        self.drawn = drawn
        self.given: dict[tuple[str, bool], int] = {}

    def next(self, name: str, *, release: bool, counted: bool = False) -> float | int:
        """Give a case's next time or count in a tree.

        Returns:
            The figure.

        Raises:
            CaseRefusedError: the program refuses the case there.

        """
        case = self.drawn.cases[int(name)]
        figure = case.release if release else case.tree
        if figure is None:
            raise speed.CaseRefusedError("exited 3")
        times, (count, more) = figure
        turn = self.given.get((name, release), 0)
        self.given[name, release] = turn + 1
        if counted:
            return count + more * (turn % 2)
        return times[turn]

    def ran(self, words: list[str], _given: BinaryIO) -> float:
        """Take the place of `speed.ran`: a program named by its case.

        Returns:
            The seconds.

        """
        program = next(w for w in reversed(words) if w.startswith("/"))
        name, release = Path(program).name, Path(program).parent.name == "release"
        if words[0] != "/valgrind":
            return float(self.next(name, release=release))
        log = next(w for w in words if w.startswith("--log-file=")).partition("=")[2]
        count = int(self.next(name, release=release, counted=True))
        Path(log).write_text(f"==7== I refs: {count:,}\n")
        return 0.0

    def answered(self, port: int, path: str) -> tuple[int, float]:
        """Take the place of `speed.answered`: the release's port is 1.

        Returns:
            The status and the seconds.

        """
        try:
            return 200, float(self.next(path, release=port == 1))
        except speed.CaseRefusedError:
            return 404, 0.5


def said_of(run: Run, number: int) -> tuple[bool, list[str]] | None:
    """Judge one case from its figures, apart from the module.

    Returns:
        Whether it was compared, and what is found of it; None where this
        tree refuses it, which ends the run.

    """
    case = run.cases[number]
    if case.tree is None:
        return None
    if case.release is None or (case.asks and run.ended[0] is not None):
        return False, []
    before, now = min(case.release[0][1:]), min(case.tree[0][1:])
    found = ["takes"] if now > speed.LIMIT * before else []
    (older, unsteady), (newer, wavers) = case.release[1], case.tree[1]
    counted = run.valgrind and not case.asks and not unsteady and not wavers
    if counted and newer > speed.COUNT_LIMIT * older:
        found.append("executes")
    return True, found


def judged(run: Run) -> tuple[int, list[tuple[str, str]], bool]:
    """Say how a run ends, apart from the module.

    Returns:
        Its status, each case found and what of it, and whether a refusal
        ended it.

    """
    served = any(case.asks for case in run.cases)
    if served and run.ended[1] is not None:
        return 1, [], True
    found: list[tuple[str, str]] = []
    compared = False
    for number in range(len(run.cases)):
        verdict = said_of(run, number)
        if verdict is None:
            return 1, found, True
        compared = compared or verdict[0]
        found += [(str(number), what) for what in verdict[1]]
    return int(bool(found) or not compared), found, not compared


@given(RUN)
def test_a_case_past_a_limit_is_a_finding_and_no_other_is(drawn: Run) -> None:
    """Every case in order, up to the first this tree refuses."""
    machine = Machine(drawn)
    served = any(case.asks for case in drawn.cases)
    cases = [
        {"name": str(n), "get": str(n)}
        if case.asks
        else {"name": str(n), "run": [str(n)]}
        for n, case in enumerate(drawn.cases)
    ]
    document: dict[str, object] = {"build": ["make"], "case": cases}
    if served:
        document["serve"] = {"run": ["server", speed.ADDRESS]}
    started: list[list[str]] = []

    @contextmanager
    def session_of(argv: list[str], *_: object) -> Generator[session.Tool]:
        started.append(argv)
        with subprocess.Popen(["true"]) as process:
            yield session.Tool(process, [15] if drawn.stopped else [])

    ends = iter(drawn.ended)
    text = prop_toml.written(document)
    with (
        checkouts.standing(
            {speed.FILE: text} if drawn.adopted else {}, tags=drawn.tags
        ),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.delenv("GITHUB_STEP_SUMMARY", raising=False)
        patched.setattr(speed, "build", lambda *_: None)
        patched.setattr(speed, "ports", lambda: (1, 2))
        patched.setattr(session, "started", session_of)
        patched.setattr(speed, "accepted", lambda *_: next(ends))
        patched.setattr(speed, "ran", machine.ran)
        patched.setattr(speed, "answered", machine.answered)
        valgrind = "/valgrind" if drawn.valgrind else None
        patched.setattr(shutil, "which", lambda _name: valgrind)
        done = ended(TASK, lambda: speed.main([]))
    if not (drawn.adopted and released(drawn.tags)):
        assert (done.status, done.err, started) == (0, "", [])
        assert done.out.endswith(", skipped\n")
        return
    assert [argv[1:] for argv in started] == (
        [["127.0.0.1:1"], ["127.0.0.1:2"]] if served else []
    )
    if drawn.stopped and served and drawn.ended[1] is None:
        assert (done.status, done.err) == (0, "")
        return
    status, found, refused = judged(drawn)
    lines = done.err.splitlines()
    assert done.status == status, done.err
    for line, (name, what) in zip(lines, found, strict=False):
        assert line.startswith(f"{TASK}: {name}: {what} ")
    assert (len(lines) > len(found)) == refused
