"""The pgrx release path's one answer to "which release came before?" (#1592).

Every site that needs the previous release asks it here: the Release
PR's derivation (belt generate-pgrx-upgrade), the mint guard
(belt/release/tag_release.py) and the build's backstop and upgrade execution
(build-pgrx-extension.yml). They used to answer it two ways, the
derivation from the extension's own upgrade graph and the guards from
GitHub's "latest" release with a `v` on its tag, and so could name
different predecessors on the same release, or the guards none at all:
an imported tag scheme (#762), a burned head (#816) and a maintenance
release published after a newer one each split them.

THE PREDECESSOR. The candidates are the versions an `<ext>--<from>--<to>.sql`
in the extension's `sql/` directory upgrades TO that are LOWER than the
version under release, newest first: an upgrade graph is the record of
what was published, where a tag scheme is only a fact about a
repository's past. Lower, not merely other: releasing 1.2.5 on an older
line while 1.3.0 is published, the predecessor is 1.2.4, and a path from
1.3.0 would be a downgrade.
The predecessor is the first candidate a non-draft release carries this
extension's tarballs for, with that release's tag, whatever it is named.
A candidate no release carries burned, or lost its release, and is passed
over. No installable candidate at all is the one meaning of first publish.

Stdlib only, so the logic sits under the coverage and mutation legs
(#1352). The answers are pure functions of the listing, the `sql/`
directory's file names and the version (`parse_listing`, `graph_of`,
`predecessor`, `judge`, `wanted`, `graph_targets`); the modes below read the forge with
`gh` and the directory with one listing, unpack with `belt.archives`
(#2359), and call them.

    belt previous-release guard --repo R --version V --crate-dir D
        Refuse a control file that strands existing installations. The
        upgrade path from the predecessor is derived and proven on the
        Release PR by belt generate-pgrx-upgrade, so by the time a
        tag exists the file exists. This guard is the BACKSTOP for a tag
        minted around that path: a missing script ships green while
        stranding every existing installation at ALTER EXTENSION UPDATE,
        so its absence refuses the release. Exit 1 on the refusal, 0 on
        every other path, each one named.

    belt previous-release fetch --repo R --version V --crate-dir D
            --pg PG --arch ARCH --tarball FILE --dest DIR
        Download and extract the predecessor's tarball of this cell, for
        the upgrade execution, and print the predecessor's version on
        stdout. Prints nothing, and says why on stderr, when there is no
        predecessor or it shipped no tarball of this cell: the
        fresh-install smokes are then the whole story.

The derivation calls `graph_targets` and `write_record` in process: the
union of the extensions' graph targets, and its one forge walk, which
writes the installability record (#825) and answers each predecessor.
The mint guard calls `listing`, `control_parts`, `upgrade_graph` and
`predecessor` in process.

The repository is always the workflow's own `GITHUB_REPOSITORY`, passed
in; nothing here names one.
"""

import argparse
import datetime as dt
import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from belt import archives, decoded, findings, pinned, workflow_command

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

# One listing of every non-draft release's assets, a line per asset. The
# filter only maps, never aggregates: `--paginate` runs it over each page
# in turn, and an aggregate would answer once per page (#825).
LISTING_JQ = (
    ".[] | select(.draft | not)"
    " | {tag: .tag_name, asset: .assets[]?.name}"
    ' | "\\(.tag)\\t\\(.asset)"'
)

