"""The scheduled fuzz search for Go (#316, #445, #1897): audit:go-fuzz.

The task's comment in mise/config.toml says what the run is and is not.
What a run keeps is belt/fuzz_search.py's rule, measured by
belt/fuzz_measure.py.

Run from the repository root, by the task, which skips a tree with no
go.mod tracked unless FUZZ_TARGET is set. FUZZ_SECONDS is each target's whole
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

from belt import audit_legs, findings, fuzz_measure, fuzz_search, tracked

TASK = "audit:go-fuzz"
GO = "go"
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
        check=False,
    )
    return [] if done.returncode != 0 else [s for s in done.stdout.splitlines() if s]


def untracked(seeds: str) -> list[str] | None:
    """List the untracked files among a target's seeds.

    Returns:
        Their paths from the repository root; None when git fails.

    """
    done = subprocess.run(
        [tracked.GIT, "ls-files", "-z", "-o", "--", f"{seeds}/"],
        capture_output=True,
        check=False,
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
                GO,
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

    def __init__(self, stage: Path, work: Path) -> None:
        """Start a run with nothing failed, crashed or placed."""
        self.stage = stage
        self.work = work
        self.half = fuzz_search.budget() // 2
        self.failed: list[str] = []
        self.crashed = 0
        self.ran = 0
        self.placed: list[str] = []

    def prepared(self, target: Target) -> list[str] | None:
        """Place an unmerged proposal among the seeds, and empty the cache.

        What a proposal holds for the target is placed among its seeds
        for the run, so a second run builds on the first. The cache is
        the finds, so it starts empty for each target.

        Returns:
            The untracked files already among the seeds; None when a
            step failed, which is named.

        """
        where = f"{target.package}.{target.name}"
        before = untracked(target.seeds)
        proposal = (
            None
            if before is None
            else fuzz_search.proposed(target.seeds, Path(target.seeds))
        )
        if before is None or proposal is None:
            self.failed.append(f"{where}(corpus)")
            return None
        self.placed += [f"{target.seeds}/{name}" for name in proposal]
        clean = subprocess.run(
            [GO, "clean", "-fuzzcache"], cwd=target.module, check=False
        )
        if clean.returncode != 0:
            self.failed.append(f"{where}(cache)")
            return None
        return before

    def target(self, target: Target) -> bool:
        """Search one target, stage what it keeps, and say what it kept.

        Returns:
            False when git could not list the seeds or go name its
            cache, which ends the run; else True.

        """
        self.ran += 1
        log = self.work / str(self.ran)
        plain, race = Path(f"{log}.plain"), Path(f"{log}.race")
        where = f"{target.package}.{target.name}"
        before = self.prepared(target)
        if before is None:
            return True
        passes = [
            f"{where}({mode})"
            for mode, out, on in (("plain", plain, False), ("race", race, True))
            if not target.fuzz(self.half, out, race=on)
        ]
        crashes = self.crashes(target, before, plain, race)
        if crashes is None:
            return False
        # A failed pass that staged no input is named by the closing finding.
        if crashes == 0:
            self.failed += passes
        candidates = cached(target)
        if candidates is None:
            return False
        # Every module's targets are measured (#1899): rel is the package
        # directory from the repository root, and the measurement runs in
        # the module that owns it.
        replay = Path(f"{log}.measure")
        kept = fuzz_search.select(
            target.leg,
            Path(target.seeds),
            lambda: fuzz_measure.go(target.leg, target.rel, target.name, replay),
            lambda f: fuzz_search.stage(f, self.stage, f"{target.seeds}/{f.name}"),
            candidates,
        )
        if kept is None:
            self.failed.append(f"{where}(measure)")
            return True
        start, end, n = kept
        plain_says, race_says = (
            fuzz_search.timing(
                fuzz_search.last_new_go(f.read_text(encoding="utf-8")), self.half
            )
            for f in (plain, race)
        )
        fuzz_search.summary(
            f"- `{target.name}` in {target.package} ({target.leg}): corpus {start}%"
            f" to {end}%, {n} input(s) kept, {crashes} crash(es);"
            f" plain: {plain_says}; race: {race_says}"
        )
        return True

    def crashes(
        self, target: Target, before: list[str], plain: Path, race: Path
    ) -> int | None:
        """Stage each failing input Go wrote among the seeds, each a finding.

        Staged as crash-<name> and moved out of the tree, where it would
        fail the measurement; each finding quotes the pass that wrote it
        (#2120).

        Returns:
            How many were staged; None when git cannot list the seeds.

        """
        others = untracked(target.seeds)
        if others is None:
            return None
        staged = 0
        where = f" (from {target.module})" if target.module != "." else ""
        for file in others:
            if file in before or file in self.placed:
                continue
            name = posixpath.basename(file)
            path = f"{target.seeds}/crash-{name}"
            if not fuzz_search.stage(Path(file), self.stage, path):
                self.failed.append(f"{target.package}.{target.name}(stage)")
                continue
            Path(file).unlink()
            staged += 1
            wrote = plain if name in plain.read_text(encoding="utf-8") else race
            fuzz_search.crash(
                fuzz_search.failure_lines_go(wrote.read_text(encoding="utf-8")),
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
            1 after the closing finding naming the passes that failed
            with no input staged, or when an input was staged (each its
            own finding); else 0, saying so.

        """
        if self.failed:
            findings.finding(
                "",
                "failing target(s):" + "".join(f" {f}" for f in self.failed),
                ["each failed with no input staged; the output above says why"],
            )
            return 1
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
        [GO, "env", "GOCACHE"],
        cwd=target.module,
        stdout=subprocess.PIPE,
        text=True,
        check=False,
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
    one = os.environ.get("FUZZ_TARGET", "")
    package_dir = os.environ.get("FUZZ_PACKAGE", "")
    found: list[Target] = []
    failed: list[str] = []
    for mod in modules:
        module = posixpath.dirname(mod) or "."
        for package in _lines([GO, "list", "./..."], module):
            for name in _lines([GO, "test", "-list", "^Fuzz", package], module):
                if not name.startswith("Fuzz") or (one and name != one):
                    continue
                listed = subprocess.run(
                    [GO, "list", "-f", "{{.Dir}}", package],
                    cwd=module,
                    stdout=subprocess.PIPE,
                    text=True,
                    check=False,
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


def run(search: Search, modules: list[str]) -> int:
    """Search each target in turn, and close the run.

    Returns:
        0 when there was nothing to search (no target ran and none
        failed `go list`), or every target ran clean; 1 when
        FUZZ_TARGET names no target, a step ends the run, or after the
        closing verdict, which a target `go list` could not place
        reaches whether or not another ran (#2279).

    """
    one = os.environ.get("FUZZ_TARGET", "")
    found, search.failed = targets(modules, Path.cwd().resolve())
    if not all(search.target(target) for target in found):
        return 1
    if not search.ran and one:
        fuzz_search.unknown(one, "of this tree's Go packages")
        return 1
    if not (search.ran or search.failed):
        print(f"{TASK}: no Go fuzz targets, skipped")
        return 0
    fuzz_search.staged_under(TASK, search.stage)
    return search.verdict()


def main(argv: list[str]) -> int:
    """Search every Go fuzz target of the tree, or FUZZ_TARGET's.

    Returns:
        0 when every target ran clean, or the tree's packages hold none;
        1 after a finding.

    """
    argparse.ArgumentParser(
        prog="fuzz-search-go", description="Run the scheduled Go fuzz search"
    ).parse_args(argv)
    # The task skips a tree with no go.mod unless FUZZ_TARGET names a
    # target there, which is red.
    modules = tracked.tracked(":!vendor/**", ":!*/vendor/*", "go.mod", "*/go.mod")
    if not modules:
        fuzz_search.unknown(
            os.environ.get("FUZZ_TARGET", ""), "of this tree (no go.mod tracked)"
        )
        return 1
    if shutil.which(GO) is None:
        findings.finding("", "go.mod present but go missing — pin go in mise.toml")
        return 1
    stage = fuzz_search.stage_dir()
    with tempfile.TemporaryDirectory() as work:
        search = Search(stage, Path(work))
        # The seeds placed in the tree are removed however the run ends.
        try:
            return run(search, modules)
        finally:
            for seed in search.placed:
                Path(seed).unlink(missing_ok=True)
