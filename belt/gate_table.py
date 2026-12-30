"""The gate's platforms: which a repository names, and the image of each.

The canon's table is mise/gate-shards.toml. The hosted image that serves
each platform has two readers: the gate's plan (belt/gate_shard.py), for
each row's image, and the release classes' matrices
(belt/release/matrix.py), for the image of the platform each target names
(#3381). So a release leg runs on the image the gate tests on.

The platforms a repository's test leg runs on are its tracked
`shards.toml`'s (#2932), or the table's default where it names none. The
plan reads them, and so does cargo-deny's config (belt/deny_config.py,
#3861), which checks the targets they compile for.

This module starts no tool. The rest of the table is the gate's own, and
belt/gate_shard.py reads it.
"""

import collections
from typing import TYPE_CHECKING

from belt import decoded, findings
from belt.tree import MISE

if TYPE_CHECKING:
    from pathlib import Path

TABLE = MISE / "gate-shards.toml"
# The test leg's platforms, a tracked file at the repository's root (#2932).
FILE = "shards.toml"


def platforms(path: Path = TABLE) -> list[str]:
    """Read `[shards] platforms`, those of a repository that names none.

    Returns:
        The platforms, in the table's order.

    """
    shards = decoded.as_object(decoded.toml_file(path).get("shards"), "shards")
    named = decoded.as_array(shards.get("platforms"), "shards.platforms")
    return [decoded.as_str(each, "shards.platforms") for each in named]


def images(path: Path = TABLE) -> dict[str, str]:
    """Read `[shards.images]`.

    Returns:
        Each platform's hosted runner label, in the table's order.

    Raises:
        findings.RefusedError: a platform names no image.

    """
    shards = decoded.as_object(decoded.toml_file(path).get("shards"), "shards")
    labels = {
        platform: decoded.as_str(label, f"shards.images.{platform}")
        for platform, label in decoded.as_object(
            shards.get("images"), "shards.images"
        ).items()
    }
    for platform, label in labels.items():
        if not label:
            raise findings.RefusedError(f"shards.images.{platform} names no image")
    return labels


def platforms_of(value: object, images: dict[str, str], red: list[str]) -> list[str]:
    """Read the test leg's platforms from the repository's file.

    Returns:
        The platforms, in the file's order; none where the value is no
        list of them. Each defect is added to `red`, and the caller
        refuses a file that has one.

    """
    if not decoded.is_strings(value) or not value:
        red.append(f"{FILE}: platforms = {value!r} is not a list of platforms")
        return []
    known = ", ".join(images)
    red += [
        f"{FILE}: platforms: {name}: not a platform the gate has ({known})"
        for name in value
        if name not in images
    ]
    red += [
        f"{FILE}: platforms: {name}: named {n} times"
        for name, n in collections.Counter(value).items()
        if n > 1
    ]
    return value


def read_platforms(files: list[str], root: Path, images: dict[str, str]) -> list[str]:
    """Read the repository's file where it is tracked.

    Returns:
        The platforms it names, or none where it names none or the tree
        tracks no file.

    Raises:
        findings.RefusedError: the file does not read or decode.
        ExceptionGroup: a refusal for each key the file may not hold, and
            each defect of its platforms.

    """
    if FILE not in files:
        return []
    try:
        doc = decoded.toml_file(root / FILE)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(str(err), subject=FILE) from err
    red = [
        f"{FILE}: {key}: not a key the file holds (platforms); a shard count is"
        " the Actions variable GATE_SHARDS's"
        for key in doc
        if key != "platforms"
    ]
    named = "platforms" in doc
    platforms = platforms_of(doc["platforms"], images, red) if named else []
    if red:
        raise ExceptionGroup(
            f"{FILE} holds defects", [findings.RefusedError(line) for line in red]
        )
    return platforms
