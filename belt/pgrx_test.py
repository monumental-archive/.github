"""The Postgres extension's own suite, one major per run (#1148).

The body of `test:pgrx`, so the task and the gate's fan-out legs run
the same code. It was `mise/pgrx-test.sh` until #2191 moved it here.

    belt pgrx-test [--cell]

Each task is this one command (#2706): a tree with no Cargo.toml
tracked skips here, before anything is asked of cargo.

THE UNIT IS ONE MAJOR, A CELL OF MISE'S MATRIX (#3463). mise runs a task
once per version of a tool, so the fan-out is mise's: `belt pgrx-test
--cell` is the body of `test:pgrx:major`, which tests the one Postgres
`MISE_TASK_MATRIX` names. The versions are the repository's own pins,
which `pins` asks mise for and `matrix` spells as mise's `--matrix`: a
task's own `matrix` is a literal map and can read no pin.

`belt pgrx-test` alone is `test:pgrx`, and starts one cell per pin, side
by side. In the gate each cell is a runner of its own, planned by `belt
pgrx-plan` from the same pins, and `ORG_PGRX_FANNED` carries that plan to
the gate's main job, where this starts nothing.

Either way the majors are held to the crate's own `[features]` first,
read through gate_surface.py: what cargo compiles. A declared major with
no pin is a red here, not a major quietly untested.

THE SUITE IS ALSO THE MEASUREMENT (#1656). An extension's functions run
inside the Postgres backend, which no `cargo llvm-cov --workspace` run
collects from, so the rust leg scored every line of one as uncovered
(#917, measured on #1652: 0 of 18 on release-lab, 0 of 143 on edtf).
This suite is the only thing that executes that code. Where the
repository holds a `.coverage-floor`, each major's run is built
instrumented, renders the extension crate's own report as
`lcov-pgrx-pgNN.info` (outside the tree, #1628), prints `pgrx-pgNN
<percent>` and holds that major to the floor by itself, through
coverage_floor.py as the job owning that leg (#1875): a major's figure
is over the lines its own build compiled, so per-major code counts in
exactly the majors that build it. No floor: the plain run, untouched.
The suite's exit status gates the figure, and a run that passed and
wrote no profile is refused by name, never read as covered.

`measure` is the same run for `belt coverage-measure`'s `pgrx` selector,
which `coverage:adopt` and the release path's floor derivation call in
this process (#2444): instrumented with or without a floor, every
declared major, no floor held, because those callers derive the
floor, and the leg lines its value.

EVERY COMPILE HAS ITS OWN MAJOR'S ENVIRONMENT. Each run's variables are
a dict of its own, handed to its own cargo processes, so no major's
ICU headers or Postgres reach another's (#1774, #1940); pgrx_env.py
names them, in process.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    cargo_workspace,
    coverage_floor,
    coverage_owner,
    coverage_run,
    decoded,
    findings,
    gate_cache_key,
    gate_surface,
    inputs,
    pgrx_env,
    pgrx_postgres,
    selections,
)
from belt.cargo_env import INCREMENTAL, NO_DEBUG
from belt.rust_task import NO_CARGO, PIN, has, installed_components, register
from belt.skipped import skipped

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

LABEL = "test:pgrx"
# The task mise runs once per pinned Postgres, and the name mise gives a cell.
CELL = "test:pgrx:major"
MATRIX = "MISE_TASK_MATRIX"
# The mise environment a repository's Postgres pins are of, and its file.
ENVIRONMENT = "pgrx"
PINS = f"mise.{ENVIRONMENT}.toml"
FANNED = "ORG_PGRX_FANNED"
LLVM_TOOLS = (
    "the extension is measured here and llvm-tools is missing — declare it with the"
    " rust pin in mise.rust.toml:"
)
AGREE = (
    f"pin one Postgres in {PINS} for each major the crate's features",
    "declare, and no other: a major with no pin is a major nothing tested (#1148)",
)
RELATIVE = "the backends write it inside the data directory pgrx deletes on shutdown"
NO_EXTENSION = "no pgrx extension tracked"
FIGURES = "coverage-figures.txt"
# The process's own standard error, as the shell's `>&2` named it: a
# measured suite's output goes there, so stdout carries only leg lines.
STDERR = 2


@dataclass(frozen=True)
class Run:
    """One suite this invocation owes: a crate at one major."""

    dir: str
    crate: str
    major: int

    @property
    def leg(self) -> str:
        """Name the coverage leg this run measures."""
        return f"pgrx-pg{self.major}"


@dataclass(frozen=True)
class Plan:
    """What the derivation found: the extensions, their majors, cargo's target."""

    crates: tuple[gate_surface.Crate, ...]
    declared: tuple[int, ...]
    root: str