RECORD_HEADER = """\
# pgrx installable versions -- DERIVED STATE, not a list to edit (#825).
#
# Which extension versions a non-draft release still CARRIES tarballs
# for, and therefore which versions a database can be sitting on.
# Written by belt generate-pgrx-upgrade on every Release PR, from
# the same forge walk that picks the upgrade derivation's predecessor,
# so the two cannot answer differently.
#
# lint:pg-upgrade-path reads this instead of asking the forge, because
# the gate is deterministic. Without it that check cannot tell a burned
# dead end -- a version whose Release PR committed an upgrade script and
# whose publish then failed -- from a published version nothing was
# derived from, whose every installation is stranded. It used to call
# both "burned", which is green and untrue for the second.
#
# The universe here is the upgrade graph: every version named by a
# tracked <ext>--<from>--<to>.sql was asked about, and nothing else was.
# A line names an extension and the versions the forge carried, newest
# first; an extension whose graph is empty is omitted rather than
# recorded as carrying nothing, since it was never asked.
#
# observed: {observed}
# derived: {provenance}
"""


class Predecessor(NamedTuple):
    """The release an installation can be sitting on before this one."""

    version: str
    tag: str


class Graph(NamedTuple):
    """An extension's upgrade graph, each list newest first."""

    targets: list[str]
    versions: list[str]


def version_key(version: str) -> tuple[int, ...]:
    """Order `X.Y.Z` numerically, by its core where it carries a suffix.

    Returns:
        The core's parts as integers: `1.3.0-rc.1` keys as 1.3.0, so
        1.3.0 is not lower than it and 1.2.x is.

    Raises:
        findings.RefusedError: a part of the core is not a number.

    """
    core = re.sub(r"[-+].*", "", version)
    try:
        return tuple(int(part) for part in core.split("."))
    except ValueError as error:
        raise findings.RefusedError(
            f"{version!r} is not a version, X.Y.Z", annotate=True
        ) from error


def graph_of(scripts: Iterable[str], name: str) -> Graph:
    """Read the extension's upgrade graph from its `sql/` file names.

    Returns:
        The versions something upgrades TO, and every version named
        (both halves), newest first; empty where no name is an edge.

    """
    edge = re.compile(
        r"^" + re.escape(name) + r"--(\d+\.\d+\.\d+)--(\d+\.\d+\.\d+)\.sql$"
    )
    targets: set[str] = set()
    versions: set[str] = set()
    for script in scripts:
        match = edge.match(script)
        if match:
            versions.update(match.groups())
            targets.add(match.group(2))
    return Graph(
        sorted(targets, key=version_key, reverse=True),
        sorted(versions, key=version_key, reverse=True),
    )


def scripts_in(sql_dir: Path) -> list[str]:
    """List the file names in a `sql/` directory.

    Returns:
        The names; none where the directory is absent.

    """
    entries = sql_dir.iterdir() if sql_dir.is_dir() else ()
    return [entry.name for entry in entries if entry.is_file()]


def upgrade_graph(sql_dir: Path, name: str) -> Graph:
    """Read the extension's upgrade graph from its `sql/` directory.

    Returns:
        What `graph_of` reads from the directory's file names.

    """
    return graph_of(scripts_in(sql_dir), name)


def carrier(rows: list[tuple[str, str]], name: str, version: str) -> str | None:
    """Name the non-draft release carrying this version's tarballs.

    Returns:
        The first such release's tag in listing order, or None.

    """
    prefix = f"{name}-{version}-pg"
    return next((tag for tag, asset in rows if asset.startswith(prefix)), None)


def predecessor(
    rows: list[tuple[str, str]], graph: Graph, name: str, version: str
) -> Predecessor | None:
    """Answer which release came before `version` of this extension.

    Returns:
        The newest graph target lower than `version` that a non-draft
        release carries, with that release's tag; None when no candidate
        is installable, the one meaning of first publish.

    """
    ceiling = version_key(version)
    for candidate in graph.targets:
        if version_key(candidate) >= ceiling:
            continue
        tag = carrier(rows, name, candidate)
        if tag is not None:
            return Predecessor(candidate, tag)
    return None


