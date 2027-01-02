"""belt/shard_runner.py's adapters, over commands and listings nobody wrote.

The properties beside `test_shard_runner.py`'s fixed rows (#3663):

- Partition (P): whatever a runner lists, the shards 1/n to n/n of a
  command are its whole population, each unit on one, and the command
  handed on is the one given, with its share in the runner's own terms,
  before the `--` that ends its options where it has one.
- Round trip (T): a command's words are split and none is lost, and the
  names a filterset escapes are the names it selects.
- Refusal (R): a listing that is not the runner's, a runner that fails or
  is not there, and a command no runner takes a share of are refused.

Every runner is answered in this process (tests/support/answering.py).

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import itertools
import json
import os
import re
import tempfile
from pathlib import Path

import pytest
from hypothesis import assume, example, given
from hypothesis import strategies as st

from belt import decoded, findings, pytest_env, shard, shard_runner
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.support.prop_json import JSON

PATH = st.from_regex(r"[a-z]{1,3}(/[a-z]{1,3}){0,2}", fullmatch=True)
NAME = st.text(st.characters(exclude_categories=["Cs"]), min_size=1, max_size=6)
SHARDS = st.integers(1, 4)
# A tool's standard output that is not UTF-8.
BROKEN = b"a\xffb\n"


# T: a nextest command's words: what is built, what is chosen, how it is run.
def switches(names: frozenset[str]) -> st.SearchStrategy[list[str]]:
    """Draw an option that takes no value.

    Returns:
        Its one word.

    """
    return st.sampled_from(sorted(names)).map(lambda word: [word])


def valued(names: frozenset[str]) -> st.SearchStrategy[list[str]]:
    """Draw an option with its value: in the next word, or in its own.

    A short option's is written on to its letter too.

    Returns:
        Its words.

    """
    short = sorted(name for name in names if not name.startswith("--"))
    return st.builds(
        lambda name, value, joined: [f"{name}={value}"] if joined else [name, value],
        st.sampled_from(sorted(names)),
        PATH,
        st.booleans(),
    ) | st.builds(lambda name, value: [f"{name}{value}"], st.sampled_from(short), PATH)


CARGO = switches(shard_runner.CARGO_SWITCHES) | valued(shard_runner.CARGO_VALUED)
RUNNING = switches(shard_runner.RUN_SWITCHES) | valued(shard_runner.RUN_VALUED)
CHOICE = st.sampled_from([["-E", "all()"], ["name"], ["--run-ignored=all"]])


@given(
    st.lists(
        st.tuples(st.just(shard_runner.Part.BUILD), CARGO)
        | st.tuples(st.just(shard_runner.Part.RUN), RUNNING)
        | st.tuples(st.just(shard_runner.Part.TESTS), CHOICE),
        max_size=6,
    ),
    st.none()
    | st.lists(st.sampled_from(["--release", "-p", "-j", "--ff", "name"]), max_size=3),
)
@example([(shard_runner.Part.BUILD, ["-p", "core"])], ["-p"])
def test_a_nextest_command_is_parted_by_what_a_word_decides(
    drawn: list[tuple[shard_runner.Part, list[str]]], after: list[str] | None
) -> None:
    """Each option with its value, in order, and all after `--` names tests."""
    names = [] if after is None else ["--", *after]
    parted = [(part, word) for part, group in drawn for word in group]
    words = [*(word for _, word in parted), *names]
    assert shard_runner.nextest_parted(words) == [
        *parted,
        *((shard_runner.Part.TESTS, name) for name in names),
    ]
    cargo = [word for part, word in parted if part is shard_runner.Part.BUILD]
    with tempfile.TemporaryDirectory() as scratch:
        archive = str(Path(scratch, "a.tar"))
        packed = shard_runner.pack(["cargo", "nextest", "run", *words], {}, archive)
        written = decoded.json_file(shard_runner.build_file(archive))
    assert written == {"cargo": cargo, "values": {}}
    assert packed == ["cargo", "nextest", "archive", *cargo, "--archive-file", archive]


# Each short switch the sets hold, with what it decides.
SHORT = [
    (part, name)
    for part, names in (
        (shard_runner.Part.BUILD, shard_runner.CARGO_SWITCHES),
        (shard_runner.Part.RUN, shard_runner.RUN_SWITCHES),
        (shard_runner.Part.TESTS, shard_runner.SHARED_SWITCHES),
    )
    for name in sorted(names)
    if not name.startswith("--")
]


@given(
    st.lists(st.sampled_from(SHORT), min_size=1, max_size=3),
    st.tuples(st.just(shard_runner.Part.BUILD), CARGO)
    | st.tuples(st.just(shard_runner.Part.RUN), RUNNING)
    | st.just((shard_runner.Part.TESTS, ["-Eall()"])),
)
@example([(shard_runner.Part.BUILD, "-r")], (shard_runner.Part.RUN, ["-j2"]))
def test_short_options_in_one_word_are_parted_as_if_written_apart(
    switched: list[tuple[shard_runner.Part, str]],
    drawn: tuple[shard_runner.Part, list[str]],
) -> None:
    """Switches and one option more, its value on or next, whatever its set."""
    part, [option, *value] = drawn
    assume(not option.startswith("--"))
    letters = "".join(name[1:] for _, name in switched)
    joined = [f"-{letters}{option[1:]}", *value]
    assert shard_runner.nextest_parted(joined) == [
        *switched,
        *((part, word) for word in [option, *value]),
    ]


# R: a build, and the command that would run from it.
OPTIONS = st.lists(CARGO, max_size=3).map(
    lambda groups: [word for group in groups for word in group]
)


VALUES = st.dictionaries(st.sampled_from(["RUSTFLAGS", "A"]), NAME, max_size=2)
BUILDS = st.builds(shard_runner.Build, OPTIONS, VALUES)


@given(BUILDS, BUILDS)
@example(shard_runner.Build([], {}), shard_runner.Build([], {}))
@example(
    shard_runner.Build(["-p", "a"], {"A": "1"}),
    shard_runner.Build(["-p=a"], {"A": "1"}),
)
@example(shard_runner.Build([], {}), shard_runner.Build([], {"RUSTFLAGS": "-Cx"}))
def test_a_build_is_run_by_the_commands_that_name_it(
    built: shard_runner.Build, asked: shard_runner.Build
) -> None:
    """The same options and the same values, or a refusal that shows both."""
    run = ["cargo", "nextest", "run"]
    with tempfile.TemporaryDirectory() as scratch:
        archive = str(Path(scratch, "a.tar"))
        shard_runner.pack([*run, *built.cargo, "-E", "all()"], built.values, archive)
        refused = outcome(
            lambda: shard_runner.hold_build([*run, *asked.cargo], asked.values, archive)
        )
    if asked == built:
        assert refused is None
        return
    assert isinstance(refused, findings.RefusedError)
    for build in (asked, built):
        assert f"`{build.shown()}`" in str(refused)


# T: a filterset, read as nextest's own grammar reads one name: up to the
# parenthesis that ends it, an escape of it aside.
EXACT = r"\(=((?:[^\\,)]|\\u\{[0-9a-f]+\})*)\)"


def unescaped(name: str) -> str:
    """Read an exact matcher's name, each code point as its character.

    Returns:
        The name.

    """
    return re.sub(r"\\u\{([0-9a-f]+)\}", lambda m: chr(int(m[1], 16)), name)


def nesting(said: str) -> int:
    """Read how deep a filterset's parentheses nest, none joining over two terms.

    Returns:
        The depth of the deepest.

    """
    deepest = 0
    # The `|` seen in each parenthesis open so far, the whole text outermost.
    joins = [0]
    for char in said:
        if char == "(":
            joins.append(0)
            deepest = max(deepest, len(joins) - 1)
        elif char == ")":
            joins.pop()
        elif char == "|":
            joins[-1] += 1
            assert joins[-1] == 1
    return deepest


BINARY = st.from_regex(r"[a-z]{1,4}(::[a-z]{1,4})?", fullmatch=True)


@given(st.lists(st.tuples(BINARY, NAME), min_size=1, max_size=20))
@example([("b", " a,)\\\U0001f600 ")])
@example([("b", "(|")] * 3)
@example([("b", "t")] * 1025)
def test_a_filterset_names_exactly_the_tests(units: list[tuple[str, str]]) -> None:
    """Every name comes back once, in order, nested as deep as halves are."""
    said = shard_runner.filterset([f"{binary} {test}" for binary, test in units])
    names = [unescaped(found) for found in re.findall(EXACT, said)]
    assert names == [name for unit in units for name in unit]
    assert said.count(" | ") == len(units) - 1
    # A binary digit of the share's size for each halving, and a term's own two.
    assert nesting(said) <= len(units).bit_length() + 2
    # What the profile's config holds is that same text.
    line = f"default-filter = {shard_runner.quoted(said)}"
    assert decoded.load_toml(line.encode()) == {"default-filter": said}


# R: nextest's listing.
STATUS = st.sampled_from(["matches", "mismatch"])
CASES = st.dictionaries(NAME, STATUS, max_size=4)


def listing(suites: dict[str, dict[str, str]]) -> dict[str, object]:
    """Write the document `cargo nextest list` prints.

    Returns:
        The document.

    """
    held = {
        binary: {
            "testcases": {
                test: {"filter-match": {"status": status}}
                for test, status in cases.items()
            }
        }
        for binary, cases in suites.items()
    }
    return {"rust-suites": held}


@given(st.dictionaries(BINARY, CASES, max_size=3))
def test_a_nextest_listing_is_the_tests_that_match(
    suites: dict[str, dict[str, str]],
) -> None:
    """By binary, then test: every one whose filter matches, and no other."""
    assert shard_runner.matching(json.dumps(listing(suites)).encode()) == [
        f"{binary} {test}"
        for binary, cases in sorted(suites.items())
        for test, status in sorted(cases.items())
        if status == "matches"
    ]


@given(
    st.one_of(
        JSON,
        JSON.map(lambda held: {"rust-suites": held}),
        JSON.map(lambda held: {"rust-suites": {"b": held}}),
        JSON.map(lambda held: {"rust-suites": {"b": {"testcases": {"t": held}}}}),
        JSON.map(
            lambda held: {
                "rust-suites": {"b": {"testcases": {"t": {"filter-match": held}}}}
            }
        ),
    )
)
def test_any_nextest_listing_is_read_or_refused(document: object) -> None:
    """A shape that is not nextest's: refused by the command, no other end."""
    found = outcome(lambda: shard_runner.matching(json.dumps(document).encode()))
    if isinstance(found, findings.RefusedError):
        assert "is not nextest's listing" in str(found)
        return
    assert all(isinstance(unit, str) for unit in found)