def listed(majors: Sequence[int]) -> str:
    """Spell majors as one ascending, comma-separated list.

    Returns:
        The list. A major named twice is spelled twice: two pins of one
        major are two cells, and no crate declares that.

    """
    return ",".join(map(str, sorted(majors)))


def pins(env: Mapping[str, str]) -> list[str]:
    """Ask mise which Postgres versions the repository pins (#3463).

    In the environment the pins are of (#3460): asked in another, mise
    answers that there are none.

    Returns:
        Each version as the repository's config requests it; none where
        it pins none.

    Raises:
        findings.RefusedError: mise refused, or its answer is not a
            list of entries that each name a requested version.

    """
    asked = [
        "mise",
        "-E",
        ENVIRONMENT,
        "ls",
        "--current",
        "--json",
        pgrx_postgres.PACKAGE,
    ]
    answer = pgrx_env.captured(asked, env)
    try:
        return [
            decoded.as_str(
                decoded.as_object(entry, "an entry").get("requested_version"),
                "requested_version",
            )
            for entry in decoded.as_array(decoded.load_json(answer), "the listing")
        ]
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(str(bad), subject=f"`{' '.join(asked)}`") from bad


def matrix(versions: Sequence[str]) -> list[str]:
    """Spell the versions as the matrix `mise run` takes for `CELL`.

    Returns:
        mise's flag and its value.

    """
    return ["--matrix", f"{pgrx_postgres.PACKAGE}={','.join(versions)}"]


def derive() -> Plan:
    """Derive the extensions and their majors from cargo's own account.

    Each step is its own: a failed derivation must never read as a
    workspace with no extension, the exact failure #813 exists to end.

    Returns:
        The plan.

    Raises:
        findings.RefusedError: an extension with no directory, or metadata with no
            target directory, named. A read of cargo's account that fails
            ends the command at the launcher (#2444).

    """
    document = cargo_workspace.workspace()
    crates: list[gate_surface.Crate] = []
    for crate in gate_surface.surface(document):
        if crate.kind != "pgrx":
            continue
        if not crate.dir:
            raise findings.RefusedError(
                f"{crate.spec} is a pgrx extension cargo reports no directory for"
            )
        crates.append(crate)
    try:
        root = decoded.as_str(document.get("target_directory"), "target_directory")
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(f"cargo metadata: {bad}") from bad
    declared = tuple(sorted({m for crate in crates for m in crate.majors}))
    return Plan(crates=tuple(crates), declared=declared, root=root)


def agreed(majors: Sequence[int], declared: Sequence[int], said: str) -> None:
    """Hold the majors a run tests to the ones the crate declares.

    Raises:
        findings.RefusedError: the two differ, `said` naming whose the
            first are.

    """
    if listed(majors) != listed(declared):
        raise findings.RefusedError(
            f"{said} [{listed(majors)}]; the crate declares [{listed(declared)}]",
            AGREE,
        )


def pinned(env: Mapping[str, str], declared: Sequence[int]) -> list[str]:
    """Take the repository's Postgres pins, held to the majors it declares.

    So pins that mise does not see are red for a crate that declares a
    major, and never a matrix of nothing.

    Returns:
        One version per declared major.

    Raises:
        findings.RefusedError: a pin names no major, as `latest`; or the
            pins and the declaration differ, through `agreed`.

    """
    versions = pins(env)
    try:
        majors = [pgrx_postgres.major_of(version) for version in versions]
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(
            f"the {pgrx_postgres.PACKAGE} pin {bad}", subject=PINS
        ) from bad
    agreed(majors, declared, f"{PINS} pins {pgrx_postgres.PACKAGE} at majors")
    return versions


