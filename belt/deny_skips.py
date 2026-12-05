"""Emit deny.toml variants, each with one `bans` skip entry removed.

A duplicate-version skip is an exception to a rule the org otherwise
enforces absolutely, and cargo-deny will not tell you when one stops
being needed: a `skip`/`skip-tree` entry that matches nothing is silent
(measured). So the exception cannot retire itself the way a
`#[expect(..., reason = "...")]` does, and a skip written for an upstream
lag outlives the lag by however long nobody looks.

This turns necessity into something testable. For every declared skip
`variants` writes a copy of the config with exactly that entry gone;
`lint:deny` (belt/deny_lint.py) then runs `cargo deny check bans`
against each. A variant that still PASSES proves its entry was doing
nothing, and the gate says so by name.

The removal is line-based on purpose. Rewriting parsed TOML would mean
re-serialising a file full of the reasons those exceptions exist, and a
comment lost in that round trip is the whole record of a decision. Every
`*.toml` in the org is taplo-formatted by `lint:toml`, so an array entry
is one line, which is what makes the narrow match below safe.
"""

import pathlib
import re

from belt import findings
from belt.decoded import UndecodableError, as_array, as_object, load_toml
from belt.typed_std import required

SKIP_KEYS = ("skip", "skip-tree")
# The line that opens a skip array, under `[bans]` or dotted at the top.
ARRAY_OPEN = re.compile(r"^\s*(?:bans\.)?(skip|skip-tree)\s*=\s*\[\s*(?:#.*)?$")
ARRAY_CLOSE = re.compile(r"^\s*\]")


def entries(config: dict[str, object]) -> list[tuple[str, str]]:
    """Collect every bans skip, in declaration order within each key.

    Returns:
        (key, spec) per entry: `skip` or `skip-tree`, and the crate as
        the entry writes it, version included. Two skips of one crate at
        two versions are two entries, each tested on its own. A `bans`
        that is not a table, or a skip key that is not an array, is
        refused by `decoded`'s readers, naming which.

    """
    found: list[tuple[str, str]] = []
    bans = as_object(config.get("bans", {}), "bans")
    for key in SKIP_KEYS:
        for item in as_array(bans.get(key, []), f"bans.{key}"):
            # Both spellings: a bare "crate@version" string, or a table
            # carrying the reason the org requires with every exception.
            spec = item.get("crate") if isinstance(item, dict) else item
            if isinstance(spec, str) and spec:
                found.append((key, spec))
    return found


def variant_without(
    lines: list[str], key: str, spec: str, occurrence: int
) -> list[str] | None:
    """Drop exactly one entry: the `occurrence`-th `spec` of the `key` array.

    Only a line inside that array is a candidate, so the same crate in a
    `deny` or `allow` list, or skipped at another version, is never
    removed with it (#1555).

    Returns:
        The remaining lines, or None when no entry matched.

    """
    # Anchored to the start of an array element, and to the whole spec,
    # so `foo` never takes `foo-bar`'s line nor `foo@1` take `foo@2`'s.
    table = re.compile(rf'^\s*\{{\s*crate\s*=\s*"{re.escape(spec)}"')
    string = re.compile(rf'^\s*"{re.escape(spec)}"\s*,?\s*(?:#.*)?$')
    inside = False  # pragma: no mutate -- None is as false: only truth is read
    seen = 0
    for index, line in enumerate(lines):
        opened = ARRAY_OPEN.match(line)
        if opened:
            inside = required(opened, 1) == key
        elif ARRAY_CLOSE.match(line):
            inside = False  # pragma: no mutate -- None is as false: only truth is read
        elif inside and (table.match(line) or string.match(line)):
            if seen == occurrence:
                return lines[:index] + lines[index + 1 :]
            seen += 1
    return None


def variants(config: str, out: pathlib.Path) -> list[tuple[str, pathlib.Path]] | None:
    """Write one variant per declared skip into `out`.

    Returns:
        `(spec, path)` per entry, none when there are none; None when
        the file cannot be read or an entry cannot be isolated, the
        finding said.

    """
    source = pathlib.Path(config)
    try:
        raw = source.read_bytes()
    except OSError as error:
        findings.finding(str(source), f"cannot be read: {error.strerror}")
        return None
    try:
        skips = entries(load_toml(raw))
    except UndecodableError as error:
        findings.finding(str(source), str(error))
        return None
    # load_toml has decoded it as UTF-8 already, so this cannot refuse.
    lines = raw.decode().splitlines(keepends=True)
    written: list[tuple[str, pathlib.Path]] = []
    counted: dict[tuple[str, str], int] = {}
    for index, (key, spec) in enumerate(skips):
        occurrence = counted.get((key, spec), 0)
        counted[key, spec] = occurrence + 1
        kept = variant_without(lines, key, spec, occurrence)
        if kept is None:
            # Declared but unmatchable by the line rule: report rather
            # than skip, because a skip this cannot test is a skip
            # nothing is checking.
            findings.finding("", f"cannot isolate {key} '{spec}'")
            return None
        path = out / f"without-{index}.toml"
        path.write_text(
            "".join(kept),
            encoding="utf-8",  # pragma: no mutate -- UTF-8 is 3.15's default, any case
        )
        written.append((spec, path))
    return written
