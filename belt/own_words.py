"""Add the belt's own words to a command, where its options end (#4037).

A runner reads what follows `--` as test names, paths or arguments, so a
word the belt adds there is none of its options. Every word the belt adds
after a test command's own options goes before the command's `--`, or at
its end where it has none: after the options, so that it outranks one of
theirs where the runner takes the last, and never past them. `go test`
ends its flags with `-args` instead, and its packages go before that
(belt/shard_runner.py).

stdlib only.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence


def with_words(
    given: Sequence[str], added: Sequence[str], taken: Collection[int] = ()
) -> list[str]:
    """Add the belt's words to a command's.

    `taken` holds the places in `given` of the words an option accounts
    for, where a `--` is that option's value and ends nothing. pytest and
    vitest give no option `--` as its value, so their runs name none.

    Returns:
        The words, the command's own in their order.

    """
    end = next(
        (at for at, word in enumerate(given) if word == "--" and at not in taken),
        len(given),
    )
    return [*given[:end], *added, *given[end:]]