# R: vitest's listing.
@given(
    st.lists(PATH, max_size=5),
    st.none() | JSON,
)
@example(["a"], {"file": "a\0b"})
@example(["a", "a", "../b"], None)
def test_a_vitest_listing_is_its_files_or_refused(
    files: list[str], odd: object
) -> None:
    """Each file once, from the working directory; any other entry refused."""
    root = Path.cwd().resolve()
    entries: list[object] = [{"file": str(root / file)} for file in files]
    source = json.dumps([*entries, *([] if odd is None else [odd])]).encode()
    found = outcome(lambda: shard_runner.vitest_files(source))
    if isinstance(found, findings.RefusedError):
        assert odd is not None
        assert "is not vitest's listing" in str(found)
        return
    own = {os.path.normpath(file) for file in files}
    extra = {"file"} if decoded.is_object(odd) else set[str]()
    assert own <= set(found)
    assert len(found) - len(own) <= len(extra)
    assert found == sorted(found)


# R: a line of pytest's listing.
@given(st.text(max_size=12))
@example("a b.py::test_x[::]")
@example("  indented::x")
def test_a_line_names_the_file_before_its_test(line: str) -> None:
    """The text before the first `::`, unless the line is indented."""
    want = (
        ""
        if line.startswith(" ") or "::" not in line
        else line.split("::", maxsplit=1)[0]
    )
    assert shard_runner.listed(line) == want