def fanned(value: str, declared: Sequence[int]) -> None:
    """Hold the gate's planned cells to the crate's declared majors.

    Raises:
        findings.RefusedError: the value is not the plan's shape, or the
            plan and the declaration differ.

    """
    try:
        majors = pgrx_postgres.planned(value)
    except decoded.UndecodableError as bad:
        raise findings.RefusedError(
            f"{FANNED} '{value}' is not a matrix of Postgres versions: {bad}"
        ) from bad
    agreed(majors, declared, "the gate planned legs for majors")


def held_floor() -> bool:
    """Say whether this run holds a floor, read by coverage_floor.py.

    The one reader, so a floor that disagrees with its own record is the
    same refusal here as in coverage:check (#2143): a floor that does
    not hold to the derived-state law refuses through it.

    Returns:
        True when the committed floor names a leg.

    """
    record = coverage_floor.load(coverage_floor.DEFAULT_PATH)
    return record is not None and bool(record.legs)


def ready_to_measure(env: Mapping[str, str]) -> str:
    """Refuse a measured run with no llvm-tools or no run to claim for.

    Returns:
        The run each major's build directory is claimed for.

    Raises:
        findings.RefusedError: llvm-tools is missing, or no mise runs.

    """
    if not has(installed_components(), "llvm-tools"):
        raise findings.RefusedError(LLVM_TOOLS, [PIN])
    # The run each major's build directory is claimed for (#2062). Every
    # task has one, so none means outside the belt.
    run = coverage_run.directory(env)
    if run is None:
        raise findings.RefusedError(
            "no mise runs this: the run a measured build directory is claimed"
            " for is mise's, so run test:pgrx through mise"
        )
    return run


def runs_of(
    crates: tuple[gate_surface.Crate, ...], majors: tuple[int, ...]
) -> list[Run]:
    """List the suites this invocation owes, every crate at each major owed.

    Returns:
        One Run per crate and major it declares among `majors`.

    """
    return [
        Run(dir=crate.dir, crate=crate.name, major=major)
        for crate in crates
        for major in crate.majors
        if major in majors
    ]


def measured_env(
    run: Run, root: str, env: Mapping[str, str], claimant: str
) -> dict[str, str]:
    """Prepare one major's instrumented build, claimed for `claimant` and cleaned.

    A target directory of its own (#1652, measured): the instrumentation
    rides RUSTC_WRAPPER, which cargo's fingerprint does not see, so in a
    directory a plain build used it reuses uninstrumented binaries and
    writes no profile at all. And of its own compiler (#1877,
    coverage_run.py says why). Its clang driver (#2022), its major's ICU
    headers and Postgres come after the target directory the Postgres
    clone is chosen by (#1940).

    Returns:
        The environment the major's suite and report run with.

    Raises:
        findings.RefusedError: a step refused, named.

    """
    compiler = gate_cache_key.directory_digest(gate_cache_key.rustc_verbose())
    target = f"{root}/llvm-cov-{run.leg}-{compiler}"
    out = {**env, "CARGO_TARGET_DIR": target}
    out |= pgrx_env.major_env(str(run.major), out)
    shown = subprocess.run(
        coverage_run.SHOW_ENV, stdout=subprocess.PIPE, text=True, env=out
    )
    if shown.returncode != 0:
        raise findings.RefusedError(
            f"{' '.join(coverage_run.SHOW_ENV)} exited {shown.returncode}",
            status=shown.returncode,
        )
    out |= coverage_run.exports(shown.stdout)
    # pgrx deletes the data directory on shutdown, and that is every
    # backend's working directory: a relative profile path is written
    # there and goes with it.
    profile = out.get("LLVM_PROFILE_FILE", "")
    if not Path(profile).is_absolute():
        raise findings.RefusedError(
            f"pg{run.major}: the profile path '{profile}' is not absolute —", [RELATIVE]
        )
    # Claimed for this run before it is cleaned (#2062): a second run
    # measuring in this checkout is refused by name, never mixed in.
    coverage_owner.claim(Path(target), claimant)
    # The workspace's own artifacts and old profiles go (#2061): `report`
    # reads every workspace executable in the directory, and one an
    # earlier build left (a version bump renames them all) joins the
    # figure with zero hits. Dependencies stay built, and the incremental
    # data stays (#3477). One caller per directory per run, so no lock:
    # the majors never share one.
    coverage_owner.clean(Path(target), out)
    return out


