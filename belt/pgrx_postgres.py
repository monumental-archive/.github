"""Locate a pinned Postgres for every major a pgrx crate declares.

Org canon — the provisioning half of #813. The gate compiles and tests a
pgrx extension, which needs a real Postgres per major: `pg_config`, the
server headers bindgen parses, and `initdb`. Measured on both platforms
before anything was written (the measurement is recorded on #813):
`aqua:theseus-rs/postgresql-binaries` is an aqua-registry package with
per-asset checksums, it installs in 2-8s, it carries `include/server`,
pgrx accepts its `pg_config` in about a second, and edtf's
extension suite passes at pg14-pg18 against it on macOS and on the
runner with **no apt or brew package installed**.

WHY THE REPOSITORY PINS IT AND NOT THE BELT. Belt tools install in every
repository in the org, so five majors in `mise/include/base.toml` would cost
stele, monumental-archive, iiif-server and the canon ~200M each for a
Postgres they never use. The org's own rule settles it — the belt carries
what the BELT needs to run, repositories carry what they BUILD with — and
Postgres is a build input of a pgrx crate exactly like its `cargo-pgrx`
pin. So the repository pins the majors and the belt owns everything else:
the task, the derivation, and this agreement check.

WHICH MAKES THE MAJORS A FACT IN TWO PLACES, so the two are compared
rather than either trusted — #820's shape, one issue later. The crate's
`[features]` are the source: they are what cargo compiles, so a major
declared there with no pin is red, and the remedy names the pin to add.
The failure that prevents is not "no Postgres" — it is a **gate that
quietly tested four majors while the publish path shipped five**, which
is the same silence #813 exists to end.

`mise which pg_config` does not answer this: measured on the runner, the
package extracts to a nested `postgresql-<version>-<triple>/` directory
with no top-level `bin/`, so mise shims nothing and prints `pg_config NOT
shimmed by mise`. `mise ls --json` plus that single nested directory is
the equivalent, and it resolves identically on both platforms.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from belt import findings
from belt.decoded import (
    UndecodableError,
    as_array,
    as_object,
    as_path,
    as_str,
    is_array,
    load_json,
)

if TYPE_CHECKING:
    from pathlib import Path

# The package the belt provisions from. Named here rather than in each
# task, so a repository's remedy line and the check that produced it can
# never name different packages.
PACKAGE = "aqua:theseus-rs/postgresql-binaries"
# The largest major there can be. Postgres gives its version as one number,
# `server_version_num`, the major times 10000 and the minor, in an int of 32
# bits.
LARGEST = (2**31 - 1) // 10_000


@dataclass(frozen=True)
class Entry:
    """One entry of `mise ls <pkg> --json`, as this check reads it."""

    version: str
    active: bool
    installed: bool
    # None where mise names none.
    install_path: Path | None


def entries(listing: object) -> list[Entry]:
    """Decode `mise ls <pkg> --json` into its entries.

    The fields are read as the check always read them: `active` and
    `installed` by truth, `version` as text, `install_path` as a path.

    Returns:
        The entries, in listing order. A listing that is not a list of
        objects, or an install path no path can be, is refused by
        `decoded`'s readers, naming where.

    """
    out: list[Entry] = []
    for index, item in enumerate(as_array(listing, "the listing")):
        raw = as_object(item, f"listing[{index}]")
        path = raw.get("install_path")
        out.append(
            Entry(
                version=str(raw.get("version", "")),
                active=bool(raw.get("active")),
                installed=bool(raw.get("installed")),
                install_path=(
                    as_path(path, f"listing[{index}].install_path") if path else None
                ),
            )
        )
    return out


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
    """Read a major's digits, the one way the belt does (#3666).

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


def planned(text: str) -> list[int]:
    """Read the majors the gate's plan runs, out of the matrix it printed.

    The plan is `mise run --matrix-json`'s stdout as it is, GitHub's
    `{"include": [...]}` with one cell per pinned Postgres, or `[]` where
    the repository pins none (#3463). This is its one reader: no shell
    takes the JSON apart first (#1880). What is not JSON or not that
    shape, and a cell whose version names no major, the readers refuse.

    Returns:
        One major per cell, in the plan's order.

    """
    value = load_json(text.encode())
    if is_array(value) and not value:
        return []
    cells = as_array(as_object(value, "the plan").get("include"), "include")
    return [
        major_of(as_str(as_object(cell, "a cell").get(PACKAGE), PACKAGE))
        for cell in cells
    ]


