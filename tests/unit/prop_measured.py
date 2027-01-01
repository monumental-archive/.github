"""measured.py's reading of a test command, in trees and runs nobody wrote.

The properties of `test_measured.py`'s fixed rows (#3662), over generated
commands, environments and trees:

- Refusal (R): a measuring flag of go's is refused in either spelling, and
  no other word is, a flag's value or a package named like one among them;
  on a `go test` of the command alone, up to its `-args` or its end.
- Invariance (V): a task's directory is one path component, and no two
  tasks have one.
- Invariance (V): the root is the path git names, whatever it holds.
- Invariance (V): `main` ends in a refusal exactly where the command, its
  environment or its shard is one the measurement refuses, and otherwise
  becomes the command, measured by the runner it starts where there is a
  floor and a run, and as it was written where there is not.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import os
import sys
import tempfile
import urllib.parse
from dataclasses import dataclass, replace
from pathlib import Path

import pytest
from hypothesis import assume, example, given
from hypothesis import strategies as st

from belt import (
    coverage_run,
    findings,
    launcher,
    measured,
    pytest_env,
    shard,
    shard_runner,
    tracked,
)
from belt.cargo_env import INCREMENTAL, NO_DEBUG
from belt.no_repository import NO_REPOSITORY
from belt.tree import ROOT
from tests.support import git_lists
from tests.support import shared as support
from tests.support.answering import Answer, Call, answering
from tests.support.measured import VENV, ExecdError, recorded

MEASURING = tuple(sorted(measured.GO_MEASURING))
VALUE = st.sampled_from(["", "=x", "=./..."])


@given(
    st.integers(0, 3),
    st.sampled_from([*(name[1:] for name in MEASURING), "run", "v", "covers", "cove"]),
    VALUE,
)
@example(0, "exec", "")
def test_a_measuring_flag_is_refused_in_gos_two_spellings(
    dashes: int, name: str, value: str
) -> None:
    """One dash or two; none is a word, and three is no flag of go's."""
    word = f"{'-' * dashes}{name}{value}"
    if dashes in {1, 2} and f"-{name}" in measured.GO_MEASURING:
        with pytest.raises(measured.GoRefusedError) as refused:
            measured.check_cover_flag("is in GOFLAGS", word)
        assert str(refused.value).startswith(f"{word} is in GOFLAGS, ")
    else:
        measured.check_cover_flag("is in GOFLAGS", word)


PLAIN = st.sampled_from([
    "./...",
    "-race",
    "-run",
    "exec",
    "cover",
    "-count=1",
    "./cover",
])
FLAG = st.sampled_from([
    *MEASURING,
    *(f"-{name}=x" for name in MEASURING),
])
WORDS = st.lists(st.one_of(PLAIN, PLAIN, FLAG), max_size=3)
GO_TEST = ("go test", "/usr/local/go/bin/go test")
SPAN = st.tuples(
    st.sampled_from([*GO_TEST, "go build", "test", "find . -name go.mod"]),
    WORDS,
    st.one_of(st.none(), st.tuples(st.sampled_from(["-args", "--args"]), WORDS)),
)
SEPARATOR = st.sampled_from([" ; ", "; ", " && ", " || ", " | "])


def measures(word: str) -> bool:
    """Say whether a drawn word is a measuring flag, as go reads it.

    Returns:
        True for a FLAG.

    """
    return (
        word.startswith("-") and f"-{word.lstrip('-').partition('=')[0]}" in MEASURING
    )


@dataclass(frozen=True)
class Line:
    """A command line, and the measuring flags its `go test`s have."""

    command: list[str]
    refused: list[str]


@st.composite
def line(draw: st.DrawFn) -> Line:
    """Draw spans, one after another, in one shell word or in many.

    Returns:
        The line.

    """
    spans, refused = [], []
    for head, words, after in draw(st.lists(SPAN, min_size=1, max_size=3)):
        spans.append(
            " ".join([head, *words, *([after[0], *after[1]] if after else [])])
        )
        refused += [word for word in words if head in GO_TEST and measures(word)]
    text = draw(SEPARATOR).join(spans)
    return Line(["sh", "-c", text] if draw(st.booleans()) else text.split(), refused)


