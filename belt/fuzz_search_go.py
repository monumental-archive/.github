"""The scheduled fuzz search for Go (#316, #445, #1897): audit:go-fuzz.

The task's comment in mise/config.toml says what the run is and is not.
What a run keeps is belt/fuzz_search.py's rule, measured by
belt/fuzz_measure.py.

Run from the repository root. A tree with no go.mod tracked is skipped,
`audit:go-fuzz: no go.mod tracked, skipped`, unless FUZZ_TARGET names a
target, which is red, naming it (#2706). FUZZ_SECONDS is each target's whole
budget, the belt's and no repository's (#1899): 1800 by default, and Go
gives half to its plain pass and half to its race pass. FUZZ_TARGET,
where set, names the one target to search, as repo-deep-tests.yml's
matrix runs it, one runner per target; with FUZZ_PACKAGE, the directory
of its package (`.` at the root), as audit_legs.py's `fuzz-targets`
lists it. Unset, every target is searched, as a local run does; a name
the search cannot find is red, naming it. A failing target is named and
the run goes on to the next, so one crash never hides another's finds.
Each failing input staged is a finding of its own, naming it and
quoting Go's own failure lines (#2120); the closing finding names only
the passes that failed with no input staged. The measurement writes to
a file beside the target's logs, printing its last 40 lines only when
it fails: it prints per seed.

Go replays a target's seeds from its package's testdata alone, so a
proposed seed and each candidate are placed there while it is measured
and removed after: the tree is left as found, but for a failing input,
which is moved to the stage.
"""

import argparse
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
    go_modules,
    selections,
    tracked,
)
from belt.skipped import skipped

TASK = "audit:go-fuzz"
LACKING = "no '--- FAIL: ' line"


