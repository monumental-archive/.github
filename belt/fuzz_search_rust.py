"""The scheduled fuzz search for Rust (#316, #445, #1897): audit:fuzz.

The task's file says what the run is and is not.
What a run keeps is belt/fuzz_search.py's rule, measured by
belt/fuzz_measure.py.

Run from the repository root. A tree with no fuzz/Cargo.toml tracked is
skipped, `audit:fuzz: no fuzz/, skipped`, unless FUZZ_TARGET names a
target, which is red, naming it (#2706). FUZZ_SECONDS is each target's whole
budget, the repository's own where it names one (#3807): 18000 by default,
and one run gets all of it; less than one is refused, since libFuzzer reads
0 as no limit. FUZZ_TARGET, where set, names the one target to
search, as repo-deep-tests.yml's matrix runs it, one runner per target on
each Linux platform the repository names (#3910).
Unset, every target is searched, as a local run does; a name the search
cannot find is red, naming it. A failing target is named and the run
goes on to the next, so one crash never hides another's finds. An input
that takes INPUT_SECONDS or longer is kept as a crash is (#3909). Each
crash staged is a finding of its own, naming its input and quoting what
the log says crashed (#2120); the closing finding names only the
targets that failed with no crash staged, of which nothing is kept
(#3163). The merge and the measurement write to files beside the
target's log, printing their last 40 lines only when they fail: they
print per corpus file.

The nightly is DECLARED by the repository (FUZZ_TOOLCHAIN), never
discovered, and refused with its remedy when it is absent, not
installed, or lacks rust-src.

`belt fuzz-search-rust build` makes the two builds a search uses and
searches nothing (#3530): repo-deep-tests.yml's `fuzz-build` job keeps
them, and every target's runner starts from them.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from belt import (
    audit_legs,
    decoded,
    findings,
    fuzz_corpus,
    fuzz_measure,
    fuzz_search,
    lazy_tools,
    pinned,
    rust_task,
    tracked,
    workflow_command,
)
from belt.skipped import skipped

TASK = "audit:fuzz"
CRASH = re.compile(r"(crash|timeout|oom)-")
LACKING = "no 'panicked at' or 'ERROR: ' line"

# The seconds at which one input is a finding, one figure for every
# repository (#3909): ten times the slowest sound input, rounded up. Of the
# 2,523 tracked inputs of the org's fuzz targets, each run three times by
# this build on both Linux architectures, that one took 859 ms.
INPUT_SECONDS = 9
INPUT_LIMIT = f"-timeout={INPUT_SECONDS}"

# --careful rebuilds std, and in that link an ELF linker's collection of
# unreferenced __start_/__stop_ sections can drop part of libFuzzer's
# coverage tables and keep their counters: the target then refuses to
# start (#3132). This turns that collection off.
KEEP_COVERAGE_TABLES = "-Clink-arg=-Wl,-z,nostart-stop-gc"

UNDECLARED = (
    (
        "AddressSanitizer is cargo-fuzz's default and needs -Zsanitizer,"
        " so stable cannot run it"
    ),
    (
        "declare BOTH toolchains in this repo's mise.rust.toml (mise holds and"
        " locks both):"
    ),
    "  [tools]",
    *(f"  {line}" for line in rust_task.both_pins("nightly-YYYY-MM-DD")),
    "  [env]",
    '  FUZZ_TOOLCHAIN = "nightly-YYYY-MM-DD"',
    "a dated nightly, never bare 'nightly' — a moving channel is not a pinned input",
)


def _listed(argv: list[str], prefix: str) -> bool:
    """Ask rustup for a listing and look for a line.

    Returns:
        Whether it succeeded and printed a line starting `prefix`.

    """
    done = subprocess.run(argv, capture_output=True)
    if done.returncode != 0:
        return False
    lines = decoded.lines(decoded.load_text(done.stdout))
    return any(line.startswith(prefix) for line in lines)


def nightly() -> str:
    """Check the declared nightly sanitized fuzzing needs.

    Returns:
        FUZZ_TOOLCHAIN.

    Raises:
        findings.RefusedError: naming the remedy, when it is undeclared,
            not installed, or lacks rust-src.

    """
    declared = os.environ.get("FUZZ_TOOLCHAIN")
    if not declared:
        raise findings.RefusedError(
            "FUZZ_TOOLCHAIN is not declared — sanitized fuzzing needs a nightly"
            " toolchain",
            UNDECLARED,
        )
    if not _listed([pinned.toolchain("rustup"), "toolchain", "list"], declared):
        raise findings.RefusedError(
            f"FUZZ_TOOLCHAIN='{declared}' is declared but not installed",
            [
                (
                    "it rides the rust pin in mise.rust.toml so it installs before"
                    " tasks run, never mid-run"
                )
            ],
        )
    # --careful implies -Zbuild-std, which rebuilds the standard library
    # from source and fails without rust-src. Asserted with a remedy
    # rather than discovered halfway through a build.
    if not _listed(
        [
            pinned.toolchain("rustup"),
            "component",
            "list",
            "--installed",
            "--toolchain",
            declared,
        ],
        "rust-src",
    ):
        raise findings.RefusedError(
            "the nightly lacks rust-src, which --careful needs (it implies"
            " -Zbuild-std)",
            [
                (
                    "components ride the pin, so declare them there rather than"
                    " adding them by hand:"
                ),
                *(f"  {line}" for line in rust_task.both_pins(declared)),
            ],
        )
    return declared


def toolchain() -> str:
    """Have cargo-fuzz, and then check the nightly.

    Returns:
        FUZZ_TOOLCHAIN.

    """
    lazy_tools.tool("cargo-fuzz")
    return nightly()


def targets() -> list[str]:
    """List the targets to search.

    Returns:
        `cargo fuzz list`'s targets, or FUZZ_TARGET alone.

    Raises:
        findings.RefusedError: the listing fails; FUZZ_TARGET naming none
            of them is `fuzz_search.unknown`'s.

    """
    listed = subprocess.run(
        [pinned.toolchain("cargo"), "fuzz", "list"], stdout=subprocess.PIPE
    )
    if listed.returncode != 0:
        raise findings.RefusedError("cargo fuzz list failed (above)")
    listing = decoded.lines(decoded.load_text(listed.stdout))
    names = [name for name in listing if name]
    one = os.environ.get("FUZZ_TARGET")
    if one and one not in names:
        fuzz_search.unknown(
            one, f"of fuzz/Cargo.toml (cargo fuzz list: {' '.join(names)})"
        )
    return [one] if one else names


# The sanitized build. `cargo fuzz build` and `cargo fuzz run` are given
# the same flags, or the search would build again what `build` made.
SANITIZED = ("-s", "address", "--careful")


def cargo_fuzz(target: str, first: Path, second: Path, *flags: str) -> list[str]:
    """Spell a sanitized `cargo fuzz run` over two corpus directories.

    Returns:
        The command.

    """
    run = [pinned.toolchain("cargo"), "fuzz", "run", *SANITIZED, target]
    return [*run, str(first), str(second), "--", *flags]


def environment(toolchain: str) -> dict[str, str]:
    """Name the environment every sanitized build and run is given.

    Returns:
        fuzz_corpus's, on the nightly; on Linux, KEEP_COVERAGE_TABLES
        after whatever RUSTFLAGS the caller set.

    """
    env = fuzz_corpus.environment() | {"RUSTUP_TOOLCHAIN": toolchain}
    if sys.platform == "linux":
        env = fuzz_corpus.linking(env, KEEP_COVERAGE_TABLES)
    return env


def listed(directory: Path) -> list[str]:
    """List a directory's names.

    Returns:
        The names, sorted; none when it is absent.

    """
    if not directory.is_dir():
        return []
    return sorted(path.name for path in directory.iterdir())


def build(target: str, env: dict[str, str], work: Path) -> None:
    """Make a target's two builds: the search's and its measurement's (#3530).

    cargo-fuzz builds for coverage only as it replays a corpus, so the
    measurement itself, over the tracked corpus, makes the second. Its
    refusals pass through.

    Raises:
        findings.RefusedError: the sanitized build fails, or a tool the
            measurement asks does, its own words above.

    """
    built = subprocess.run(
        [pinned.toolchain("cargo"), "fuzz", "build", *SANITIZED, target], env=env
    )
    if built.returncode != 0:
        raise findings.RefusedError(f"{target}: cargo fuzz build failed (above)")
    corpus = work / target
    fuzz_corpus.copy(target, corpus)
    leg = audit_legs.leg_name(target)
    try:
        figure = fuzz_measure.rust(leg, target, corpus, work / f"{leg}.log")
    except subprocess.CalledProcessError as err:
        raise findings.RefusedError(
            f"{target}: its corpus could not be measured (above)"
        ) from err
    workflow_command.say(f"{TASK}: {target} built, and its corpus reaches {figure}%")


class Search:
    """One run over a tree's targets, and what it found."""

    def __init__(self, toolchain: str, stage: Path, work: Path) -> None:
        """Start a run with nothing failed and nothing crashed."""
        self.toolchain = toolchain
        self.stage = stage
        self.work = work
        self.secs = fuzz_search.budget()
        self.failed: list[str] = []
        self.crashed = False
        self.env = environment(toolchain)

    def scratch(self, target: str, name: str) -> Path:
        """Name one of a target's scratch paths.

        Returns:
            `<work>/<target>/<name>`: `base`, the corpus the search
            reads; `finds`, where it writes; `measured`, the corpus
            measured; `judged`, the candidates; `log`, the search's
            stamped output.

        """
        return self.work / target / name

    def target(self, target: str) -> None:
        """Search one target, stage what it keeps, and say what it kept."""
        base, finds = self.scratch(target, "base"), self.scratch(target, "finds")
        log = self.scratch(target, "log")
        artifacts = Path("fuzz/artifacts") / target
        # The search starts from the tracked corpus and what an unmerged
        # proposal adds to it, which is then judged again (#3257).
        finds.mkdir(parents=True)
        try:
            fuzz_corpus.copy(target, base)
            old = fuzz_search.proposed(fuzz_search.rust_corpus(target), base)
        except findings.RefusedError as refused:
            refused.write()
            self.failed.append(f"{target}(corpus)")
            return
        before = listed(artifacts)
        workflow_command.say(
            f"{TASK}: {target} for {self.secs}s under AddressSanitizer"
            f" ({self.toolchain})"
        )
        # finds/ first: libFuzzer writes what it finds into the first
        # directory. Each line is stamped with its second, for the summary.
        status = fuzz_search.teed(
            cargo_fuzz(
                target, finds, base, f"-max_total_time={self.secs}", INPUT_LIMIT
            ),
            log,
            env=self.env,
            stamped=True,
        )
        crashes = self.crashes(target, artifacts, before)
        # A failed search that staged no crash keeps nothing: what stopped
        # it, a target that does not link, stops the merge too, whose
        # finding would hide the cause (#3163). The closing finding names it.
        if status != 0 and not crashes:
            self.failed.append(target)
            return
        self.keep(target, crashes, old)

    def crashes(self, target: str, artifacts: Path, before: list[str]) -> int:
        """Stage every crash libFuzzer wrote this run, each a finding (#2120).

        So the gate's replay is red on the pull request until it is fixed.
        An input past INPUT_SECONDS is one of them, and the gate times no
        input: what is red on it is the next search of a corpus that holds it.

        Returns:
            How many were staged.

        """
        staged = 0
        log = decoded.text_file(self.scratch(target, "log"))
        for name in listed(artifacts):
            if not CRASH.match(name) or name in before:
                continue
            path = f"{fuzz_search.rust_corpus(target)}/{name}"
            try:
                fuzz_search.stage(artifacts / name, self.stage, path)
            except findings.RefusedError as refused:
                refused.write()
                self.failed.append(f"{target}(stage)")
                continue
            staged += 1
            fuzz_search.crash(
                fuzz_search.failure_lines_rust(log),
                LACKING,
                path,
                f"{target} failed; its input is staged at {path} for"
                " repo-deep-tests.yml to propose; replay it with:"
                f" cargo fuzz run {target} {artifacts}/{name} -- {INPUT_LIMIT}",
            )
        self.crashed |= staged > 0
        return staged

    def keep(self, target: str, crashes: int, old: list[str]) -> None:
        """Merge the finds, keep what raises the figure, and say so.

        The figure is the tracked corpus's. The candidates are `old`,
        the inputs an unmerged proposal added to the base, and then what
        libFuzzer's merge adds to it from the finds, with the search's
        flags. `cargo fuzz cmin` is never used: it deletes and renames
        tracked seeds.
        """
        base = self.scratch(target, "base")
        measured = self.scratch(
            target,
            "measured",  # pragma: no mutate -- a scratch directory's name, which only this run reads: any name the target's others do not take holds the same
        )
        log = self.scratch(target, "log")
        try:
            shutil.copytree(base, measured)
            for name in old:
                (measured / name).unlink()
        except OSError:
            self.failed.append(f"{target}(merge)")
            return
        merge = cargo_fuzz(target, base, self.scratch(target, "finds"), "-merge=1")
        merged = fuzz_measure.logged(Path(f"{log}.merge"), merge, env=self.env)
        if not merged:
            findings.finding(
                "", f"{target}: libFuzzer's merge of the finds failed (above)"
            )
            self.failed.append(f"{target}(merge)")
            return
        leg = audit_legs.leg_name(target)
        replay = Path(f"{log}.measure")
        corpus = fuzz_search.rust_corpus(target)
        judged = self.scratch(
            target,
            "judged",  # pragma: no mutate -- a scratch directory's name, as `measured` is
        )
        try:
            start, end, n = fuzz_search.select(
                leg,
                measured,
                lambda: fuzz_measure.rust(leg, target, measured, replay),
                lambda f: fuzz_search.stage(f, self.stage, f"{corpus}/{f.name}"),
                fuzz_search.in_turn(
                    [base / name for name in old],
                    [base / n for n in listed(base) if not (measured / n).exists()],
                    judged,
                ),
            )
        except findings.RefusedError as refused:
            refused.write()
            self.failed.append(f"{target}(measure)")
            return
        except subprocess.CalledProcessError:
            # The tool's own words are above; the closing finding names it.
            self.failed.append(f"{target}(measure)")
            return
        last = fuzz_search.last_new_rust(decoded.text_file(log))
        fuzz_search.summary(
            f"- `{target}` ({leg}): corpus {start}% to {end}%, {n} input(s) kept,"
            f" {crashes} crash(es); {fuzz_search.timing(last, self.secs)}"
        )

    def verdict(self) -> int:
        """Close the run.

        Returns:
            1 when a crash was staged (each its own finding); else 0,
            saying so.

        Raises:
            findings.RefusedError: the closing finding, naming the
                targets that failed with no crash staged.

        """
        if self.failed:
            raise findings.RefusedError(
                "failing target(s):" + "".join(f" {f}" for f in self.failed),
                ["each failed with no crash staged; the output above says why"],
            )
        if self.crashed:
            return 1
        workflow_command.say(f"{TASK}: all targets ran {self.secs}s clean under ASan")
        return 0


