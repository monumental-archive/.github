"""Stage and name the pgrx artifact image's inputs (#1381).

Verbs for build-pgrx-images.yml, which kept them inline until #1381:
`stage` builds the per-architecture trees the image copies, and
`prove` proves the pushed image the way a consumer uses it, through the
three steps below it: the recipe's Dockerfile, the extension's name and
the base image.

STAGE.

The artifact image (docker/pgrx-artifact.Dockerfile) copies one tree per
architecture, `staged/<arch>/image/`, holding the image's one layout on
every major (#1298): `/lib` and `/share/extension`, and under
`/usr/share/licenses/<extension>/` the notices of what the library was
compiled from (#3448). This builds those trees from the verified release
tarballs the extension build produced, the same bytes the release
attests, so the image has one byte path.

For each of amd64 and arm64 it extracts
`<tarballs>/<name>-<version>-pg<major>-linux-<arch>.tar.gz` into
`staged/<arch>/tarball/` and copies the Debian tree the tarball installs,
`pkgroot/usr/lib/postgresql/<major>/lib` and
`pkgroot/usr/share/postgresql/<major>/extension`, into
`staged/<arch>/image/lib` and `staged/<arch>/image/share/extension`.
The tarball's `LICENSES/` and `THIRD-PARTY-LICENSES/`, beside `pkgroot/`,
go whole under `staged/<arch>/image/usr/share/licenses/<extension>/`,
the extension named by its control file.
`<name>` is the crate directory's last segment with `-` as `_`, as
cargo-pgrx names the extension. It reads nothing else of the tarball.

Refusals, each on stderr as an error workflow command and exit 1:

- a missing tarball: the extension build did not produce that cell;
- a directory of notices that is a link or holds one, whatever it points
  at: what writes them writes files and directories alone;
- a tarball without its `lib` or `extension` directory, or without
  either directory of notices;
- a tarball whose `extension` directory does not hold one control file.

THE RECIPE'S DOCKERFILE. The Dockerfile for one of the consumer
proof's two recipes (docs/release.md), the text the workflow used to
write through a heredoc: `copy` COPYs the image's one layout into the
stock postgres's own directories, `path` puts the image whole under
/extensions/ext. Both references must carry `@sha256:`; an unpinned one
is refused by name and renders nothing, so no unpinned base can reach a
build (#1381: a base named by a build argument is decided where the
build runs, out of lint:from-digests' sight, so the text is rendered
here instead of tracked).

THE EXTENSION'S NAME. The name of the one extension the artifact image
ships, the stem of the one `*.control` file in the staged
`share/extension/` tree it was built from. The consumer proof creates
that name and no other (#1439): the stock image's own extension
directory holds 45-47 contrib control files, and picking the first of
them created adminpack or amcheck on every major. A tree with no
control file, or more than one, is refused by name: the proof cannot
tell what it is proving.

THE BASE IMAGE. The `[build]` row for the major from
docker/pgrx-base-images.toml: the digest-pinned image the extension was
built against, so the proof installs it where it was built. A major
with no row is refused by name.

    belt pgrx-images stage --version V --crate-dir DIR --pg MAJOR
                         [--tarballs DIR] [--out DIR]
    belt pgrx-images prove --image REF --record FILE --pg MAJOR
                         --canon DIR --staged DIR

PROVE. Proves a pushed artifact image the way a consumer uses it
(#1381). It reads the digest from the record the push step wrote
({pg, image, tag, digest}) and pulls the image back BY DIGEST, never by
tag, through exactly the documented recipes (docs/release.md), built
on the stock postgres the extension was built on (the `[build]` row of
the canon's docker/pgrx-base-images.toml):

    every major   `copy`: the image's one layout COPYed into the system
                  directories, and docker/pgrx-copy-proof.sh runs
                  CREATE EXTENSION (as root, through su postgres);
    18 and above  `path`: the image whole under /extensions/ext, and
                  docker/pgrx-path-proof.sh (as postgres) loads it
                  through extension_control_path and
                  dynamic_library_path.

The COPY recipe creates the extension named by the one control file of
the staged tree the image was built from (#1439). Below 18 there is no
extension_control_path, so there is nothing to prove on the second
recipe and it says so. Every Dockerfile is rendered, and so every
refusal met, before the first docker call; a docker call that fails
ends the proof with its status. Each proof container is given the
canon's finding writer (#1934), the workflow-command writer (#1660)
and the tracked-file producer (#1986) it sources, mounted read-only.
"""