@given(
    line(),
    WORDS,
    st.sampled_from(["", "", "/elsewhere"]),
    st.sampled_from(["/py/bin/python", "/my py/python", "/it's/python"]),
)
def test_only_a_go_tests_own_flags_are_refused(
    drawn: Line, goflags: list[str], counters: str, python: str
) -> None:
    """The first one is named; else the measurement is merged behind GOFLAGS."""
    env = {"GOFLAGS": " ".join(goflags), "GOCOVERDIR": counters}
    named = [
        *(["the environment's GOCOVERDIR"] if counters else []),
        *(word for word in goflags if measures(word)),
        *drawn.refused,
        *([f"'{python}' holds a quote"] if "'" in python else []),
    ]
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(sys, "executable", python)
        run = Path(scratch)
        if named:
            with pytest.raises(findings.RefusedError) as refused:
                measured.measure_go(drawn.command, env, run)
            assert str(refused.value).startswith(f"{named[0]}")
            return
        measured.measure_go(drawn.command, env, run)
        assert (run / "go").is_dir()
        assert env["GOCOVERDIR"] == str(run / "go")
    behind = env["GOFLAGS"].removeprefix(" ".join([*goflags, ""]))
    assert behind == (
        f"{measured.GO_COVER} \"-exec='{python}' -I '{ROOT}' go-test-exec\""
    )


TASK = st.text(st.characters(blacklist_categories=["Cs"]), max_size=8)


@given(TASK, TASK)
@example("test:unit", "test%3Aunit")
def test_two_tasks_are_never_one_directory(one: str, two: str) -> None:
    """The name comes back from it, and it takes no separator or colon."""
    named = measured.task_directory(one)
    assert urllib.parse.unquote(named) == one
    assert not {"/", ":", "\\"} & set(named)
    assert (named == measured.task_directory(two)) == (one == two)


@given(
    st.binary(max_size=8).filter(lambda name: not {0, 10, 47} & set(name)),
    st.sampled_from([0, 0, 0, 128]),
)
@example(b" spaced ", 0)
def test_the_root_is_the_path_git_names(name: bytes, status: int) -> None:
    """Every byte of it, or git's refusal."""
    with answering(lambda _: Answer(status, b"/t/" + name + b"\n", b"fatal: no")):
        if status:
            with pytest.raises(tracked.GitUnanswerableError, match="fatal: no"):
                measured.toplevel()
        else:
            assert os.fsencode(measured.toplevel()) == b"/t/" + name


COMMANDS = {
    "pytest": ["pytest", "-q"],
    "vitest": ["pnpm", "exec", "vitest"],
    "nextest": ["cargo", "nextest", "run", "--workspace"],
    "go test": ["go", "test", "./..."],
    "doc tests": ["cargo", "test", "--doc"],
    "none": ["make", "check"],
    "nothing": [],
}
PROVIDERS = {
    "one": "  vitest@4.1.12:\n  '@vitest/coverage-v8@4.1.12':\n",
    "no": "  vitest@4.1.12:\n",
}


@dataclass(frozen=True)
class Tree:
    """Where a command is run: what is tracked, the floor, what is set."""

    tracked: frozenset[str]
    lock: str
    floor: bool
    env: dict[str, str]
    # A run directory a first vitest run of the task already wrote into.
    again: bool

    def answer(self, call: Call, root: Path) -> Answer:
        """Answer git, ps, cargo and rustc for this tree.

        Returns:
            What each prints.

        """
        if call.program == "git":
            if "--show-toplevel" in call.argv:
                return Answer(out=f"{root}\n".encode())
            return git_lists.listed(call, self.tracked)
        if call.program == "rustc":
            return Answer(out=support.rustc_verbose().encode())
        if "metadata" in call.argv:
            return Answer(
                out=json.dumps({"target_directory": f"{root}/target"}).encode()
            )
        if "show-env" in call.argv:
            return Answer(out=b"export RUSTC_WRAPPER=/stub/wrapper\n")
        # `ps` lists no mise above, and `llvm-cov clean` has nothing to say.
        return Answer()


# The packed build's name; the run's directory and it are under the tree.
PACKED = "packed.tar.zst"
MANIFESTS = frozenset({"go.mod", "Cargo.toml", "pnpm-lock.yaml"})
TREES = st.builds(
    Tree,
    st.one_of(
        st.just(MANIFESTS),
        st.just(frozenset({"pnpm-lock.yaml"})),
        st.frozensets(st.sampled_from(sorted(MANIFESTS))),
    ),
    st.sampled_from([PROVIDERS["one"], PROVIDERS["one"], PROVIDERS["no"]]),
    st.sampled_from([True, True, False]),
    st.fixed_dictionaries(
        {
            "ORG_COVERAGE_RUN": st.sampled_from(["run", "run", "run", ""]),
            shard.VARIABLE: st.sampled_from(["", "", "", "1/1", "1/2", "2/1"]),
            shard.ARCHIVE: st.sampled_from(["", "", "", PACKED]),
            "MISE_TASK_NAME": st.sampled_from(["test:unit", "test:unit", ""]),
        },
        optional={
            "ORG_PLPGSQL_COVERAGE": st.sampled_from(["", "/kept"]),
            "GOFLAGS": st.sampled_from(["-mod=mod", "-mod=mod", "-cover"]),
            "GOCOVERDIR": st.sampled_from(["", "", "/elsewhere"]),
            "RUSTC_WRAPPER": st.sampled_from(["", "", "sccache"]),
            coverage_run.PLATFORM: st.sampled_from(["linux-x64", "windows-x64"]),
        },
    ),
    st.sampled_from([False, False, True]),
)
BEHIND = st.sampled_from([
    [],
    [],
    ["env", "A=1"],
    ["/usr/bin/env", "A=1", "B="],
    ["env", "GOFLAGS=-cover"],
    ["env", "env", "A=1"],
    ["env", "-i"],
    ["env", "A=1", "-u", "B"],
])


