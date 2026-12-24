"""Read a tree's vitest coverage provider, and a command's vitest run.

Org canon (#1357). The `typescript` leg of `belt coverage-measure` reads
the run of the repository's own vitest under vitest's own coverage
provider, and both are READ, never chosen: they are whatever the
repository's lockfile pins (belt/pnpm_lock.py), and the belt pins
neither. A second instrumentation of the suite (c8 or nyc beside the
runner) is rejected in the issue, and so is a provider version the belt
would own where the repository's lockfile should.

`provider` answers the first question, which provider the lockfile pins
beside vitest:

    v8, istanbul  the one it pins
    none          vitest, and no provider
    both          vitest and the two, and the leg does not choose
    None          no vitest: the lockfile is untracked, or pins none

`measured_run` answers the second question, asked by `measured`
(#2105) in its own process: whether the command it was handed is the
vitest run the leg measures. vitest's coverage has no
environment switch, so the measurement rides the test command's own
line, as Go's `-cover` would were GOFLAGS not there. Where `provider`
answers `v8` or `istanbul`, and the command runs vitest behind nothing
but pnpm, the run is answered back, with `run` inserted where vitest
was given no subcommand and the leg's five coverage flags appended, the
reports going to the run's directory. Anything else answers nothing,
and `measured` execs the command unchanged: a tree that is not vitest's,
a provider the leg reports on (none, or both), a command with no
vitest in it, or a vitest subcommand other than `run`. A coverage flag
of the command's own is refused by name before anything runs, because
the leg sets them. Running the command with a coverage-adding `vitest`
first on PATH was measured and refused (#1357): `pnpm exec` puts
`node_modules/.bin` at the head of PATH, so the repository's own
binary runs and the shim never does.
"""

import re
from pathlib import Path
from typing import TYPE_CHECKING

from belt import findings, pnpm_lock, typed_std

if TYPE_CHECKING:
    from collections.abc import Sequence

VITEST = re.compile(pnpm_lock.ENTRY.format(name="vitest"))
PROVIDER = re.compile(
    pnpm_lock.ENTRY.format(name=r"@vitest/coverage-(v8|istanbul)"),
)


def providers(lock: str) -> set[str]:
    """Read the vitest coverage providers a lockfile carries.

    Returns:
        `v8` and/or `istanbul`.

    """
    return {typed_std.required(match, 1) for match in PROVIDER.finditer(lock)}


def provider(root: Path | None = None) -> str | None:
    """Name the coverage provider the tree's lockfile pins beside vitest.

    A lockfile that does not read refuses through pnpm_lock.py.

    Returns:
        `v8`, `istanbul`, `none` or `both`; None where the lockfile is
        untracked or pins no vitest.

    """
    lock = pnpm_lock.read(root)
    if lock is None or not VITEST.search(lock):
        return None
    found = providers(lock)
    if len(found) > 1:
        return "both"
    return found.pop() if found else "none"


# What may stand before `vitest` on `measured`'s command line: pnpm's
# ways of running a dependency's binary, or nothing.
# A path ending in `/vitest` (`node_modules/.bin/vitest`) is the binary
# itself.
LAUNCHERS = (
    (),
    ("pnpm",),
    ("pnpm", "exec"),
)

# vitest subcommands other than `run`; a run given one of them is not
# the suite's run, and `measured` leaves it as it is. An argument that
# is none of them is a file filter or an option, which `vitest run`
# takes as it is.
SUBCOMMANDS = frozenset({
    "watch",
    "dev",
    "bench",
    "init",
    "list",
    "related",
    "typecheck",
})


def measured_run(
    provider: str, directory: str, command: Sequence[str]
) -> list[str] | None:
    """Read a test command for the vitest run the leg measures.

    The first argument whose basename is `vitest`, with only one of the
    LAUNCHERS before it, is the run; a next argument that is one of the
    SUBCOMMANDS is not a run; no subcommand is `run`.

    Returns:
        The command with `run` where vitest was given no subcommand and
        the leg's coverage flags appended, or None when the command is
        not a vitest run and goes unchanged.

    Raises:
        findings.RefusedError: the run carries a `--coverage` argument of
            its own.

    """
    at = next(
        (i for i, word in enumerate(command) if Path(word).name == "vitest"), None
    )
    if at is None or tuple(command[:at]) not in LAUNCHERS:
        return None
    rest = list(command[at + 1 :])
    if rest and rest[0] in SUBCOMMANDS:
        return None
    if not rest or rest[0] != "run":
        rest = ["run", *rest]
    own = next((word for word in rest if word.startswith("--coverage")), None)
    if own is not None:
        raise findings.RefusedError(
            f"{own} is on the vitest run, which would measure TypeScript a"
            " second way or replace the measurement's own (#2105); drop it:"
            " the typescript leg sets vitest's coverage flags on the measured run"
        )
    # The repository's own vitest config decides what is in the suite and
    # in the report (`coverage.include`: vitest counts only files a test
    # loaded unless it is set). The leg sets only what makes the number
    # readable: the provider, the two reporters, and the run's directory,
    # so nothing lands in the tree unasked.
    return [
        *command[: at + 1],
        *rest,
        "--coverage.enabled=true",
        f"--coverage.provider={provider}",
        "--coverage.reporter=json-summary",
        "--coverage.reporter=lcov",
        f"--coverage.reportsDirectory={directory}",
    ]
