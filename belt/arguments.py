"""The argument type the belt's commands parse with argparse (#2177).

A command names its arguments with `argparse` and nothing else; a value
whose shape is the command's to check is checked by a `type=`, here
where commands share it, so argparse refuses it as it refuses any other
usage error: exit 2, the usage line, and
`belt <command>: error: argument <NAME>: <why>`.
"""

import argparse


def count(text: str) -> int:
    """Read a positive whole number.

    Returns:
        The number.

    Raises:
        ArgumentTypeError: the text is not one.

    """
    if not text.isdecimal() or int(text) < 1:
        msg = f"{text!r} is not a positive whole number"
        raise argparse.ArgumentTypeError(msg)
    return int(text)
