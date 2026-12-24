"""Read the repository's pnpm lockfile, for every leg that asks it (#3084).

pnpm is the org's JavaScript package manager, so what a JavaScript tree
runs is what its root `pnpm-lock.yaml` pins. This module alone names
that file and knows how it spells an entry; a caller says which package
it looks for.

- `read(root=None)`: the root lockfile's text, or None where git does
  not track one: an untracked lockfile is not the repository's. `root`
  is taken as `tracked.has` takes it. A tracked lockfile that does not
  read or decode is refused, the lockfile the finding's subject.
- `ENTRY`: the pattern of one package's entry, its `{name}` the
  caller's pattern for the package's name.

stdlib only.
"""

from pathlib import Path

from belt import decoded, findings, tracked

LOCKFILE = "pnpm-lock.yaml"

# A package's entry, a key two spaces in, quoted where the name is
# scoped: `  vitest@4.1.12:` and `  '@vitest/coverage-v8@4.1.12':`. A
# name under a project's dependencies, or as a peer inside another
# package's key, is no entry.
ENTRY = r"(?m)^  '?{name}@\d"


def read(root: Path | None = None) -> str | None:
    """Read the root lockfile, where git tracks one.

    Returns:
        Its text, or None where it is untracked.

    Raises:
        findings.RefusedError: it did not read or decode, its subject
            the lockfile.

    """
    if not tracked.has(LOCKFILE, root):
        return None
    try:
        return decoded.load_text(Path(root or "", LOCKFILE).read_bytes())
    except (OSError, decoded.UndecodableError) as err:
        raise findings.RefusedError(str(err), subject=LOCKFILE) from err
