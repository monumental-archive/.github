"""The scheduled fuzz search for Go (#316, #445, #1897): audit:go-fuzz.

The task's file says what the run is and is not.
What a run keeps is belt/fuzz_search.py's rule, measured by
belt/fuzz_measure.py.

Run from the repository root. A tree with no go.mod tracked is skipped,
`audit:go-fuzz: no go.mod tracked, skipped`, unless FUZZ_TARGET names a
target, which is red, naming it (#2706). FUZZ_SECONDS is each target's whole
budget, the repository's own where it names one (#3807): 18000 by default,
and Go gives half to its plain pass and half to its race pass, and one that
leaves a pass no second is refused, since Go reads 0 as no limit. Each pass
runs an input at most 100 times to shrink it: Go's default, 60 seconds an
input, spends most of a large-seed target's budget there (#3378). FUZZ_TARGET,
where set, names the one target to search, as repo-deep-tests.yml's
matrix runs it, one runner per target on each Linux platform the
repository names (#3910); with FUZZ_PACKAGE, the directory of its package
(`.` at the root), as audit_legs.py's `fuzz-targets` lists it. Unset, every target is searched, as a local run does; a name
the search cannot find is red, naming it. A failing target is named and
the run goes on to the next, so one crash never hides another's finds.
Each failing input staged is a finding of its own, naming it and
quoting Go's own failure lines (#2120); the closing finding names only
the passes that failed with no input staged. The measurement writes to
a file beside the target's logs, printing its last 40 lines only when
it fails: it prints per seed.

Go replays a target's seeds from its package's testdata alone, and
writes a failing input there, so each target is searched in a copy of
its own (#3085): every tracked file as it stands on disk, in a scratch
directory that goes when the target ends. The proposed seeds, the
candidates and Go's failing inputs are written in the copy, never in the
repository, and nothing is put back. The run's Go cache is its own too,
in its scratch, so the machine's is neither read nor emptied.
"""

import argparse
import contextlib
import os
import posixpath
import shutil
import subprocess
import tempfile
from pathlib import Path

from belt import (
    audit_legs,
    decoded,
    findings,
    fuzz_measure,
    fuzz_search,
    pinned,
    selections,
    tracked,
    workflow_command,
)
from belt.no_repository import NO_REPOSITORY
from belt.skipped import skipped

TASK = "audit:go-fuzz"
LACKING = "no '--- FAIL: ' line"


