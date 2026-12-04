"""Derive a versioned release's facts and its VEX with stele.

publish.yml's `facts` and `sbom` steps (#1934 moved them out of the
workflow, #2191 out of release/derive-facts.sh and
release/derive-vex.sh). stele derives every fact and every statement
and validates them at construction (publish.yml has why); this names
their inputs and routes what stele prints.

- `facts`: run from the caller's checkout, with VERSION, IMAGE_TITLE,
  IMAGE_DESCRIPTION (either may be empty), GITHUB_REPOSITORY,
  GITHUB_SERVER_URL and GITHUB_OUTPUT. stele's `facts=` and `epoch=`
  lines are the step's outputs; its other lines print.
- `vex`: run from the job's workspace, the inventories in dist/, with
  VERSION, SBOM_BASENAME (empty names the repository), SBOM_CREATED and
  GITHUB_REPOSITORY. The ecosystems and the author are the assert
  policy's (blastRadius), the document id its vexId template, and the
  release view's product the verify policy's resourceUri (stele#397,
  #1372). Every other inventory in dist/ is covered under its own
  document name. Writes dist/<base>-<version>.vex.openvex.json; a
  gate-class advisory with no decision fails here.

Exit status: stele's own.
"""

import argparse
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from belt import typed_std

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

# The canon's tree, whose policies and decisions the VEX is derived by.
CANON = Path(__file__).absolute().parent.parent.parent

# The lines of stele's facts that are the step's outputs.
OUTPUTS = ("facts=", "epoch=")


def stele(*args: str, capture: bool = False) -> subprocess.CompletedProcess[str]:
    """Run the belt's stele, its standard error passed through.

    Returns:
        The finished process; its standard output when captured.

    """
    return subprocess.run(
        [typed_std.on_path("stele"), "derive", *args],
        stdout=subprocess.PIPE if capture else None,
        text=True,
        check=False,
    )


def facts(env: Mapping[str, str]) -> int:
    """Derive the facts, the outputs to GITHUB_OUTPUT.

    Returns:
        stele's exit status; nothing is written when it failed.

    """
    done = stele(
        "facts",
        "--archetype",
        "versioned",
        "--version",
        env["VERSION"],
        "--repo",
        env["GITHUB_REPOSITORY"],
        "--server-url",
        env["GITHUB_SERVER_URL"],
        "--git-dir",
        ".",
        "--title",
        env["IMAGE_TITLE"],
        "--description",
        env["IMAGE_DESCRIPTION"],
        capture=True,
    )
    if done.returncode != 0:
        return done.returncode
    lines = done.stdout.splitlines()
    with Path(env["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as out:
        out.write("".join(f"{x}\n" for x in lines if x.startswith(OUTPUTS)))
    print("".join(f"{x}\n" for x in lines if not x.startswith(OUTPUTS)), end="")
    return 0


def vex(env: Mapping[str, str]) -> int:
    """Derive the release's VEX over every inventory in dist/.

    The documents' base is SBOM_BASENAME, or the repository's name, a
    leading dot dropped either way, as the inventories were named.

    Returns:
        stele's exit status.

    """
    version = env["VERSION"]
    named = env["SBOM_BASENAME"] or env["GITHUB_REPOSITORY"].rpartition("/")[2]
    base = named.removeprefix(".")
    return stele(
        "vex",
        "--policy",
        f"{CANON}/slsa/assert-policy.json",
        "--verify-policy",
        f"{CANON}/slsa/verify-policy.json",
        "--inventories",
        "dist",
        "--release-view",
        f"dist/{base}-{version}.spdx.json",
        "--vex",
        f"{CANON}/security/vex",
        "--repo",
        env["GITHUB_REPOSITORY"],
        "--version",
        version,
        "--released",
        env["SBOM_CREATED"],
        "--out",
        f"dist/{base}-{version}.vex.openvex.json",
    ).returncode


MODES: dict[str, Callable[[Mapping[str, str]], int]] = {"facts": facts, "vex": vex}


class Args(argparse.Namespace):
    """The command's one argument, typed as parsed."""

    mode: str


def main(argv: list[str], *, env: Mapping[str, str] | None = None) -> int:
    """Run one derivation.

    Returns:
        stele's exit status.

    """
    parser = argparse.ArgumentParser(
        prog="belt derive-release",
        description="Derive a versioned release's facts or its VEX with stele",
    )
    modes: tuple[str, ...] = tuple(MODES)
    parser.add_argument("mode", choices=modes)
    args = parser.parse_args(argv, namespace=Args())
    return MODES[args.mode](os.environ if env is None else env)
