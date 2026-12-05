"""A fuzz target's figure (#1896, #1897): the one measurement.

The scheduled search (belt/fuzz_search.py) hands `rust` or `go` the
corpus, then the corpus plus a candidate, so both figures are taken one
way. The figure is the line coverage of replaying the corpus once,
returned as a bare percent; no coverage floor holds it (#2090). Each
replay writes all of its output to the log file it is handed, and
prints nothing unless it fails: then its last 40 lines go to stderr,
before the finding that names the failure (#2120). A replay prints a
line or two per corpus file, and a search measures once per candidate.

Rust: the corpus replayed by `cargo fuzz coverage -s none` into a build
directory of its compiler (#1877); the figure is llvm-cov's over the
tracked sources outside fuzz/fuzz_targets/. A fuzz/coverage it made is
removed before it returns. Go: the package directory is from the
repository root; the module is the nearest directory above it holding a
tracked go.mod, the root's or a nested one's (#1899), and `go test -run
'^<name>$'`, which replays exactly the package's seed corpus (f.Add and
its testdata), runs inside that module on the package's path relative
to it, with -coverpkg naming the module's packages the package imports.

Both need their language's tools, which the caller checks, and run from
the repository root. Each returns None on any failure: after a finding
naming the leg and the step, or, where a tool asked for its output
fails (rustc, cargo metadata, go list), with the tool's own errors
passed through.
"""

import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from belt import decoded, findings, gate_cache_key, tracked, typed_std

CARGO = "cargo"
GO = "go"
RUSTC = "rustc"

# `go tool cover -func`'s closing line: `total:  (statements)  <pct>%`.
TOTAL = re.compile(r"^total:\s+\S+\s+(\S+)", re.MULTILINE)

# The lines of a failed step's log printed before its finding.
TAIL = 40

# The second line of every finding about a figure that read nothing.
READS_NOTHING = "measurement that reads nothing must not decide what the search keeps"


def logged(
    log: Path, cwd: str, argv: list[str], env: dict[str, str] | None = None
) -> bool:
    """Run `argv` in `cwd`, all of its output to `log`.

    Returns:
        True when it exits 0; False after its last TAIL lines are
        printed on stderr.

    """
    with log.open("wb") as out:
        status = subprocess.run(
            argv,
            cwd=cwd,
            stdout=out,
            stderr=subprocess.STDOUT,
            env=env,
            check=False,  # pragma: no mutate -- None and an absent check are False too; neither raises
        ).returncode
    if status == 0:
        return True
    lines = log.read_bytes().decode(errors="replace").splitlines()
    for line in lines[-TAIL:]:
        print(line, file=sys.stderr)
    return False


def _output(argv: list[str], cwd: str = ".") -> str | None:
    """Run a tool for its standard output, its errors passed through.

    Returns:
        What it printed; None when it failed.

    """
    done = subprocess.run(
        argv,
        cwd=cwd,
        stdout=subprocess.PIPE,
        text=True,
        check=False,  # pragma: no mutate -- None and an absent check are False too; neither raises
    )
    return done.stdout if done.returncode == 0 else None


def _lines(exported: str) -> tuple[object, object]:
    """Read llvm-cov's line totals out of its export.

    Returns:
        The count and the covered, as llvm-cov wrote them; None for
        either it did not write.

    """
    try:
        export = decoded.load_json(exported)
    except decoded.UndecodableError:
        return None, None
    match export:
        case {"data": [{"totals": {"lines": dict() as lines}}, *_]}:
            return lines.get("count"), lines.get("covered")
        case _:
            return None, None


@dataclass(frozen=True)
class Toolchain:
    """What the measurement asks of the Rust toolchain on PATH."""

    verbose: str
    host: str
    llvm_cov: Path


def toolchain() -> Toolchain | None:
    """Find the compiler's host and its llvm-cov.

    Returns:
        The toolchain; None after a finding when rustc or llvm-cov
        cannot be found.

    """
    try:
        verbose = gate_cache_key.rustc_verbose()
    except ValueError as err:
        findings.finding("", str(err))
        return None
    hosts = [
        s.removeprefix("host: ") for s in verbose.splitlines() if s.startswith("host: ")
    ]
    host = hosts[0] if hosts else ""
    sysroot = _output([RUSTC, "--print", "sysroot"])
    if sysroot is None:
        return None
    llvm_cov = Path(sysroot.strip()) / "lib" / "rustlib" / host / "bin" / "llvm-cov"
    if not host or not shutil.which(llvm_cov):
        findings.finding(
            "",
            f"no llvm-cov at {llvm_cov} — the llvm-tools component is declared but",
            ["its binaries are not where the toolchain keeps them"],
        )
        return None
    return Toolchain(verbose, host, llvm_cov)


