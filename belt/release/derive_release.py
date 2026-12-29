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
  GITHUB_REPOSITORY. The ecosystems and the author are the policy's
  (blastRadius), the document id its vexId template, and the release
  view's product its build.resourceUri (stele#397, #1372). Every other
  inventory in dist/ is covered under its own document name. Writes
  dist/<base>-<version>.vex.openvex.json; a gate-class advisory with
  no decision fails here.

Exit status: 1 an input not set, else stele's own.
"""

import argparse
import io
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, inputs, pinned, stele_findings, workflow_command
from belt.tree import ROOT

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

# The lines of stele's facts that are the step's outputs.
OUTPUTS = ("facts", "epoch")


def facts(env: Mapping[str, str]) -> int:
    """Derive the facts, the outputs to GITHUB_OUTPUT.

    An input not set is the reader's refusal.

    Returns:
        stele's exit status; nothing is written when it failed.

    """
    done = subprocess.run(
        [
            pinned.tool("stele"),
            "derive",
            "facts",
            "--archetype",
            "versioned",
            "--version",
            inputs.required("VERSION", env=env),
            "--repo",
            inputs.required("GITHUB_REPOSITORY", env=env),
            "--server-url",
            inputs.required("GITHUB_SERVER_URL", env=env),
            "--git-dir",
            ".",
            "--title",
            inputs.stated("IMAGE_TITLE", env=env),
            "--description",
            inputs.stated("IMAGE_DESCRIPTION", env=env),
        ],
        stdout=subprocess.PIPE,
    )
    if done.returncode != 0:
        return done.returncode
    outputs: dict[str, str] = {}
    # A newline alone ends a line: a description may hold any other
    # character `splitlines` ends one at, and JSON writes it as it is.
    for line in io.StringIO(decoded.load_text(done.stdout)):
        said = line.removesuffix("\n")
        name, equals, value = said.partition("=")
        if equals and name in OUTPUTS:
            outputs[name] = value
        else:
            print(said)
    workflow_command.assign(Path(inputs.required("GITHUB_OUTPUT", env=env)), outputs)
    return 0


def vex(env: Mapping[str, str]) -> int:
    """Derive the release's VEX over every inventory in dist/.

    The documents' base is SBOM_BASENAME, or the repository's name, a
    leading dot dropped either way, as the inventories were named. An
    input not set is the reader's refusal.

    Returns:
        stele's exit status.

    """
    version = inputs.required("VERSION", env=env)
    repo = inputs.required("GITHUB_REPOSITORY", env=env)
    _, repository = repo.split("/")
    base = (env.get("SBOM_BASENAME") or repository).removeprefix(".")
    return subprocess.run([
        pinned.tool("stele"),
        "derive",
        "vex",
        "--policy",
        f"{ROOT}/{stele_findings.POLICY}",
        "--inventories",
        "dist",
        "--release-view",
        f"dist/{base}-{version}.spdx.json",
        "--vex",
        f"{ROOT}/security/vex",
        "--repo",
        repo,
        "--version",
        version,
        "--released",
        inputs.required("SBOM_CREATED", env=env),
        "--out",
        f"dist/{base}-{version}.vex.openvex.json",
    ]).returncode


MODES: dict[str, Callable[[Mapping[str, str]], int]] = {"facts": facts, "vex": vex}


class Args(argparse.Namespace):
    """The command's one argument, typed as parsed."""

    mode: str


def main(argv: list[str]) -> int:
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
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    return MODES[args.mode](os.environ)
