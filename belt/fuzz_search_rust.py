"""The scheduled fuzz search for Rust (#316, #445, #1897): audit:fuzz.

The task's comment in mise/config.toml says what the run is and is not.
What a run keeps is belt/fuzz_search.py's rule, measured by
belt/fuzz_measure.py.

Run from the repository root, by the task, which skips a tree with no
fuzz/Cargo.toml tracked unless FUZZ_TARGET is set. FUZZ_SECONDS is each target's whole
budget, the belt's and no repository's (#1899): 1800 by default, and
one run gets all of it. FUZZ_TARGET, where set, names the one target to
search, as repo-deep-tests.yml's matrix runs it, one runner per target.
Unset, every target is searched, as a local run does; a name the search
cannot find is red, naming it. A failing target is named and the run
goes on to the next, so one crash never hides another's finds. Each
crash staged is a finding of its own, naming its input and quoting what
the log says crashed (#2120); the closing finding names only the
targets that failed with no crash staged. The merge and the measurement
write to files beside the target's log, printing their last 40 lines
only when they fail: they print per corpus file.

The nightly is DECLARED by the repository (FUZZ_TOOLCHAIN), never
discovered, and refused with its remedy when it is absent, not
installed, or lacks rust-src.
"""

import argparse
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from belt import audit_legs, findings, fuzz_corpus, fuzz_measure, fuzz_search, tracked

TASK = "audit:fuzz"
CRASH = re.compile(r"(crash|timeout|oom)-")
LACKING = "no 'panicked at' or 'ERROR: ' line"

UNDECLARED = (
    (
        "AddressSanitizer is cargo-fuzz's default and needs -Zsanitizer,"
        " so stable cannot run it"
    ),
    "declare BOTH toolchains in this repo's mise.toml (mise holds and locks both):",
    "  [tools]",
    '  rust = ["1.xx.x", "nightly-YYYY-MM-DD"]',
    "  [env]",
    '  FUZZ_TOOLCHAIN = "nightly-YYYY-MM-DD"',
    "a dated nightly, never bare 'nightly' — a moving channel is not a pinned input",
)


def _listed(argv: list[str], prefix: str) -> bool:
    """Ask rustup for a listing and look for a line.

    Returns:
        Whether it succeeded and printed a line starting `prefix`.

    """
    done = subprocess.run(argv, capture_output=True, text=True)
    lines = done.stdout.splitlines()
    return done.returncode == 0 and any(line.startswith(prefix) for line in lines)


def toolchain() -> str | None:
    """Check cargo-fuzz and the declared nightly sanitized fuzzing needs.

    Returns:
        FUZZ_TOOLCHAIN; None after a finding naming the remedy when
        cargo-fuzz is missing, or the nightly is undeclared, not
        installed, or lacks rust-src.

    """
    nightly = os.environ.get("FUZZ_TOOLCHAIN")
    if shutil.which("cargo-fuzz") is None:
        findings.finding("", "cargo-fuzz missing (pin cargo:cargo-fuzz in mise.toml)")
    elif not nightly:
        findings.finding(
            "",
            "FUZZ_TOOLCHAIN is not declared — sanitized fuzzing needs a nightly"
            " toolchain",
            UNDECLARED,
        )
    elif not _listed(["rustup", "toolchain", "list"], nightly):
        findings.finding(
            "",
            f"FUZZ_TOOLCHAIN='{nightly}' is declared but not installed",
            [
                (
                    "it rides the rust pin in mise.toml so it installs before"
                    " tasks run, never mid-run"
                )
            ],
        )
    # --careful implies -Zbuild-std, which rebuilds the standard library
    # from source and fails without rust-src. Asserted with a remedy
    # rather than discovered halfway through a build.
    elif not _listed(
        ["rustup", "component", "list", "--installed", "--toolchain", nightly],
        "rust-src",
    ):
        findings.finding(
            "",
            "the nightly lacks rust-src, which --careful needs (it implies"
            " -Zbuild-std)",
            [
                (
                    "components ride the pin, so declare them there rather than"
                    " adding them by hand:"
                ),
                (
                    f'  rust = ["1.xx.x", {{ version = "{nightly}",'
                    ' components = "rust-src" }]'
                ),
            ],
        )
    else:
        return nightly
    return None


