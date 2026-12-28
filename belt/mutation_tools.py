"""What adopts each mutation leg whose tool the belt pins (#3158).

A repository adopts a language's mutation by tracking one file, the
tool's own config. Each is named here once, and `adoption` is the leg's
own first step (#2895).

mutmut and StrykerJS are not here: the belt's pytest environment and the
repository's own lockfile hold them.

It imports no leg, so asking whether one is adopted brings none of what
runs it. Imported, never run; stdlib only.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from belt.skipped import Skip
from belt.tracked import has

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True)
class MutationTool:
    """One mutation tool, by the file that adopts it."""

    file: str

    def adoption(self, root: Path | None = None) -> str | Skip:
        """Find the tracked file that adopts the tool's leg.

        Returns:
            The file, or the skip where the tree does not track it.

        """
        if has(self.file, root=root):
            return self.file
        return Skip(f"no {self.file} tracked")


CARGO_MUTANTS = MutationTool(".cargo/mutants.toml")
GOMU = MutationTool(".gomuignore")
