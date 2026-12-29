"""notices_go.py's modules, on any answer of go's (#3652).

The properties of `test_notices_go.py`'s fixed rows, over generated
targets and package graphs, go replaced in process as `subprocess.run`
starts it:

- V: each module that is not a main one is listed once, in name order,
  whatever its directory is called and however many of its packages go
  prints; one go names no directory for is refused by name.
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

from belt import pinned
from belt.release import notices, notices_go
from tests.support.endings import Ending, ending

if TYPE_CHECKING:
    from collections.abc import Mapping

COMMANDS = ["example.com/m/cmd/a"]


class Module(NamedTuple):
    """A module as go names it; its directory is empty where it has none."""

    main: bool
    name: str
    version: str
    directory: str

    def line(self) -> str:
        """Print it as the query has go print it.

        Returns:
            The line, its newline left out.

        """
        main = str(self.main).lower()
        return f"{main}\t{self.name}\t{self.version}\t{self.directory}"


def in_a_line(directory: str) -> bool:
    """Say whether text mode reads a name back as it was printed.

    Returns:
        True for one with no line break.

    """
    return not {"\n", "\r"} & set(directory)


DIRECTORY = st.just("") | st.text(max_size=6).filter(in_a_line).map("/mod/{}".format)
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
) -> tuple[Ending[list[notices.Package]], list[tuple[str | None, str | None]]]:
    """List the modules, go answering so.

    Returns:
        How it ended, and the platform go was asked for, each time it was.

    """
    asked: list[tuple[str | None, str | None]] = []

    def go(
        argv: list[str], *, check: bool, env: Mapping[str, str], **_: object
    ) -> subprocess.CompletedProcess[str]:
        assert check
        assert argv[:3] == ["go", "list", "-deps"]
        assert argv[-1:] == COMMANDS
        asked.append((env.get("GOOS"), env.get("GOARCH")))
        if status:
            raise subprocess.CalledProcessError(status, argv)
        out = "".join(f"{module.line() if module else ''}\n" for module in listed)
        return subprocess.CompletedProcess(argv, 0, out)

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(subprocess, "run", go)
        patched.setattr(pinned, "toolchain", str)
        shipment = notices.Shipment(COMMANDS, target)
        return ending(lambda: notices_go.modules(shipment)), asked


@given(LISTED)
@example([Module(main=False, name="a.org/a", version="v1.0.0", directory="")])
def test_each_module_is_listed_once_or_refused(
    listed: list[Module | None],
) -> None:
    """V, whatever order go prints them in, and each as often as it likes."""
    others = [module for module in listed if module and not module.main]
    end, asked = modules("linux-arm64", [*listed, *listed], 0)
    assert asked == [("linux", "arm64")]
    lost = [module for module in others if not module.directory]
    if lost:
        assert end.said == [
            (
                f"go names no directory for {lost[0].name}@{lost[0].version},"
                " whose licence files are owed"
            )
        ]
    else:
        assert end.returned == sorted({
            notices.Package(module.name, module.version, Path(module.directory))
            for module in others
        })


@given(
    st.from_regex(r"[a-z]{1,7}-[a-z0-9]{1,7}", fullmatch=True) | st.text(max_size=8),
    st.just(0) | st.integers(1, 255),
)
def test_go_is_asked_for_the_target_or_not_at_all(target: str, status: int) -> None:
    """V: the platform before the first dash, the architecture after it."""
    goos, _, goarch = target.partition("-")
    if not goos or not goarch:
        end, asked = modules(target, [], status)
        assert (end.said, asked) == ([f"{target!r} is not <goos>-<goarch>"], [])
    elif status:
        with pytest.raises(subprocess.CalledProcessError) as failed:
            modules(target, [], status)
        assert failed.value.returncode == status
    else:
        end, asked = modules(target, [], status)
        assert (end.returned, asked) == ([], [(goos, goarch)])