def listing(repo: str) -> tuple[int, list[tuple[str, str]]]:
    """List every non-draft release's assets, one call for all of them.

    Returns:
        `gh`'s status, and `(tag, asset)` per asset, none where it
        failed. A repository with no release answers an empty listing,
        not an error, so a non-zero status is a failed read and never a
        first publish. A listing that is not UTF-8 is `load_text`'s
        refusal.

    """
    result = subprocess.run(
        [
            pinned.tool("gh"),
            "api",
            f"repos/{repo}/releases",
            "--paginate",
            "--jq",
            LISTING_JQ,
        ],
        stdout=subprocess.PIPE,
    )
    if result.returncode != 0:
        return result.returncode, []
    return 0, parse_listing(decoded.load_text(result.stdout))


def parse_listing(text: str) -> list[tuple[str, str]]:
    """Read the listing's lines, `TAG<TAB>ASSET` each.

    Returns:
        `(tag, asset)` per line that has a tab, split at its first; any
        other line is not an asset and is passed over.

    """
    lines = (line.partition("\t") for line in decoded.lines(text))
    return [(tag, asset) for tag, sep, asset in lines if sep]


def extension_name(crate_dir: str) -> str:
    """Name the extension: the crate directory's basename, `-` as `_`.

    Returns:
        What `basename DIR | tr - _` printed.

    """
    return Path(crate_dir).name.replace("-", "_")


class Verdict(NamedTuple):
    """The guard's answer: whether it refuses, and what it says."""

    refused: bool
    message: str


def judge(
    rows: list[tuple[str, str]], scripts: Collection[str], crate_dir: str, version: str
) -> Verdict:
    """Decide whether this release strands an existing installation.

    `scripts` are the file names in the crate's `sql/` directory.

    Returns:
        A refusal naming the missing upgrade script and the predecessor's
        release; otherwise the path that needs none, or the script found.

    """
    name = extension_name(crate_dir)
    if carrier(rows, name, version) is not None:
        return Verdict(
            refused=False, message=f"re-run of {version}; upgrade path not applicable"
        )
    prev = predecessor(rows, graph_of(scripts, name), name, version)
    if prev is None:
        return Verdict(
            refused=False,
            message="no previous release; first publish needs no upgrade path",
        )
    script = f"{name}--{prev.version}--{version}.sql"
    if script not in scripts:
        return Verdict(
            refused=True,
            message=(
                f"no upgrade path {crate_dir}/sql/{script} from published"
                f" {prev.version} ({prev.tag}) — existing installations would"
                " be stranded"
            ),
        )
    return Verdict(
        refused=False, message=f"upgrade path {prev.version} -> {version} present"
    )


def guard(repo: str, version: str, crate_dir: str) -> int:
    """Refuse a release whose predecessor has no upgrade path to it.

    Returns:
        0 on every path that needs no upgrade script, or `gh`'s own
        status where reading the listing failed.

    Raises:
        findings.RefusedError: the predecessor has no upgrade path.

    """
    status, rows = listing(repo)
    if status != 0:
        return status
    verdict = judge(rows, scripts_in(Path(crate_dir) / "sql"), crate_dir, version)
    if verdict.refused:
        raise findings.RefusedError(verdict.message, annotate=True)
    workflow_command.notice(verdict.message)
    return 0


class Args(argparse.Namespace):
    """The flags every mode's parser may set, typed as parsed."""

    mode: str
    repo: str
    version: str
    crate_dir: str
    pg: str
    arch: str
    tarball: str
    dest: str


def wanted(
    rows: list[tuple[str, str]],
    scripts: Collection[str],
    crate_dir: str,
    version: str,
    cell: tuple[str, str],
) -> tuple[Predecessor, str] | None:
    """Name the predecessor's tarball of one `(pg, arch)` cell.

    Returns:
        The predecessor and its asset's name; None on a re-run of this
        version or with no predecessor.

    """
    name = extension_name(crate_dir)
    if carrier(rows, name, version) is not None:
        return None
    prev = predecessor(rows, graph_of(scripts, name), name, version)
    if prev is None:
        return None
    pg, arch = cell
    return prev, f"{name}-{prev.version}-pg{pg}-linux-{arch}.tar.gz"


