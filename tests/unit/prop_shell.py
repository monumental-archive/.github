"""shell.py's two lists and its verdict, on trees and tools nobody wrote.

The properties of `test_shell.py`'s fixed rows (#3658):

- Invariance (V): `disables` names exactly the lines whose comment is a
  shellcheck directive with a `disable=` in it, wherever it stands among
  its other keys; the same text in a string or a here-document is none,
  and a script shfmt cannot parse has none.
- Refusal (R): `shell_files` is the names shfmt printed, any bytes a
  file name can hold among them, and a shfmt that fails is a refusal
  with its status, never a traceback.
- Invariance (V): `lint` is red exactly when a check is: a tracked
  `.shellcheckrc`, shfmt's status, a directive, shellcheck's status; and
  `fix` ends with shfmt's.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import errno
import functools
import os

from hypothesis import example, given
from hypothesis import strategies as st

from belt import shell
from tests.support import trees
from tests.support.answering import Answer, Call, answering, started
from tests.support.ended import ended

LINT = "lint:shell"
# The keys a directive may name beside its `disable=`.
KEYS = st.lists(st.sampled_from(["shell=bash", "source=/dev/null"]), max_size=2)
DIRECTIVE = st.builds(
    lambda pad, before, code: (
        f"#{pad}shellcheck {' '.join([*before, f'disable={code}'])}"
    ),
    st.sampled_from(["", " ", "\t"]),
    KEYS,
    st.sampled_from(["SC2086", "all", ""]),
)
DISABLING = st.one_of(
    DIRECTIVE,
    DIRECTIVE.map(lambda said: f"echo a {said}"),
    DIRECTIVE.map(lambda said: f"if true; then {said}\n  :\nfi"),
)
PASSED = st.one_of(
    st.sampled_from([
        "",
        "echo ok",
        "# shellcheck shell=bash",
        "# disable=SC2086",
        "# see shellcheck disable=SC2086",
        "echo '\f\x85\u2028\r'",
    ]),
    DIRECTIVE.map(lambda said: f"echo '{said}'"),
    DIRECTIVE.map(lambda said: f"cat << 'EOF'\n{said}\nEOF"),
)
PART = st.one_of(
    DISABLING.map(lambda text: (text, True)), PASSED.map(lambda text: (text, False))
)


@given(parts=st.lists(PART, max_size=6), broken=st.booleans())
@example(parts=[("# shellcheck shell=bash disable=SC2086", True)], broken=False)
@example(parts=[("# shellcheck disable=SC2086", True)], broken=True)
def test_exactly_the_directives_that_disable(
    *, parts: list[tuple[str, bool]], broken: bool
) -> None:
    """Each by its line, and none of a script shfmt cannot parse."""
    lines = ["#!/bin/bash"]
    expected: list[int] = []
    for text, disabling in parts:
        if disabling:
            expected.append(len(lines) + 1)
        lines += text.split("\n")
    if broken:
        lines.append("if")
        expected = []
    assert shell.disables("\n".join([*lines, ""]).encode(), "a.sh") == expected


NAME = st.binary(min_size=1, max_size=8).filter(lambda name: 0 not in name)


@given(
    st.lists(NAME, max_size=4),
    st.none() | st.integers(0, 255),
    st.lists(st.just("a.sh")),
)
@example([b"a\xff.sh", b"a\nb\r"], 0, ["a.sh"])
@example([], 2, ["a.sh"])
@example([b"a"], 2, [])
@example([], None, ["a.sh"])
def test_the_names_shfmt_prints_or_its_refusal(
    names: list[bytes], status: int | None, files: list[str]
) -> None:
    """As file names decode, in its order; nothing asked of no file.

    No status is a shfmt that is not there to start.
    """
    printed = b"".join(name + b"\0" for name in names)
    found: list[str] = []

    def answer(_: Call) -> Answer:
        if status is None:
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT))
        return Answer(status, printed, b"why\n")

    with answering(answer) as tools:
        ran = ended(LINT, lambda: found.extend(shell.shell_files(files)))
    assert [call.argv for call in tools.calls] == (
        [["shfmt", "--find=0", *files]] if files else []
    )
    if not files:
        assert (ran.status, found) == (0, [])
    elif status is None:
        said = [f"{LINT}: shfmt: No such file or directory"]
        assert (ran.status, ran.err.splitlines()) == (127, said)
    elif status:
        said = [f"{LINT}: shfmt: could not name the shell files:", "  why"]
        assert (ran.status, ran.err.splitlines()) == (status, said)
    else:
        assert (ran.status, found) == (0, [os.fsdecode(name) for name in names])


DISABLED = b"# shellcheck disable=SC1\n"


@functools.cache
def parsed(argv: tuple[str, ...], script: bytes) -> Answer:
    """Have the real shfmt parse a script, once for each it is asked.

    Returns:
        Its answer.

    """
    return started(Call([*argv], dict(os.environ), stdin=script))


@given(
    st.sampled_from(["lint", "fix"]),
    st.fixed_dictionaries({
        "shfmt": st.integers(0, 255),
        "shellcheck": st.integers(0, 255),
    }),
    st.lists(st.booleans(), max_size=3),
    st.sets(st.sampled_from([".shellcheckrc", "sub/.shellcheckrc"])),
)
@example("lint", {"shfmt": 0, "shellcheck": 0}, [False], set())
@example("lint", {"shfmt": 0, "shellcheck": 0}, [True], set())
@example("fix", {"shfmt": 3, "shellcheck": 0}, [True], set())
def test_red_exactly_where_a_check_is(
    mode: str, statuses: dict[str, int], scripts: list[bool], own: set[str]
) -> None:
    """Every check says what it found, whatever another did."""
    files = {
        f"{at}.sh": DISABLED if disabling else b":\n"
        for at, disabling in enumerate(scripts)
    }

    def answer(call: Call) -> Answer:
        if "--find=0" in call.argv:
            return Answer(out="".join(f"{name}\0" for name in files).encode())
        if "--to-json" in call.argv:
            assert isinstance(call.stdin, bytes)
            return parsed(tuple(call.argv), call.stdin)
        assert call.argv[-len(files) :] == [*files]
        return Answer(statuses[call.program])

    with (
        trees.standing({**files, **dict.fromkeys(own, "")}),
        answering(answer, real=["git"]),
    ):
        ran = ended(LINT, lambda: shell.main([mode]))
    if not files:
        assert ran == (0, f"{LINT}: no shell tracked, skipped\n", "")
    elif mode == "fix":
        assert ran == (statuses["shfmt"], "", "")
    else:
        red = [
            bool(own),
            statuses["shfmt"] != 0,
            any(scripts),
            statuses["shellcheck"] != 0,
        ]
        assert ran.status == int(any(red))
        assert ("a repo must not track its own" in ran.err) == red[0]
        assert ("run fix:shell" in ran.err) == red[1]
        assert [
            f"{LINT}: {name}:1: {shell.DISABLE}" in ran.err for name in files
        ] == scripts
        assert (f"{len(files)} script(s) formatted and linted" in ran.out) != any(red)
