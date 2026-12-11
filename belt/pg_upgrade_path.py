"""lint:pg-upgrade-path: every published pgrx version reaches the current one.

Every PUBLISHED extension version must reach the current one by
`ALTER EXTENSION <name> UPDATE` (#816, #825). A gate-time repository
invariant, not a release step: it runs in `ci` so a Release PR goes red
while the fix is still cheap. It is the check that caught #816: the
derivation had silently produced no upgrade path at all after a burned
release, and this was the only thing that noticed.

pgrx repos set `default_version` to the crate version, so every
release mints a new extension version whether or not the SQL surface
moved. With no path joining an installed version to the new one, a
user's only route is DROP and CREATE, and these functions are
routinely used inside CHECK constraints and expression indexes, so
DROP either errors on those dependencies or, with CASCADE, silently
removes them.

REACHABILITY, not "is the current version some script's target":
Postgres walks the shortest path across the whole graph, so a single
new script can leave older published versions stranded while a
target-only check stays green. Every version that owes a path must
reach the current one by some chain of `<name>--<from>--<to>.sql`. A
release that derived no script (#816) is caught here too: every
version before it owes a path to a version the graph never names.

Which versions owe a path is two questions (#825). A `from` owes one: a
later release was derived from it. A `to`-only version owes one only if
it published, which the graph cannot say: it burned (#816, #821), or it
published and the next release was not derived from it. The release
path's record (RECORD, written by `belt generate-pgrx-upgrade` from
the same forge walk that picks the derivation's predecessor) can. It is
read as data, with no forge call of its own, because the gate is
deterministic. The record may ACCUSE, never excuse, and a record that
is present is held to the derived-state law: it carries the derivation
that wrote it, and anything else is drift, which reds. Not from git
tags either: lint checkouts are shallow and tagless, and imported
repos carry pre-canon tag schemes.

Applicability: a repository with no tracked `*.control` is not a pgrx
repository and this skips clean. A control with no upgrade scripts is a
FIRST PUBLISH and also skips clean: there is no published predecessor
to strand. The crate's version is cargo's own (`cargo pkgid`), so a
workspace-inherited version reads as cargo reads it.

Usage: belt pg-upgrade-path, in the repository's root.

Exit status: 0 every version reaches the current one, 1 refused, 2
usage. A refusal is one finding per line, each an error annotation
under the task's name, written by the launcher (#2706).
"""

import argparse
import collections
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from belt import decoded, findings, tracked, workflow_command

if TYPE_CHECKING:
    from collections.abc import Iterable

EXIT_REFUSED = 1
TASK = "lint:pg-upgrade-path"
# The derived record, at the repository root beside `.coverage-floor`
# and for the same reason (#652, #825). The name is also written by
# `belt generate-pgrx-upgrade`; the end-to-end row in
# tests/unit/release/test_generate_pgrx_upgrade.py derives a tree and
# lints it, so a rename on one side reds rather than silently reading
# nothing.
RECORD = ".pgrx-installable"


def refusals(*lines: str) -> list[findings.RefusedError]:
    """Make a refusal of a graph or a record: one finding per line, in order.

    Returns:
        Each line as an annotated refusal ending EXIT_REFUSED.

    """
    return [
        findings.RefusedError(line, annotate=True, status=EXIT_REFUSED)
        for line in lines
    ]


@dataclass(frozen=True)
class Installable:
    """What the record says of one extension: the versions a release carried.

    `provenance` is the record's derivation and when it observed the
    forge, said beside every judgement the versions decide.
    """

    versions: frozenset[str]
    provenance: str


