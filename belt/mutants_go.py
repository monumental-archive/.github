"""The Go leg of `audit:mutants` (#1356): would the suite fail? (#2191).

gomu changes the code one site at a time and runs the package's tests
against each change; a mutant the tests still pass is a SURVIVOR, and a
survivor is a named line to fix.

THE MEASURE IS "NO UNEXPLAINED SURVIVOR", NEVER A SCORE (#1336). Red
while any survivor stands. Its three outcomes, in order (#1981): delete
code it proves redundant, kill it with an assertion, or (the code must
stay and no input can tell) record it, at its site, as equivalent, with
a reason.

ADOPTION IS THE TOOL'S OWN FILE. gomu has no config file; the one file
it reads is `.gomuignore`. A repository adopts by tracking one at its
root, and without it this skips clean, by name. It must hold NO
pattern: a pattern drops whole files from the run and from the count, a
denominator bought (#1336, "no number can be bought"). gomu finds the
nearest `.gomuignore` walking up from each file, so a pattern in ANY
tracked one is red, by name.

THE RECORD OF AN EQUIVALENT MUTANT IS A COMMENT AT ITS SITE:

    //mutants:equivalent <type> <reason>

either trailing the mutant's line (code before the comment: its site is
that line) or alone on the line directly above it (its site is the next
line). <type> is gomu's mutator name (`gomu run --list`). It explains
every covered survivor of its type at its site. It is red, by name, when
it gives no type or no reason, when it is in no mutated file, and (in
the shard that mutated its file) when the survivor at its site is of
another type, when that survivor is NOT COVERED (untested is not
equivalent: only a test fixes it), or when nothing survives there at all
(stale: the mutant is now killed, or gone). The belt delivers the
reader, never a record.

NOT COVERED IS ITS OWN VERDICT. gomu takes no coverage, so it runs a
mutant on a line no test executes and calls it SURVIVED. This leg takes
the shard's packages' own coverage profile first (`set` mode: gomu runs
only the package's own tests against its mutants, so the package's own
tests are the coverage that counts), and a survivor on a line no test
executes is reported NOT COVERED.

Each gomu result is classed by its `status`:

- KILLED and TIMED_OUT are killed: the suite noticed, by hanging; the
  timeout is ten times the package's own measured test time, never less
  than gomu's 30 s default, so a slow package is not read as a hang;
- NOT_VIABLE is counted on its own and is never killed: gomu's compile
  check rejected the mutant, so no test was asked anything. It counts
  only when the error is the compiler's, naming a `.go` file and line;
  any other failure of the check (a shim, a missing toolchain) was not a
  judgement of the mutant, and is red as not judged;
- SURVIVED on a covered line is explained by a record at its site of
  its type, or is a survivor;
- ERROR, or any other status, was not judged, and is red.

GOMU EXITS 0 WHATEVER HAPPENED (v0.3.0, outside --ci-mode), and it
SKIPS A FILE SILENTLY when generating or executing its mutants fails:
it prints "(error: ...)" or "(execution error: ...)" and carries on. So
the verdict is read from its JSON, never its exit status, and either
message is red. A file whose run exits non-zero, or writes no report,
is red by name, and the first failure's own output is shown once.

NOTHING IS WRITTEN INTO THE TREE. gomu writes `.gomu_history.json` and
`mutation-report.json` to its working directory, so it runs from a
scratch directory with the file's absolute path; `--incremental=false`,
always, because an incremental run judges only what changed. ONE
WORKER: four parallel `-overlay` workers were running when a Mac ran
out of memory (93 GB, 2026-11-17).

THE REAL TOOLCHAIN, NEVER A SHIM: `$(go env GOROOT)/bin` goes first on
the PATH every child is given, and the leg refuses to run if `go`
resolves anywhere else. A shim that fails `go test` for a reason of its
own exits 1, and a mutation tool reads exit 1 as killed (measured on
gremlins and on gomu, #1356). gomu itself runs as its binary, never
mise's shim: a shim runs it under mise's own environment, which puts
the shims back ahead of the real toolchain, and every mutant read as
NOT_VIABLE (measured, #1356).

A GOMU BUILT WITH AN OLDER GO IS REFUSED: gomu reads export data with
the importer of the Go it was built with, so an older build cannot read
the newer toolchain's (the v0.3.0 release binary, built with Go
1.24.13, panicked on every import against Go 1.27). An unreadable build
version is refused the same way. The belt builds it with the
repository's own go; a stale local binary or a cache restored across a
Go bump is refused here, by name.

GENERATED FILES ARE NOT MUTATED (gomu's own default; a survivor there
is fixed by the generator): Go's marker, before the package clause,
takes a file out of the population, so a record in one is in no
mutated file.

SHARDS: MUTANTS_SHARD=k/n, 1 <= k <= n (belt/shard.py, the one reader,
#2199) takes the k-th of every n packages in `go list` order, sorted.
EXCLUDED IS THE WHOLE POPULATION'S: the number of well-formed records
in mutated files, the same figure in every shard, because the totals
across shards take it once (`belt mutation-totals` refuses shards that
disagree). Given MUTANTS_SUMMARY_DIR, the leg writes its counts to
`go.tsv` there (creating it) for the job that states the totals, when
it judged everything it was given.

    belt mutants-go      run the leg on this shard
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from belt import decoded, findings, shard, typed_std
from belt.tracked import has, tracked

# The leg's language: the subject of its findings, as its label names it.
LANGUAGE = "go"
LABEL = "audit:mutants: go"
SHARD = "MUTANTS_SHARD"
ADOPTION = ".gomuignore"
GOMU = "go:github.com/sivchari/gomu/cmd/gomu"
EXIT_RED = 1

MARK = "//mutants:equivalent"
KILLED = frozenset({"KILLED", "TIMED_OUT"})
SKIPPED = ("(error:", "(execution error:")
# A Go release as `go version` spells it: go1.27, go1.27.4, go1.28rc1.
GO_RELEASE = re.compile(r"go(\d+)\.(\d+)(?:\.(\d+))?")
# A compiler error names its place: `file.go:LINE:COL: message`.
COMPILER = re.compile(r"\.go:\d+:\d+: ")
# Go's generated-code marker, which must precede the package clause.
GENERATED = re.compile(r"^// Code generated .* DO NOT EDIT\.$")
# Every package: its import path, its directory, its files, tab-separated.
LISTING = (
    '{{.ImportPath}}{{"\\t"}}{{.Dir}}{{range .GoFiles}}{{"\\t"}}{{.}}{{end}}'
    '{{range .CgoFiles}}{{"\\t"}}{{.}}{{end}}'
)
# gomu's floor for a mutant's run, in seconds, and the multiple of the
# package's own test time it is given beyond that.
FLOOR = 30
FACTOR = 10
# The lines of a failed gomu run's output shown once.
SHOWN = 40


class RefusedError(Exception):
    """The leg cannot run: its finding's message and detail."""

    def __init__(self, message: str, detail: list[str] | None = None) -> None:
        """Hold the finding."""
        super().__init__(message)
        self.message = message
        self.detail = detail or []