@dataclass(frozen=True)
class Became:
    """The command a call became, under what, and the go readers it started."""

    argv: list[str]
    env: dict[str, str]
    followed: list[Path]


SHARED = shard_runner.Handed(["runner", "share"], {"SHARE": "1"}, Path("/times"))


def measures_in(tree: Tree, env: dict[str, str]) -> bool:
    """Say whether a run in the tree is measured.

    Returns:
        True with a floor and a run, and on no platform but Linux x64.

    """
    platform = env.get(coverage_run.PLATFORM, "linux-x64")
    return tree.floor and bool(env.get("ORG_COVERAGE_RUN")) and platform == "linux-x64"


def is_shard(env: dict[str, str]) -> bool:
    """Say whether a command is handed its share.

    Returns:
        True for one of two, and for the whole where a build is named.

    """
    named = env.get(shard.VARIABLE)
    return named == "1/2" or (named == "1/1" and bool(env.get(shard.ARCHIVE)))


def refusals(tree: Tree, name: str, env: dict[str, str]) -> list[str]:
    """Name why a command is refused here, `env` its environment.

    Returns:
        The start of each refusal that holds.

    """
    sharded = is_shard(env)
    out: list[str] = []
    if env.get(shard.VARIABLE) == "2/1":
        out.append("ORG_SHARD='2/1' is not a shard")
    if not sharded and env.get(shard.ARCHIVE) and name != "nextest":
        out.append("is no `cargo nextest run`")
    if not measures_in(tree, env):
        return out
    if "Cargo.toml" in tree.tracked and name == "nextest" and env.get("RUSTC_WRAPPER"):
        out.append("the environment's RUSTC_WRAPPER is set")
    if "go.mod" in tree.tracked and env.get("GOCOVERDIR"):
        out.append("the environment's GOCOVERDIR is set")
    if "go.mod" in tree.tracked and env.get("GOFLAGS") == "-cover":
        out.append("-cover is in GOFLAGS")
    if (
        "pnpm-lock.yaml" in tree.tracked
        and name == "vitest"
        and not sharded
        and tree.lock == PROVIDERS["one"]
    ):
        if not env.get("MISE_TASK_NAME"):
            out.append("no task names this vitest run")
        elif tree.again:
            out.append("a second vitest run in the task test:unit")
    return out


def became(tree: Tree, root: Path, command: list[str]) -> Became | str:
    """Call the command in the tree, which ends in exec or in a refusal.

    Returns:
        What it became, or the refusal's words.

    """
    followed: list[Path] = []
    env = {k: str(root / v) if v in {"run", PACKED} else v for k, v in tree.env.items()}
    with (
        pytest.MonkeyPatch.context() as patched,
        answering(lambda call: tree.answer(call, root), **env) as tools,
    ):
        patched.chdir(root)
        patched.setattr(os, "execvpe", recorded)
        patched.setattr(measured, "follow_go", followed.append)
        patched.setattr(shard_runner, "share", lambda *_: SHARED)
        patched.setattr(shard_runner, "hold_build", lambda *_: None)
        patched.setattr(pytest_env, "python", lambda: VENV)
        try:
            status = launcher.ended(lambda: measured.main(command))
        except ExecdError as execd:
            return Became(execd.argv, execd.env, followed)
    return tools.err if status == 1 else f"ended {status}"


def held_command(
    argv: list[str], name: str, env: dict[str, str], leg: set[str]
) -> None:
    """Hold what was run to its runner: measured, packed, or as it was."""
    if name == "pytest":
        assert argv[0] == VENV
        assert any(word.startswith("--rcfile=") for word in argv) == ("run" in leg)
    elif name == "nextest":
        packed = "archive" if env.get(shard.ARCHIVE) else "run"
        assert argv[:3] == ["cargo", "nextest", packed]
    elif name == "vitest":
        assert ("--coverage.enabled=true" in argv) == ("vitest" in leg)
    elif name == "nothing":
        # An `env` with values and no command is the command itself.
        assert argv[0].endswith("env")
        assert all("=" in word for word in argv[1:])
    else:
        assert argv == COMMANDS[name]