class Graph:
    """One extension's upgrade scripts as a graph of versions."""

    def __init__(self, name: str, paths: Iterable[str]) -> None:
        """Read the graph off the scripts' names.

        Raises:
            ExceptionGroup: of findings.RefusedError, a script's name is
                not `<name>--<from>--<to>.sql`.

        """
        pattern = re.compile(r"^" + re.escape(name) + r"--(.+?)--(.+)\.sql$")
        self.edges: dict[str, list[str]] = collections.defaultdict(list[str])
        self.released: set[str] = set()
        self.targets: set[str] = set()
        for path in paths:
            match = pattern.match(Path(path).name)
            if not match:
                raise ExceptionGroup(
                    TASK,
                    refusals(
                        f"cannot parse upgrade script name: {Path(path).name}",
                        f"expected {name}--<from>--<to>.sql",
                    ),
                )
            self.edges[match.group(1)].append(match.group(2))
            self.released.add(match.group(1))
            self.targets.add(match.group(2))

    def reaches(self, start: str, version: str) -> bool:
        """Say whether `start` gets to `version` by any chain of scripts.

        Returns:
            Whether it does.

        """
        seen: set[str] = set()
        queue = collections.deque([start])
        while queue:
            node = queue.popleft()  # pragma: no mutate -- with no pop the queue never empties: the mutant only loops
            if node == version:
                return True
            if node in seen:
                continue
            seen.add(
                node
            )  # pragma: no mutate -- unmarked, a cycle only loops; a walk with no cycle ends the same
            queue.extend(self.edges.get(node, ()))
        return False


def read_record(path: str) -> dict[str, Installable] | None:
    """Read what the release path last observed at the forge.

    `None` is no record at all: a tree that has not been through a
    Release PR since #825, where the honest answer is that publication
    is unknown.

    Returns:
        The installable versions by extension, each with the record's
        provenance.

    Raises:
        ExceptionGroup: of findings.RefusedError, the record does not
            carry its derivation, or names an extension twice.

    """
    try:
        text = decoded.load_text(Path(path).read_bytes())
    except FileNotFoundError:
        return None
    # The `# key: value` comments; the derivation is two of them.
    keyed: dict[str, str] = {}
    by_extension: dict[str, set[str]] = {}
    problems: list[str] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("#"):
            key, sep, value = stripped.removeprefix("#").partition(":")
            if sep:
                keyed[key.strip()] = value.strip()
            continue
        if not stripped:
            continue
        extension, *carried = stripped.split()
        if extension in by_extension:
            problems.append(f"line {lineno}: {extension} is named twice")
            continue
        by_extension[extension] = set(carried)
    observed, derived = keyed.get("observed"), keyed.get("derived")
    if not observed or not derived:
        problems.append("carries no `# observed:` and `# derived:` derivation")
    if problems:
        raise ExceptionGroup(
            TASK,
            refusals(
                *(f"{path} {problem}" for problem in problems),
                f"{path} is derived state written by the release path;",
                "regenerate it by re-running the Release PR, never by hand",
            ),
        )
    provenance = f"{derived}, observed {observed}"
    return {
        extension: Installable(frozenset(versions), provenance)
        for extension, versions in by_extension.items()
    }


def notes(
    name: str, version: str, graph: Graph, installable: Installable | None
) -> list[str]:
    """Say what each `to`-only version is, from the record or as an open question.

    A `to`-only version is the open question this check used to close by
    guessing (#825): never call it burned on the strength of a filename.

    Returns:
        The lines to print.

    """
    lines: list[str] = []
    for dead in sorted(v for v in graph.targets - graph.released if v != version):
        if installable is None:
            lines += [
                f"NOTE: {name} {dead} is a target nothing was derived from; no",
                f"      {RECORD} in this tree says whether it published, and",
                "      if it did, installations on it are stranded",
            ]
        elif dead not in installable.versions:
            lines += [
                f"NOTE: {name} {dead} is a target nothing was derived from, and no",
                (
                    "      non-draft release carried its tarballs"
                    f" ({installable.provenance}) —"
                ),
                f"      nothing can be installed on it; need not reach {version}",
            ]
    return lines


def stranded(
    name: str, version: str, graph: Graph, installable: Installable | None
) -> list[str]:
    """Name every version that owes a path and has none.

    A `from` owes a path whatever the record says about it: dropping the
    requirement on the strength of a later observation would let a
    deleted asset retire a real obligation. Only the versions the RECORD
    put on the hook are explained; a `from` is on it for a reason the
    graph already shows.

    Returns:
        The refusal's lines; none when every version reaches `version`.

    """
    owes = set(graph.released)
    if installable is not None:
        owes |= installable.versions & graph.targets
    lost = sorted(v for v in owes if v != version and not graph.reaches(v, version))
    lines: list[str] = []
    for accused in lost:
        if installable is not None and accused not in graph.released:
            lines += [
                f"{name} {accused} is a target nothing was derived from,",
                (
                    "but a non-draft release carries its tarballs"
                    f" ({installable.provenance})"
                ),
                "— it published, so installations on it are stranded",
            ]
    if lost:
        lines.append(
            f"no ALTER EXTENSION UPDATE path to {version} from: {' '.join(lost)}"
        )
    return lines