@dataclass
class Record:
    """One `//mutants:equivalent` comment."""

    path: str
    line: int
    site: int
    kind: str
    reason: str
    used: bool = False

    @property
    def sound(self) -> bool:
        """Whether it names a type and gives a reason."""
        return bool(self.kind and self.reason)

    @property
    def spelled(self) -> str:
        """Its location and mark, as every message about it begins."""
        return f"{self.path}:{self.line}: {MARK}"


@dataclass
class Verdict:
    """What one shard found."""

    killed: int = 0
    not_viable: int = 0
    total: int = 0
    survived: list[str] = field(default_factory=list)
    not_covered: list[str] = field(default_factory=list)
    red: list[str] = field(default_factory=list)
    unjudged: list[str] = field(default_factory=list)
    # (file, line) to each survivor there: its type, and whether a test runs it.
    at_site: dict[tuple[str, int], list[tuple[str, bool]]] = field(default_factory=dict)

    @property
    def green(self) -> bool:
        """Whether nothing is unexplained."""
        return not (self.survived or self.not_covered or self.red or self.unjudged)


@dataclass(frozen=True)
class Package:
    """One package `go list` names: its import path, directory and files."""

    path: str
    directory: str
    files: tuple[str, ...]


@dataclass
class Shard:
    """The population, this shard's share of it, its coverage and records."""

    root: str
    packages: dict[str, str]
    population: set[str]
    mine: set[str]
    covered: dict[str, list[range]]
    records: list[Record]


