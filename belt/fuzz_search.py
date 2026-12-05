"""What the scheduled fuzz search keeps (#1897), for Rust and Go alike.

belt/fuzz_search_rust.py (audit:fuzz) and belt/fuzz_search_go.py
(audit:go-fuzz) both keep a find by this one rule, and report a run's
length one way.

The search never writes a find into the tracked corpus. A find is a
candidate, and a candidate is kept only when it raises its target's
line coverage (belt/fuzz_measure.py, #1896), one at a time in name
order. A crashing input is kept as well. What is kept is STAGED: copied
under the stage directory at the path it would have in the repository,
which repo-deep-tests.yml uploads and its `propose` job turns into a
pull request. Nothing here pushes, and nothing here holds a token.

The stage is ORG_FUZZ_CANDIDATES, made if absent, or a new scratch
directory when it is unset (a local run, which prints where it staged).
Each line of a run's summary is printed, and appended to
ORG_FUZZ_SUMMARY when it is set (the pull request's body): each runner
writes a file of its own in one directory (#1899), so the propose job's
merged download keeps every one.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

from belt import findings, tracked

if TYPE_CHECKING:
    from collections.abc import Callable

# The names the search reads from, and stages as, a corpus file: one
# path segment, never `.` or `..`. The `propose` job holds every staged
# path to the same grammar.
SEGMENT = re.compile(r"[A-Za-z0-9._-]+")

# What a proposal never feeds the search: a crash already proposed would
# stop it.
CRASHES = ("crash-", "timeout-", "oom-")

# The lines of a log a crash's finding quotes, at most (#2120).
QUOTED = 40

# Each target's whole budget in seconds, the belt's and no repository's
# (#1899).
BUDGET = 1800

PROPOSAL = "refs/remotes/origin/fuzz-corpus"

# A Rust search's progress line, stamped: `<secs> #<n> NEW …`.
RUST_NEW = re.compile(r"^\s*([0-9]+)\s+#[0-9]+\s+NEW(?:\s|$)")


def budget() -> int:
    """Read each target's whole budget.

    Returns:
        FUZZ_SECONDS, or BUDGET when it is unset or empty.

    """
    return int(os.environ.get("FUZZ_SECONDS") or BUDGET)


def unknown(target: str, what: str) -> None:
    """Say that FUZZ_TARGET names no target the task can find."""
    package = os.environ.get("FUZZ_PACKAGE", "")
    where = f" in '{package}'" if package else ""
    findings.finding(
        "",
        f"FUZZ_TARGET '{target}'{where} is no fuzz target {what}",
        [
            (
                "repo-deep-tests.yml's matrix lists the targets audit_legs.py"
                " reads from the tree;"
            ),
            (
                "a local run names one of the targets, or leaves FUZZ_TARGET"
                " unset to run every one"
            ),
        ],
    )


def stage_dir() -> Path:
    """Find, or make, the stage.

    Returns:
        ORG_FUZZ_CANDIDATES, made if absent; a new scratch directory
        when it is unset or empty.

    """
    named = os.environ.get("ORG_FUZZ_CANDIDATES", "")
    if not named:
        return Path(tempfile.mkdtemp())
    Path(named).mkdir(parents=True, exist_ok=True)
    return Path(named)


def staged_under(task: str, stage: Path) -> None:
    """Say where a local run staged, which a runner's stage names itself."""
    if not os.environ.get("ORG_FUZZ_CANDIDATES"):
        print(f"{task}: staged under {stage}")


def stage(file: Path, stage_root: Path, path: str) -> bool:
    """Copy `file` under the stage at its repository path.

    Returns:
        True; False after a finding when it cannot be copied.

    """
    to = stage_root / path
    try:
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, to)
    except OSError:
        findings.finding("", f"could not stage {file} at {path}")
        return False
    return True


def teed(
    argv: list[str],
    log: Path,
    *,
    cwd: str = ".",
    env: dict[str, str] | None = None,
    stamped: bool = False,
) -> int:
    """Run a search, printing its output and writing it to `log`.

    Stamped, each line is prefixed with the whole seconds since it
    started and a space: libFuzzer's lines carry no time of their own,
    and the run's length is read from these.

    Returns:
        The search's status.

    """
    start = time.monotonic()
    with (
        log.open("w", encoding="utf-8") as out,
        subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        ) as run,
    ):
        lines = run.stdout or ()
        for raw in lines:
            line = raw.removesuffix("\n")
            if stamped:
                line = f"{int(time.monotonic() - start)} {line}"
            print(line, flush=True)
            out.write(f"{line}\n")
    return run.returncode