def build_dir(tools: Toolchain) -> Path | None:
    """Name the build directory of the compiler's own (#1877).

    Beside the fuzz crate's other builds: a toolchain bump is a new,
    empty directory, never an old compiler's binary read as this one's.

    Returns:
        The directory; None after a finding when cargo names none.

    """
    metadata = _output([
        CARGO,
        "metadata",
        "--no-deps",
        "--format-version",
        "1",
        "--locked",
        "--manifest-path",
        "fuzz/Cargo.toml",
    ])
    if metadata is None:
        return None
    match decoded.load_json(metadata):
        case {"target_directory": str(named)} if named:
            digest = gate_cache_key.directory_digest(tools.verbose)
            return Path(named) / f"coverage-{digest}"
        case _:
            findings.finding(
                "",
                "cargo metadata named no target_directory for fuzz/ — nowhere to"
                " build into",
            )
            return None


def replayed(
    leg: str, target: str, corpus: Path, log: Path, tools: Toolchain
) -> tuple[object, object] | None:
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
        The count and the covered, as llvm-cov wrote them; None after a
        finding when the replay fails or cargo names no build directory.

    """
    build = build_dir(tools)
    if build is None:
        return None
    root = Path.cwd().resolve()
    sources = [str(root / f) for f in tracked.tracked("*.rs", ":!fuzz/fuzz_targets/**")]
    coverage = Path("fuzz/coverage")
    made = not coverage.exists()
    shutil.rmtree(coverage / target / "raw", ignore_errors=True)
    replay = [CARGO, "fuzz", "coverage", "-s", "none", "--target-dir", str(build)]
    try:
        if not logged(
            log,
            ".",  # pragma: no mutate -- None runs in the current directory too
            [*replay, target, str(corpus)],
        ):
            findings.finding(
                "",
                f"{leg}: cargo fuzz coverage failed replaying the committed"
                " corpus (above)",
            )
            return None
        exported = _output([
            str(tools.llvm_cov),
            "export",
            "-summary-only",
            f"-instr-profile={coverage / target / 'coverage.profdata'}",
            str(build / tools.host / "release" / target),
            *sources,
        ])
        return (None, None) if exported is None else _lines(exported)
    finally:
        if made:
            shutil.rmtree(coverage, ignore_errors=True)


def rust(leg: str, target: str, corpus: Path, log: Path) -> str | None:
    """Measure a Rust target's figure over `corpus`.

    Returns:
        The percent; None after a finding.

    """
    if not corpus.is_dir() or not any(p.is_file() for p in corpus.rglob("*")):
        findings.finding(
            "",
            f"{leg}: fuzz target '{target}' has no committed corpus — a",
            [f"{READS_NOTHING} (lint:fuzz-build names the remedy)"],
        )
        return None
    tools = toolchain()
    totals = None if tools is None else replayed(leg, target, corpus, log, tools)
    if totals is None:
        return None
    count, covered = totals
    if not isinstance(count, int) or not isinstance(covered, int) or count <= 0:
        shown = "absent" if count is None else count
        findings.finding(
            "",
            f"{leg}: llvm-cov counted no tracked line (count '{shown}') — a",
            [READS_NOTHING],
        )
        return None
    return format(covered * 100 / count, ".16g")


def module_of(leg: str, package: str, name: str) -> str | None:
    """Find the module that owns a package, as Go resolves it.

    Returns:
        The nearest directory at or above `package` holding a tracked
        go.mod, `.` for the root; None after a finding when there is none.

    """
    path = PurePosixPath(package)
    for module in (path, *path.parents):
        if tracked.has(f"{module}/go.mod"):
            return str(module)
    findings.finding("", f"{leg}: no go.mod above {package} — no module owns {name}")
    return None


def go(leg: str, package: str, name: str, log: Path) -> str | None:
    """Measure a Go target's figure over its package's seed corpus.

    Returns:
        The percent; None after a finding.

    """
    module = module_of(leg, package, name)
    if module is None:
        return None
    rel = PurePosixPath(package).relative_to(module)
    # The module's packages the target's package imports, itself
    # included: the code its seeds can reach.
    pkgs = _output(
        [
            GO,
            "list",
            "-deps",
            "-f",
            "{{if and .Module .Module.Main}}{{.ImportPath}}{{end}}",
            f"./{rel}",
        ],
        module,
    )
    if pkgs is None:
        return None
    coverpkg = ",".join(p for p in pkgs.splitlines() if p)
    if not coverpkg:
        findings.finding(
            "", f"{leg}: go list named no package of the module for ./{package}"
        )
        return None
    with tempfile.TemporaryDirectory() as work:
        profile = Path(work) / f"{leg}.out"
        replayed = logged(
            log,
            module,
            [
                GO,
                "test",
                "-count=1",
                "-run",
                f"^{name}$",
                f"-coverpkg={coverpkg}",
                f"-coverprofile={profile}",
                f"./{rel}",
            ],
        )
        if not replayed:
            findings.finding(
                "", f"{leg}: {name}'s seed corpus failed under measurement (above)"
            )
            return None
        cover = _output([GO, "tool", "cover", f"-func={profile}"], module)
    total = TOTAL.search(cover) if cover else None
    pct = typed_std.required(total, 1).removesuffix("%") if total else ""
    if not pct:
        findings.finding(
            "",
            f"{leg}: could not read a total from the Go profile — a",
            [READS_NOTHING],
        )
        return None
    return pct