@dataclass(frozen=True)
class Mutant:
    """One mutant as gomu's report names it."""

    # The absolute file, as gomu spells it.
    file: str
    line: int
    column: int
    kind: str


@dataclass(frozen=True)
class Result:
    """One mutant's result: its status and the check's error, if any."""

    mutant: Mutant
    status: str
    error: str


@dataclass(frozen=True)
class Report:
    """One of gomu's JSON reports: the mutants it counted, and each result."""

    counted: int
    results: tuple[Result, ...]


@dataclass(frozen=True)
class Toolchain:
    """The real go, the gomu binary, and the environment every child is given."""

    go: str
    gomu: str
    env: dict[str, str]


@dataclass
class Runs:
    """What the gomu runs left: each report, gomu's output, failed runs."""

    reports: list[tuple[str, bytes]] = field(default_factory=list)
    log: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    shown: bool = False


def read_result(item: object, where: str) -> Result:
    """Decode one entry of a report's `results`.

    Returns:
        The result; a missing or empty `error` reads as "".

    """
    result = decoded.as_object(item, where)
    mutant = decoded.as_object(result.get("mutant"), f"{where}.mutant")
    error = result.get("error")
    return Result(
        mutant=Mutant(
            file=decoded.as_str(mutant.get("filePath"), f"{where}.mutant.filePath"),
            line=decoded.as_int(mutant.get("line"), f"{where}.mutant.line"),
            column=decoded.as_int(mutant.get("column"), f"{where}.mutant.column"),
            kind=decoded.as_str(mutant.get("type"), f"{where}.mutant.type"),
        ),
        status=decoded.as_str(result.get("status"), f"{where}.status"),
        error=decoded.as_str(error, f"{where}.error") if error else "",
    )


def read_report(source: bytes) -> Report:
    """Decode one of gomu's JSON reports.

    A missing or empty `results` is none, and a missing `totalMutants`
    is 0, as gomu leaves them out; any field of another shape is refused
    by name, through `decoded`'s readers.

    Returns:
        The report.

    """
    data = decoded.as_object(decoded.load_json(source), "the report")
    results = data.get("results")
    counted = data.get("totalMutants", 0)
    return Report(
        counted=decoded.as_int(counted, "totalMutants"),
        results=tuple(
            read_result(item, f"results[{index}]")
            for index, item in enumerate(
                decoded.as_array(results, "results") if results else []
            )
        ),
    )


def relative(path: str, root: str) -> str:
    """Spell a path from the repository root.

    Returns:
        The path relative to `root`; the root itself is "".

    """
    if path == root:
        return ""
    return path.removeprefix(root.rstrip("/") + "/")


def records_in(path: str, text: str) -> list[Record]:
    """Parse every `//mutants:equivalent` comment in one file's text.

    Returns:
        One record per comment, malformed ones included.

    """
    found = []
    for number, content in enumerate(text.splitlines(), 1):
        before, mark, after = content.partition(MARK)
        if not mark:
            continue
        words = after.split(None, 1)
        found.append(
            Record(
                path=path,
                line=number,
                site=number if before.strip() else number + 1,
                kind=words[0] if words else "",
                reason=words[1].strip() if len(words) > 1 else "",
            )
        )
    return found


def read_records(root: Path) -> list[Record]:
    """Parse every record in a tracked Go file outside `vendor/`.

    Returns:
        One record per comment, malformed ones included.

    """
    return [
        record
        for path in tracked("*.go", ":!vendor/**", root=root)
        for record in records_in(path, (root / path).read_text(encoding="utf-8"))
    ]


def read_coverage(text: str, packages: dict[str, str]) -> dict[str, list[range]]:
    """Read the profile's executed blocks, keyed by file from the root.

    `packages` maps an import path to its directory from the root; the
    profile names a file by its import path. A block with count 0 was
    not executed and is dropped.

    Returns:
        File to the line ranges of blocks a test executed.

    """
    covered: dict[str, list[range]] = {}
    for entry in text.splitlines():
        if not entry or entry.startswith("mode:"):
            continue
        spec, _statements, count = entry.rsplit(" ", 2)
        name, span = spec.rsplit(":", 1)
        package, _, base = name.rpartition("/")
        directory = packages.get(package)
        if int(count) == 0 or directory is None:
            continue
        start, end = span.split(",")
        path = f"{directory}/{base}" if directory else base
        block = range(int(start.split(".")[0]), int(end.split(".")[0]) + 1)
        covered.setdefault(path, []).append(block)
    return covered


