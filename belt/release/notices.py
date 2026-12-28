"""Fill a release's stage with the licence texts it owes (#3416, #3446).

Org canon: docs/release.md, "An artifact carries the licences of what is
in it". Every artifact that holds compiled code holds two directories
beside it, the same in every class:

  LICENSES/               the repository's own tracked `LICENSES/`, whole
  THIRD-PARTY-LICENSES/   the licence text and the copyright notice of
                          everything compiled into the artifact, for its
                          target, from the lock that built it

One helper, called by every class: `fill`, in process, or this command,

    belt notices LANGUAGE --target TARGET --stage DIR
            [--features FEATURES] PACKAGE...

from the top of the repository being released. LANGUAGE names the half
that writes the second directory (WRITERS); PACKAGE is each package the
artifact ships, as that language names one. A package with no text to
give refuses the release, by name.

THE TOOL IS THE BELT'S, installed here and by no workflow: `mise x`, on
the belt's own config and lock, installs the one tool it names and
starts it. So a class that ships compiled code cannot call this and
forget the install, and a build leg stays without the rest of the belt.

Exit status: 0 filled, 1 refused, else the failing tool's.
"""

import argparse
import json
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import decoded, findings, project_licence, tracked, tree

if TYPE_CHECKING:
    from collections.abc import Callable

OWN = "LICENSES"
THIRD_PARTY = "THIRD-PARTY-LICENSES"


class Shipment(NamedTuple):
    """What one artifact compiles in: its packages, for one target.

    `features` is what each package was built with in place of its
    default features, as cargo's `--no-default-features --features` takes
    them; empty, the defaults.
    """

    packages: list[str]
    target: str
    features: str = ""


def belt_tool(key: str, *command: str) -> bytes:
    """Run a tool the belt pins, installed first where it is not.

    `key` is the tool's `[tools]` key, and the belt's config and lock are
    named to mise beside the caller's own. The tool's stderr is this
    process's; one that fails raises, having said why.

    Returns:
        Its standard output.

    """
    env = os.environ | {
        "MISE_GLOBAL_CONFIG_FILE": str(tree.MISE / "config.toml"),
        "MISE_LOCKED": "1",
    }
    return subprocess.run(
        ["mise", "x", key, "--", *command], check=True, env=env, stdout=subprocess.PIPE
    ).stdout


def write(text: bytes, path: Path) -> None:
    """Write one licence text, mode 0644 asserted, never the umask's."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text)
    path.chmod(0o644)


def own(stage: Path) -> None:
    """Copy the repository's tracked licence texts into the stage.

    Raises:
        findings.RefusedError: it tracks none.

    """
    texts = tracked.tracked(f"{OWN}/")
    if not texts:
        raise findings.RefusedError(
            f"no tracked {OWN}/ — an artifact carries its repository's licence texts",
            annotate=True,
        )
    for path in texts:
        write(Path(path).read_bytes(), stage / path)


def accepted(deny: dict[str, object], expression: str) -> str:
    """Write cargo-about's config from the repository's own licence policy.

    What `deny.toml` allows, for every crate and for the one an
    exception names, and what the project itself is under, which its own
    crates are and cargo-deny passes as private. A build dependency is
    kept: one such as openssl-src compiles the C that is linked in.

    A policy that is not cargo-deny's shape is the reader's refusal.

    Returns:
        The config, TOML.

    """
    licences = decoded.as_object(deny.get("licenses"), "licenses")
    allow = names(licences.get("allow"), "licenses.allow")
    ours = project_licence.licensees(expression)
    every = allow + [licence for licence in ours if licence not in allow]
    exceptions: dict[str, list[str]] = {}
    listed = decoded.as_array(licences.get("exceptions", []), "licenses.exceptions")
    for i, item in enumerate(listed):
        where = f"licenses.exceptions[{i}]"
        exception = decoded.as_object(item, where)
        crate = decoded.as_str(exception.get("crate"), f"{where}.crate")
        exceptions.setdefault(crate.partition("@")[0], []).extend(
            names(exception.get("allow"), f"{where}.allow")
        )
    lines = [f"accepted = {json.dumps(every)}", "ignore-dev-dependencies = true"]
    for crate, extra in exceptions.items():
        lines += ["", f"[{json.dumps(crate)}]", f"accepted = {json.dumps(extra)}"]
    return "\n".join([*lines, ""])


def names(value: object, where: str) -> list[str]:
    """Read a list of licences.

    Returns:
        Each, in order.

    """
    return [
        decoded.as_str(item, f"{where}[{i}]")
        for i, item in enumerate(decoded.as_array(value, where))
    ]


# The half that writes a language's THIRD-PARTY-LICENSES/: what is shipped,
# and the directory it fills.
WRITERS: dict[str, Callable[[Shipment, Path], None]] = {}


def fill(language: str, shipment: Shipment, stage: Path) -> None:
    """Fill a stage with both directories, the artifact's own files beside them.

    A repository with no licence text, and a package with none to give,
    are each a refusal.
    """
    own(stage)
    WRITERS[language](shipment, stage / THIRD_PARTY)


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    language: str
    target: str
    stage: Path
    features: str
    packages: list[str]


def main(argv: list[str]) -> int:
    """Fill one stage.

    Returns:
        The exit status: 0 filled, else the failing tool's.

    """
    parser = argparse.ArgumentParser(
        prog="belt notices",
        description="Fill a release's stage with the licence texts it owes",
    )
    languages: list[str] = list(WRITERS)
    parser.add_argument("language", choices=languages)
    parser.add_argument("--target", required=True)
    parser.add_argument("--stage", required=True, type=Path)
    parser.add_argument(
        "--features", default="", help="built with these in place of the defaults"
    )
    parser.add_argument("packages", nargs="+", metavar="PACKAGE")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    try:
        fill(
            args.language,
            Shipment(args.packages, args.target, args.features),
            args.stage,
        )
    except subprocess.CalledProcessError as failed:
        return failed.returncode
    return 0
