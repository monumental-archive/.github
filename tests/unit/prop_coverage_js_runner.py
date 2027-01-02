"""coverage_js_runner.py's readers, on lockfiles and commands nobody wrote.

The properties of `test_coverage_js_runner.py`'s fixed rows (#1548),
over generated lockfile entries and `measured` command lines:

- Invariance (V): `providers` names exactly the vitest coverage
  providers a lockfile's entries carry, bare or quoted and in any
  order, and nothing for a package whose name only begins like one.
- Invariance (V): `provider` answers with the one provider pinned beside
  vitest, `none`, `both`, or nothing for a tree with no vitest (#3662).
- Invariance (V): the run shard_runner.runner reads off a command keeps,
  through `measured_run`, every word behind any launcher it knows, in
  order, `run` inserted only where there is no subcommand, and the
  coverage flags after its options: before any `--`, or last (#2105,
  #4037).
- Refusal (R): a run that carries a `--coverage` option of its own is
  refused by the first it carries, and by no other option (#3662).
- Refusal (R): vitest behind any other command, or no vitest at all, is
  read as no vitest run: never one the leg would measure.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import coverage_js_runner as cj
from belt import findings, shard_runner
from tests.support import git_lists
from tests.support.answering import answering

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


# Every answer git has to whether the lockfile is tracked, and its bytes.
@given(
    drawn=lockfile(),
    vitest=st.booleans(),
    untracked=st.sampled_from([0, 0, 0, 1]),
    tail=st.sampled_from([b"", b"\xff"]),
)
def test_the_provider_pinned_beside_vitest(
    *,
    drawn: tuple[str, set[str]],
    vitest: bool,
    untracked: int,
    tail: bytes,
) -> None:
    """Named, or `none` or `both`; None with no vitest or no lockfile."""
    text, found = drawn
    entry = "  vitest@4.1.12:\n" if vitest else ""
    pinned = vitest or any(
        line.strip(" '").startswith("vitest@") for line in text.split("\n")
    )
    with (
        tempfile.TemporaryDirectory() as scratch,
        contextlib.chdir(scratch),
        answering(lambda call: git_lists.holds(call, tracked=not untracked)),
    ):
        Path("pnpm-lock.yaml").write_bytes((text + entry).encode() + tail)
        if tail and not untracked:
            with pytest.raises(findings.RefusedError, match="not UTF-8") as refused:
                cj.provider()
            assert refused.value.subject == "pnpm-lock.yaml"
            return
        got = cj.provider()
    one = {0: "none", 2: "both"}.get(len(found)) or next(iter(found))
    assert got == (one if pinned and not untracked else None)


BINARY = st.sampled_from(["vitest", "node_modules/.bin/vitest", "./x/vitest"])


# Words after vitest: file filters and options, never a subcommand.
def not_subcommand(word: str) -> bool:
    """Say whether a word is not a vitest subcommand.

    Returns:
        True for a file filter or an option.

    """
    return word not in shard_runner.SUBCOMMANDS


OPTION = st.from_regex(r"--?[a-z][a-z.=-]{0,8}", fullmatch=True)
MEASURING = st.sampled_from([
    "--coverage",
    "--coverage=true",
    "--coverage.enabled",
    "--coverage.provider=v8",
])
ARGS = st.lists(
    st.one_of(WORD.filter(not_subcommand), OPTION, OPTION, MEASURING), max_size=4
)
# Names after the `--` that ends the options, or no such word.
NAMES = st.just(list[str]()) | st.lists(WORD, max_size=2).map(lambda w: ["--", *w])
# `run` given, or no subcommand at all.
RUN: list[str] = ["run"]
NONE: list[str] = []
SUBCOMMAND = (RUN, NONE)


# Known launchers measured; any other command left as it is.
@given(
    st.sampled_from(shard_runner.LAUNCHERS),
    BINARY,
    st.sampled_from(SUBCOMMAND),
    ARGS,
    NAMES,
)
def test_a_known_launcher_keeps_its_words(
    launcher: tuple[str, ...],
    binary: str,
    run: list[str],
    args: list[str],
    names: list[str],
) -> None:
    """Every word kept in order, `run` once, the flags added, or refused."""
    head = [*launcher, binary]
    given_words = [*run, *args]
    rest = given_words if given_words[:1] == ["run"] else ["run", *given_words]
    vitest = shard_runner.runner([*head, *given_words, *names])
    if vitest is None:
        pytest.fail("a vitest run behind a known launcher went unmeasured")
    assert vitest.name == "vitest"
    own = [word for word in args if word.startswith("--coverage")]
    if own:
        with pytest.raises(findings.RefusedError) as refused:
            cj.measured_run("v8", "/d", vitest)
        assert str(refused.value).startswith(f"{own[0]} is on the vitest run")
        return
    got = cj.measured_run("v8", "/d", vitest)
    assert got[: len(head)] == head
    assert got[len(head) : len(head) + len(rest)] == rest
    after = len(got) - len(names)
    assert got[after:] == names
    tail = got[len(head) + len(rest) : after]
    # The enabling flag, the provider, the two reporters, the directory.
    assert len(tail) == 5
    assert all(w.startswith("--coverage.") for w in tail), tail


@given(st.sampled_from(["sudo", "env", "time", "bunx", "nice"]), BINARY, ARGS)
def test_an_unknown_launcher_is_unchanged(
    prefix: str, binary: str, args: list[str]
) -> None:
    """Never measured, so the leg's report names the remedy."""
    read = shard_runner.runner([prefix, binary, *args])
    assert read is None or read.name != "vitest"


@given(ARGS)
def test_no_vitest_is_unchanged(args: list[str]) -> None:
    """A command naming no vitest is not the leg's."""
    read = shard_runner.runner(["sh", *(a for a in args if a != "vitest")])
    assert read is None or read.name != "vitest"