def pinned(listing: list[Entry]) -> tuple[dict[int, Entry], list[str]]:
    """Read the Postgres majors this repository's config actually pins.

    Only ACTIVE entries count, the same rule as the MSRV toolchain check:
    `mise ls` reports every version installed on the machine, and a
    package somebody installed by hand is not a pin — it would pass
    locally and be absent in CI.

    A version that begins with no number, as a channel's name does, is no
    pin; one whose number no major can be is `major`'s refusal.

    Returns:
        Each pinned major mapped to its entry, and the majors that are
        declared but not installed.

    """
    found: dict[int, Entry] = {}
    absent: list[str] = []
    for entry in listing:
        if not entry.active:
            continue
        head = entry.version.partition(".")[0]
        if not digits(head):
            continue
        if entry.installed:
            found[major(head, entry.version)] = entry
        else:
            absent.append(entry.version)
    return found, absent


def pg_config(entry: Entry) -> Path | None:
    """Find the `pg_config` inside one installed package.

    Returns:
        Its path, or None when the install carries none — which is a
        broken install rather than a missing pin, and is worded as one.

    """
    root = entry.install_path
    if root is None or not root.is_dir():
        return None
    direct = root / "bin" / "pg_config"
    if direct.is_file():
        return direct
    nested = (hit for hit in sorted(root.glob("*/bin/pg_config")) if hit.is_file())
    return next(nested, None)


def plan(
    majors: list[int],
    listing: list[Entry],
) -> tuple[list[Path], list[str]]:
    """Resolve every declared major to a `pg_config`.

    Returns:
        Each major's `pg_config`, in the order given, and one finding
        per major this cannot serve. The paths are given only when there
        are no findings — a partial plan would test some majors and
        report success.

    """
    found, absent = pinned(listing)
    configs: list[Path] = []
    found_lines: list[str] = []
    for each in majors:
        entry = found.get(each)
        if entry is None:
            found_lines.append(
                f"pg{each} is declared by the crate's features and no "
                f"Postgres {each}.x is pinned",
            )
            continue
        where = pg_config(entry)
        if where is None:
            found_lines.append(
                f"pg{each} is pinned at {entry.version} and that "
                "install carries no bin/pg_config — reinstall it",
            )
            continue
        configs.append(where)
    if not found_lines:
        return configs, []
    found_lines.extend(
        (
            "pin them in this repository's mise.pgrx.toml, beside cargo-pgrx:",
            f'  "{PACKAGE}" = ["18.6.0", "17.11.0", ...]',
            (
                "  a major the crate declares and the gate cannot test is "
                "a major the release is the first to try"
            ),
        ),
    )
    if absent:
        found_lines.append(f"  ({', '.join(absent)} is pinned but not installed)")
    # No partial plan: a caller handed some of the majors would test some
    # of them and report success, which is the failure this exists to
    # prevent wearing a smaller hat.
    return [], found_lines


def resolved(majors: str, listed: bytes) -> list[Path]:
    """Resolve comma-separated majors against `mise ls`'s JSON, `listed`.

    belt/pgrx_env.py calls it for the one major it provisions, and
    belt/rust_task.py for every major a pass builds.

    Returns:
        Each major's `pg_config`.

    Raises:
        findings.RefusedError: the listing does not read, the majors name
            none, or a declared major is not pinned, each named.

    """
    try:
        document = load_json(listed)
    except UndecodableError as bad:
        raise findings.RefusedError(
            f"`mise ls {PACKAGE}` did not give JSON", [str(bad)]
        ) from bad
    try:
        listing = entries(document)
    except UndecodableError as bad:
        raise findings.RefusedError(str(bad), subject=f"`mise ls {PACKAGE}`") from bad

    named = (part.strip() for part in majors.split(","))
    wanted = [major(part, majors) for part in named if digits(part)]
    if not wanted:
        raise findings.RefusedError(f"{majors!r} names no Postgres major")

    configs, found = plan(wanted, listing)
    if found:
        raise findings.RefusedError(
            "the crate declares a major this repository does not pin", found
        )
    return configs