def judge(name: str, version: str, sql_dir: str, paths: list[str]) -> None:
    """Judge one extension's graph, printing what it found.

    Raises:
        ExceptionGroup: of findings.RefusedError, a version is stranded.

    """
    graph = Graph(name, paths)
    record = read_record(RECORD)
    # None when the record does not exist, and also when it does not
    # name THIS extension (a crate added since the last release): nobody
    # has asked the forge about these versions.
    installable = None if record is None else record.get(name)
    for line in notes(name, version, graph, installable):
        print(line)
    lost = stranded(name, version, graph, installable)
    if lost:
        raise ExceptionGroup(
            TASK,
            refusals(
                *lost,
                f"add {sql_dir}/{name}--<from>--<to>.sql to connect them",
                "an empty file is correct when the SQL surface did not change",
            ),
        )
    # Claim exactly what was checked: without the record, nothing about
    # publication was seen.
    if installable is None:
        workflow_command.notice(
            f"every {name} version a later release was derived from"
        )
        workflow_command.notice(f"reaches {version}; no {RECORD} here, so whether a")
        workflow_command.notice("target-only version published was not checked")
    else:
        workflow_command.notice(f"every installable {name} version reaches {version}")
        workflow_command.notice(f"installable set recorded {installable.provenance}")
    for path in sorted(paths):
        print(f"ok  {Path(path).name}")


def crate_version(crate_dir: str) -> str:
    """Resolve the crate's version as cargo does.

    Returns:
        The version `cargo pkgid` names, or "" when cargo cannot say.

    """
    try:
        done = subprocess.run(
            ["cargo", "pkgid", "--manifest-path", f"{crate_dir}/Cargo.toml"],
            stdout=subprocess.PIPE,
            text=True,
        )
    except FileNotFoundError:
        return ""
    if done.returncode != 0:
        return ""
    # `path+file:///…/crate#1.2.3` or `…#name@1.2.3`: the version is
    # after the last `#` or `@`.
    return re.sub(r".*[@#]", "", done.stdout.strip())


def check() -> None:
    """Judge every tracked extension in the working directory's tree.

    Raises:
        ExceptionGroup: of findings.RefusedError, an extension's graph
            is refused, or its crate version cannot be resolved.

    """
    controls = tracked.tracked("*.control")
    if not controls:
        print(f"{TASK}: no extension control files tracked")
        return
    checked = 0
    for control in controls:
        crate_dir = str(Path(control).parent)
        name = Path(control).name.removesuffix(".control")
        sql_dir = f"{crate_dir}/sql"
        scripts = tracked.tracked(f"{sql_dir}/{name}--*--*.sql")
        if not scripts:
            print(
                f"{TASK}: {name} has no upgrade scripts;"
                " first publish has no predecessor to strand"
            )
            continue
        version = crate_version(crate_dir)
        if not version:
            raise ExceptionGroup(
                TASK,
                refusals(
                    f"could not resolve the {name} crate version"
                    f" from {crate_dir}/Cargo.toml"
                ),
            )
        judge(name, version, sql_dir, scripts)
        checked += 1
    print(f"{TASK}: {checked} extension(s) checked")


def main(argv: list[str]) -> int:
    """Run the lint over the working directory's tree.

    A refused graph or record ends the command at the launcher, each
    line a finding, with EXIT_REFUSED.

    Returns:
        0 when every version reaches the current one; argparse's 2 on a
        usage error.

    """
    parser = argparse.ArgumentParser(
        prog="belt pg-upgrade-path",
        description="Every published pgrx extension version reaches the current one",
    )
    parser.parse_args(argv)
    check()
    return 0
