"""Write a config once for each `skip-tree` it declares, that one left out.

A `[[bans.skip-tree]]` is an exception to a rule the org otherwise
enforces absolutely, and cargo-deny does not say when one stops being
needed: where its root is in the graph and hides no duplicate, it draws no
warning (measured, 0.22.3). So a skip-tree written for an upstream lag
outlives the lag by however long nobody looks. Every other dead exception
is a warning of cargo-deny's own, which `lint:deny` holds red (#3861).

This turns necessity into something testable. `lint:deny`
(belt/deny_lint.py) runs `cargo deny check bans` against each variant, and
one that still PASSES proves its entry was doing nothing.

A variant is read by cargo-deny alone and thrown away, so it is the decoded
config written again, and the comments of the repository's file are not in
it.
"""

import json
from typing import TYPE_CHECKING

from belt.decoded import as_array, as_object, as_str, toml_file

if TYPE_CHECKING:
    from pathlib import Path

KEY = "skip-tree"


def written(document: dict[str, object]) -> str:
    """Write a config cargo-deny has read: strings, numbers, lists and tables.

    A table on one line is JSON's object with `=` for `:`, and TOML's strings
    take every escape JSON writes. DEL alone is one JSON leaves as it is and
    TOML refuses.

    Returns:
        The TOML text, a line for each of its top-level keys.

    """
    encoder = json.JSONEncoder(
        separators=(",", "="),
        ensure_ascii=False,  # pragma: no mutate -- None is as false: only truth is read
    )
    text = "".join(
        f"{key} = {encoder.encode(value)}\n" for key, value in document.items()
    )
    return text.replace(
        "\x7f",
        "\\u007f",  # pragma: no mutate -- TOML reads a hex digit in either case; the row on DEL holds the escape
    )


def variants(config: Path, out: Path) -> list[tuple[str, Path]]:
    """Write one variant per declared skip-tree into `out`.

    A config that does not read, or an entry that names no crate, is
    refused by `decoded`'s readers.

    Returns:
        `(crate, path)` per entry, the crate as the entry writes it, in
        their order; none when there are none.

    """
    document = toml_file(config)
    bans = as_object(document.get("bans", {}), "bans")
    entries = as_array(bans.get(KEY, []), f"bans.{KEY}")
    found: list[tuple[str, Path]] = []
    for index, entry in enumerate(entries):
        named = as_object(entry, f"bans.{KEY}").get("crate")
        crate = as_str(named, f"bans.{KEY}.crate")
        rest = entries[:index] + entries[index + 1 :]
        path = out / f"without-{index}.toml"
        path.write_text(written(document | {"bans": bans | {KEY: rest}}))
        found.append((crate, path))
    return found