def legs_of(tree: Tree, name: str, env: dict[str, str]) -> set[str]:
    """Say what of a command is measured: `run` for any, then each leg.

    Returns:
        The names.

    """
    if not measures_in(tree, env):
        return set()
    holds = {
        "run": True,
        "go": "go.mod" in tree.tracked,
        "rust": "Cargo.toml" in tree.tracked and name == "nextest",
        "vitest": "pnpm-lock.yaml" in tree.tracked and tree.lock == PROVIDERS["one"],
    }
    return {leg for leg, held in holds.items() if held}


# A tree every leg measures, in a run of a task's.
WHOLE = Tree(
    MANIFESTS,
    PROVIDERS["one"],
    floor=True,
    env={
        "ORG_COVERAGE_RUN": "run",
        shard.VARIABLE: "",
        shard.ARCHIVE: "",
        "MISE_TASK_NAME": "test:unit",
    },
    again=False,
)
WRAPPED = replace(WHOLE, env=WHOLE.env | {"RUSTC_WRAPPER": "sccache"})
ELSEWHERE = replace(WHOLE, env=WHOLE.env | {coverage_run.PLATFORM: "windows-x64"})


@given(TREES, BEHIND, st.sampled_from([*COMMANDS]))
@example(WHOLE, [], "nextest")
@example(WRAPPED, [], "nextest")
@example(ELSEWHERE, [], "nextest")
@example(WHOLE, [], "vitest")
@example(replace(WHOLE, again=True), [], "vitest")
@example(replace(WHOLE, env=WHOLE.env | {"MISE_TASK_NAME": ""}), [], "vitest")
@example(WHOLE, ["env", "A=1"], "nothing")
def test_a_command_is_measured_refused_or_left_as_it_is(
    tree: Tree, behind: list[str], name: str
) -> None:
    """By the runner it starts, the floor, the platform, the run and what is set."""
    # No command line at all is the parser's to refuse, below.
    assume(behind or name != "nothing")
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch).resolve()
        (root / "pnpm-lock.yaml").write_text(tree.lock)
        if tree.floor:
            (root / ".coverage-floor").write_text("")
        if tree.again:
            (root / "run" / "typescript" / "test%3Aunit").mkdir(parents=True)
        done = became(tree, root, [*behind, *COMMANDS[name]])
    given_env = dict(word.split("=", 1) for word in behind if "=" in word)
    env = tree.env | given_env
    why = refusals(tree, name, env)
    if any(word.startswith("-") for word in behind):
        why = ["is an option of the test command's env"]
    if isinstance(done, str):
        assert any(said in done for said in why), (why, done)
        return
    assert why == []
    leg = legs_of(tree, name, env)
    sharded = is_shard(env)
    assert done.followed == ([Path("/times")] if sharded else [])
    if sharded:
        assert done.argv == SHARED.command
        assert done.env["SHARE"] == "1"
    else:
        held_command(done.argv, name, env, leg)
    held_environment(done.env, env, leg, root / "run")


@given(TREES)
def test_no_command_is_a_usage_error_in_any_tree(tree: Tree) -> None:
    """The parser's words and status, and nothing asked of the tree."""
    with (
        answering(lambda _: Answer(), **tree.env) as tools,
        pytest.raises(SystemExit) as ended,
    ):
        measured.main([])
    assert ended.value.code == support.USAGE
    assert "belt measured: error: no command" in tools.err
    assert tools.calls == []


def held_environment(
    got: dict[str, str], env: dict[str, str], leg: set[str], run: Path
) -> None:
    """Hold what a command runs under: what was set, and each leg's own."""
    assert got.items() >= (NO_DEBUG | INCREMENTAL | NO_REPOSITORY).items()
    merged = {"GOFLAGS", "GOCOVERDIR", "RUSTC_WRAPPER", "ORG_PLPGSQL_COVERAGE"}
    for name in env.keys() - merged - {coverage_run.VARIABLE, shard.ARCHIVE}:
        assert got[name] == env[name]
    archive = str(run.parent / PACKED) if env[shard.ARCHIVE] else ""
    assert got[shard.ARCHIVE] == archive
    assert (measured.GO_COVER in got.get("GOFLAGS", "")) == ("go" in leg)
    assert got.get("GOFLAGS", "").startswith(env.get("GOFLAGS", ""))
    assert (got.get("GOCOVERDIR") == str(run / "go")) == ("go" in leg)
    assert (got.get("RUSTC_WRAPPER") == "/stub/wrapper") == ("rust" in leg)
    reports = str(run / "plpgsql-coverage") if "run" in leg else ""
    kept = env.get("ORG_PLPGSQL_COVERAGE") or reports
    assert got.get("ORG_PLPGSQL_COVERAGE", "") == kept