def plain_env(run: Run, root: str, env: Mapping[str, str]) -> dict[str, str]:
    """Prepare one major's plain build.

    Each major has a target directory of its own: cargo locks one for
    the length of a build, so cells side by side in one would queue, and
    a cell cannot tell whether it has company.

    Returns:
        The environment the major's suite runs with.

    """
    out = {**env, "CARGO_TARGET_DIR": f"{root}/pgrx-pg{run.major}"}
    out |= pgrx_env.major_env(str(run.major), out)
    return out


def pgrx() -> list[str]:
    """Name cargo-pgrx as `cargo pgrx` runs it: the plugin, then `pgrx`.

    Returns:
        The argv's head.

    """
    return ["cargo-pgrx", "pgrx"]


def llvm_cov() -> list[str]:
    """Name cargo-llvm-cov as `cargo llvm-cov` runs it: the plugin, then `llvm-cov`.

    Returns:
        The argv's head.

    """
    return ["cargo-llvm-cov", "llvm-cov"]


def suite(run: Run) -> list[str]:
    """Spell one major's suite.

    Returns:
        The argv, run in the crate's own directory.

    """
    return [*pgrx(), "test", f"pg{run.major}"]


def total(report: Path) -> str:
    """Total a report's lines found and hit, as the shell's awk did.

    Returns:
        The percentage, to 16 significant digits; nothing when the
        report is unreadable or counts no line.

    """
    found = hit = 0
    try:
        for line in decoded.text_file(report).splitlines():
            record, _, value = line.partition(":")
            if record == "LF":
                found += int(value)
            elif record == "LH":
                hit += int(value)
    except OSError, ValueError:
        return ""
    return f"{hit * 100 / found:.16g}" if found > 0 else ""


def figure(run: Run, env: Mapping[str, str], reports: Path) -> str:
    """Report one measured major, after its suite passed.

    Returns:
        Its leg line, `pgrx-pgNN <percent>`.

    Raises:
        findings.RefusedError: no profile, no report or no total, named.

    """
    profiles = Path(inputs.required("LLVM_PROFILE_FILE", env=env)).parent
    if not any(profiles.glob("*.profraw")):
        raise findings.RefusedError(
            f"{run.leg}: the suite passed and wrote no coverage profile — an extension",
            ["that measured nothing must not read as held (#1656)"],
        )
    report = reports / f"lcov-{run.leg}.info"
    done = subprocess.run(
        [
            *coverage_run.report(llvm_cov()),
            "-p",
            run.crate,
            "--lcov",
            "--output-path",
            str(report),
        ],
        stdout=STDERR,
        env=env,
    )
    if done.returncode != 0:
        raise findings.RefusedError(
            f"{run.leg}: llvm-cov report exited {done.returncode}",
            status=done.returncode,
        )
    pct = total(report)
    if not pct:
        raise findings.RefusedError(
            f"{run.leg}: could not read a total from the report — a",
            ["measurement that reads nothing must not become a floor"],
        )
    return f"{run.leg} {pct}"


