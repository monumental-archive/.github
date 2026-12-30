"""notices_go.py's modules, on any answer of go's (#3652).

The properties of `test_notices_go.py`'s fixed rows, over generated
targets and package graphs, go answered in process
(tests/support/answering.py):

- V: each module that is not a main one is listed once, in name order,
  whatever its directory is called and however many of its packages go
  prints; one go names no directory for is refused by name, and so is
  an answer that is not UTF-8.
- V: go is asked for the target's own platform, and a target that names
  none is refused before go is asked; a go that fails ends the listing
  with its status.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt.release import notices, notices_go
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome

if TYPE_CHECKING:
    from belt import findings

COMMANDS = ["example.com/m/cmd/a"]


class Module(NamedTuple):
    """A module as go names it; its directory is empty where it has none."""

    main: bool
    name: str
    version: str
    directory: bytes

    def line(self) -> bytes:
        """Print it as the query has go print it.

        Returns:
            The line, its newline left out.

        """
        main = str(self.main).lower()
        return f"{main}\t{self.name}\t{self.version}\t".encode() + self.directory


def text(name: bytes) -> str | None:
    """Read a directory's name.

    Returns:
        It; None where it is not UTF-8.

    """
    try:
        return name.decode()
    except UnicodeDecodeError:
        return None


def in_a_line(directory: bytes) -> bool:
    """Say whether a name is one go can print, and be read back as printed.

    Returns:
        True for one with no line break and no NUL.

    """
    return not set(b"\n\r\0") & set(directory)


# What an argument to a program can hold, as the target is one.
ARGUMENT = st.text(st.characters(codec="utf-8", exclude_characters="\0"), max_size=8)
DIRECTORY = st.just(b"") | (
    st.text(max_size=6).map(str.encode)
    | st.text(max_size=6).map(str.encode)
    | st.binary(max_size=3)
).filter(in_a_line).map(b"/mod/".__add__)
# None is a package of the standard library, which has no module.
LISTED = st.lists(
    st.none()
    | st.builds(
        Module,
        main=st.booleans(),
        name=st.from_regex(r"[a-z]{1,3}\.org/[a-z]{1,2}(/v2)?", fullmatch=True),
        version=st.sampled_from(["v1.0.0", "v0.0.0-20261228000000-0123456789ab"]),
        directory=DIRECTORY,
    ),
    max_size=6,
)


def modules(
    target: str, listed: list[Module | None], status: int
) -> tuple[list[notices.Package] | findings.RefusedError, list[tuple[str, str]]]:
    """List the modules, go answering so.

    Returns:
        How it ended, and the platform go was asked for, each time it was.

    """

    def go(call: Call) -> Answer:
        assert call.argv[:3] == ["go", "list", "-deps"]
        assert call.argv[-1:] == COMMANDS
        lines = [module.line() if module else b"" for module in listed]
        return Answer(status, b"".join(line + b"\n" for line in lines))

    with answering(go) as tools:
        shipment = notices.Shipment(COMMANDS, target)
        found = outcome(lambda: notices_go.modules(shipment))
    assert all(call.env["CGO_ENABLED"] == "0" for call in tools.calls)
    return found, [(call.env["GOOS"], call.env["GOARCH"]) for call in tools.calls]


@given(LISTED)
@example([Module(main=False, name="a.org/a", version="v1.0.0", directory=b"")])
@example([Module(main=False, name="a.org/a", version="v1.0.0", directory=b"/\xff")])
def test_each_module_is_listed_once_or_refused(
    listed: list[Module | None],
) -> None:
    """V, whatever order go prints them in, and each as often as it likes."""
    others = [module for module in listed if module and not module.main]
    found, asked = modules("linux-arm64", [*listed, *listed], 0)
    assert asked == [("linux", "arm64")]
    if None in {text(module.directory) for module in listed if module}:
        assert str(found).startswith("not UTF-8: ")
        return
    lost = [module for module in others if not module.directory]
    if lost:
        assert str(found) == (
            f"go names no directory for {lost[0].name}@{lost[0].version},"
            " whose licence files are owed"
        )
    else:
        assert found == sorted({
            notices.Package(
                module.name, module.version, Path(module.directory.decode())
            )
            for module in others
        })


@given(
    st.from_regex(r"[a-z]{1,7}-[a-z0-9]{1,7}", fullmatch=True) | ARGUMENT,
    st.just(0) | st.integers(1, 255),
)
def test_go_is_asked_for_the_target_or_not_at_all(target: str, status: int) -> None:
    """V: the platform before the first dash, the architecture after it."""
    goos, _, goarch = target.partition("-")
    if not goos or not goarch:
        found, asked = modules(target, [], status)
        assert (str(found), asked) == (f"{target!r} is not <goos>-<goarch>", [])
    elif status:
        with pytest.raises(subprocess.CalledProcessError) as failed:
            modules(target, [], status)
        assert failed.value.returncode == status
    else:
        found, asked = modules(target, [], status)
        assert (found, asked) == ([], [(goos, goarch)])
