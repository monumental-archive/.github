"""pinned.py, on any PATH and any answer of mise's (#3681).

- Tool (T): a tool is the first executable of its name on PATH, and is
  refused where there is none, or where the tree tracks no file for its
  environment, whatever PATH holds.
- Named (N): a toolchain's command is the path mise names with status 0,
  and is refused, with mise's own words, at every other answer; another
  tree is held to the same.
- Asked (A): a mise that is not on PATH, or cannot be started, is a refusal.
- Spelled (S): a command's own words are never changed, its program alone.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, pinned
from tests.support import git_lists
from tests.support.answering import Answer, answering

if TYPE_CHECKING:
    from tests.support import standins

# What an entry of PATH is: not there, a file, a directory without the tool,
# one whose file of its name does not run, and one that holds it.
ENTRY = st.sampled_from(["missing", "file", "empty", "blocked", "holds"])
PATHS = st.lists(ENTRY, max_size=4)
SAYS = "#!/bin/sh\necho /pin/cargo\n"


def path_of(
    made: str, entries: list[str], name: str, program: Path | None = None
) -> str:
    """Make a PATH of these entries, `program` or an empty file the tool.

    Returns:
        The PATH.

    """
    paths: list[str] = []
    for at, entry in enumerate(entries):
        here = Path(made) / str(at)
        paths.append(str(here))
        if entry == "file":
            here.touch()
        elif entry != "missing":
            here.mkdir()
        if entry == "blocked":
            (here / name).touch(mode=0o644)
        elif entry == "holds" and program:
            (here / name).hardlink_to(program)
        elif entry == "holds":
            (here / name).touch(mode=0o755)
    return os.pathsep.join(paths)


@given(
    entries=PATHS,
    environment=st.sampled_from(["", "pypi", "rust"]),
    tracks=st.booleans(),
)
def test_a_tool_is_the_first_on_path_or_refused(
    entries: list[str], environment: str, *, tracks: bool
) -> None:
    """T."""
    tool = pinned.tool  # the stand-in names every tool by its name
    with tempfile.TemporaryDirectory() as made:
        path = path_of(made, entries, "gh")
        with answering(lambda call: git_lists.holds(call, tracked=tracks), PATH=path):
            refused = pinned.missing("gh", lambda name: tool(name, environment))
            if "holds" in entries and (tracks or not environment):
                first = Path(made) / str(entries.index("holds")) / "gh"
                assert (tool("gh", environment), refused) == (str(first), [])
                return
    [why] = refused
    lacks = f"gh is of the {environment} environment, which this tree lacks"
    listed = tracks or not environment
    assert str(why) == ("gh is not on PATH" if listed else lacks)


@given(PATHS)
@example(["empty", "file"])
@example(["blocked"])
def test_a_mise_that_cannot_be_started_is_refused(
    store: standins.Store, entries: list[str]
) -> None:
    """A, by the system's own start."""
    with tempfile.TemporaryDirectory() as made:
        program = store.plant(Path(made) / "program", SAYS)
        env = {"PATH": path_of(made, entries, "mise", program)}
        if "holds" in entries:
            assert pinned.path_of(pinned.which("cargo", env)) == "/pin/cargo"
            return
        with pytest.raises(findings.RefusedError):
            pinned.which("cargo", env)


# A word the system takes in a command: no NUL.
WORD = st.text(st.characters(codec="utf-8", exclude_characters="\0"), max_size=6)
COMMAND = st.sampled_from(sorted(pinned.TOOLCHAINS)) | WORD
ANSWER = st.builds(
    Answer,
    st.sampled_from([0, 1]) | st.integers(-64, 255),
    st.sampled_from([b"/pin/cargo\n", b"", b"\n"]) | st.binary(max_size=8),
    st.sampled_from([b"mise ERROR no\n"]) | st.binary(max_size=8),
)


def named_by(answer: Answer) -> str | None:
    """Say what path an answer of mise's names.

    Returns:
        The path, "" for none; None where it is no path.

    """
    if answer.status:
        return ""
    try:
        path = decoded.load_text(answer.out).strip()
    except decoded.UndecodableError:
        return None
    return None if "\0" in path else path and str(Path(path))


@given(COMMAND, st.sampled_from(["", "rust@1.99.1"]), ANSWER)
@example("cargo", "", Answer(0, b"", b""))
@example("cargo", "", Answer(0, b"/pin/\xff\n", b""))
@example("cargo", "rust@1.99.1", Answer(1, b"", b"\xff"))
def test_a_toolchain_is_what_mise_names_or_refused(
    command: str, pin: str, answer: Answer
) -> None:
    """N, for the tree here and for another."""
    want = named_by(answer)
    with answering(lambda _: answer) as tools:
        if want:
            assert pinned.named(command, pin) == want
            pinned.held(command, Path("other"), {}, "v1")
        else:
            with pytest.raises(findings.RefusedError) as refused:
                pinned.named(command, pin)
            if want is None:
                assert refused.value.subject == "mise"
            else:
                words = tuple(decoded.lines(decoded.shown_text(answer.err)))
                assert refused.value.detail[: len(words)] == words
            if command in pinned.TOOLCHAINS:
                with pytest.raises(findings.RefusedError):
                    pinned.held(command, Path("other"), {}, "v1")
            else:
                pinned.held(command, Path("other"), {}, "v1")
    asked = [call.argv[-1 if "--tool" not in call.argv else -3] for call in tools.calls]
    assert asked == [command] * (1 + (command in pinned.TOOLCHAINS))


@given(COMMAND, st.lists(WORD, max_size=3))
def test_a_commands_program_alone_is_changed(program: str, words: list[str]) -> None:
    """S."""
    argv = [program, *words]
    with (
        answering(lambda call: Answer(out=f"/pin/{call.argv[-1]}\n".encode())),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(pinned, "toolchain", pinned.named)
        resolved = pinned.resolved(argv)
    known = program in pinned.TOOLCHAINS
    assert resolved == [f"/pin/{program}" if known else program, *words]
    assert argv == [program, *words]
    if known:
        assert pinned.spelled(resolved) == " ".join(argv)
