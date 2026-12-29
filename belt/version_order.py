"""Order versions as `sort -V` does, for whoever sorts tags.

The release path orders the burned tags by it
(belt/release/prepare_release.py) and the canon-lag audit the canon's
own (belt/canon_lag.py, belt/org_pins.py). Stdlib only.
"""

import re

PART = re.compile(r"([0-9]+)")


def number(digits: str) -> tuple[int, str]:
    """Read a run of digits as something that orders as its number.

    As `sort -V` compares one: its leading zeros aside, the longer is the
    larger, and of one length the text decides. So a run of any length is
    ordered, where `int` refuses one past its limit.

    Returns:
        How many digits it has without its leading zeros, and those digits.

    """
    digits = digits.lstrip(
        "0",  # pragma: no mutate -- a set of characters: with X in it the same digits are stripped, for a run of digits holds no X
    )
    return len(digits), digits


def key(version: str) -> list[str | tuple[int, str]]:
    """Order a version as `sort -V` does: digit runs as numbers.

    Split on its digit runs, a version alternates text and digits, text
    first and last (either may be empty), so two keys hold the same
    kind at every place they share.

    Returns:
        The version's parts: its text runs as written, its digit runs
        as `number` reads them.

    """
    return [
        number(part) if place % 2 else part
        for place, part in enumerate(PART.split(version))
    ]