def fetch(args: Args) -> int:
    """Fetch and extract the predecessor's tarball of this cell.

    Returns:
        0, having printed the predecessor's version where it was fetched;
        `gh`'s status where the listing failed.

    """
    status, rows = listing(args.repo)
    if status != 0:
        return status
    scripts = scripts_in(Path(args.crate_dir) / "sql")
    cell = wanted(rows, scripts, args.crate_dir, args.version, (args.pg, args.arch))
    if cell is None:
        workflow_command.notice(
            "no previous release; upgrade execution skipped", stream=sys.stderr
        )
        return 0
    prev, asset = cell
    download = subprocess.run(
        [
            pinned.tool("gh"),
            "release",
            "download",
            prev.tag,
            "--repo",
            args.repo,
            "--pattern",
            asset,
            "--output",
            args.tarball,
        ],
        stderr=subprocess.DEVNULL,
    )
    if download.returncode != 0:
        workflow_command.notice(
            f"{prev.tag} shipped no {asset}; upgrade execution skipped",
            stream=sys.stderr,
        )
        return 0
    archives.extract(Path(args.tarball), Path(args.dest))
    workflow_command.value(f"{prev.version}\n")
    return 0


def control_parts(control: str) -> tuple[Path, str]:
    """Split a control file's path into its `sql/` directory and name.

    Returns:
        The sibling `sql/` directory, and the extension's name.

    """
    path = Path(control)
    return path.parent / "sql", path.name.removesuffix(".control")


def write_record(
    rows: list[tuple[str, str]], controls: list[str], version: str, out: str
) -> list[Predecessor | None]:
    """Write the installability record and answer each predecessor.

    The derivation's one forge walk (#825, #1592): the record names, for
    every version each extension's graph names, those a non-draft release
    carries; an extension whose graph is empty is omitted.

    Returns:
        Each control file's predecessor, in order; None where it has none.

    """
    lines: dict[str, str] = {}
    answers: list[Predecessor | None] = []
    for control in controls:
        sql_dir, name = control_parts(control)
        graph = upgrade_graph(sql_dir, name)
        if graph.versions:
            carried = [v for v in graph.versions if carrier(rows, name, v)]
            lines[name] = " ".join([name, *carried])
        answers.append(predecessor(rows, graph, name, version))
    header = RECORD_HEADER.format(
        observed=dt.datetime.now(dt.UTC).date().isoformat(),
        provenance=f"v{version}",
    )
    body = "\n".join(lines[name] for name in sorted(lines)) + "\n"
    Path(out).write_text(header + body)
    return answers


def graph_targets(controls: list[str], below: str | None = None) -> list[str]:
    """Union the extensions' graph targets, newest first.

    Returns:
        Every version any graph upgrades TO; empty is the empty graph.
        With `below`, only those lower than it: the predecessor's
        candidates.

    """
    union: set[str] = set()
    for control in controls:
        union.update(upgrade_graph(*control_parts(control)).targets)
    ceiling = version_key(below) if below else None
    return [
        version
        for version in sorted(union, key=version_key, reverse=True)
        if ceiling is None or version_key(version) < ceiling
    ]


def main(argv: list[str]) -> int:
    """Parse the mode and its flags, and answer.

    Returns:
        The mode's exit status.

    """
    parser = argparse.ArgumentParser(
        prog="belt previous-release", description=__doc__.splitlines()[0]
    )
    sub = parser.add_subparsers(dest="mode", required=True)
    fetching = sub.add_parser("fetch")
    for mode in (sub.add_parser("guard"), fetching):
        for flag in ("--repo", "--version", "--crate-dir"):
            mode.add_argument(flag, required=True)
    for flag in ("--pg", "--arch", "--tarball", "--dest"):
        fetching.add_argument(flag, required=True)
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    if args.mode == "guard":
        return guard(args.repo, args.version, args.crate_dir)
    return fetch(args)