def patterns(root: Path) -> list[str]:
    """Read every pattern in a tracked `.gomuignore`, at any depth.

    Returns:
        `file:line: pattern` for each line that is neither blank nor a
        comment.

    """
    found = []
    for path in tracked(ADOPTION, f"*/{ADOPTION}", root=root):
        text = (root / path).read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            bare = line.strip()
            if bare and not bare.startswith("#"):
                found.append(f"{path}:{number}: {line}")
    return found


def run_tool(
    argv: list[str], env: dict[str, str] | None = None, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a tool, its output read whole and its errors passed through.

    Returns:
        The finished process.

    """
    return subprocess.run(
        argv, stdout=subprocess.PIPE, text=True, check=False, env=env, cwd=cwd
    )


def release(spelled: str) -> tuple[int, int, int] | None:
    """Read a Go release from `go version`'s spelling.

    Returns:
        (major, minor, patch), a missing patch as 0; None when unreadable.

    """
    found = GO_RELEASE.fullmatch(spelled) or GO_RELEASE.match(spelled)
    if not found:
        return None
    major, minor = typed_std.group(found, 1), typed_std.group(found, 2)
    patch = typed_std.group(found, 3)
    return int(major or 0), int(minor or 0), int(patch or 0)


def older(built: str, running: str) -> bool:
    """Whether gomu's build Go cannot read the running Go's export data.

    Returns:
        True when `built` is unreadable or an earlier release than
        `running`; False when equal or later.

    """
    have, need = release(built), release(running)
    return have is None or (need is not None and have < need)


def binary(found: str, name: str) -> str:
    """Resolve a Go tool to its binary where it is mise's shim.

    Returns:
        The binary's path.

    Raises:
        RefusedError: it is a shim, and mise names no binary.

    """
    try:
        target = Path(found).readlink()
    except OSError:
        return found
    if target.name != "mise":
        return found
    done = run_tool([str(Path(found).parent / target), "which", name])
    named = done.stdout.strip()
    if done.returncode != 0 or not named:
        msg = f"{name} resolves to a mise shim and `mise which {name}` names no binary"
        raise RefusedError(msg)
    return named


def toolchain() -> Toolchain:
    """Find gomu and the real go, and refuse a gomu go cannot feed.

    Returns:
        The gomu binary, and the environment with the toolchain first.

    Raises:
        RefusedError: go or gomu is missing, go resolves to anything but
            the toolchain's own, or gomu was built with an older Go.

    """
    first = shutil.which("go")
    if first is None:
        msg = f"{ADOPTION} is tracked but go is missing — pin go in mise.toml"
        raise RefusedError(msg)
    found = shutil.which("gomu")
    if found is None:
        msg = "gomu missing — the belt pins it lazy; install it by name:"
        raise RefusedError(msg, [f"  mise install {GOMU}"])
    gomu = binary(found, "gomu")
    goroot = run_tool([first, "env", "GOROOT"]).stdout.strip()
    go = f"{goroot}/bin/go"
    path = f"{goroot}/bin{os.pathsep}{os.environ.get('PATH', '')}"
    env = os.environ | {"PATH": path}
    resolved = shutil.which("go", path=path)
    if resolved != go:
        msg = f"go resolves to {resolved}, not {go}"
        raise RefusedError(msg)
    report = run_tool([go, "version", "-m", gomu], env).stdout.splitlines()
    words = report[0].split() if report else []
    built = words[1] if len(words) > 1 else ""
    running = run_tool([go, "env", "GOVERSION"], env).stdout.strip()
    if older(built, running):
        msg = (
            f"{gomu} was built with {built or 'an unreadable Go'}, older than"
            f" the {running} it runs under —"
        )
        raise RefusedError(
            msg,
            [
                (
                    "it cannot read this toolchain's export data; rebuild it"
                    " with the repository's go:"
                ),
                f"  mise install {GOMU}",
            ],
        )
    return Toolchain(go, gomu, env)


def listing(root: Path, tools: Toolchain) -> list[Package]:
    """List every package, sorted so every shard cuts the same list.

    Returns:
        Each package with its directory and Go files.

    Raises:
        RefusedError: `go list` failed.

    """
    done = run_tool([tools.go, "list", "-f", LISTING, "./..."], tools.env, root)
    if done.returncode != 0:
        msg = f"go list exited {done.returncode}"
        raise RefusedError(msg)
    packages = []
    for line in sorted(done.stdout.splitlines()):
        fields = line.split("\t")
        packages.append(Package(fields[0], fields[1], tuple(fields[2:])))
    return packages


def generated(path: Path) -> bool:
    """Whether Go's generated-code marker precedes the package clause.

    Returns:
        True for a generated file.

    """
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("package "):
            return False
        if GENERATED.match(line):
            return True
    return False


def timeout(baseline: str, package: str) -> int:
    """Give a package's mutants ten times its own test time, at least 30 s.

    Returns:
        The timeout in seconds, from the baseline run's `ok` line.

    """
    for line in baseline.splitlines():
        match line.split():
            case ["ok", name, spent, *_] if name == package:
                try:
                    seconds = float(spent.removesuffix("s"))
                except ValueError:
                    seconds = 0
                return max(FLOOR, int(seconds * FACTOR) + 1)
            case _:
                pass
    return FLOOR


def baseline(tools: Toolchain, scratch: Path, packages: list[str]) -> str:
    """Run the shard's packages' own tests once, for coverage and time.

    Returns:
        The run's output.

    Raises:
        RefusedError: the suite fails before any mutant, its output shown.

    """
    done = subprocess.run(
        [
            tools.go,
            "test",
            "-vet=off",
            "-covermode=set",
            f"-coverprofile={scratch / 'cover.out'}",
            *packages,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
        env=tools.env,
    )
    if done.returncode != 0:
        sys.stderr.write(done.stdout)
        msg = f"the suite fails before any mutant (go test exited {done.returncode})"
        raise RefusedError(msg)
    return done.stdout


def mutate(tools: Toolchain, run: Path, file: str, seconds: int) -> tuple[int, str]:
    """Run gomu on one file from its own scratch directory.

    Returns:
        gomu's exit status and its output.

    """
    run.mkdir()
    done = subprocess.run(
        [
            tools.gomu,
            "run",
            file,
            "--workers",
            "1",
            "--timeout",
            str(seconds),
            "--incremental=false",
            "--output",
            "json",
            "--fail-on-gate=false",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
        env=tools.env,
        cwd=run,
    )
    return done.returncode, done.stdout


def gather(runs: Runs, gomu: str, run: Path, name: str, done: tuple[int, str]) -> None:
    """Keep one file's run: its report, or why it has none."""
    status, output = done
    runs.log.append(output)
    report = run / "mutation-report.json"
    if status != 0:
        runs.failed.append(f"{name}: gomu exited {status}")
        if not runs.shown:
            # The first failure's own output, once: without it a run that
            # failed for every file says only "exited N" (#1356, stele's
            # first run: exit 2 on all 26 files of a shard).
            runs.shown = True
            print(
                f"{LABEL}: gomu ({gomu}) exited {status} on {name}; its output:",
                file=sys.stderr,
            )
            for line in output.splitlines()[-SHOWN:]:
                print(f"    {line}", file=sys.stderr)
    elif report.is_file() and report.stat().st_size:
        runs.reports.append((f"{len(runs.log)}.json", report.read_bytes()))
    else:
        runs.failed.append(f"{name}: gomu wrote no report")


def class_survivor(shard: Shard, verdict: Verdict, mutant: Mutant, site: str) -> None:
    """Class one SURVIVED mutant: not covered, explained, or a survivor."""
    path = relative(mutant.file, shard.root)
    line = mutant.line
    runs = any(line in block for block in shard.covered.get(path, []))
    verdict.at_site.setdefault((path, line), []).append((mutant.kind, runs))
    if not runs:
        verdict.not_covered.append(site)
        return
    matched = [
        r
        for r in shard.records
        if r.sound and (r.path, r.site, r.kind) == (path, line, mutant.kind)
    ]
    for r in matched:
        r.used = True
    if not matched:
        verdict.survived.append(site)


def class_report(shard: Shard, verdict: Verdict, name: str, source: bytes) -> None:
    """Class every result in one of gomu's JSON reports.

    A report that is not gomu's shape is not judged, by name.
    """
    try:
        data = read_report(source)
    except decoded.UndecodableError as err:
        verdict.unjudged.append(f"{name}: {err}")
        return
    results = data.results
    counted = data.counted
    if counted != len(results):
        verdict.unjudged.append(
            f"{name}: gomu counted {counted} mutants and reported {len(results)}"
        )
    for result in results:
        verdict.total += 1
        mutant = result.mutant
        path = relative(mutant.file, shard.root)
        site = f"{path}:{mutant.line}:{mutant.column} {mutant.kind}"
        status = result.status
        if status in KILLED:
            verdict.killed += 1
        elif status == "NOT_VIABLE" and COMPILER.search(result.error):
            verdict.not_viable += 1
        elif status == "NOT_VIABLE":
            reason = (result.error or "no error given").splitlines()[0]
            verdict.unjudged.append(f"NOT_VIABLE: {site} — not the compiler: {reason}")
        elif status == "SURVIVED":
            class_survivor(shard, verdict, mutant, site)
        else:
            verdict.unjudged.append(f"{status}: {site} — gomu did not judge it")


def malformed(shard: Shard) -> list[str]:
    """Hold every record to its form, in every shard alike.

    Returns:
        One message per record that cannot explain anything.

    """
    found = []
    for r in shard.records:
        if r.path not in shard.population:
            found.append(f"{r.spelled} is in no mutated file")
        elif not r.kind:
            found.append(f"{r.spelled} names no mutator")
        elif not r.reason:
            found.append(f"{r.spelled} {r.kind} gives no reason")
    return found


def unmatched(shard: Shard, verdict: Verdict) -> list[str]:
    """Hold each sound record in this shard's files to its site.

    Returns:
        One message per record that explained nothing here.

    """
    found = []
    for r in shard.records:
        if r.used or not r.sound or r.path not in shard.mine:
            continue
        here = verdict.at_site.get((r.path, r.site), [])
        named = f"{r.spelled} {r.kind}"
        if any(kind == r.kind and not runs for kind, runs in here):
            found.append(
                f"{named} records a mutant no test runs — untested is not"
                " equivalent; only a test fixes it"
            )
        elif here:
            kinds = ", ".join(sorted({kind for kind, _ in here}))
            found.append(f"{named} names {r.kind}, but what survives here is {kinds}")
        else:
            found.append(
                f"{named} is stale: nothing survives at line {r.site} — delete it"
            )
    return found


def summary(row: str) -> None:
    """Write the shard's counts for the totals job, where it reads them."""
    folder = os.environ.get("MUTANTS_SUMMARY_DIR", "")
    if not folder:
        return
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / "go.tsv").write_text(f"{row}\n", encoding="utf-8")


