"""Read a tree's vitest coverage provider, and measure a vitest run by it.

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

`measured_run` writes the measured form of the vitest run `measured`
hands it (#2105), one shard_runner.runner read off the test command
(#3094): this module recognises no command. vitest's coverage has no
environment switch, so the measurement rides the test command's own
line, as Go's `-cover` would were GOFLAGS not there. Where `provider`
answers `v8` or `istanbul`, the run is answered back as `vitest run`,
whether or not it was given the subcommand, with the leg's five
coverage flags after its own options (belt/own_words.py), the reports
going to the run's directory. In a tree that is not vitest's, or whose
provider the leg reports on (none, or both), `measured` execs the command
unchanged. A coverage flag of the command's own is refused by name before
anything runs, because the leg sets them. Running the command with a coverage-adding
`vitest` first on PATH was measured and refused (#1357): `pnpm exec`
puts `node_modules/.bin` at the head of PATH, so the repository's own
binary runs and the shim never does.
"""

import re
from typing import TYPE_CHECKING

from belt import findings, own_words, pnpm_lock, typed_std

if TYPE_CHECKING:
    from belt.shard_runner import Run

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


def provider(lockfile: str = pnpm_lock.LOCKFILE) -> str | None:
    """Name the coverage provider the tree's lockfile pins beside vitest.

    `lockfile` is its path from the working directory. A lockfile
    that does not read refuses through pnpm_lock.py.

    Returns:
        `v8`, `istanbul`, `none` or `both`; None where the lockfile is
        untracked or pins no vitest.

    """
    lock = pnpm_lock.read(lockfile)
    if lock is None or not VITEST.search(lock):
        return None
    found = providers(lock)
    if len(found) > 1:
        return "both"
    return found.pop() if found else "none"


def measured_run(provider: str, directory: str, run: Run) -> list[str]:
    """Give a vitest run the leg's coverage flags.

    Returns:
        The run's command, `run` its subcommand, the flags after its own
        options.

    Raises:
        findings.RefusedError: the run carries a `--coverage` argument of
            its own.

    """
    own = next((word for word in run.rest if word.startswith("--coverage")), None)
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
    flags = [
        "--coverage.enabled=true",
        f"--coverage.provider={provider}",
        "--coverage.reporter=json-summary",
        "--coverage.reporter=lcov",
        f"--coverage.reportsDirectory={directory}",
    ]
    return [*run.head, "run", *own_words.with_words(run.rest, flags)]