def hold(lines: list[str], runs: list[Run], *, floor: bool) -> None:
    """In the gate, print the leg lines and hold them to the floor.

    Through coverage_floor.py, the one holder (#1875), as the job that
    owns each major this run measured: a leg below the floor is red, and
    so is a major the floor records and this run did not report. Its
    hold lines go to stderr, so stdout stays the leg lines. Measured
    for the `pgrx` selector instead, the lines are `measure`'s value
    (#2444), and nothing is printed or held here.

    A leg that did not hold refuses through coverage_floor.py.

    """
    if not floor:
        return
    text = "\n".join(lines)
    print(text, flush=True)
    jobs = frozenset(f"pgrx:{r.major}" for r in runs)
    with contextlib.redirect_stdout(sys.stderr):
        coverage_floor.hold(coverage_floor.DEFAULT_PATH, LABEL, text, jobs)


def keep(lines: list[str], reports: Path) -> None:
    """Keep the leg lines this run held, beside its reports (#1692).

    The gate's pgrx job keeps them for the release job, which derives the
    floor from them instead of measuring the extension again. Written
    after the hold, so a leg below the floor keeps nothing.
    """
    (reports / FIGURES).write_text("".join(f"{ln}\n" for ln in lines))


def alone(run: Run, env: Mapping[str, str], *, measured: bool) -> None:
    """Run the one suite in the foreground.

    Measured, the suite's own output goes to stderr, so stdout carries
    only the leg line.

    Raises:
        findings.RefusedError: the suite failed.

    """
    print(f"{LABEL}: {run.dir} at pg{run.major}", flush=True)
    done = subprocess.run(
        suite(run),
        cwd=run.dir,
        env=env,
        stdout=STDERR if measured else None,
    )
    if done.returncode == 0:
        return
    if measured:
        raise findings.RefusedError(failed_measuring(run))
    raise findings.RefusedError(
        f"{run.dir} at pg{run.major} failed", status=done.returncode
    )


def failed_measuring(run: Run) -> str:
    """Say that a measured suite failed.

    Returns:
        The words.

    """
    return (
        f"{run.dir} at pg{run.major} failed — a suite that does not pass"
        " measures nothing"
    )


def side_by_side(prepared: list[tuple[Run, dict[str, str]]]) -> None:
    """Run every measured suite at once, each with its own log.

    Their Postgres is already separate: a data directory and a port per
    major. The logs are scratch, removed once the failed ones are shown.

    Raises:
        findings.RefusedError: any suite failed; each failed one's log is printed.

    """
    started: list[tuple[Run, subprocess.Popen[bytes]]] = []
    with contextlib.ExitStack() as stack:
        logs = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for run, env in prepared:
            print(f"{LABEL}: {run.dir} at pg{run.major} (concurrent)", flush=True)
            log = stack.enter_context((logs / f"pg{run.major}.log").open("wb"))
            child = subprocess.Popen(
                suite(run), cwd=run.dir, env=env, stdout=log, stderr=log
            )
            started.append((run, child))
        failed = [run for run, child in started if child.wait() != 0]
        for run in failed:
            sys.stderr.write(
                f"---- {LABEL}: pg{run.major} failed; its output follows ----\n"
            )
            sys.stderr.write((logs / f"pg{run.major}.log").read_text(errors="replace"))
    if failed:
        raise findings.RefusedError(
            "failed at:" + "".join(f" pg{run.major}" for run in failed),
            [failed_measuring(run) for run in failed],
        )


def reports_dir(stack: contextlib.ExitStack, env: Mapping[str, str]) -> Path:
    """Say where a measured run's reports go: never the working tree (#1628).

    A report in the tree is one `git add -A` from a commit.
    ORG_COVERAGE_REPORTS where the gate names it, whose artifact step
    keeps that directory; otherwise a scratch directory removed on exit,
    after the figure is read.

    Returns:
        The directory, made.

    """
    named = env.get("ORG_COVERAGE_REPORTS")
    if not named:
        return Path(stack.enter_context(tempfile.TemporaryDirectory()))
    Path(named).mkdir(parents=True, exist_ok=True)
    return Path(named)


