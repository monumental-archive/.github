"""Move a tree's canon pins to the newest release, and lock what they name.

    belt canon-bump                     (in the repository, from its root)

Renovate moves these pins on its own schedule; this is the same bump
made by hand (#3461). The newest release is the one GitHub calls the
canon's latest. Its tag, and the commit the tag names, are written at
every canon pin of the tracked files, vendor/ aside:

- YAML: a `uses: <canon>/…@<sha> # vX.Y.Z` that is not commented out, its
  reference quoted or not, and the `ref:` under a lefthook remote's
  `git_url` of the canon;
- Renovate configs: the `github><canon>#vX.Y.Z` preset;
- `mise.toml` and each `mise.<env>.toml`: a
  `git::…/<canon>.git//<path>?ref=<sha>`, and the version in the comment
  that ends its line, where there is one.

Then the tree's locks are written, by what `belt lock-follow` runs
(belt/lock_follow.py), whether or not a pin moved: a bump whose lock
failed is finished by running it again. Nothing is committed.

Exit 0 with one line for each file written; 1 when GitHub or mise
refused, as mise does a lock it would not install from (#3548). Needs
`gh`, signed in, and mise.
"""

import argparse
import re
from pathlib import Path

from belt import (
    canon_pins,
    identity,
    lock_follow,
    mise_config,
    selections,
    tracked,
    workflow_command,
)
from belt.release import forge

SHA = "[0-9a-f]{40}"
TAG = r"v[0-9][\w.+-]*"


def newest(canon: str) -> tuple[str, str]:
    """Read the canon's newest release.

    Returns:
        Its tag, and the commit the tag names.

    """
    tag = forge.api(
        f"read the newest release of {canon}",
        f"repos/{canon}/releases/latest",
        "--jq",
        ".tag_name",
    )
    sha = forge.api(
        f"read the commit {tag} names",
        f"repos/{canon}/commits/{tag}",
        "--jq",
        ".sha",
    )
    return tag, sha


def moved(text: str, canon: str, tag: str, sha: str) -> str:
    """Write a release at every canon pin of one file's text.

    Returns:
        The text, unchanged where it holds no pin or holds this release.

    """
    name = re.escape(canon)
    include = rf"/{name}\.git//[^\"?\s]+\?ref="
    for pattern, wanted in (
        (
            rf"(?m)^([^#\n]*uses:[ \t]*([\"']?){name}/[^@\s]+@){SHA}(\2 # ){TAG}",
            rf"\g<1>{sha}\g<3>{tag}",
        ),
        (rf"(git_url: https://github\.com/{name}\n\s*ref: ){TAG}", rf"\g<1>{tag}"),
        (rf"(github>{name}#){TAG}", rf"\g<1>{tag}"),
        (rf"({include}){SHA}", rf"\g<1>{sha}"),
        (rf"({include}{SHA}\"[\],\t ]*# ){TAG}", rf"\g<1>{tag}"),
    ):
        text = re.sub(pattern, wanted, text)
    return text


def main(argv: list[str]) -> int:
    """Move every canon pin of the tree, then write its locks.

    Returns:
        0; a refused read or lock ends the command at the launcher.

    """
    argparse.ArgumentParser(
        prog="belt canon-bump", description=__doc__.splitlines()[0]
    ).parse_args(argv)
    canon = identity.repository()
    tag, sha = newest(canon)
    surfaces = (*canon_pins.YAML, *canon_pins.RENOVATE)
    named = tracked.tracked(selections.VENDOR, *surfaces)
    for name in (*named, *mise_config.tree_configs()):
        path = Path(name)
        old = canon_pins.read(path)
        new = moved(old, canon, tag, sha)
        if new != old:
            path.write_bytes(new.encode(errors="surrogateescape"))
            workflow_command.say(f"{name}: {canon} is {tag}")
    for name in lock_follow.relock():
        workflow_command.say(f"{name}: locked")
    return 0
