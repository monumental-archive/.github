"""vendored's helpers, shared by both suites (#2706).

tests/unit/test_vendored.py and its tests/repo twin import them from
here: a helper two suites need lives in tests/support.
"""

import hashlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support


TASK = "lint:vendored"
COMMIT = "90dacfc6c25f151fc3d48fdba150c677e9dddf1d"
SKILL = b"# upstream skill\n"
REFERENCE = b"# upstream reference\n"
MANIFEST = "vendor/atlas/PINNED.toml"
HINT = (
    "  vendored text is verified, never linted: re-fetch from a full commit "
    "or an archive and update PINNED.toml in the same change"
)

# The two sources a manifest may state.
REPOSITORY = {
    "repo": "https://github.com/ariga/atlas",
    "commit": COMMIT,
    "upstream_path": "skills/atlas",
}
ARCHIVE = {
    "archive": "https://example.org/suite/suite-1.0.tgz",
    "sha256": "5e" * 32,
    "upstream_path": "suite-1.0",
}


def sha(data: bytes) -> str:
    """Hash bytes the way the manifest records them.

    Returns:
        The lowercase hex sha256.

    """
    return hashlib.sha256(data).hexdigest()


def manifest(
    files: dict[str, bytes],
    source: dict[str, str] = REPOSITORY,
    drop: str = "",
) -> str:
    """Render a PINNED.toml over some files, from a source less one key.

    Returns:
        The manifest text, with an [omitted] table that must not matter.

    """
    head = {**source, "retrieved": "2026-11-13"}
    lines = ["# Pinned upstream copy - do NOT edit these files by hand."]
    lines += [f'{k} = "{v}"' for k, v in head.items() if k != drop]
    lines += ["", "[files]"]
    lines += [f'"{p}" = "{sha(b)}"' for p, b in files.items()]
    lines += ["", "[omitted]", '"references/cloud.md" = "not taken"']
    return "\n".join(lines) + "\n"


PINNED = {"SKILL.md": SKILL, "references/lint.md": REFERENCE}


def skill_tree(
    overrides: dict[str, bytes | str | None] | None = None,
) -> dict[str, bytes | str]:
    """Build a correct one-manifest tree, then apply `overrides`.

    A path mapped to None is removed.

    Returns:
        The tree's files, by path.

    """
    files: dict[str, bytes | str] = {
        "README.md": "ours\n",
        MANIFEST: manifest(PINNED),
        "vendor/atlas/SKILL.md": SKILL,
        "vendor/atlas/references/lint.md": REFERENCE,
    }
    for path, body in (overrides or {}).items():
        if body is None:
            files.pop(path)
        else:
            files[path] = body
    return files


class Tree:
    """A planted git tree the lint reads."""

    def __init__(self, root: Path, track: support.Track) -> None:
        """Hold the tree and its tracker."""
        self.root = root
        self.track = track

    def plant(self, files: dict[str, bytes | str]) -> None:
        """Write each file and track the tree."""
        for rel, body in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(body, str):
                path.write_text(body)
            else:
                path.write_bytes(body)
        self.track(self.root)


def red(*messages: str, verified: int = 1, manifests: int = 1) -> list[str]:
    """Render a red run's stderr: each finding, then the summary.

    Returns:
        The lines, in order.

    """
    summary = (
        f"{TASK}: {verified} files verified against {manifests} manifests, "
        f"{len(messages)} problems above"
    )
    return [*(f"{TASK}: {m}" for m in messages), summary, HINT]
