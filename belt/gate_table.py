"""The hosted image that serves each platform, read from mise/gate-shards.toml.

Two callers read it: the gate's plan (belt/gate_shard.py), for each
row's image, and the release classes' matrices (belt/release/matrix.py),
for the image of the platform each target names (#3381). So a release
leg runs on the image the gate tests on. The rest of the file is the
gate's own, and belt/gate_shard.py reads it.
"""

from typing import TYPE_CHECKING

from belt import decoded, findings
from belt.tree import MISE

if TYPE_CHECKING:
    from pathlib import Path

TABLE = MISE / "gate-shards.toml"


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
