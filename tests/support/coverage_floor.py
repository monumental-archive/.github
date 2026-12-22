"""coverage_floor's helpers, shared by both suites (#2706).

tests/unit/test_coverage_floor.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

from belt import coverage_floor as cf


def leg_names(text: str) -> list[str]:
    """Name each leg a file states a line for, in order.

    Returns:
        Each line's first word, outside a comment.

    """
    return [
        line.split()[0]
        for line in text.splitlines()
        if line.strip() and not line.startswith("#")
    ]


def planted(
    name: str,
    floor: str,
    measured: str | None = None,
    reset: str | None = None,
) -> str:
    """Build one leg's section: its record and its line.

    Returns:
        `# <leg> measured: <m>` (or `# <leg> reset: <why>`) and
        `<leg> <floor>`.

    """
    stated = f"reset: {reset}" if reset is not None else f"measured: {measured}"
    return f"# {name} {stated}\n{name} {floor}\n"


def record(
    *sections: str,
    legs: str | None = None,
    band: str | None = None,
    derived: str | None = "v0.20.0",
    extra: tuple[str, ...] = (),
) -> str:
    """Build a floor file with the fields a row wants stated.

    `legs` defaults to every section's leg that the gate measures. `band`
    is for a row about a line no reader takes.

    Returns:
        The file text: the comment record, then each leg's section.

    """
    named = [
        found
        for section in sections
        for found in leg_names(section)
        if not cf.apart(found)
    ]
    lines = ["# Coverage floor -- DERIVED STATE, not a number to edit (#652).", "#"]
    if band is not None:
        lines.append(f"# band: {band}")
    if derived is not None:
        lines.append(f"# derived: {derived}")
    lines.append(f"# legs: {' '.join(named) if legs is None else legs}")
    lines.extend(extra)
    return "\n".join(lines) + "\n" + "".join(sections)


REMEDY = (
    "  {needs}; or record the leg's removal on purpose:"
    " `# dropped: {leg} <reason>` in .coverage-floor\n"
)


def owned_record(legs: str) -> str:
    """Build a floor that records `legs`, each measured 92.0 and held at 90.

    Returns:
        The file text.

    """
    return record(*(planted(name, "90", "92.0") for name in legs.split()))


NO_OWNER = REMEDY.replace("{needs}", "restore what the leg measures")