import argparse
import contextlib
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import archives, decoded, findings, pg_major, workflow_command

if TYPE_CHECKING:
    from collections.abc import Callable

ARCHES = ("amd64", "arm64")
# The directories of notices a release tarball holds beside `pkgroot/`.
NOTICES = (Path("LICENSES"), Path("THIRD-PARTY-LICENSES"))


def major(pg: str, subject: str = "") -> int:
    """Read a Postgres major, `subject` the file that names it.

    The mapping's keys and `--pg` are majors, each spelled as its own
    number: `17.2` is a version, and `018` names no row.

    Returns:
        It, as the number majors order by.

    Raises:
        findings.RefusedError: it is not written as one.

    """
    with contextlib.suppress(decoded.UndecodableError):
        number = pg_major.major_of(pg)
        if str(number) == pg:
            return number
    raise findings.RefusedError(
        f"{pg!r} is not a Postgres major", subject=subject, annotate=True
    )


def tarball_name(crate_dir: str, version: str, pg: str, arch: str) -> str:
    """Name the release tarball for one cell.

    Returns:
        `<name>-<version>-pg<major>-linux-<arch>.tar.gz`, the name from
        the crate directory's last segment with `-` as `_`.

    """
    name = Path(crate_dir).name.replace("-", "_")
    return f"{name}-{version}-pg{pg}-linux-{arch}.tar.gz"


def stage_arch(tarball: Path, pg: str, arch_dir: Path, shown: str) -> None:
    """Extract one tarball and copy what the image ships into its tree.

    `extension_name`'s refusal, of a tarball that ships no one extension,
    propagates.

    Raises:
        findings.RefusedError: the tarball is missing, has a link among
            its notices, or lacks `lib`, `extension` or a directory of
            notices.

    """
    if not tarball.is_file():
        raise findings.RefusedError(
            f"missing {shown} — the extension build did not produce this cell",
            annotate=True,
        )
    # Beside the image, so nothing but what is copied can reach it.
    unpacked = arch_dir / "tarball"
    archives.extract(tarball, unpacked)
    lib = Path("pkgroot/usr/lib/postgresql") / pg / "lib"
    share = Path("pkgroot/usr/share/postgresql") / pg / "extension"
    # Before what is missing: a directory of notices that is a link to
    # nothing is a link, and named as one.
    for rel in NOTICES:
        notices = unpacked / rel
        for entry in (notices, *sorted(notices.rglob("*"))):
            if entry.is_symlink():
                raise findings.RefusedError(
                    f"{shown}: {entry.relative_to(unpacked)} is a link;"
                    " notices are files and directories alone",
                    annotate=True,
                )
    for rel in (lib, share, *NOTICES):
        if not (unpacked / rel).is_dir():
            raise findings.RefusedError(f"{shown} has no {rel}", annotate=True)
    licences = Path("usr/share/licenses") / extension_name(unpacked / share)
    shipped = {
        lib: Path("lib"),
        share: Path("share/extension"),
        **{rel: licences / rel for rel in NOTICES},
    }
    for rel, into in shipped.items():
        # A link in the library's or the extension's directory ships as one.
        shutil.copytree(unpacked / rel, arch_dir / "image" / into, symlinks=True)


class Cell(NamedTuple):
    """What names one major's tarballs: the crate, the version, the major."""

    crate_dir: str
    version: str
    pg: str


def stage(cell: Cell, tarballs: Path, out: Path, shown: str) -> None:
    """Stage both architectures, in order, stopping at the first refusal.

    `shown` is the tarball directory as the messages name it. A refusal
    from either architecture propagates as stage_arch raised it.

    """
    for arch in ARCHES:
        name = tarball_name(cell.crate_dir, cell.version, cell.pg, arch)
        stage_arch(tarballs / name, cell.pg, out / arch, f"{shown}/{name}")


