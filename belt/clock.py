"""The belt's clock: the one place it reads the time of day.

A library, not a command. Every module asks for the moment as
`clock.now()`, by the module's name, so that a test that replaces `now`
stops the clock for all of them (#4016). How long something takes is not
a time of day, and is measured with `time.monotonic` where it is spent.
"""

import datetime as dt


def now() -> dt.datetime:
    """Read the clock.

    Returns:
        The moment, in UTC.

    """
    return dt.datetime.now(dt.UTC)