def _lines(argv: list[str], cwd: str) -> list[str]:
    """Ask go for a listing, its errors dropped.

    Returns:
        The lines it printed; none when it failed.

    """
    done = subprocess.run(
        argv,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    return [] if done.returncode != 0 else [s for s in done.stdout.splitlines() if s]


def untracked(seeds: str) -> list[str] | None:
    """List the untracked files among a target's seeds.

    Returns:
        Their paths from the repository root; None when git fails.

    """
    done = subprocess.run(
        ["git", "ls-files", "-z", "-o", "--", f"{seeds}/"],
        capture_output=True,
    )
    return tracked.split(done.stdout) if done.returncode == 0 else None


class Target:
    """One Go fuzz target: its module, package and place in the tree."""

    def __init__(self, module: str, package: str, name: str, rel: str) -> None:
        """Name the target and where its seeds live."""
        self.module = module
        self.package = package
        self.name = name
        self.rel = rel
        self.seeds = (
            f"testdata/fuzz/{name}" if rel == "." else f"{rel}/testdata/fuzz/{name}"
        )
        short = name.removeprefix("Fuzz")
        self.leg = audit_legs.leg_name(short if rel == "." else f"{rel}-{short}")

    def fuzz(self, half: int, log: Path, *, race: bool) -> bool:
        """Run one -fuzz pass, printing its output and writing it to `log`.

        Returns:
            Whether it passed.

        """
        race_flag = ["-race"] if race else []
        mode = "race detector on" if race else "plain"
        print(f"{TASK}: {self.name} in {self.package} for {half}s, {mode}", flush=True)
        env = os.environ | {"CGO_ENABLED": "1"} if race else None
        status = fuzz_search.teed(
            [
                "go",
                "test",
                *race_flag,
                "-fuzz",
                f"^{self.name}$",
                "-fuzztime",
                f"{half}s",
                self.package,
            ],
            log,
            cwd=self.module,
            env=env,
        )
        return status == 0


class Search:
    """One run over a tree's Go targets, and what it found."""

    def __init__(self, stage: Path, work: Path, unplaced: list[str]) -> None:
        """Start a run with nothing crashed, failed by the targets unplaced."""
        self.stage = stage
        self.work = work
        self.half = fuzz_search.budget() // 2
        self.failed = unplaced
        self.crashed = 0
        self.ran = 0

    def prepared(self, target: Target) -> tuple[list[str], list[str]] | None:
        """Empty the cache, and place an unmerged proposal among the seeds.

        The cache is the finds, so it starts empty for each target. What
        a proposal holds for the target is then placed among its seeds
        for the run, so a second run builds on the first; nothing is
        placed when a step before it fails.

        Returns:
            The untracked files already among the seeds, and the seeds
            placed, by their paths from the repository root; None when
            a step failed, which is named.

        """
        where = f"{target.package}.{target.name}"
        before = untracked(target.seeds)
        if before is None:
            self.failed.append(f"{where}(corpus)")
            return None
        if subprocess.run(["go", "clean", "-fuzzcache"], cwd=target.module).returncode:
            self.failed.append(f"{where}(cache)")
            return None
        try:
            proposal = fuzz_search.proposed(target.seeds, Path(target.seeds))
        except findings.RefusedError as refused:
            refused.write()
            self.failed.append(f"{where}(corpus)")
            return None
        return before, [f"{target.seeds}/{name}" for name in proposal]

    def target(self, target: Target) -> bool:
        """Search one target, stage what it keeps, and say what it kept.

        The seeds placed for it are removed however the search ends.

        Returns:
            False when git could not list the seeds or go name its
            cache, which ends the run; else True.

        """
        self.ran += 1
        seeds = self.prepared(target)
        if seeds is None:
            return True
        before, placed = seeds
        try:
            return self.searched(target, before + placed)
        finally:
            for seed in placed:
                Path(seed).unlink()

    def searched(self, target: Target, known: list[str]) -> bool:
        """Run both passes over a prepared target, and keep what raises it.

        `known` are the files among the seeds before the passes ran.

        Returns:
            False when git could not list the seeds or go name its
            cache; else True.

        """
        # Each pass, and the measurement, writes to a log named after it.
        logs = {step: self.work / step for step in ("plain", "race", "measure")}
        where = f"{target.package}.{target.name}"
        passes = [
            f"{where}({mode})"
            for mode in ("plain", "race")
            if not target.fuzz(self.half, logs[mode], race=mode == "race")
        ]
        crashes = self.crashes(target, known, logs["plain"], logs["race"])
        if crashes is None:
            return False
        # A failed pass that staged no input is named by the closing finding.
        if not crashes:
            self.failed += passes
        candidates = cached(target)
        if candidates is None:
            return False
        # Every module's targets are measured (#1899), each in the module
        # it was listed under (#2462).
        try:
            start, end, n = fuzz_search.select(
                target.leg,
                Path(target.seeds),
                lambda: fuzz_measure.go(
                    target.leg, target.module, target.rel, target.name, logs["measure"]
                ),
                lambda f: fuzz_search.stage(f, self.stage, f"{target.seeds}/{f.name}"),
                candidates,
            )
        except findings.RefusedError as refused:
            refused.write()
            self.failed.append(f"{where}(measure)")
            return True
        except subprocess.CalledProcessError:
            # Go's own words are above; the closing finding names it.
            self.failed.append(f"{where}(measure)")
            return True
        plain_says, race_says = (
            fuzz_search.timing(
                fuzz_search.last_new_go(decoded.load_text(log.read_bytes())),
                self.half,
            )
            for log in (logs["plain"], logs["race"])
        )
        fuzz_search.summary(
            f"- `{target.name}` in {target.package} ({target.leg}): corpus {start}%"
            f" to {end}%, {n} input(s) kept, {crashes} crash(es);"
            f" plain: {plain_says}; race: {race_says}"
        )
        return True

    def crashes(
        self, target: Target, known: list[str], plain: Path, race: Path
    ) -> int | None:
        """Stage each failing input Go wrote among the seeds, each a finding.

        Staged as crash-<name> and moved out of the tree, where it would
        fail the measurement; each finding quotes the pass that wrote it
        (#2120). A file in `known` was there before the passes.

        Returns:
            How many were staged; None when git cannot list the seeds.

        """
        others = untracked(target.seeds)
        if others is None:
            return None
        staged = 0
        where = f" (from {target.module})" if target.module != "." else ""
        for file in others:
            if file in known:
                continue
            name = posixpath.basename(file)
            path = f"{target.seeds}/crash-{name}"
            try:
                fuzz_search.stage(Path(file), self.stage, path)
            except findings.RefusedError as refused:
                refused.write()
                self.failed.append(f"{target.package}.{target.name}(stage)")
                continue
            Path(file).unlink()
            staged += 1
            wrote = plain if name in decoded.load_text(plain.read_bytes()) else race
            fuzz_search.crash(
                fuzz_search.failure_lines_go(decoded.load_text(wrote.read_bytes())),
                LACKING,
                path,
                f"{target.name} in {target.package} failed; its input is staged at"
                f" {path} for repo-deep-tests.yml to propose; replay it, once"
                f" proposed, with: go test -run={target.name}/crash-{name}"
                f" {target.package}{where}",
            )
        self.crashed += staged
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
        print(
            f"{TASK}: {self.ran} target(s) ran {self.half}s plain and"
            f" {self.half}s raced, clean"
        )
        return 0


def cached(target: Target) -> list[Path] | None:
    """List what the search left in the fuzz cache: the candidates.

    Returns:
        Each file, in name order; None when go cannot name its cache.

    """
    cache = subprocess.run(
        ["go", "env", "GOCACHE"],
        cwd=target.module,
        stdout=subprocess.PIPE,
        text=True,
    )
    if cache.returncode != 0:
        return None
    finds = Path(cache.stdout.strip()) / "fuzz" / target.package / target.name
    return sorted(finds.iterdir()) if finds.is_dir() else []


def targets(modules: list[str], root: Path) -> tuple[list[Target], list[str]]:
    """List the Go fuzz targets the run searches.

    Every module's packages' `Fuzz` tests, or the one FUZZ_TARGET and
    FUZZ_PACKAGE name.

    Returns:
        The targets, in module and package order, and each
        `<package>.<target>(list)` whose package directory go could not
        name.

    """
    one = os.environ.get("FUZZ_TARGET")
    package_dir = os.environ.get("FUZZ_PACKAGE")
    found: list[Target] = []
    failed: list[str] = []
    for mod in modules:
        module = posixpath.dirname(mod) or "."
        for package in _lines(["go", "list", "./..."], module):
            for name in _lines(["go", "test", "-list", "^Fuzz", package], module):
                if not name.startswith("Fuzz") or (one and name != one):
                    continue
                listed = subprocess.run(
                    ["go", "list", "-f", "{{.Dir}}", package],
                    cwd=module,
                    stdout=subprocess.PIPE,
                    text=True,
                )
                if listed.returncode != 0:
                    failed.append(f"{package}.{name}(list)")
                    continue
                directory = listed.stdout.strip()
                rel = (
                    "."
                    if directory == str(root)
                    else directory.removeprefix(f"{root}/")
                )
                if not package_dir or rel == package_dir:
                    found.append(Target(module, package, name, rel))
    return found, failed


def run(stage: Path, work: Path, modules: list[str]) -> int:
    """Search each target in turn, and close the run.

    Returns:
        0 when there was nothing to search (no target ran and none
        failed `go list`), or every target ran clean; 1 when a step
        ends the run, or from the closing verdict, which a target `go
        list` could not place reaches whether or not another ran
        (#2279). FUZZ_TARGET naming no target, and the closing
        finding, are refusals.

    """
    one = os.environ.get("FUZZ_TARGET")
    found, unplaced = targets(modules, Path.cwd().resolve())
    search = Search(stage, work, unplaced)
    if not all(search.target(target) for target in found):
        return 1
    if not search.ran and one:
        fuzz_search.unknown(one, "of this tree's Go packages")
    if not (search.ran or search.failed):
        print(f"{TASK}: no Go fuzz targets, skipped")
        return 0
    fuzz_search.staged_under(TASK, search.stage)
    return search.verdict()


def main(argv: list[str]) -> int:
    """Search every Go fuzz target of the tree, or FUZZ_TARGET's.

    Returns:
        0 when every target ran clean, the tree's packages hold none, or
        the tree tracks no go.mod and no target is named; 1 when a step
        ends the run or an input was staged.

    Raises:
        findings.RefusedError: go missing; a target named on a tree with
            no go.mod and the closing finding are refusals too.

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
    if shutil.which("go") is None:
        raise findings.RefusedError(go_modules.NO_GO)
    stage = fuzz_search.stage_dir()
    with tempfile.TemporaryDirectory() as work:
        return run(stage, Path(work), modules)