RECIPES = {
    "copy": (
        "COPY --from=ext /lib/ /usr/lib/postgresql/{pg}/lib/\n"
        "COPY --from=ext /share/extension/ /usr/share/postgresql/{pg}/extension/\n"
        "COPY --from=ext /usr/share/licenses/ /usr/share/licenses/\n"
    ),
    "path": "COPY --from=ext / /extensions/ext/\n",
}


def consumer_dockerfile(recipe: str, image: str, base: str, pg: str) -> str:
    """Render one consumer proof recipe's Dockerfile.

    Returns:
        `FROM <image> AS ext`, `FROM <base>`, then the recipe's COPY lines.

    Raises:
        findings.RefusedError: a reference that is not pinned by digest.

    """
    for role, ref in (("extension image", image), ("base image", base)):
        if "@sha256:" not in ref:
            raise findings.RefusedError(
                f"the {role} {ref} is not pinned by digest (@sha256:); the"
                " consumer proof builds only from pinned references",
                annotate=True,
            )
    return f"FROM {image} AS ext\nFROM {base}\n" + RECIPES[recipe].format(pg=pg)


def extension_name(tree: Path) -> str:
    """Name the one extension a staged `share/extension/` tree ships.

    Returns:
        The stem of its one `*.control` file.

    Raises:
        findings.RefusedError: no control file, or more than one.

    """
    controls = sorted(p.stem for p in tree.glob("*.control"))
    if not controls:
        raise findings.RefusedError(
            f"{tree} holds no extension control file; the artifact image"
            " ships no extension for the consumer proof to create",
            annotate=True,
        )
    if len(controls) > 1:
        raise findings.RefusedError(
            f"{tree} holds {len(controls)} extension control files"
            f" ({', '.join(controls)}); the consumer proof creates the one"
            " extension the artifact image ships and cannot tell which",
            annotate=True,
        )
    return controls[0]


def read_object(path: Path, load: Callable[[Path], object]) -> dict[str, object]:
    """Read a file the proof is given, decoded by `load`.

    Returns:
        Its one object or table.

    Raises:
        findings.RefusedError: it cannot be read or decoded, or holds
            something else; the file is the finding's subject.

    """
    try:
        return decoded.as_object(load(path), "the document")
    except decoded.UndecodableError as err:
        raise findings.RefusedError(str(err), subject=str(path), annotate=True) from err


def base_image(table: Path, pg: str) -> str:
    """Name the image the extension was built against, for one major.

    Returns:
        The `[build]` row's digest-pinned reference.

    Raises:
        findings.RefusedError: the file does not decode, `[build]` is not a
            table, it has no row for the major, or the row is not a reference.

    """
    rows = read_object(table, decoded.toml_file).get("build", {})
    # `build` must be a table and its row a reference: `build = false`
    # and a row of `[]` died here as a TypeError, and `build = "x16"`
    # matched pg 16 as a substring (#1556).
    if not decoded.is_object(rows):
        raise findings.RefusedError(
            f"[build] in {table} is not a table of majors", annotate=True
        )
    if pg not in rows:
        raise findings.RefusedError(
            f"pg{pg} has no build image in {table}", annotate=True
        )
    ref = rows[pg]
    if not isinstance(ref, str) or not ref:
        raise findings.RefusedError(
            f"pg{pg}'s build image in {table} is not a reference", annotate=True
        )
    return ref


# The first major with extension_control_path, so the `path` recipe.
PATH_RECIPE_FLOOR = 18
# What each proof container is given to write with: the finding writer
# (#1934) and the workflow-command writer (#1660) it sources from its own
# directory.
WRITERS = ("findings.sh", "workflow-command.sh")


class Proof(NamedTuple):
    """What one consumer proof is run against."""

    image: str
    record: Path
    pg: str
    canon: Path
    staged: Path


def record_digest(record: Path) -> str:
    """Read the digest the push step recorded.

    Returns:
        The record's `digest`, empty when it carries none, so the
        reference built from it is refused as unpinned.

    """
    digest = read_object(record, decoded.json_file).get("digest")
    return digest if isinstance(digest, str) else ""