@dataclass(frozen=True)
class Owed:
    """What this invocation owes: its suites, and the run they are measured for.

    `claimant` is that run, which claims each major's build directory
    (#2062); None where the suites run unmeasured.
    """

    plan: Plan
    runs: tuple[Run, ...]
    majors: tuple[int, ...]
    floor: bool
    claimant: str | None


def extensions() -> Plan:
    """Derive the extensions, where cargo is here to be asked.

    Returns:
        The plan.

    Raises:
        findings.RefusedError: no cargo on PATH.

    """
    if shutil.which("cargo") is None:
        raise findings.RefusedError(NO_CARGO)
    return derive()


def owed(
    env: Mapping[str, str], plan: Plan, majors: tuple[int, ...], *, held: bool
) -> Owed:
    """Say what an invocation owes: the majors' suites, measured or not.

    `held` is a cell of the gate, measured where the tree has a floor and
    held to it; otherwise the majors are measured and hold nothing.

    Returns:
        What it owes.

    """
    floor = held and held_floor()
    return Owed(
        plan=plan,
        runs=tuple(runs_of(plan.crates, majors)),
        majors=majors,
        floor=floor,
        claimant=ready_to_measure(env) if floor or not held else None,
    )


def provisioned(job: Owed, env: Mapping[str, str]) -> dict[str, str]:
    """Fetch once, and check every major before anything compiles.

    Returns:
        The environment every run starts from: the caller's, with the
        SDK correction and no debugging information (#3399).

    Raises:
        findings.RefusedError: the fetch, the check or a pin refused; its status.

    """
    fetched = subprocess.run(["cargo", "fetch", "--locked"], env=env)
    if fetched.returncode != 0:
        raise findings.RefusedError(
            f"cargo fetch --locked exited {fetched.returncode}",
            status=fetched.returncode,
        )
    # The SDK, every major's ICU headers (#1774) and every major's
    # Postgres pin (#1940), checked before anything compiles, as every
    # pgrx task does it (rust_task.py); each run adds its own major's
    # headers and a clone of its pin.
    status, prepared = register(job.majors)
    if status != 0:
        raise findings.RefusedError(
            f"the majors {listed(job.majors)} could not be readied (above)",
            status=status,
        )
    return {**env, **prepared, **NO_DEBUG, **INCREMENTAL}


def said(runs: list[Run]) -> None:
    """Say which suites ran, after every one passed."""
    if len(runs) == 1:
        print(f"{LABEL}: 1 suite run: {runs[0].dir}(pg{runs[0].major})")
    else:
        tested = "".join(f" {run.dir}(pg{run.major})" for run in runs)
        print(f"{LABEL}: {len(runs)} suite run(s):{tested}")


def execute(
    job: Owed, base: Mapping[str, str], env: Mapping[str, str], claimant: str
) -> list[str]:
    """Run every suite owed, measured, alone or side by side; hold its figures.

    A step that refuses raises findings.RefusedError, named, through this.

    Returns:
        The leg lines, `pgrx-pgNN <percent>`.

    """
    runs = list(job.runs)
    root = job.plan.root
    with contextlib.ExitStack() as stack:
        reports = reports_dir(stack, env)
        prepared = [(run, measured_env(run, root, base, claimant)) for run in runs]
        if len(prepared) == 1:
            alone(*prepared[0], measured=True)
        else:
            side_by_side(prepared)
        lines = [figure(run, one, reports) for run, one in prepared]
        hold(lines, runs, floor=job.floor)
        keep(lines, reports)
    said(runs)
    return lines


def plain(job: Owed, base: Mapping[str, str]) -> None:
    """Run every suite owed, unmeasured, one after another.

    A step that refuses raises findings.RefusedError, named, through this.
    """
    runs = list(job.runs)
    for run, one in [(run, plain_env(run, job.plan.root, base)) for run in runs]:
        alone(
            run,
            one,
            measured=False,  # pragma: no mutate -- its reader tests it for truth: None reads as False does
        )
    said(runs)


