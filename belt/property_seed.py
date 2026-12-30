"""The seed of an audit's random search, from ORG_PROPERTY_SEED (#3774).

The three property audits (belt/rust_properties.py,
belt/typescript_properties.py, belt/testing/property_runner.py) each draw a
seed and print it, and ORG_PROPERTY_SEED=<n> reruns the search it names.
`read` is the one reader of the variable, and each audit gives it the bound
of its tool: every seed that audit can draw is below it. So a value is
refused exactly where no run could have printed it, before the audit runs a
search that is not the one asked for.
"""

import random
import re
from typing import TYPE_CHECKING

from belt import findings

if TYPE_CHECKING:
    from collections.abc import Mapping

EXIT_USAGE = 2
VARIABLE = "ORG_PROPERTY_SEED"
# A number in ASCII digits, the zeros before it apart from it.
FORM = re.compile(r"0*([1-9][0-9]*|0)")


def read(environ: Mapping[str, str], bound: int) -> int:
    """Read the seed a run is given, or draw one below the bound.

    Returns:
        The number ORG_PROPERTY_SEED names in ASCII digits, zeros before
        it aside; a drawn one where the variable is unset or empty.

    Raises:
        findings.RefusedError: the variable holds anything else, a number
            at the bound or above among it: a usage error.

    """
    given = environ.get(VARIABLE)
    if not given:
        return random.randrange(bound)
    written = FORM.fullmatch(given)
    # A number longer than the bound is above it, and may have more digits
    # than Python reads as a number.
    if written and len(written[1]) <= len(str(bound)):
        seed = int(written[1])
        if seed < bound:
            return seed
    raise findings.RefusedError(
        f"{VARIABLE} must be an integer from 0 to {bound - 1}, got {given!r}",
        status=EXIT_USAGE,
    )
