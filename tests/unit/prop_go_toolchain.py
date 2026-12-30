"""go_toolchain.py's two answers, whatever go and the tool say.

The properties of `test_go_toolchain.py`'s fixed rows (#3666). `go` answers
in this process (tests/support/answering.py) and the lazy tool is had or
refused as drawn (belt/lazy_tools.py's own rows hold how):

- T: a release is its numbers, a missing patch 0, whatever follows them;
  text that opens with no release is none.
- V: a tool is given back exactly when the build in hand, or the one made
  after the one rebuild, carries a whole release at least as new as the
  running go, which names its root and its version; it is built again
  exactly when the first is not; and every other ending is
  `GoRefusedError`, never another exception, whatever bytes go prints
  and however it ends.

`build_info` and `decode` are held by `release/prop_check_go_stamps.py`.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, go_toolchain, lazy_tools
from tests.support import git_lists
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome

Release = tuple[int, int, int | None]
PART = st.integers(0, 40)
RELEASE: st.SearchStrategy[Release] = st.tuples(
    st.integers(1, 2), PART, st.none() | PART
)
# What follows the numbers where the spelling is no release whole: a
# candidate's, an experiment's, or anything.
SUFFIX = st.sampled_from(["rc1", " X:loopvar", "-custom", ".", "x"])
NOT_TEXT = b"\xff\xfe"
WORDS = ["words"]


def spelled(release: Release) -> str:
    """Spell a release as `go version` does.

    Returns:
        The spelling.

    """
    major, minor, patch = release
    return f"go{major}.{minor}" + ("" if patch is None else f".{patch}")


def numbers(release: Release) -> tuple[int, int, int]:
    """Read a release's numbers.

    Returns:
        The three, a missing patch as 0.

    """
    major, minor, patch = release
    return major, minor, patch or 0


@given(RELEASE, st.just("") | SUFFIX)
def test_a_release_is_its_numbers(release: Release, suffix: str) -> None:
    """Whatever follows them."""
    assert go_toolchain.release(spelled(release) + suffix) == numbers(release)


@given(st.text(max_size=12) | st.sampled_from(["go", "go1", "go1.", "devel go1.28"]))
@example("go1.²")
@example("go1.٣")
@example("go1." + "9" * 5000)
@example("go1.27.12345678901")
def test_other_text_is_no_release(text: str) -> None:
    """None, and never an exception: `int()` refuses more digits than 4300."""
    opened = go_toolchain.release(text)
    assert opened is None or text.startswith(f"go{opened[0]}.")


@dataclass(frozen=True)
class Build:
    """One build of the tool, as `go version -m -json` answers for it."""

    status: int
    # The Go it was made with; None where the report says none.
    release: Release | None
    suffix: str
    # Bytes printed in the report's place.
    noise: bytes | None

    def answer(self) -> Answer:
        """Answer for this build.

        Returns:
            go's status and what it prints.

        """
        if self.noise is not None:
            return Answer(self.status, self.noise)
        made = "" if self.release is None else spelled(self.release) + self.suffix
        return Answer(self.status, json.dumps({"GoVersion": made}).encode())

    def unfit(self, running: Release) -> str:
        """Say why it cannot read what the running go writes.

        Returns:
            The refusal's words; none for a release whole, at least as new.

        """
        if self.status or self.noise is not None or not self.release or self.suffix:
            return "/bin/gomu carries no Go build information —"
        if numbers(self.release) >= numbers(running):
            return ""
        than = f"older than the {spelled(running)} it runs under"
        return f"/bin/gomu was built with {spelled(self.release)}, {than} —"


BUILD = st.builds(
    Build,
    status=st.sampled_from([0, 0, 0, 1, 2, -9]),
    release=st.none() | RELEASE,
    suffix=st.just("") | SUFFIX,
    noise=st.none() | st.none() | st.binary(max_size=20),
)


@dataclass
class Machine:
    """A go, and a tool mise has or does not, rebuilt when it is asked to."""

    goroot: str
    running: Release
    builds: tuple[Build, Build]
    # Whether the tool is had before the rebuild, and after it.
    had: tuple[bool, bool]
    # What go answers for its root, and for its version, where it names none.
    rootless: Answer | None
    unversioned: Answer | None
    rebuilt: int = 0

    def answer(self, call: Call) -> Answer:
        """Answer for go.

        Returns:
            Its root, its version, or the tool's build. git tracks the
            environment's file, where the remedy asks.

        """
        if call.program == "git":
            return git_lists.holds(call, tracked=True)
        if call.argv[1:] == ["env", "GOROOT"]:
            return self.rootless or Answer(out=f"{self.goroot}\n".encode())
        if call.argv[1:] == ["env", "GOVERSION"]:
            running = f"{spelled(self.running)}\n".encode()
            return self.unversioned or Answer(out=running)
        assert call.argv[1:] == ["version", "-m", "-json", "/bin/gomu"]
        return self.builds[min(self.rebuilt, 1)].answer()

    def tool(self, name: str) -> str:
        """Have the tool, or refuse.

        Returns:
            Its path.

        Raises:
            findings.RefusedError: it cannot be had.

        """
        if self.had[min(self.rebuilt, 1)]:
            return f"/bin/{name}"
        raise findings.RefusedError("no tool", WORDS)

    def install(self, name: str, *, force: bool) -> None:
        """Build it again."""
        assert (name, force) == ("gomu", True)
        self.rebuilt += 1


# What go answers in place of a value: nothing, no text, or a status that says
# the value beside it is none.
SILENT = st.sampled_from([
    *[None] * 9,
    Answer(),
    Answer(0, b"\n"),
    Answer(0, NOT_TEXT),
    Answer(2),
    Answer(2, b"/usr\n"),
])


@given(
    running=RELEASE,
    builds=st.tuples(BUILD, BUILD),
    had=st.tuples(st.sampled_from([True, True, False]), st.booleans()),
    present=st.sampled_from([True, True, True, False]),
    silent=st.tuples(SILENT, SILENT),
)
@example(
    running=(1, 27, 4),
    builds=(Build(0, (1, 27, 4), "", None),) * 2,
    had=(True, True),
    present=True,
    silent=(Answer(), None),
)
def test_the_tool_is_one_the_running_go_can_feed(
    *,
    running: Release,
    builds: tuple[Build, Build],
    had: tuple[bool, bool],
    present: bool,
    silent: tuple[Answer | None, Answer | None],
) -> None:
    """The build in hand, the one rebuild, or the refusal that says which."""
    with (
        tempfile.TemporaryDirectory() as goroot,
        pytest.MonkeyPatch.context() as patched,
    ):
        if present:
            (Path(goroot) / "bin").mkdir()
            (Path(goroot) / "bin" / "go").touch(0o755)
        machine = Machine(goroot, running, builds, had, *silent)
        patched.setattr(lazy_tools, "tool", machine.tool)
        patched.setattr(lazy_tools, "install", machine.install)
        with answering(machine.answer, PATH="/none"):
            got = outcome(lambda: go_toolchain.toolchain("gomu"))
        why = [build.unfit(running) for build in builds]
        named = silent == (None, None) and present
        if isinstance(got, go_toolchain.Toolchain):
            assert had[0]
            assert named
            assert not why[machine.rebuilt]
            assert (got.go, got.binary) == (f"{goroot}/bin/go", "/bin/gomu")
            assert got.env["PATH"].startswith(f"{goroot}/bin:")
        else:
            assert isinstance(got, go_toolchain.GoRefusedError)
            if had[0] and silent[0]:
                assert str(got).startswith("go env GOROOT ")
            elif had[0] and not present:
                assert str(got) == f"go resolves to None, not {goroot}/bin/go"
            elif had[0] and silent[1]:
                assert str(got).startswith("go env GOVERSION ")
            elif had[0] and had[1]:
                assert all(why)
                assert str(got) == why[1]
                assert got.detail[0] == go_toolchain.REBUILD
            else:
                assert (str(got), got.detail) == ("no tool", tuple(WORDS))
    assert machine.rebuilt == int(had[0] and named and bool(why[0]))