def last_new_rust(log: str) -> int | None:
    """Read the second of a stamped Rust run's last new coverage.

    Returns:
        The stamp of the last libFuzzer `NEW` line
        (`<secs> #<n> NEW cov: …`); None when it found none.

    """
    stamps = [str(m.group(1)) for m in map(RUST_NEW.match, log.splitlines()) if m]
    return int(stamps[-1]) if stamps else None


# A Go search's progress line: the last `elapsed: <duration>,` and the
# last `new interesting: <count>` on it.
ELAPSED = re.compile(r".*elapsed: ([^,]*)")
INTERESTING = re.compile(r".*new interesting: ([0-9]*)")


def seconds(duration: str) -> int:
    """Read a Go duration as it prints one (`9s`, `1m3s`, `1h0m0s`).

    Returns:
        The whole seconds.

    """
    total = 0.0
    number = ""
    for c in duration:
        if c.isdecimal() or c == ".":
            number += c
            continue
        value = float(number) if number else 0.0
        total += {"h": 3600, "m": 60, "s": 1}.get(c, 0) * value
        number = ""
    return int(total)


def last_new_go(log: str) -> int | None:
    """Read the second of a Go run's last new coverage.

    Returns:
        The `elapsed:` of the last progress line whose `new
        interesting:` count rose, in seconds; None when none did.

    """
    last = None
    seen = 0
    for line in log.splitlines():
        elapsed = ELAPSED.match(line)
        count = INTERESTING.match(line)
        if "fuzz: elapsed: " not in line or elapsed is None or count is None:
            continue
        found = int(str(count.group(1)) or 0)
        if found <= seen:
            continue
        seen = found
        last = seconds(str(elapsed.group(1)))
    return last


def failure_lines_rust(log: str) -> list[str]:
    """Quote what a stamped Rust log says crashed, for a crash's finding.

    Returns:
        Unstamped, from the first line holding `panicked at` or
        `ERROR: ` to the line holding `SUMMARY: `, at most QUOTED lines;
        none when the log holds no such line.

    """
    quoted: list[str] = []
    for stamped in log.splitlines():
        line = re.sub(r"^[0-9]+ ", "", stamped, count=1)
        if not quoted and "panicked at" not in line and "ERROR: " not in line:
            continue
        quoted.append(line)
        if len(quoted) >= QUOTED or "SUMMARY: " in line:
            break
    return quoted


def failure_lines_go(log: str) -> list[str]:
    """Quote what a Go log says failed, for a failing input's finding.

    Returns:
        From the first `--- FAIL: ` line to the `FAIL` line that closes
        the package's run, at most QUOTED lines; none when the log holds
        no such line.

    """
    quoted: list[str] = []
    for line in log.splitlines():
        if not quoted and not line.startswith("--- FAIL: "):
            continue
        quoted.append(line)
        if len(quoted) >= QUOTED or line.startswith("FAIL"):
            break
    return quoted


def crash(quoted: list[str], lacking: str, subject: str, message: str) -> None:
    """Report a crash, its detail what the log says crashed (#2120).

    `lacking` names the line the log would hold, for a log with none.
    """
    findings.finding(
        subject,
        message,
        quoted or [f"the run's log holds no line saying what crashed ({lacking})"],
    )


def timing(last: int | None, budget: int) -> str:
    """Say how long a run went on finding new code, as the summary prints it.

    Returns:
        The line; in the last quarter of the budget it says the run
        stopped while still finding: a longer run would likely have
        found more.

    """
    if last is None:
        return f"no new coverage in {budget}s"
    if 4 * last >= 3 * budget:
        return (
            f"last new coverage at {last}s of {budget}s: still finding new code"
            " when it stopped"
        )
    return f"last new coverage at {last}s of {budget}s"