# P: the four adapters, each shard asked for its share.
FLAG = st.sampled_from([
    ["-v"],
    ["-race"],
    ["-tags", "x"],
    ["-count=1"],
    ["--run", "T"],
])


def parted(words: list[str]) -> tuple[list[str], list[str]]:
    """Split a command as its runner does, at its first `--`.

    Returns:
        The words before it, which alone may be options, and the rest.

    """
    options = list(itertools.takewhile(lambda word: word != "--", words))
    return options, words[len(options) :]


class Listed:
    """The runners, answering what each one would list of a population."""

    def __init__(self, population: list[str], *, keeps: bool = True) -> None:
        """Hold the population, and whether vitest keeps the share it is handed."""
        self.population = population
        self.keeps = keeps

    def __call__(self, call: Call) -> Answer:
        """Answer a listing.

        Returns:
            What the runner prints.

        """
        if call.program == "go":
            return Answer(out="\n".join(self.population).encode())
        if call.program == "cargo":
            if "metadata" in call.argv:
                return Answer(out=b'{"target_directory": "/work/target"}')
            suites = {"b": dict.fromkeys(self.population, "matches")}
            return Answer(out=json.dumps(listing(suites)).encode())
        if call.program == "vitest":
            files = self.population
            options, _ = parted(call.argv)
            if any(word.startswith("--shard=") for word in options) and self.keeps:
                share = Path(call.env[shard_runner.SHARE]).read_text()
                files = share.split("\n") if share else []
            named = [{"file": str(Path.cwd() / file)} for file in files]
            return Answer(out=json.dumps(named).encode())
        lines = [f"{file}::test_{i}" for file in self.population for i in range(2)]
        return Answer(out="\n".join([*lines, "", "2 tests collected"]).encode())