def _lines(argv: list[str], cwd: str) -> list[str]:
    """Ask go for a listing, its errors dropped.

    One of a package's tests is its test program's to print, so go is given
    what a test is (#3943).

    Returns:
        The lines it printed; none when it failed.

    """
    done = subprocess.run(
        argv,
        cwd=cwd,
        env=os.environ | NO_REPOSITORY,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    if done.returncode != 0:
        return []
    return [line for line in decoded.lines(decoded.load_text(done.stdout)) if line]


class Target:
    """One Go fuzz target: its module, package and place in the tree."""

    def __init__(self, module: str, package: str, name: str, rel: str) -> None:
        """Name the target and where its seeds live."""
        self.module = module
        self.package = package
        self.name = name
        self.rel = rel
        # How a finding names the target; the step that failed follows it.
        self.where = f"{package}.{name}"
        self.seeds = fuzz_search.go_corpus(rel, name)
        short = name.removeprefix("Fuzz")
        self.leg = audit_legs.leg_name(short if rel == "." else f"{rel}-{short}")

    def fuzz(self, half: int, log: Path, *, race: bool) -> bool:
        """Run one -fuzz pass, printing its output and writing it to `log`.

        Returns:
            Whether it passed.

        """
        race_flag = ["-race"] if race else []
        mode = "race detector on" if race else "plain"
        workflow_command.say(
            f"{TASK}: {self.name} in {self.package} for {half}s, {mode}"
        )
        env = os.environ | NO_REPOSITORY
        if race:
            env["CGO_ENABLED"] = "1"
        status = fuzz_search.teed(
            [
                pinned.toolchain("go"),
                "test",
                *race_flag,
                "-fuzz",
                f"^{self.name}$",
                "-fuzztime",
                f"{half}s",
                "-fuzzminimizetime",
                "100x",
                self.package,
            ],
            log,
            cwd=self.module,
            env=env,
        )
        return status == 0


class Search:
    """One run over a tree's Go targets, and what it found."""

    def __init__(
        self, stage: Path, work: Path, cache: Path, unplaced: list[str]
    ) -> None:
        """Start a run with nothing crashed, failed by the targets unplaced."""
        self.stage = stage
        self.work = work
        self.cache = cache
        self.half = fuzz_search.budget(passes=2)
        self.failed = unplaced
        self.crashed = False
        self.ran = 0

    def target(self, target: Target) -> None:
        """Search one target in a copy of its own, which goes when it ends.

        What an unmerged proposal holds for it is placed among the
        copy's seeds first, so a second run searches on from the first.
        A step that fails before the passes is named, and nothing is run.
        """
        self.ran += 1
        with tempfile.TemporaryDirectory() as scratch:
            copy = Path(scratch)
            try:
                copied(copy)
            except findings.RefusedError as refused:
                refused.write()
                self.failed.append(f"{target.where}(copy)")
                return
            try:
                old = fuzz_search.proposed(target.seeds, copy / target.seeds)
            except findings.RefusedError as refused:
                refused.write()
                self.failed.append(f"{target.where}(corpus)")
                return
            with contextlib.chdir(copy):
                self.searched(target, old)

    def searched(self, target: Target, old: list[str]) -> None:
        """Run both passes over a target, and keep what raises its figure.

        The figure is the tracked seeds', so `old`, the inputs an unmerged
        proposal added to them, are taken out after the passes and judged
        again, before the finds (#3257). Run from the target's copy.
        """
        seeds = Path(target.seeds)
        known = set(seeds.glob("*"))
        # Each pass, and the measurement, writes to a log named after it.
        logs = {step: self.work / step for step in ("plain", "race", "measure")}
        passes = [
            f"{target.where}({mode})"
            for mode in ("plain", "race")
            if not target.fuzz(self.half, logs[mode], race=mode == "race")
        ]
        crashes = self.crashes(target, known, logs["plain"], logs["race"])
        # A failed pass that staged no input is named by the closing finding.
        if not crashes:
            self.failed += passes
        # Every module's targets are measured (#1899), each in the module
        # it was listed under (#2462).
        try:
            candidates = fuzz_search.in_turn(
                [seeds / name for name in old],
                self.cached(target),
                self.work / str(self.ran),
            )
            for name in old:
                (seeds / name).unlink()
            start, end, n = fuzz_search.select(
                target.leg,
                seeds,
                lambda: fuzz_measure.go(
                    target.leg, target.module, target.rel, target.name, logs["measure"]
                ),
                lambda f: fuzz_search.stage(f, self.stage, f"{target.seeds}/{f.name}"),
                candidates,
            )
            plain_says, race_says = (
                fuzz_search.timing(
                    fuzz_search.last_new_go(decoded.text_file(log)),
                    self.half,
                )
                for log in (logs["plain"], logs["race"])
            )
        except findings.RefusedError as refused:
            refused.write()
            self.failed.append(f"{target.where}(measure)")
            return
        except subprocess.CalledProcessError:
            # Go's own words are above; the closing finding names it.
            self.failed.append(f"{target.where}(measure)")
            return
        fuzz_search.summary(
            f"- `{target.name}` in {target.package} ({target.leg}): corpus {start}%"
            f" to {end}%, {n} input(s) kept, {crashes} crash(es);"
            f" plain: {plain_says}; race: {race_says}"
        )

    def cached(self, target: Target) -> list[Path]:
        """List what the search left in the run's fuzz cache: the candidates.

        Returns:
            Each file, in name order.

        """
        finds = self.cache / "fuzz" / target.package / target.name
        return sorted(finds.glob("*"))

    def crashes(self, target: Target, known: set[Path], plain: Path, race: Path) -> int:
        """Stage each failing input Go wrote among the seeds, each a finding.

        Staged as crash-<name> and taken out of the seeds, where it would
        fail the measurement; each finding quotes the pass that wrote it
        (#2120). A file in `known` was there before the passes.

        Returns:
            How many were staged.

        """
        staged = 0
        where = f" (from {target.module})" if target.module != "." else ""
        for file in sorted(set(Path(target.seeds).glob("*")) - known):
            path = f"{target.seeds}/crash-{file.name}"
            try:
                fuzz_search.stage(file, self.stage, path)
            except findings.RefusedError as refused:
                refused.write()
                self.failed.append(f"{target.where}(stage)")
                continue
            file.unlink()
            staged += 1
            wrote = plain if file.name in decoded.text_file(plain) else race
            fuzz_search.crash(
                fuzz_search.failure_lines_go(decoded.text_file(wrote)),
                LACKING,
                path,
                f"{target.name} in {target.package} failed; its input is staged at"
                f" {path} for repo-deep-tests.yml to propose; replay it, once"
                f" proposed, with: go test -run={target.name}/crash-{file.name}"
                f" {target.package}{where}",
            )
        self.crashed |= staged > 0
        return staged

    def verdict(self) -> int:
        """Close a run that searched a target, or failed to place one.

        Returns:
            1 when an input was staged (each its own finding); else 0,
            saying so.

        Raises:
            findings.RefusedError: the closing finding, naming the
                passes that failed with no input staged.

        """
        if self.failed:
            raise findings.RefusedError(
                "failing target(s):" + "".join(f" {f}" for f in self.failed),
                ["each failed with no input staged; the output above says why"],
            )
        if self.crashed:
            return 1
        workflow_command.say(
            f"{TASK}: {self.ran} target(s) ran {self.half}s plain and"
            f" {self.half}s raced, clean"
        )
        return 0


def copied(dest: Path) -> None:
    """Copy every tracked file into `dest`, as it stands on disk.

    Uncommitted edits are in the copy, and a link is copied as a link. A
    tracked file missing from disk is left out.

    Raises:
        findings.RefusedError: a file cannot be copied.

    """
    for name in tracked.tracked():
        file = Path(name)
        if not file.exists(
            follow_symlinks=False,  # pragma: no mutate -- pathlib reads it only for its truth, and None is false
        ):
            continue
        to = dest / file
        try:
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(
                file,
                to,
                follow_symlinks=False,  # pragma: no mutate -- shutil reads it only for its truth, and None is false
            )
        except OSError as err:
            raise findings.RefusedError(f"could not copy {file} to search it") from err


def targets(modules: list[str], root: Path) -> tuple[list[Target], list[str]]:
    """List the Go fuzz targets the run searches.

    Every module's packages' `Fuzz` tests, or the one FUZZ_TARGET and
    FUZZ_PACKAGE name.

    Returns:
        The targets, in module and package order, and each
        `<package>.<target>(list)` whose package directory go could not
        name, or named outside the module, where its seeds cannot be
        measured.

    """
    one = os.environ.get("FUZZ_TARGET")
    package_dir = os.environ.get("FUZZ_PACKAGE")
    found: list[Target] = []
    failed: list[str] = []
    for mod in modules:
        module = posixpath.dirname(mod) or "."
        for package in _lines([pinned.toolchain("go"), "list", "./..."], module):
            for name in _lines(
                [pinned.toolchain("go"), "test", "-list", "^Fuzz", package], module
            ):
                if not name.startswith("Fuzz") or (one and name != one):
                    continue
                listed = subprocess.run(
                    [pinned.toolchain("go"), "list", "-f", "{{.Dir}}", package],
                    cwd=module,
                    stdout=subprocess.PIPE,
                )
                place = f"{package}.{name}(list)"
                if listed.returncode != 0:
                    failed.append(place)
                    continue
                directory = decoded.as_path(
                    decoded.load_text(listed.stdout).strip(),
                    f"go list's directory of {package}",
                )
                if not directory.is_relative_to(root / module):
                    failed.append(place)
                    continue
                rel = str(directory.relative_to(root))
                if not package_dir or rel == package_dir:
                    found.append(Target(module, package, name, rel))
    return found, failed


def run(stage: Path, work: Path, modules: list[str]) -> int:
    """Search each target in turn, and close the run.

    Every go command the run starts takes its cache from `work`, empty
    until the first, through the environment. A path the environment
    names is made absolute first: a target is searched from its copy.

    Returns:
        0 when there was nothing to search (no target ran and none
        failed `go list`), or every target ran clean; 1 from the closing
        verdict, which a target `go list` could not place reaches
        whether or not another ran (#2279). FUZZ_TARGET naming no
        target, and the closing finding, are refusals.

    """
    cache = Path(tempfile.mkdtemp(dir=work))
    os.environ["GOCACHE"] = str(cache)
    for name in ("ORG_FINDINGS", "ORG_FUZZ_SUMMARY"):
        if named := os.environ.get(name):
            os.environ[name] = str(Path(named).absolute())
    one = os.environ.get("FUZZ_TARGET")
    found, unplaced = targets(modules, Path.cwd().resolve())
    search = Search(stage, work, cache, unplaced)
    for target in found:
        search.target(target)
    if not search.ran and one:
        fuzz_search.unknown(one, "of this tree's Go packages")
    if not (search.ran or search.failed):
        return skipped("no Go fuzz targets")
    fuzz_search.staged_under(TASK, search.stage)
    return search.verdict()


def main(argv: list[str]) -> int:
    """Search every Go fuzz target of the tree, or FUZZ_TARGET's.

    Returns:
        0 when every target ran clean, the tree's packages hold none, or
        the tree tracks no go.mod and no target is named; 1 when an
        input was staged.

    A go the repository does not pin, a target named on a tree with no
    go.mod, and the closing finding are refusals.

    """
    argparse.ArgumentParser(
        prog="belt fuzz-search-go", description="Run the scheduled Go fuzz search"
    ).parse_args(argv)
    # A tree with no go.mod is skipped, unless FUZZ_TARGET names a target
    # there, which is red.
    modules = selections.selected("go-modules")
    if not modules:
        named = os.environ.get("FUZZ_TARGET")
        if not named:
            return skipped("no go.mod tracked")
        fuzz_search.unknown(named, "of this tree (no go.mod tracked)")
    pinned.toolchain("go")
    stage = fuzz_search.stage_dir()
    with tempfile.TemporaryDirectory() as work:
        return run(stage, Path(work), modules)
