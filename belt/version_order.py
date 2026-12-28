"""Order versions as `sort -V` does, for whoever sorts tags.

The release path orders the burned tags by it
(belt/release/prepare_release.py) and the canon-lag audit the canon's
own (belt/canon_lag.py, belt/org_pins.py). Stdlib only.
"""

import re

PART = re.compile(r"(\d+)")


def key(version: str) -> list[int | str]:
    """Order a version as `sort -V` does: digit runs as numbers.

    Split on its digit runs, a version alternates text and digits, text
    first and last (either may be empty), so two keys hold the same
    kind at every place they share.

    Returns:
        The version's parts: its text runs as written, its digit runs
        as numbers.

    """
    return [
        int(part) if place % 2 else part
        for place, part in enumerate(PART.split(version))
    ]