COMMANDS = {
    "pytest": ["pytest"],
    "vitest": ["vitest", "run"],
    "nextest": ["cargo", "nextest", "run"],
    "go test": ["go", "test"],
}
# A runner, and the words its command gives it: go's flags, or names after
# the `--` that ends another's options.
NAMES = st.lists(PATH, max_size=2).map(lambda names: ["--", *names])
GIVEN = st.tuples(
    st.just("go test"),
    st.lists(FLAG, max_size=2).map(lambda flags: [w for flag in flags for w in flag]),
) | st.tuples(
    st.sampled_from(["nextest", "pytest", "vitest"]), st.just(list[str]()) | NAMES
)


def interpreter() -> str:
    """Name the pytest environment's interpreter, building nothing.

    Returns:
        A name `answering` answers.

    """
    return "python"


def handed(
    name: str, command: list[str], k: int, n: int, env: dict[str, str]
) -> list[str]:
    """Take one shard's command, and read back the units it is told to run.

    Returns:
        The units, as the runner reads its command.

    """
    given_ = dict(os.environ) | env
    done = shard_runner.share(command, k, n, given_)
    if done.command == ["true"]:
        return []
    if name == "go test":
        assert (done.reader is None) is (shard.REPORTS not in os.environ)
        return [word for word in done.command if word.startswith("m/")]
    options, after = parted(done.command)
    assert after == parted(command)[1]
    if name == "vitest":
        assert options[-1] == f"--shard={k}/{n}"
        assert (shard_runner.DURATIONS in done.env) is (shard.REPORTS in os.environ)
        # A share of no file is an empty one, as the sequencer reads it.
        return Path(done.env[shard_runner.SHARE]).read_text().splitlines()
    if name == "nextest":
        config = options[options.index("--tool-config-file") + 1]
        written = decoded.toml_file(Path(config.removeprefix("org:")))
        profiles = decoded.as_object(written["profile"], "profile")
        org = decoded.as_object(profiles["org"], "the profile")
        assert ("junit" in org) is (shard.REPORTS in os.environ)
        selected = decoded.as_str(org["default-filter"], "the filter")
        found = re.findall(rf"& test{EXACT}", selected)
        return [unescaped(test) for test in found]
    out = {w.removeprefix("--deselect=") for w in options if "deselect" in w}
    assert ("--junitxml" in options) is (shard.REPORTS in os.environ)
    return [file for file in given_["POPULATION"].split(",") if f"{file}::" not in out]


@given(
    asked=GIVEN,
    population=st.lists(PATH.map("m/{}".format), unique=True, min_size=1, max_size=6),
    n=SHARDS,
    beside=st.sets(st.sampled_from(["reports", "archive"])),
)
def test_the_shards_of_a_command_are_its_population(
    *,
    asked: tuple[str, list[str]],
    population: list[str],
    n: int,
    beside: set[str],
) -> None:
    """Each unit on one shard, and the reports a whole union."""
    name, words = asked
    recorded = "reports" in beside
    env = {"POPULATION": ",".join(population)}
    with tempfile.TemporaryDirectory() as scratch:
        reports = Path(scratch, "reports")
        kept = {shard.REPORTS: str(reports)} if recorded else {}
        if name == "nextest" and "archive" in beside:
            env[shard.ARCHIVE] = str(Path(scratch, "build.tar"))
        ran: list[str] = []
        for k in range(1, n + 1):
            named = {shard.VARIABLE: f"{k}/{n}", shard.TASK: "t", "TMPDIR": scratch}
            with (
                answering(Listed(population), **named, **kept),
                pytest.MonkeyPatch.context() as patched,
            ):
                patched.setattr(pytest_env, "python", interpreter)
                patched.setattr(tempfile, "tempdir", scratch)
                # A shard is named only where there are several.
                if n == 1:
                    patched.delenv(shard.VARIABLE)
                    patched.delenv(shard.REPORTS, raising=False)
                ran += handed(name, [*COMMANDS[name], *words], k, n, env)
        assert sorted(ran) == sorted(population)
        if recorded and n > 1:
            assert shard.union(shard.load(reports), {"t": n}) == []