def carry_out(job: Owed, env: Mapping[str, str]) -> list[str]:
    """Provision once, then run every suite owed, measured or plain.

    A step that refuses raises findings.RefusedError, named, through this.

    Returns:
        The leg lines, `pgrx-pgNN <percent>`; none from a plain run.

    """
    base = provisioned(job, env)
    if job.claimant is None:
        plain(job, base)
        return []
    return execute(job, base, env, job.claimant)


def cell_major(env: Mapping[str, str]) -> int:
    """Read the major this cell of the matrix tests.

    Returns:
        The major of the Postgres `MISE_TASK_MATRIX` names.

    Raises:
        findings.RefusedError: it names no one Postgres version, as
            outside a matrix.

    """
    label = env.get(MATRIX, "")
    tool, _, version = label.rpartition("@")
    if tool == pgrx_postgres.PACKAGE:
        with contextlib.suppress(decoded.UndecodableError):
            return pgrx_postgres.major_of(version)
    raise findings.RefusedError(
        f"{MATRIX} '{label}' names no pinned Postgres",
        [f"{LABEL} runs this task once for each one the repository pins"],
    )


def cell(env: Mapping[str, str]) -> int:
    """Run test:pgrx:major: the suite at the one major the cell names.

    A step that refuses raises findings.RefusedError, named, through this.

    Returns:
        0.

    Raises:
        findings.RefusedError: the crate does not declare the major.

    """
    major = cell_major(env)
    plan = extensions()
    if major not in plan.declared:
        raise findings.RefusedError(
            f"asked for pg{major}; the crate declares [{listed(plan.declared)}]"
        )
    carry_out(owed(env, plan, (major,), held=True), env)
    return 0


def every_cell(env: Mapping[str, str]) -> int:
    """Run test:pgrx: one cell per pinned Postgres, unless the gate's jobs do.

    Every cell runs to its end whatever its neighbour does: which majors
    pass is the information.

    Returns:
        mise's status; 0 where the gate's fan-out runs the cells, or the
        tree has no extension.

    """
    declared = extensions().declared
    if FANNED in env:
        fanned(env[FANNED], declared)
        if declared:
            print(
                f"{LABEL}: run by the gate's fan-out, one leg per major:"
                f" {listed(declared)}"
            )
            return 0
        return skipped(NO_EXTENSION)
    if not declared:
        return skipped(NO_EXTENSION)
    cells = matrix(pinned(env, declared))
    started = ["mise", "run", "--continue-on-error", *cells, CELL]
    return subprocess.run(started, env=env).returncode


def measure(env: Mapping[str, str]) -> list[str]:
    """Measure every declared major for coverage-measure's `pgrx` selector.

    A step that refuses raises findings.RefusedError, named, through this.

    Returns:
        The `pgrx-pgNN <percent>` lines; none without an extension.

    """
    plan = extensions()
    if not plan.crates:
        skipped(NO_EXTENSION)
        return []
    job = owed(
        env,
        plan,
        plan.declared,
        held=False,  # pragma: no mutate -- every reader tests it for truth: None reads as False does
    )
    return carry_out(job, env)


class Args(argparse.Namespace):
    """The command's one flag, typed as parsed."""

    cell: bool


def main(argv: list[str]) -> int:
    """Run test:pgrx, or with `--cell` test:pgrx:major.

    A refusal ends the command at the launcher, in its words and with
    its status: 1, or the refusing command's own (#2675).

    Returns:
        0, or the status of the mise that ran the cells.

    """
    parser = argparse.ArgumentParser(
        prog="belt pgrx-test", description="the pgrx extension's own suite"
    )
    parser.add_argument(
        "--cell",
        action="store_true",
        help=f"run the one major {MATRIX} names",
    )
    args = parser.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse fills a plain Namespace alike
    )
    # The task this reports for, where mise named none (#1934).
    os.environ.setdefault("MISE_TASK_NAME", CELL if args.cell else LABEL)
    if not selections.selected("cargo-manifests"):
        return skipped("no Cargo.toml tracked")
    return (cell if args.cell else every_cell)(dict(os.environ))