def writer_mounts(canon: Path) -> list[str]:
    """Mount the canon's writers into a proof container.

    `canon` is absolute: docker reads a bare relative name as a volume's.

    Returns:
        docker run's `-v` and `-e` arguments.

    """
    mounts: list[str] = []
    for name in WRITERS:
        mounts += ["-v", f"{canon}/mise/{name}:/opt/org/{name}:ro"]
    return [*mounts, "-e", "ORG_FINDINGS_WRITER=/opt/org/findings.sh"]


def docker(*args: str) -> int:
    """Run docker, its output the step's.

    Returns:
        Its exit status.

    """
    return subprocess.run(["docker", *args]).returncode


def prove(proof: Proof) -> int:
    """Build and run each recipe the major has, copy first.

    Every refusal (an unreadable record, a staged tree without one
    extension, a major with no build image or that is none, a reference
    not pinned by digest) is met before the first docker call.

    Returns:
        0 when every recipe proved, else the failing docker call's status.

    """
    digest = record_digest(proof.record)
    ext = extension_name(proof.staged)
    base = base_image(proof.canon / "docker" / "pgrx-base-images.toml", proof.pg)
    ref = f"{proof.image}@{digest}"
    below = major(proof.pg) < PATH_RECIPE_FLOOR
    recipes = ["copy"] if below else ["copy", "path"]
    rendered = {r: consumer_dockerfile(r, ref, base, proof.pg) for r in recipes}
    canon = proof.canon.resolve()
    mount = ["-v", f"{canon}/docker:/proof:ro", *writer_mounts(canon)]
    tags = {
        "copy": f"consumer-proof:pg{proof.pg}",
        "path": f"consumer-path-proof:pg{proof.pg}",
    }
    runs = {
        "copy": [*mount, tags["copy"], "bash", "/proof/pgrx-copy-proof.sh", ext],
        "path": [
            "--user",
            "postgres",
            *mount,
            tags["path"],
            "bash",
            "/proof/pgrx-path-proof.sh",
        ],
    }
    with tempfile.TemporaryDirectory() as context:
        for recipe, text in rendered.items():
            dockerfile = Path(context) / f"{recipe}.Dockerfile"
            dockerfile.write_text(text)
            build = ["buildx", "build", "--file", str(dockerfile), "--load"]
            calls = (
                [*build, "--tag", tags[recipe], context],
                ["run", "--rm", *runs[recipe]],
            )
            for call in calls:
                status = docker(*call)
                if status:
                    return status
    if below:
        workflow_command.say(
            f"pg{proof.pg}: below 18, no extension_control_path;"
            " path proof not applicable"
        )
    return 0


class Args(argparse.Namespace):
    """The arguments every verb's parser may set, typed as parsed."""

    verb: str
    version: str
    crate_dir: str
    pg: str
    tarballs: str
    out: str
    image: str
    record: Path
    canon: Path
    staged: Path


def main(argv: list[str]) -> int:
    """Run one verb, or refuse with the workflow's error line.

    A refused input is the launcher's to write, as an error line.

    Returns:
        0 on success, else a failing docker call's status.

    """
    parser = argparse.ArgumentParser(
        prog="belt pgrx-images", description=__doc__.splitlines()[0]
    )
    verbs = parser.add_subparsers(dest="verb", required=True)
    staging = verbs.add_parser("stage")
    staging.add_argument("--version", required=True)
    staging.add_argument("--crate-dir", required=True)
    staging.add_argument("--pg", required=True)
    staging.add_argument("--tarballs", default="tarballs")
    staging.add_argument("--out", default="staged")
    proving = verbs.add_parser("prove")
    proving.add_argument("--image", required=True)
    proving.add_argument("--record", type=Path, required=True)
    proving.add_argument("--pg", required=True)
    proving.add_argument("--canon", type=Path, required=True)
    proving.add_argument("--staged", type=Path, required=True)
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if args.verb == "prove":
        return prove(Proof(args.image, args.record, args.pg, args.canon, args.staged))
    stage(
        Cell(args.crate_dir, args.version, args.pg),
        Path(args.tarballs),
        Path(args.out),
        args.tarballs.rstrip("/"),
    )
    return 0
