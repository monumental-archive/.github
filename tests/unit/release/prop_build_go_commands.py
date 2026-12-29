"""build_go_commands.py, the go-binary build, on any package graph.

The properties of `test_build_go_commands.py`'s fixed rows (#1556),
over generated `go list` output and statuses. `go` is pinned and replaced
in-process, as `subprocess.run` starts it: `list` prints the row's main packages,
`build -o OUT PKG` writes OUT.

- V: a module with no main package is refused, and two sharing a last
  path element are, by that element, whatever order `go list` prints
  them in and whatever other packages stand between; packages whose
  last elements are distinct each build, once, to staged/<element>,
  nothing else is built, and the licence texts are filled for them and
  the leg's target.
- V: a go that fails ends the step with its status, and nothing after
  it runs.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import subprocess
import tempfile
from pathlib import Path
from typing import Protocol

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import pinned
from belt.release import build_go_commands as commands
from belt.release import notices
from tests.support.ended import ended

# An import path as `go list` prints one; lowercase, as the shipped
# names are on a case-sensitive runner.
ELEMENT = st.from_regex(r"[a-z0-9][a-z0-9._-]{0,6}", fullmatch=True)
IMPORT_PATH = st.lists(ELEMENT, min_size=1, max_size=4).map("/".join)


# What `go list` prints for a package that is no command: an empty line.
LISTED = st.lists(
    st.just("") | IMPORT_PATH, max_size=6, unique_by=lambda p: p or object()
)


class Run(Protocol):
    """A stand-in for `subprocess.run`, as the build calls it."""

    def __call__(
        self, argv: list[str], *, check: bool, **options: object
    ) -> subprocess.CompletedProcess[str]:
        """Answer one run of `go`."""
        ...


def fake_go(listed: list[str], fails: tuple[int, int] | None) -> tuple[Run, list[str]]:
    """Stand a `go` in for the build: `list` prints `listed`, a build writes.

    `fails` is the run that fails, `list` being the first, and its status.

    Returns:
        The stand-in for `subprocess.run`, and the packages it built, in
        the order built.

    """
    built: list[str] = []
    runs = iter(range(len(listed) + 1))

    def run(
        argv: list[str], *, check: bool, **_: object
    ) -> subprocess.CompletedProcess[str]:
        assert check
        if fails and next(runs) == fails[0]:
            raise subprocess.CalledProcessError(fails[1], argv)
        if argv[1] == "list":
            out = "".join(f"{package}\n" for package in listed)
            return subprocess.CompletedProcess(argv, 0, out)
        out, pkg = argv[-2:]
        built.append(pkg)
        Path(out).write_text(pkg)
        return subprocess.CompletedProcess(argv, 0)

    return run, built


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
    run, built = fake_go(listed, fails)
    filled: list[tuple[notices.Shipment, Path]] = []

    def fill(_half: object, shipment: notices.Shipment, stage: Path) -> None:
        filled.append((shipment, stage))

    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(subprocess, "run", run)
        patched.setattr(pinned, "toolchain", str)
        patched.setattr(notices, "fill", fill)
        patched.chdir(tmp)
        did = ended("build-go-commands", lambda: commands.main([target]))
        staged = sorted(p.name for p in (Path(tmp) / "staged").iterdir())
    why = refusal(names)
    # How many builds a clash leaves to run: those before its second name.
    builds = next((i for i, n in enumerate(names) if n in names[:i]), len(names))
    if fails and fails[0] <= builds:
        assert (did.status, did.err) == (fails[1], "")
        assert built == pkgs[: max(fails[0] - 1, 0)]
        assert filled == []
    elif why:
        assert (did.status, filled) == (1, [])
        assert did.err == f"::error::build-go-commands: {why}\n"
        assert built == pkgs[:builds]
    else:
        assert did == (0, "", "")
        assert (built, staged) == (pkgs, sorted(names))
        assert filled == [(notices.Shipment(pkgs, target), Path("staged"))]