def summary(line: str) -> None:
    """Print one line of the run's summary, and append it to ORG_FUZZ_SUMMARY."""
    print(line, flush=True)
    named = os.environ.get("ORG_FUZZ_SUMMARY", "")
    if not named:
        return
    try:
        Path(named).parent.mkdir(parents=True, exist_ok=True)
        with Path(named).open("a", encoding="utf-8") as out:
            out.write(f"{line}\n")
    except OSError:
        findings.finding("", f"could not write the summary to {named}")


def proposed(directory: str, dest: Path) -> list[str] | None:
    """Copy what an unmerged proposal holds under `directory` into `dest`.

    The files origin/fuzz-corpus holds directly under `directory`, as
    data, so the search builds on a first run nobody has merged yet:
    only regular files named by one segment; never a name starting
    crash-, timeout- or oom-, which would stop the search on a crash
    already proposed; never over a file `dest` already holds. Run from
    the repository root.

    Returns:
        Each name written, in git's order; none when there is no
        proposal; None after a finding when git cannot read it.

    """
    there = subprocess.run(
        [tracked.GIT, "rev-parse", "-q", "--verify", f"{PROPOSAL}^{{commit}}"],
        capture_output=True,
        check=False,
    )
    if there.returncode != 0:
        return []
    listing = subprocess.run(
        [tracked.GIT, "ls-tree", "-z", "--full-tree", PROPOSAL, "--", f"{directory}/"],
        capture_output=True,
        check=False,
    )
    if listing.returncode != 0:
        findings.finding(
            "", f"git ls-tree failed listing {directory}/ on origin/fuzz-corpus"
        )
        return None
    written: list[str] = []
    for entry in tracked.split(listing.stdout):
        head, _, path = entry.partition("\t")
        mode, kind, oid = head.split()
        name = path.removeprefix(f"{directory}/")
        if kind != "blob" or mode not in {"100644", "100755"}:
            continue
        if not SEGMENT.fullmatch(name) or name in {".", ".."}:
            continue
        if name.startswith(CRASHES) or (dest / name).exists():
            continue
        if not _blob(oid, dest / name):
            findings.finding("", f"could not read {path} from origin/fuzz-corpus")
            return None
        written.append(name)
    return written


def _blob(oid: str, to: Path) -> bool:
    """Write one object of the repository's store to `to`.

    Returns:
        Whether git read it and the file was written.

    """
    blob = subprocess.run(
        [tracked.GIT, "cat-file", "blob", oid], capture_output=True, check=False
    )
    if blob.returncode != 0:
        return False
    try:
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_bytes(blob.stdout)
    except OSError:
        return False
    return True


def name_order(file: Path) -> str:
    """Order candidates by name, then by path.

    Returns:
        The key: the name and the path, tab-separated.

    """
    return f"{file.name}\t{file}"


def select(
    leg: str,
    corpus: Path,
    measure: Callable[[], str | None],
    keep: Callable[[Path], bool],
    candidates: list[Path],
) -> tuple[str, str, int] | None:
    """Keep the candidates that raise the figure (#1897 item 2).

    `measure` takes the figure of `corpus` as it is. Measured once as
    found, then with each candidate added in name order: a candidate
    whose figure is strictly higher is kept, handed to `keep` (which
    stages it), and stays in `corpus` for the next one's measurement;
    any other is taken out again. A candidate whose name `corpus`
    already holds is the same input and is skipped. Every candidate
    added is removed before it returns, so `corpus` is left as found.

    The first figure is printed on stderr, once per target, as `<leg>:
    corpus reaches <percent>% of the lines it links` (#2090):
    information only, which nothing holds.

    Returns:
        The first figure, the last, and how many were kept; None after
        a finding.

    """
    corpus.mkdir(parents=True, exist_ok=True)
    before = measure()
    if before is None:
        return None
    print(f"{leg}: corpus reaches {before}% of the lines it links", file=sys.stderr)
    current = before
    kept = 0
    added: list[Path] = []
    try:
        for file in sorted(candidates, key=name_order):
            into = corpus / file.name
            if into.exists():
                continue
            try:
                shutil.copyfile(file, into)
            except OSError:
                findings.finding("", f"could not add {file} to {corpus}")
                return None
            added.append(into)
            figure = measure()
            if figure is None:
                return None
            if float(figure) <= float(current):
                into.unlink()
                continue
            if not keep(file):
                return None
            current = figure
            kept += 1
    finally:
        for into in added:
            into.unlink(missing_ok=True)
    return before, current, kept