def report(named: tuple[int, int], verdict: Verdict, excluded: int) -> None:
    """Print the survivors, the reds and the summary line; write go.tsv."""
    for site in verdict.survived:
        print(f"{LABEL}: survived: {site}")
    for site in verdict.not_covered:
        print(f"{LABEL}: not covered: {site}")
    for line in verdict.unjudged:
        findings.finding(LANGUAGE, f"not judged: {line}")
    for line in verdict.red:
        findings.finding(LANGUAGE, line)
    k, n = named
    scope = f" shard {k}/{n}:" if n > 1 else ""
    print(
        f"{LABEL}:{scope} {verdict.total} mutants, {verdict.killed} killed,"
        f" {len(verdict.survived)} survived, {len(verdict.not_covered)} not covered,"
        f" {verdict.not_viable} not viable, {excluded} excluded"
    )
    if not verdict.unjudged:
        red = len(verdict.survived) + len(verdict.not_covered)
        summary(f"{k}/{n}\t{verdict.total}\t{verdict.killed}\t{red}\t{excluded}\twhole")
    if not verdict.green:
        findings.finding(
            LANGUAGE,
            "red — delete code a survivor proves redundant, kill each survivor"
            " with an assertion, add a test for each line no test runs, or"
            " record an equivalent mutant at its site:"
            f" {MARK} <type> <reason>",
        )


