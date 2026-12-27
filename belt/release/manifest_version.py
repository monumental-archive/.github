"""Refuse a release whose version is not its workspace's (#3332).

A Rust class builds from a tag, and what it builds carries the
manifest's version: a tag that says another would ship one release under
two names. So the build job asks before it compiles anything. The
canon's workspaces state their version once, in `[workspace.package]`,
and every member inherits it, so members that disagree are refused
before the tag is compared with any of them.

Exit status: 0 the workspace's version is the one given, 1 refused.
"""

import argparse

from belt import cargo_workspace, decoded, findings


def versions(document: dict[str, object]) -> set[str]:
    """Read the versions the workspace's packages state.

    A package that is not the shape cargo prints is the reader's refusal.

    Returns:
        Each version, once.

    """
    return {
        decoded.as_str(
            decoded.as_object(package, f"packages[{i}]").get("version"),
            f"packages[{i}].version",
        )
        for i, package in enumerate(
            decoded.as_array(document.get("packages"), "packages")
        )
    }


def hold(version: str, stated: set[str]) -> None:
    """Hold the release's version to the one the workspace states.

    Raises:
        findings.RefusedError: the members disagree, or agree on another.

    """
    if len(stated) != 1:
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
    manifest_path: str | None


def main(argv: list[str]) -> int:
    """Hold the version given to the workspace named, or the one here.

    Returns:
        0 when they agree; a refusal is the launcher's to write.

    """
    parser = argparse.ArgumentParser(
        prog="belt manifest-version",
        description="Refuse a release whose version is not its workspace's",
    )
    parser.add_argument("version", help="the version released, without its leading v")
    parser.add_argument(
        "--manifest-path", help="a crate of the workspace, as cargo's own flag names it"
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    where = ["--manifest-path", args.manifest_path] if args.manifest_path else []
    hold(args.version, versions(cargo_workspace.workspace(where)))
    return 0