class Args(argparse.Namespace):
    """The command line, typed where argparse writes it."""

    mode: str | None


def main(argv: list[str]) -> int:
    """Search, or build, every fuzz target of the tree, or FUZZ_TARGET's.

    A target named on a tree with no fuzz crate, a missing tool and
    the closing finding are refusals, which the launcher writes.

    Returns:
        0 when every target ran clean or was built, or the tree has no
        fuzz crate and no target is named; 1 when a crash was staged.

    """
    parser = argparse.ArgumentParser(
        prog="belt fuzz-search-rust", description="Run the scheduled Rust fuzz search"
    )
    parser.add_subparsers(dest="mode").add_parser(
        "build", help="make the builds a search starts from, and search nothing"
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    # A tree with no fuzz crate is skipped, unless FUZZ_TARGET names a
    # target there, which is red.
    if not tracked.has("fuzz/Cargo.toml"):
        named = os.environ.get("FUZZ_TARGET")
        if not named:
            return skipped("no fuzz/")
        fuzz_search.unknown(named, "of this tree (no fuzz/)")
    declared = toolchain()
    names = targets()
    if args.mode == "build":
        with tempfile.TemporaryDirectory() as work:
            for name in names:
                build(name, environment(declared), Path(work))
        return 0
    # The search reads a scratch copy of the corpus and writes its finds
    # to a second scratch directory, so the tracked corpus is never
    # written.
    stage = fuzz_search.stage_dir()
    with tempfile.TemporaryDirectory() as work:
        search = Search(declared, stage, Path(work))
        for name in names:
            search.target(name)
    fuzz_search.staged_under(TASK, stage)
    return search.verdict()
