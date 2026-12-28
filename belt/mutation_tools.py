"""The mutation tools the belt pins `lazy`, and what adopts each (#3158).

A task that names the tool's environment does not install a lazy tool
with it: the leg that starts the tool does (#3460). Each tool is named
here once, as mise installs it, with the one tracked file that adopts
its language's mutation, and `adoption` is the leg's own first step
(#2895).

mutmut and StrykerJS are not here: the belt's pytest environment and the
repository's own lockfile hold them.

It imports no leg, so naming a tool brings none of what runs it.
Imported, never run; stdlib only.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from belt.skipped import Skip
from belt.tracked import has

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True)
class LazyTool:
    """One lazy tool: mise's name for it, and the file that adopts it."""

    name: str
    file: str

    def adoption(self, root: Path | None = None) -> str | Skip:
        """Find the tracked file that adopts the tool's leg.

        Returns:
            The file, or the skip where the tree does not track it.

        """
        if has(self.file, root=root):
            return self.file
        return Skip(f"no {self.file} tracked")


CARGO_MUTANTS = LazyTool("cargo:cargo-mutants", ".cargo/mutants.toml")
GOMU = LazyTool("go:github.com/sivchari/gomu/cmd/gomu", ".gomuignore")
