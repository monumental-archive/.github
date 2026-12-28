"""coverage_js_runner.py's readers, on lockfiles and commands nobody wrote.

The properties of `test_coverage_js_runner.py`'s fixed rows (#1548),
over generated lockfile entries and `measured` command lines:

- Invariance (V): `providers` names exactly the vitest coverage
  providers a lockfile's entries carry, bare or quoted and in any
  order, and nothing for a package whose name only begins like one.
- Invariance (V): the run shard_runner.runner reads off a command keeps,
  through `measured_run`, every word behind any launcher it knows, in
  order, `run` inserted only where there is no subcommand, and the
  coverage flags last (#2105). `env` and any assignments in front of the
  launcher are kept too, and the run read is the same one (#3609).
- Refusal (R): vitest behind any other command, an `env` with an option
  among them, or no vitest at all, is read as no vitest run: never one
  the leg would measure.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import coverage_js_runner as cj
from belt import shard_runner

VERSION = st.from_regex(r"[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,2}", fullmatch=True)
# pnpm's two spellings of an entry, for a package at a version.
SPELLINGS = ("  {name}@{version}:", "  '{name}@{version}':")
PACKAGE = st.sampled_from([
    "@vitest/coverage-v8",
    "@vitest/coverage-istanbul",
    "@vitest/coverage-v8x",
    "vitest",
    "left-pad",
])
WORD = st.from_regex(r"[a-z][a-z0-9.=-]{0,8}", fullmatch=True)


def draw_lockfile(draw: st.DrawFn) -> tuple[str, set[str]]:
    """Draw lockfile lines naming packages.

    Returns:
        The text and the providers it carries.

    """
    lines, expected = [], set()
    for _ in range(draw(st.integers(0, 6))):
        name = draw(PACKAGE)
        lines.append(
            draw(st.sampled_from(SPELLINGS)).format(name=name, version=draw(VERSION))
        )
        if name in {"@vitest/coverage-v8", "@vitest/coverage-istanbul"}:
            expected.add(name.rsplit("-", 1)[-1])
    return "\n".join(lines) + "\n", expected


lockfile = st.composite(draw_lockfile)


# Either spelling, every order.
@given(lockfile())
@example(("  '@vitest/coverage-v8x@4.1.12':\n", set()))
def test_exactly_the_providers_named(drawn: tuple[str, set[str]]) -> None:
    """v8 and istanbul as the entries carry them, nothing else."""
    text, expected = drawn
    assert cj.providers(text) == expected


BINARY = st.sampled_from(["vitest", "node_modules/.bin/vitest", "./x/vitest"])


# Words after vitest: file filters and options, never a subcommand or a
# coverage flag (WORD starts with a letter).
def not_subcommand(word: str) -> bool:
    """Say whether a word is not a vitest subcommand.

    Returns:
        True for a file filter or an option.

    """
    return word not in shard_runner.SUBCOMMANDS


ARGS = st.lists(WORD.filter(not_subcommand), max_size=4)
# `run` given, or no subcommand at all.
RUN: list[str] = ["run"]
NONE: list[str] = []
SUBCOMMAND = (RUN, NONE)
# `NAME=value` as `env` takes it, the value any text one argument can hold.
ASSIGNMENT = st.builds(
    "{}={}".format,
    st.from_regex(r"[A-Za-z_][A-Za-z0-9_]{0,8}", fullmatch=True),
    st.text(st.characters(exclude_characters="\0", codec="utf-8"), max_size=8),
)
# What stands in front of the launcher: nothing, or `env` and its assignments.
BEFORE = st.one_of(
    st.just(NONE),
    st.lists(ASSIGNMENT, max_size=3).map(lambda assigned: ["env", *assigned]),
)


# Known launchers measured; any other command left as it is.
@given(
    BEFORE,
    st.sampled_from(shard_runner.LAUNCHERS),
    BINARY,
    st.sampled_from(SUBCOMMAND),
    ARGS,
)
def test_a_known_launcher_keeps_its_words(
    before: list[str],
    launcher: tuple[str, ...],
    binary: str,
    run: list[str],
    args: list[str],
) -> None:
    """Every word kept in order, `run` once, the flags appended."""
    head = [*before, *launcher, binary]
    given_words = [*run, *args]
    rest = given_words if given_words[:1] == ["run"] else ["run", *given_words]
    vitest = shard_runner.runner([*head, *given_words])
    if vitest is None:
        pytest.fail("a vitest run behind a known launcher went unmeasured")
    alone = shard_runner.runner([*launcher, binary, *given_words])
    assert alone == shard_runner.Run("vitest", [*launcher, binary], vitest.rest)
    assert vitest.name == "vitest"
    got = cj.measured_run("v8", "/d", vitest)
    assert got[: len(head)] == head
    assert got[len(head) : len(head) + len(rest)] == rest
    tail = got[len(head) + len(rest) :]
    # The enabling flag, the provider, the two reporters, the directory.
    assert len(tail) == 5
    assert all(w.startswith("--coverage.") for w in tail), tail


@given(
    st.sampled_from(["sudo", "env -i", "env -u A", "time", "bunx", "nice"]),
    BINARY,
    ARGS,
)
def test_an_unknown_launcher_is_unchanged(
    prefix: str, binary: str, args: list[str]
) -> None:
    """Never measured, so the leg's report names the remedy."""
    read = shard_runner.runner([*prefix.split(), binary, *args])
    assert read is None or read.name != "vitest"


@given(ARGS)
def test_no_vitest_is_unchanged(args: list[str]) -> None:
    """A command naming no vitest is not the leg's."""
    read = shard_runner.runner(["sh", *(a for a in args if a != "vitest")])
    assert read is None or read.name != "vitest"