# R: what is not a share.
@given(
    st.sampled_from(sorted(COMMANDS)),
    st.integers(1, 255) | st.sampled_from([0, None]),
    st.binary(max_size=8) | st.just(BROKEN),
)
@example("pytest", 0, BROKEN)
@example("go test", 0, BROKEN)
@example("nextest", 0, BROKEN)
@example("vitest", 0, BROKEN)
@example("vitest", None, b"")
def test_a_runner_that_lists_nothing_is_refused(
    name: str, status: int | None, said: bytes
) -> None:
    """It fails, prints no listing or is not there: a refusal, never a share."""

    def answer(call: Call) -> Answer:
        del call
        if status is None:
            raise FileNotFoundError(2, "No such file or directory")
        return Answer(status=status, out=said, err=said)

    with answering(answer) as tools, pytest.MonkeyPatch.context() as patched:
        patched.setattr(pytest_env, "python", interpreter)
        refused = outcome(lambda: shard_runner.share(COMMANDS[name], 1, 2, {}))
    if status:
        assert isinstance(refused, findings.RefusedError)
        assert f"failed (exit {status})" in str(refused)
        lines = decoded.lines(decoded.shown_text(said))
        assert tools.err == 2 * "".join(f"{line}\n" for line in lines)
    elif status == 0 and said == BROKEN:
        # Whichever runner it is, its listing's refusal says what was asked.
        assert isinstance(refused, findings.RefusedError)
        assert str(refused).startswith("`")
        assert "not UTF-8: byte 1" in str(refused)
    elif not isinstance(refused, findings.RefusedError):
        # Any words are the packages `go list` names.
        assert (status, name) == (0, "go test")
        assert said.split()


@given(st.lists(PATH, unique=True, min_size=2, max_size=5))
def test_a_vitest_that_keeps_another_share_is_refused(files: list[str]) -> None:
    """No sequencer of the protocol's: named by the files that differ."""
    with (
        answering(Listed(files, keeps=False)),
        pytest.raises(findings.RefusedError, match="did not keep the share"),
    ):
        shard_runner.share(["vitest"], 1, 2, dict(os.environ))


@given(
    st.lists(st.sampled_from(["sh", "cargo", "test", "node", "go", "run"]), max_size=4)
)
def test_a_command_no_runner_shares_is_refused(command: list[str]) -> None:
    """Every shard would run all of it, so it starts nothing."""
    if shard_runner.runner(command) is not None:
        return
    with pytest.raises(findings.RefusedError, match="runs no runner"):
        shard_runner.share(command, 1, 2, {})
    with pytest.raises(findings.RefusedError, match="only one the belt can pack"):
        shard_runner.pack(command, {}, "build.tar")
    with pytest.raises(findings.RefusedError, match="only one the belt can pack"):
        shard_runner.hold_build(command, {}, "build.tar")


@given(st.lists(PATH, max_size=3))
def test_a_nextest_that_ignores_its_filter_is_refused(words: list[str]) -> None:
    """The share is that filter."""
    command = [*COMMANDS["nextest"], *words, shard_runner.IGNORING]
    with pytest.raises(findings.RefusedError, match="passes --ignore-default-filter"):
        shard_runner.share(command, 1, 2, {})


# T: go's words.
@given(st.lists(FLAG | PATH.map(lambda p: [p]), max_size=6))
def test_a_go_commands_words_are_its_flags_and_its_patterns(
    groups: list[list[str]],
) -> None:
    """Nothing lost, each value with its flag, one dash or two."""
    flags, patterns = shard_runner.go_parted([w for g in groups for w in g])
    assert flags == [g for g in groups if g[0].startswith("-")]
    assert patterns == [g[0] for g in groups if not g[0].startswith("-")]
    for flag in flags:
        assert shard_runner.go_name(f"-{flag[0].lstrip('-')}") == shard_runner.go_name(
            f"--{flag[0].lstrip('-')}"
        )