def targets() -> list[str] | None:
    """List the targets to search.

    Returns:
        `cargo fuzz list`'s targets, or FUZZ_TARGET alone; None after a
        finding when the listing fails or FUZZ_TARGET is none of them.

    """
    listed = subprocess.run(
        ["cargo", "fuzz", "list"], stdout=subprocess.PIPE, text=True
    )
    if listed.returncode != 0:
        findings.finding("", "cargo fuzz list failed (above)")
        return None
    names = [name for name in listed.stdout.splitlines() if name]
    one = os.environ.get("FUZZ_TARGET")
    if one and one not in names:
        fuzz_search.unknown(
            one, f"of fuzz/Cargo.toml (cargo fuzz list: {' '.join(names)})"
        )
        return None
    return [one] if one else names


def cargo_fuzz(target: str, first: Path, second: Path, flag: str) -> list[str]:
    """Spell a sanitized `cargo fuzz run` over two corpus directories.

    Returns:
        The command.

    """
    run = ["cargo", "fuzz", "run", "-s", "address", "--careful", target]
    return [*run, str(first), str(second), "--", flag]


def listed(directory: Path) -> list[str]:
    """List a directory's names.

    Returns:
        The names, sorted; none when it is absent.

    """
    if not directory.is_dir():
        return []
    return sorted(path.name for path in directory.iterdir())


