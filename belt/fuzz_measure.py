"""A fuzz target's figure (#1896, #1897): the one measurement.

The scheduled search (belt/fuzz_search.py) hands `rust` or `go` the
corpus, then the corpus plus a group of candidates, so every figure is
taken one way. The figure is the line coverage of replaying the corpus once,
returned as a bare percent; no coverage floor holds it (#2090). Each
replay writes all of its output to the log file it is handed, and
prints nothing unless it fails: then its last 40 lines go to stderr,
before the finding that names the failure (#2120). A replay prints a
line or two per corpus file, and a search measures many times.

Rust: the corpus replayed by `cargo fuzz coverage -s none`, built with
cargo's own release profile (belt/fuzz_corpus.py, #3163) into a build
directory of its compiler (#1877); the figure is llvm-cov's over the
tracked sources outside fuzz/fuzz_targets/. A fuzz/coverage it made is
removed before it returns. Go: the module and the package directories
are both from the repository root, the module the one the search listed
the package under, the root's or a nested one's (#1899, #2462), and `go
test -run '^<name>$'`, which replays exactly the package's seed corpus
(f.Add and its testdata), runs inside that module on the package's path
relative to it, with -coverpkg naming the module's packages the package
imports.

Both need their language's tools, which the caller checks, and run from
the repository root. Each raises on any failure: `findings.RefusedError`
holding the finding that names the leg and the step, or, where a tool
asked for its output fails (rustc, llvm-cov, go list),
`subprocess.CalledProcessError` with the tool's own errors passed
through and no finding of the belt's. The search catches both and goes
on to its next target (belt/fuzz_search.py `select`).
"""

