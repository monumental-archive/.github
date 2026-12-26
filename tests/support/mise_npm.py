"""What `mise lock` wrote for a small npm tool, planted as it wrote it.

The recorded files (tests/testdata/SOURCE.md) are kept under `.txt`
names, so that this repository's own linters read them as text and not
as its lockfile, its YAML or its package.json; `plant` gives each its
own name back, bytes unchanged. The tool is `npm:rimraf` 3.0.2, whose
tree is the smallest found that every linter #3280 names refuses: flow
mappings and two lines over 130 columns in `aube-lock.yaml`, and no
`engines` in `package.json`.
"""

from pathlib import Path

RECORDED = Path(__file__).parents[1] / "testdata" / "mise-2026.12.16-npm-rimraf-3.0.2"
TOOL = "npm:rimraf"
CONFIG = f'[tools]\n"{TOOL}" = "3.0.2"\n'
# The tree, from the lock's directory, as the recorded lock's `aube` names it.
TREE = ".mise/locks/npm-rimraf/3.0.2"
AUBE_LOCK = f"{TREE}/aube-lock.yaml"
PACKAGE = f"{TREE}/package.json"
FILES = {
    "mise.lock": "lock.txt",
    AUBE_LOCK: "aube-lock.txt",
    PACKAGE: "package.txt",
}


def plant(root: Path) -> None:
    """Write the config, its lock and the lock's tree in `root`."""
    (root / TREE).mkdir(parents=True)  # and `root`, for a subdirectory
    (root / "mise.toml").write_text(CONFIG)
    for name, recorded in FILES.items():
        (root / name).write_bytes((RECORDED / recorded).read_bytes())
