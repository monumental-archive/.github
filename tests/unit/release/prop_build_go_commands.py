"""build_go_commands.py, the go-binary build, on any package graph.

The properties of `test_build_go_commands.py`'s fixed rows (#1556),
over generated `go list` output and statuses. `go` is answered in process
(tests/support/answering.py): `list` prints the row's main packages,
`build -o OUT PKG` writes OUT.

- V: a module with no main package is refused, and two sharing a last
  path element are, by that element, whatever order `go list` prints
  them in and whatever other packages stand between; packages whose
  last elements are distinct each build, once, to staged/<element>,
  nothing else is built, and the licence texts are filled for them and
  the leg's target.
- R: any other bytes go prints are read or refused by name.
- V: a go that fails ends the step with its status, and nothing after
  it runs.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings
from belt.release import build_go_commands as commands
from belt.release import notices
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.outcome import outcome

# An import path as `go list` prints one; lowercase, as the shipped
# names are on a case-sensitive runner.
ELEMENT = st.from_regex(r"[a-z0-9][a-z0-9._-]{0,6}", fullmatch=True)
IMPORT_PATH = st.lists(ELEMENT, min_size=1, max_size=4).map("/".join)

# What `go list` prints for a package that is no command: an empty line.
LISTED = st.lists(
    st.just("") | IMPORT_PATH, max_size=6, unique_by=lambda p: p or object()
)


def refusal(names: list[str]) -> str | None:
    """Say why commands of these names are not a release.

    Returns:
        The refusal's words; None where they are one.

    """
    if not names:
        return "no main packages in this module — go-binary is the wrong class"
    clash = [n for i, n in enumerate(names) if n in names[:i]]
    return f"two main packages both build a binary named {clash[0]}" if clash else None


# V, both: no command, one binary name for two, or each built once.
@given(
    LISTED,
    st.none() | st.tuples(st.integers(0, 6), st.integers(1, 255)),
    st.from_regex(r"[a-z0-9-]{0,8}", fullmatch=True).filter(
        lambda target: not target.startswith("-")
    ),
)
@example(["example.com/a/tool", "", "example.com/b/tool"], None, "linux-amd64")
@example([], None, "linux-amd64")
@example(["", ""], None, "linux-amd64")
@example(["example.com/a"], (1, 2), "linux-amd64")
def test_each_command_builds_once_or_the_module_is_refused(
    listed: list[str], fails: tuple[int, int] | None, target: str
) -> None:
    """Against the packages listed; a failing go is its own status."""
    pkgs = [package for package in listed if package]
    names = [p.rpartition("/")[2] for p in pkgs]
    filled: list[tuple[notices.Shipment, Path]] = []

    def fill(_half: object, shipment: notices.Shipment, stage: Path) -> None:
        filled.append((shipment, stage))

    def go(call: Call) -> Answer:
        if fails and len(tools.calls) - 1 == fails[0]:
            return Answer(fails[1])
        if call.argv[1] == "list":
            return Answer(out="".join(f"{package}\n" for package in listed).encode())
        Path(call.after("-o")).write_text(call.argv[-1])
        return Answer()

    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
        answering(go) as tools,
    ):
        patched.setattr(notices, "fill", fill)
        patched.chdir(tmp)
        did = ended("build-go-commands", lambda: commands.main([target]))
        staged = sorted(p.name for p in (Path(tmp) / "staged").iterdir())
    built = [call.argv[-1] for call in tools.calls if call.argv[1] == "build"]
    why = refusal(names)
    # How many builds a clash leaves to run: those before its second name.
    builds = next((i for i, n in enumerate(names) if n in names[:i]), len(names))
    if fails and fails[0] <= builds:
        assert (did.status, did.err) == (fails[1], "")
        assert built == pkgs[: fails[0]]
        assert filled == []
    elif why:
        assert (did.status, filled) == (1, [])
        assert did.err == f"::error::build-go-commands: {why}\n"
        assert built == pkgs[:builds]
    else:
        assert did == (0, "", "")
        assert (built, staged) == (pkgs, sorted(names))
        assert filled == [(notices.Shipment(pkgs, target), Path("staged"))]


# No import path holds a NUL, and no command starts with one in its words.
@given(st.binary().filter(lambda printed: 0 not in printed))
@example(b"example.com/\xff\n")
def test_any_list_is_read_or_refused(printed: bytes) -> None:
    """R: bytes that are not UTF-8 name no package, and nothing is built."""

    def go(call: Call) -> Answer:
        return Answer(out=printed if call.argv[1] == "list" else b"")

    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
        answering(go) as tools,
    ):
        patched.chdir(tmp)
        found = outcome(commands.build)
    if isinstance(found, findings.RefusedError):
        assert all(call.argv[1] in {"list", "build"} for call in tools.calls)
    else:
        assert [call.argv[-1] for call in tools.calls[1:]] == found
