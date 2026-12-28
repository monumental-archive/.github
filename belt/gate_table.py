"""mise/gate-shards.toml, read: the gate's defaults and the hosted images.

Two callers read the table: the gate's plan (belt/gate_shard.py), for
its counts and each row's image, and the release classes' matrices
(belt/release/matrix.py), for the image of the platform each target
names (#3381). So a release leg runs on the image the gate tests on.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from belt import decoded, findings
from belt.tree import MISE

if TYPE_CHECKING:
    from pathlib import Path

TABLE = MISE / "gate-shards.toml"
# GitHub refuses a matrix of more than 256 jobs.
MATRIX_LIMIT = 256
# The languages each per-language count is for.
LANGUAGES = {
    "mutants": ("rust", "go", "python", "typescript"),
    "deep-tests": ("python", "typescript"),
}


@dataclass(frozen=True)
class Costs:
    """mise/gate-shards.toml as decoded: the canon's defaults.

    `images` is each platform the gate or a release leg runs on, and the
    hosted runner label that serves it.
    """

    platforms: list[str]
    images: dict[str, str]
    lint_shards: int
    ceiling: int
    languages: dict[str, dict[str, int]] = field(default_factory=dict)


def load(path: Path = TABLE) -> Costs:
    """Read the canon's defaults.

    Returns:
        Its platforms, their images, its shard defaults and ceiling.

    Raises:
        findings.RefusedError: a field is missing, or not the type it
            must be.

    """
    doc = decoded.toml_file(path)
    shards = decoded.as_object(doc.get("shards"), "shards")
    named = decoded.as_array(shards.get("platforms"), "shards.platforms")
    platforms = [decoded.as_str(p, "shards.platforms") for p in named]
    images = {
        platform: decoded.as_str(image, f"shards.images.{platform}")
        for platform, image in decoded.as_object(
            shards.get("images"), "shards.images"
        ).items()
    }
    lint_shards = decoded.as_int(shards.get("lint"), "shards.lint")
    ceiling = decoded.as_int(shards.get("ceiling"), "shards.ceiling")
    languages: dict[str, dict[str, int]] = {}
    for leg, names in LANGUAGES.items():
        table = decoded.as_object(shards.get(leg), f"shards.{leg}")
        languages[leg] = {
            n: decoded.as_int(table.get(n), f"shards.{leg}.{n}") for n in names
        }
        if set(table) - set(names):
            raise findings.RefusedError(
                f"shards.{leg}: unknown {sorted(set(table) - set(names))}"
            )
    counts = [lint_shards, *(n for t in languages.values() for n in t.values())]
    if min(counts) < 1 or max(counts) > ceiling or ceiling > MATRIX_LIMIT:
        raise findings.RefusedError(
            "shards: every count from 1 to the ceiling, and the ceiling at"
            f" most {MATRIX_LIMIT}"
        )
    return Costs(platforms, images, lint_shards, ceiling, languages)