def judge(shard_: Shard, runs: Runs, named: tuple[int, int]) -> int:
    """Class every report and record, and say what the shard found.

    Returns:
        0 when nothing is unexplained, 1 otherwise.

    """
    verdict = Verdict()
    verdict.unjudged.extend(
        line.strip()
        for output in runs.log
        for line in output.splitlines()
        if any(s in line for s in SKIPPED)
    )
    verdict.unjudged.extend(runs.failed)
    verdict.red.extend(malformed(shard_))
    for name, source in runs.reports:
        class_report(shard_, verdict, name, source)
    verdict.red.extend(unmatched(shard_, verdict))
    excluded = sum(1 for r in shard_.records if r.sound and r.path in shard_.population)
    report(named, verdict, excluded)
    return 0 if verdict.green else EXIT_RED


def mutate_shard(
    tools: Toolchain,
    scratch: Path,
    mine: list[Package],
    files: list[tuple[str, str]],
    top: str,
) -> Runs:
    """Measure the shard's packages, then run gomu on each of their files.

    `files` holds every unmarked file as (import path, absolute file);
    each is named from `top`, the repository root.

    Returns:
        What the runs left.

    """
    runs = Runs()
    if not mine:
        return runs
    seen = baseline(tools, scratch, [p.path for p in mine])
    for package in mine:
        seconds = timeout(seen, package.path)
        for owner, file in files:
            if owner == package.path:
                run = scratch / f"run-{len(runs.log) + 1}"
                done = mutate(tools, run, file, seconds)
                gather(runs, tools.gomu, run, relative(file, top), done)
    return runs