import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from belt import (
    cargo_workspace,
    decoded,
    findings,
    fuzz_corpus,
    gate_cache_key,
    tracked,
    typed_std,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

# `go tool cover -func`'s closing line: `total:  (statements)  <pct>%`.
TOTAL = re.compile(r"^total:\s+\S+\s+(\S+)", re.MULTILINE)

# The lines of a failed step's log printed before its finding.
TAIL = 40

# The second line of every finding about a figure that read nothing.
READS_NOTHING = "measurement that reads nothing must not decide what the search keeps"


def logged(
    log: Path,
    argv: list[str],
    *,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
) -> bool:
    """Run `argv`, in `cwd` when one is named, all of its output to `log`.

    Returns:
        True when it exits 0; False after its last TAIL lines are
        printed on stderr.

    """
    with log.open("wb") as out:
        status = subprocess.run(
            argv, cwd=cwd, stdout=out, stderr=subprocess.STDOUT, env=env
        ).returncode
    if status == 0:
        return True
    lines = log.read_bytes().decode(errors="replace").splitlines()
    for line in lines[-TAIL:]:
        print(line, file=sys.stderr)
    return False


def _output(
    argv: list[str], cwd: str | None = None, env: Mapping[str, str] | None = None
) -> bytes:
    """Run a tool for its standard output, its errors passed through.

    A tool that fails raises `subprocess.CalledProcessError`, its
    errors on stderr already.

    Returns:
        What it printed.

    """
    return subprocess.run(
        argv, cwd=cwd, env=env, stdout=subprocess.PIPE, check=True
    ).stdout


def sysroot(env: Mapping[str, str] | None = None) -> Path:
    """Ask the `rustc` on PATH where its toolchain is.

    `env` is the one rustc runs under (a RUSTUP_TOOLCHAIN naming the
    toolchain asked of a rustup proxy); None, this process's. A rustc
    that fails is `_output`'s.

    Returns:
        The toolchain's directory.

    """
    asked = _output(["rustc", "--print", "sysroot"], env=env)
    return Path(asked.decode().strip())


def _lines(exported: bytes) -> tuple[int, int]:
    """Read llvm-cov's line totals out of its export.

    Returns:
        The count and the covered.

    Raises:
        decoded.UndecodableError: the export is not JSON, or a field
            the totals are read from is missing or of another kind,
            naming which (#1676).

    """
    export = decoded.as_object(decoded.load_json(exported), "the export")
    data = decoded.as_array(export.get("data"), "data")
    if not data:
        raise decoded.UndecodableError("data is empty")
    first = decoded.as_object(data[0], "data[0]")
    totals = decoded.as_object(first.get("totals"), "data[0].totals")
    lines = decoded.as_object(totals.get("lines"), "data[0].totals.lines")
    return (
        decoded.as_int(lines.get("count"), "data[0].totals.lines.count"),
        decoded.as_int(lines.get("covered"), "data[0].totals.lines.covered"),
    )


@dataclass(frozen=True)
class Toolchain:
    """What the measurement asks of the Rust toolchain on PATH."""

    verbose: str
    host: str
    llvm_cov: Path


def toolchain() -> Toolchain:
    """Find the compiler's host and its llvm-cov.

    Returns:
        The toolchain.

    Raises:
        findings.RefusedError: rustc or llvm-cov cannot be found.

    """
    verbose = gate_cache_key.rustc_verbose()
    hosts = [
        s.removeprefix("host: ") for s in verbose.splitlines() if s.startswith("host: ")
    ]
    host = hosts[0] if hosts else ""
    llvm_cov = sysroot() / "lib" / "rustlib" / host / "bin" / "llvm-cov"
    if not host or not shutil.which(llvm_cov):
        raise findings.RefusedError(
            f"no llvm-cov at {llvm_cov} — the llvm-tools component is declared but",
            ["its binaries are not where the toolchain keeps them"],
        )
    return Toolchain(verbose, host, llvm_cov)


def build_dir(tools: Toolchain) -> Path:
    """Name the build directory of the compiler's own (#1877).

    Beside the fuzz crate's other builds: a toolchain bump is a new,
    empty directory, never an old compiler's binary read as this one's.

    Returns:
        The directory.

    Raises:
        findings.RefusedError: cargo's account could not be read, or
            its target_directory is not a string, named by the reader
            (#1676), or is empty.

    """
    document = cargo_workspace.workspace(("--manifest-path", "fuzz/Cargo.toml"))
    named = decoded.as_str(
        document.get("target_directory"),
        "cargo metadata's target_directory for fuzz/",
    )
    if not named:
        raise findings.RefusedError(
            "cargo metadata named no target_directory for fuzz/ — nowhere to build into"
        )
    digest = gate_cache_key.directory_digest(tools.verbose)
    return Path(named) / f"coverage-{digest}"


def replayed(
    leg: str, target: str, corpus: Path, log: Path, tools: Toolchain
) -> tuple[int, int]:
    """Replay `corpus` once and read llvm-cov's line totals.

    cargo fuzz coverage writes its profiles under fuzz/coverage/<target>/
    and offers no other place; a directory this call made is removed
    before it returns, and a target's stale raw profiles are cleared
    before its run, which would otherwise merge into this one's. The
    figure's surface is everything the repository tracks as Rust outside
    the harnesses themselves, by absolute path as cargo records it: a
    file the target does not link counts nothing, and nothing outside
    the repository (registry, toolchain, generated code) is named.

    Returns:
        The count and the covered.

    Raises:
        findings.RefusedError: the replay fails, or the export cannot
            be read; cargo naming no build directory is `build_dir`'s,
            and llvm-cov failing `_output`'s.

    """
    build = build_dir(tools)
    root = Path.cwd().resolve()
    sources = [str(root / f) for f in tracked.tracked("*.rs", ":!fuzz/fuzz_targets/**")]
    coverage = Path("fuzz/coverage")
    made = not coverage.exists()
    shutil.rmtree(coverage / target / "raw", ignore_errors=True)
    replay = ["cargo", "fuzz", "coverage", "-s", "none", "--target-dir", str(build)]
    try:
        if not logged(
            log, [*replay, target, str(corpus)], env=fuzz_corpus.environment()
        ):
            raise findings.RefusedError(
                f"{leg}: cargo fuzz coverage failed replaying the committed"
                " corpus (above)"
            )
        exported = _output([
            str(tools.llvm_cov),
            "export",
            "-summary-only",
            f"-instr-profile={coverage / target / 'coverage.profdata'}",
            str(build / tools.host / "release" / target),
            *sources,
        ])
        return _lines(exported)
    except decoded.UndecodableError as err:
        raise findings.RefusedError(
            f"{leg}: llvm-cov's export could not be read: {err}"
        ) from err
    finally:
        if made:
            shutil.rmtree(coverage, ignore_errors=True)


def rust(leg: str, target: str, corpus: Path, log: Path) -> str:
    """Measure a Rust target's figure over `corpus`.

    Returns:
        The percent.

    Raises:
        findings.RefusedError: the corpus is empty, or llvm-cov counted
            no line; a step's own failure is raised as the step raises it.

    """
    if not corpus.is_dir() or not any(p.is_file() for p in corpus.rglob("*")):
        raise findings.RefusedError(
            f"{leg}: fuzz target '{target}' has no committed corpus — a",
            [f"{READS_NOTHING} (lint:fuzz-build names the remedy)"],
        )
    count, covered = replayed(leg, target, corpus, log, toolchain())
    if count <= 0:
        raise findings.RefusedError(
            f"{leg}: llvm-cov counted no tracked line (count '{count}') — a",
            [READS_NOTHING],
        )
    return format(covered * 100 / count, ".16g")


def go(leg: str, module: str, package: str, name: str, log: Path) -> str:
    """Measure a Go target's figure over its package's seed corpus.

    Returns:
        The percent.

    Raises:
        findings.RefusedError: go lists no package of the module, the
            seeds fail under measurement, or no total can be read; `go
            list` failing is `_output`'s.

    """
    rel = PurePosixPath(package).relative_to(module)
    # The module's packages the target's package imports, itself
    # included: the code its seeds can reach.
    pkgs = _output(
        [
            "go",
            "list",
            "-deps",
            "-f",
            "{{if and .Module .Module.Main}}{{.ImportPath}}{{end}}",
            f"./{rel}",
        ],
        module,
    )
    coverpkg = ",".join(p for p in pkgs.decode().splitlines() if p)
    if not coverpkg:
        raise findings.RefusedError(
            f"{leg}: go list named no package of the module for ./{package}"
        )
    with tempfile.TemporaryDirectory() as work:
        profile = Path(work) / f"{leg}.out"
        replayed = logged(
            log,
            [
                "go",
                "test",
                "-count=1",
                "-run",
                f"^{name}$",
                f"-coverpkg={coverpkg}",
                f"-coverprofile={profile}",
                f"./{rel}",
            ],
            cwd=module,
        )
        if not replayed:
            raise findings.RefusedError(
                f"{leg}: {name}'s seed corpus failed under measurement (above)"
            )
        cover = subprocess.run(
            ["go", "tool", "cover", f"-func={profile}"],
            cwd=module,
            stdout=subprocess.PIPE,
        )
    # A failed report reads as no total: the profile then decides nothing.
    total = TOTAL.search(cover.stdout.decode()) if cover.returncode == 0 else None
    pct = typed_std.required(total, 1).removesuffix("%") if total else ""
    if not pct:
        raise findings.RefusedError(
            f"{leg}: could not read a total from the Go profile — a",
            [READS_NOTHING],
        )
    return pct
