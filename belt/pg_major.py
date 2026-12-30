"""Read the number of a Postgres major, the one way the belt does (#3666).

A major is read out of a version (`18.6.0`, `major_of`) and out of a
crate's feature (`pg18`, `major`), and `int()` alone ends in a
ValueError on digits that are not ASCII and on more than 4300 of them.
Here each is a refusal by name.

Its own module because its users differ in what they need:
belt/pgrx_postgres.py and belt/pgrx_test.py find and run the Postgres a
pgrx build needs, and belt/gate_surface.py, which reads what a crate
declares, and belt/release/pgrx_images.py, which reads the base-image
mapping's majors, are loaded by release jobs that need no Postgres.

Imported, never run; stdlib only.
"""

from belt.decoded import UndecodableError

# The largest major there can be. Postgres gives its version as one number,
# `server_version_num`, the major times 10000 and the minor, in an int of 32
# bits.
LARGEST = (2**31 - 1) // 10_000


def digits(text: str) -> bool:
    """Say whether text is a run of ASCII digits.

    `str.isdecimal` alone also accepts `٣` and the other non-ASCII
    decimal digits, and no major spells one (#1555: a version `²`
    passed `isdigit` and `int()` raised ValueError).

    Returns:
        True for one or more of 0-9 and nothing else.

    """
    return text.isascii() and text.isdecimal()


def major(text: str, within: str) -> int:
    """Read a major's digits.

    `within` is what holds them, a version or a feature, for the refusal.
    The length is held first: `int()` takes no more than 4300 digits.

    Returns:
        The major.

    Raises:
        UndecodableError: they are no number a Postgres major can be.

    """
    if len(text) <= len(str(LARGEST)) and digits(text) and int(text) <= LARGEST:
        return int(text)
    raise UndecodableError(f"{within!r} names no Postgres major")


def major_of(version: str) -> int:
    """Take the major a Postgres version is of, the number before its first dot.

    Returns:
        The major.

    Raises:
        UndecodableError: the version begins with no canonical number.

    """
    head = version.partition(".")[0]
    if head.startswith("0"):
        raise UndecodableError(f"{version!r} names no Postgres major")
    return major(head, version)