def mutated(root: Path, named: tuple[int, int], scratch: Path) -> int:
    """Measure, mutate and judge this shard of an adopting tree.

    Returns:
        0 when nothing is unexplained, 1 otherwise.

    """
    tools = toolchain()
    k, n = named
    every = listing(root, tools)
    mine = every[k - 1 :: n]
    top = str(root)
    files = [
        (p.path, f"{p.directory}/{f}")
        for p in every
        for f in p.files
        if not generated(Path(p.directory, f))
    ]
    if mine:
        where = f", shard {k}/{n}" if n > 1 else ""
        print(f"{LABEL}: measuring coverage of {len(mine)} package(s){where}")
    runs = mutate_shard(tools, scratch, mine, files, top)
    cover = scratch / "cover.out"
    packages = {p.path: relative(p.directory, top) for p in every}
    picked = {p.path for p in mine}
    shard_ = Shard(
        root=top,
        packages=packages,
        population={relative(f, top) for _, f in files},
        mine={relative(f, top) for o, f in files if o in picked},
        covered=read_coverage(
            cover.read_text(encoding="utf-8") if cover.is_file() else "", packages
        ),
        records=read_records(root),
    )
    return judge(shard_, runs, named)


def run(root: Path, named: tuple[int, int]) -> int:
    """Run the leg on this shard.

    Returns:
        0 when nothing is unexplained or the leg skips, 1 otherwise.

    """
    k, n = named
    if not has(ADOPTION, root=root):
        print(f"{LABEL}: no {ADOPTION} tracked, skipped")
        summary(f"{k}/{n}\tskipped")
        return 0
    found = patterns(root)
    for hit in found:
        findings.finding(
            LANGUAGE,
            f"pattern in {hit}",
            [
                f"a {ADOPTION} pattern drops whole files from the run and the count;",
                (
                    "record an equivalent mutant at its site instead:"
                    f" {MARK} <type> <reason>"
                ),
            ],
        )
    if found:
        return EXIT_RED
    try:
        with tempfile.TemporaryDirectory() as scratch:
            return mutated(root, named, Path(scratch))
    except RefusedError as bad:
        findings.finding(LANGUAGE, bad.message, bad.detail)
        return EXIT_RED


def main(argv: list[str]) -> int:
    """Run the leg on the shard MUTANTS_SHARD names.

    Returns:
        The leg's status: 0 green or skipped, 1 red.

    """
    parser = argparse.ArgumentParser(
        prog="belt mutants-go", description="Run this shard's Go mutants"
    )
    parser.parse_args(argv)
    try:
        named = shard.parse(os.environ.get(SHARD, ""), SHARD)
    except shard.ShardError as bad:
        findings.finding("", str(bad))
        return EXIT_RED
    return run(Path.cwd().resolve(), named or (1, 1))
