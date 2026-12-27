"""Refuse a release whose version is not its workspace's (#3385).

A Rust class builds from a tag, and what it builds carries the
manifest's version: a tag that says another would ship one release under
two names. So the build job asks before it compiles anything. The
canon's workspaces state their version once, in `[workspace.package]`,
and every member inherits it, so members that disagree are refused
before the tag is compared with any of them.

Asked of every member a release class ships, a pgrx extension among
them. A cargo-fuzz harness is outside every class
(belt/release/exclude_flags.py), so the version it states is its own.

Exit status: 0 the workspace's version is the one given, 1 refused.
"""

import argparse

from belt import cargo_workspace, decoded, findings
from belt.release import exclude_flags


def versions(document: dict[str, object]) -> set[str]:
    """Read the versions the members a release ships state.

    A package that is not the shape cargo prints is the reader's refusal.

    Returns:
        Each version, once.

    """
    packages = [
        decoded.as_object(package, f"packages[{i}]")
        for i, package in enumerate(
            decoded.as_array(document.get("packages"), "packages")
        )
    ]
    harnesses = exclude_flags.harnesses(document)
    return {
        decoded.as_str(package.get("version"), f"packages[{i}].version")
        for i, package in enumerate(packages)
        if package.get("name") not in harnesses
    }


def hold(version: str, stated: set[str]) -> None:
    """Hold the release's version to the one the workspace states.

    Raises:
        findings.RefusedError: no member states one, the members disagree,
            or they agree on another.

    """
    if not stated:
        raise findings.RefusedError(
            "no workspace member is released: there is no version to hold the tag to",
            annotate=True,
        )
    if len(stated) > 1:
        raise findings.RefusedError(
            "workspace members disagree on version;"
            " canon is [workspace.package] inheritance",
            annotate=True,
        )
    (manifest,) = stated
    if manifest != version:
        raise findings.RefusedError(
            f"tag says {version}, manifest says {manifest}", annotate=True
        )


class Args(argparse.Namespace):
    """The command's arguments, typed as parsed."""

    version: str


def main(argv: list[str]) -> int:
    """Hold the version given to the workspace in the working directory.

    Returns:
        0 when they agree; a refusal is the launcher's to write.

    """
    parser = argparse.ArgumentParser(
        prog="belt manifest-version",
        description="Refuse a release whose version is not its workspace's",
    )
    parser.add_argument("version", help="the version released, without its leading v")
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    hold(args.version, versions(cargo_workspace.workspace()))
    return 0