class Search:
    """One run over a tree's targets, and what it found."""

    def __init__(self, nightly: str, stage: Path, work: Path) -> None:
        """Start a run with nothing failed and nothing crashed."""
        self.nightly = nightly
        self.stage = stage
        self.work = work
        self.secs = fuzz_search.budget()
        self.failed: list[str] = []
        self.crashed: list[str] = []
        self.env = os.environ | {"RUSTUP_TOOLCHAIN": nightly}

    def scratch(self, target: str, name: str) -> Path:
        """Name one of a target's scratch paths.

        Returns:
            `<work>/<target>/<name>`: `base`, the corpus the search
            reads; `finds`, where it writes; `measured`, the corpus
            measured; `log`, the search's stamped output.

        """
        return self.work / target / name

    def target(self, target: str) -> None:
        """Search one target, stage what it keeps, and say what it kept."""
        base, finds = self.scratch(target, "base"), self.scratch(target, "finds")
        log = self.scratch(target, "log")
        artifacts = Path("fuzz/artifacts") / target
        # The tracked corpus, and what an unmerged proposal adds to it,
        # so a second run builds on a first one nobody has merged yet.
        finds.mkdir(parents=True)
        if (
            fuzz_corpus.copy(target, base) is None
            or fuzz_search.proposed(f"fuzz/corpus/{target}", base) is None
        ):
            self.failed.append(f"{target}(corpus)")
            return
        before = listed(artifacts)
        print(
            f"{TASK}: {target} for {self.secs}s under AddressSanitizer"
            f" ({self.nightly})",
            flush=True,
        )
        # finds/ first: libFuzzer writes what it finds into the first
        # directory. Each line is stamped with its second, for the summary.
        status = fuzz_search.teed(
            cargo_fuzz(target, finds, base, f"-max_total_time={self.secs}"),
            log,
            env=self.env,
            stamped=True,
        )
        crashes = self.crashes(target, artifacts, before)
        # A failed search that staged no crash is named by the closing finding.
        if status != 0 and not crashes:
            self.failed.append(target)
        self.keep(target, len(crashes))

    def crashes(self, target: str, artifacts: Path, before: list[str]) -> list[str]:
        """Stage every crash libFuzzer wrote this run, each a finding (#2120).

        So the gate's replay is red on the pull request until it is fixed.

        Returns:
            Each staged path.

        """
        staged: list[str] = []
        log = self.scratch(target, "log").read_text()
        for name in listed(artifacts):
            if not CRASH.match(name) or name in before:
                continue
            path = f"fuzz/corpus/{target}/{name}"
            if not fuzz_search.stage(artifacts / name, self.stage, path):
                self.failed.append(f"{target}(stage)")
                continue
            staged.append(path)
            fuzz_search.crash(
                fuzz_search.failure_lines_rust(log),
                LACKING,
                path,
                f"{target} crashed; its input is staged at {path} for"
                " repo-deep-tests.yml to propose; replay it with:"
                f" cargo fuzz run {target} {artifacts}/{name}",
            )
        self.crashed += staged
        return staged

    def keep(self, target: str, crashes: int) -> None:
        """Merge the finds, keep those that raise the figure, and say so.

        The candidates are what libFuzzer's merge adds to the corpus
        from the finds, with the search's flags. `cargo fuzz cmin` is
        never used: it deletes and renames tracked seeds.
        """
        base = self.scratch(target, "base")
        measured = self.scratch(
            target,
            "measured",  # pragma: no mutate -- a scratch directory's name, which only this run reads: any name the target's others do not take holds the same
        )
        log = self.scratch(target, "log")
        try:
            shutil.copytree(base, measured)
        except OSError:
            self.failed.append(f"{target}(merge)")
            return
        merge = cargo_fuzz(target, base, self.scratch(target, "finds"), "-merge=1")
        merged = fuzz_measure.logged(
            Path(f"{log}.merge"),
            ".",  # pragma: no mutate -- the search runs from the repository root, so "." and None start cargo in the one directory
            merge,
            env=self.env,
        )
        if not merged:
            findings.finding(
                "", f"{target}: libFuzzer's merge of the finds failed (above)"
            )
            self.failed.append(f"{target}(merge)")
            return
        candidates = [base / n for n in listed(base) if not (measured / n).exists()]
        leg = audit_legs.leg_name(target)
        replay = Path(f"{log}.measure")
        kept = fuzz_search.select(
            leg,
            measured,
            lambda: fuzz_measure.rust(leg, target, measured, replay),
            lambda f: fuzz_search.stage(
                f, self.stage, f"fuzz/corpus/{target}/{f.name}"
            ),
            candidates,
        )
        if kept is None:
            self.failed.append(f"{target}(measure)")
            return
        start, end, n = kept
        last = fuzz_search.last_new_rust(log.read_text())
        fuzz_search.summary(
            f"- `{target}` ({leg}): corpus {start}% to {end}%, {n} input(s) kept,"
            f" {crashes} crash(es); {fuzz_search.timing(last, self.secs)}"
        )

    def verdict(self) -> int:
        """Close the run.

        Returns:
            1 after the closing finding naming the targets that failed
            with no crash staged, or when a crash was staged (each its
            own finding); else 0, saying so.

        """
        if self.failed:
            findings.finding(
                "",
                "failing target(s):" + "".join(f" {f}" for f in self.failed),
                ["each failed with no crash staged; the output above says why"],
            )
            return 1
        if self.crashed:
            return 1
        print(f"{TASK}: all targets ran {self.secs}s clean under ASan")
        return 0


def main(argv: list[str]) -> int:
    """Search every fuzz target of the tree, or FUZZ_TARGET's.

    Returns:
        0 when every target ran clean; 1 after a finding.

    """
    argparse.ArgumentParser(
        prog="belt fuzz-search-rust", description="Run the scheduled Rust fuzz search"
    ).parse_args(argv)
    # The task skips a tree with no fuzz crate unless FUZZ_TARGET names a
    # target there, which is red.
    if not tracked.has("fuzz/Cargo.toml"):
        fuzz_search.unknown(
            os.environ.get("FUZZ_TARGET", ""), "of this tree (no fuzz/)"
        )
        return 1
    nightly = toolchain()
    names = None if nightly is None else targets()
    if nightly is None or names is None:
        return 1
    # The search reads a scratch copy of the corpus and writes its finds
    # to a second scratch directory, so the tracked corpus is never
    # written.
    stage = fuzz_search.stage_dir()
    with tempfile.TemporaryDirectory() as work:
        search = Search(nightly, stage, Path(work))
        for name in names:
            search.target(name)
    fuzz_search.staged_under(TASK, stage)
    return search.verdict()
