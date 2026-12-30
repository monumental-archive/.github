"""What the scheduled fuzz search keeps (#1897), for Rust and Go alike.

belt/fuzz_search_rust.py (audit:fuzz) and belt/fuzz_search_go.py
(audit:go-fuzz) both keep a find by this one rule, and report a run's
length one way. The search of the Python properties
(audit:python-fuzz, belt/testing/property_runner.py, #3671) reads its
budget here, and keeps its finds in Hypothesis's own database (#3808).

The search never writes a find into the tracked corpus. A find is a
candidate, and a candidate is kept only when it raises its target's
line coverage (belt/fuzz_measure.py, #1896) over the tracked corpus and
those kept before it (`select`). What an unmerged proposal holds for the
target feeds the search (`proposed`) and is a candidate again, judged
before the night's finds (`in_turn`): an input that no longer raises the
figure on today's tree is not kept (#3257). A crashing input is kept as
well. What is kept is STAGED: copied under the stage directory at the
path it would have in the repository, which repo-deep-tests.yml uploads
and its `propose` job turns into a pull request. Nothing here pushes,
and nothing here holds a token.

The stage is ORG_FUZZ_CANDIDATES, made if absent, or a new scratch
directory when it is unset (a local run, which prints where it staged).
Each line of a run's summary is printed, and appended to
ORG_FUZZ_SUMMARY when it is set (the pull request's body): each runner
writes a file of its own in one directory (#1899), so the propose job's
merged download keeps every one.

A step that fails raises `findings.RefusedError` holding its finding
(#2706); a search that goes on past a failed target catches it, writes
it and names the target's step in its closing finding.
"""

import itertools
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Never

from belt import decoded, findings, tracked, workflow_command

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

# Each target's whole budget in seconds, and the search's of the
# Python properties, where the repository names none (#3807): five hours of
# the six GitHub gives a job, the rest for what the job does outside its
# search.
BUDGET = 18000

PROPOSAL = "refs/remotes/origin/fuzz-corpus"


def rust_corpus(target: str) -> str:
    """Name the directory a Rust target's corpus is tracked in.

    Returns:
        Its repository path.

    """
    return f"fuzz/corpus/{target}"


def go_corpus(package: str, target: str) -> str:
    """Name the directory a Go target's seeds are tracked in.

    `package` is its package's directory, `.` at the root.

    Returns:
        Its repository path.

    """
    seeds = f"testdata/fuzz/{target}"
    return seeds if package == "." else f"{package}/{seeds}"


# A Rust search's progress line, stamped: `<secs> #<n> NEW …`. A target
# prints into the same log, so a number longer than 64 bits hold, 19
# digits, is no line of the search's.
RUST_NEW = re.compile(r"^\s*([0-9]{1,19})\s+#[0-9]+\s+NEW(?:\s|$)")


def budget(passes: int = 1) -> int:
    """Share a search's whole budget out over its passes.

    The deep tests hand the repository's Actions variable FUZZ_SECONDS
    here, empty where it has none (#3807).

    A pass of no seconds has no end: libFuzzer and Go each read 0 as no
    limit.

    Returns:
        The whole seconds of one pass, of FUZZ_SECONDS, or of BUDGET when
        it is unset or empty.

    Raises:
        findings.RefusedError: FUZZ_SECONDS is no whole number, or gives
            a pass less than a second.

    """
    named = os.environ.get("FUZZ_SECONDS") or str(BUDGET)
    try:
        share = int(named) // passes
    except ValueError:
        share = 0
    if share < 1:
        raise findings.RefusedError(
            f"FUZZ_SECONDS '{named}' is no whole number of seconds that gives"
            f" each of {passes} pass(es) at least one"
        )
    return share


def unknown(target: str, what: str) -> Never:
    """Refuse a FUZZ_TARGET that names no target the task can find.

    Raises:
        findings.RefusedError: always, naming the target and the remedy.

    """
    package = os.environ.get("FUZZ_PACKAGE")
    where = f" in '{package}'" if package else ""
    raise findings.RefusedError(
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
        ORG_FUZZ_CANDIDATES by its absolute path, made if absent; a new
        scratch directory when it is unset or empty.

    Raises:
        findings.RefusedError: the one named cannot be made.

    """
    named = os.environ.get("ORG_FUZZ_CANDIDATES")
    if not named:
        return Path(tempfile.mkdtemp())
    stage = Path(named).absolute()
    try:
        stage.mkdir(parents=True, exist_ok=True)
    except OSError as err:
        raise findings.RefusedError(
            f"could not make the stage {stage}: {err.strerror}"
        ) from err
    return stage


def staged_under(task: str, stage: Path) -> None:
    """Say where a local run staged, which a runner's stage names itself."""
    if not os.environ.get("ORG_FUZZ_CANDIDATES"):
        workflow_command.say(f"{task}: staged under {stage}")


def stage(file: Path, stage_root: Path, path: str) -> None:
    """Copy `file` under the stage at its repository path.

    Raises:
        findings.RefusedError: it cannot be copied.

    """
    to = stage_root / path
    try:
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file, to)
    except OSError as err:
        raise findings.RefusedError(f"could not stage {file} at {path}") from err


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
        log.open("w") as out,
        subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            errors="replace",
        ) as run,
    ):
        lines = run.stdout or ()
        for raw in lines:
            line = raw.removesuffix("\n")
            if stamped:
                line = f"{int(time.monotonic() - start)} {line}"
            workflow_command.say(line)
            out.write(f"{line}\n")
    return run.returncode


def last_new_rust(log: str) -> int | None:
    """Read the second of a stamped Rust run's last new coverage.

    Returns:
        The stamp of the last libFuzzer `NEW` line
        (`<secs> #<n> NEW cov: …`); None when it found none.

    """
    stamps = [str(m.group(1)) for m in map(RUST_NEW.match, decoded.lines(log)) if m]
    return int(stamps[-1]) if stamps else None


# A Go search's progress line, `fuzz: elapsed: <duration>, …, new
# interesting: <count> …`: its last such duration and count, which is as
# long at most as RUST_NEW's.
PROGRESS = re.compile(r".*fuzz: elapsed: ([^,]*),.*new interesting: ([0-9]{1,19})\b")

# A Go duration's parts, each a number and its unit.
PART = re.compile(r"([\d.]+)([hms])")
UNIT = {"h": 3600, "m": 60, "s": 1}


def seconds(duration: str) -> int:
    """Read a Go duration as it prints one (`9s`, `1m3s`, `1h0m0s`).

    Returns:
        The whole seconds.

    Raises:
        findings.RefusedError: a part's number is none (`1.2.3s`), or is
            past any a duration holds.

    """
    parts = PART.finditer(duration)
    try:
        return int(sum(float(str(part[1])) * UNIT[str(part[2])] for part in parts))
    except (ValueError, OverflowError) as err:
        raise findings.RefusedError(
            f"could not read the Go duration '{duration}'"
        ) from err


def last_new_go(log: str) -> int | None:
    """Read the second of a Go run's last new coverage.

    Returns:
        The `elapsed:` of the last progress line whose `new
        interesting:` count rose, in seconds; None when none did. A
        duration that is none is `seconds`'s refusal.

    """
    last = None
    seen = 0
    for progress in map(PROGRESS.match, decoded.lines(log)):
        if progress is None:
            continue
        found = int(str(progress.group(2)))
        if found <= seen:
            continue
        seen = found
        last = seconds(str(progress.group(1)))
    return last


def failure_lines_rust(log: str) -> list[str]:
    """Quote what a stamped Rust log says crashed, for a crash's finding.

    Returns:
        Unstamped, from the first line holding `panicked at` or
        `ERROR: ` to the line holding `SUMMARY: `, at most QUOTED lines;
        none when the log holds no such line.

    """
    quoted: list[str] = []
    for stamped in decoded.lines(log):
        line = re.sub(r"^[0-9]+ ", "", stamped)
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
    for line in decoded.lines(log):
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
    workflow_command.say(line)
    named = os.environ.get("ORG_FUZZ_SUMMARY")
    if not named:
        return
    try:
        Path(named).parent.mkdir(parents=True, exist_ok=True)
        with Path(named).open("a") as out:
            out.write(f"{line}\n")
    except OSError:
        findings.finding("", f"could not write the summary to {named}")


def proposed(directory: str, dest: Path) -> list[str]:
    """Copy what an unmerged proposal added under `directory` into `dest`.

    The files origin/fuzz-corpus holds directly under `directory` that
    its merge base with HEAD does not, as data, so the search builds on a
    first run nobody has merged yet. A file the tree has since removed is
    on the branch because the branch was cut from an older one, and is
    not the proposal's (#3257).

    Of those, only regular files named by one segment; never a name
    starting crash-, timeout- or oom-, which would stop the search on a
    crash already proposed; never over a file `dest` already holds. Run
    from the repository root. A git that cannot list the proposal, or
    read a file of it, is `tracked`'s refusal, which ends the run (#3063).

    Returns:
        Each name written, in git's order; none when there is no
        proposal.

    Raises:
        findings.RefusedError: a file of it cannot be written.

    """
    if not tracked.ref(PROPOSAL):
        return []
    listing = tracked.answer(
        f"list {directory}/ on origin/fuzz-corpus",
        [
            *("diff-tree", "-r", "-z", "--diff-filter=A"),
            *("--merge-base", "HEAD", PROPOSAL, "--", f"{directory}/"),
        ],
    )
    written: list[str] = []
    # Each added file is two fields: its modes, ids and status, then its path.
    for entry, path in itertools.batched(
        tracked.split(listing),
        2,
        strict=True,  # pragma: no mutate -- git writes both fields of every file it lists, so no listing is odd
    ):
        _, mode, _, oid, _ = entry.split()
        name = path.removeprefix(f"{directory}/")
        if mode not in {"100644", "100755"}:
            continue
        if not SEGMENT.fullmatch(name) or name in {".", ".."}:
            continue
        if name.startswith(CRASHES) or (dest / name).exists():
            continue
        blob = tracked.answer(
            f"read {path} from origin/fuzz-corpus", ["cat-file", "blob", oid]
        )
        try:
            dest.mkdir(parents=True, exist_ok=True)
            (dest / name).write_bytes(blob)
        except OSError as err:
            raise findings.RefusedError(
                f"could not write {path} from origin/fuzz-corpus"
            ) from err
        written.append(name)
    return written


def add(files: list[Path], corpus: Path) -> None:
    """Copy each of `files` into `corpus`, under its own name.

    Raises:
        findings.RefusedError: one cannot be copied.

    """
    for file in files:
        try:
            shutil.copyfile(file, corpus / file.name)
        except OSError as err:
            raise findings.RefusedError(f"could not add {file} to {corpus}") from err


def in_turn(old: list[Path], finds: list[Path], scratch: Path) -> list[Path]:
    """Lay a search's candidates out in the order `select` judges them (#3257).

    What an unmerged proposal held comes first, then the finds, each in
    name order: `select` goes by path, so each is copied into a directory
    of `scratch` numbered by its turn. A find named as an old input is that
    input, and is left out.

    Returns:
        The copies.

    """
    held = {file.name for file in old}
    new = [file for file in finds if file.name not in held]
    laid: list[Path] = []
    for turn, files in enumerate((old, new)):
        place = scratch / str(turn)
        place.mkdir(parents=True)
        add(files, place)
        laid += [place / file.name for file in files]
    return laid


def higher(figure: str, than: str) -> bool:
    """Say whether one percent is strictly above another.

    Returns:
        True when it is.

    """
    return float(figure) > float(than)


def select(
    leg: str,
    corpus: Path,
    measure: Callable[[], str],
    keep: Callable[[Path], None],
    candidates: list[Path],
) -> tuple[str, str, int]:
    """Keep the candidates that raise the figure (#1897 item 2).

    `corpus` is the caller's scratch, and `measure` takes its figure as
    it is. The candidates are judged in path order, which `in_turn`
    makes the old proposal's and then the finds; one whose name `corpus`
    already holds is the same input and is skipped.

    A candidate is kept when it raises the figure of the corpus with
    those kept before it. They are judged in groups (#3168): the next
    1, 2, 4, 8, … are added together and measured, over the kept ones.
    The covered lines are a union, so adding inputs never lowers the
    figure: a group that does not raise it holds no candidate that
    would, and is dropped whole. One that raises it is halved to the
    first candidate at which it rises, and those before it are dropped.

    That candidate raises an exact figure, as Rust's is, by itself. Go's
    is rounded to a tenth of a percent, and several candidates can move
    it together where none does alone. So one that was never measured by
    itself is measured alone, and kept only if the figure rises then
    too. Kept, it is handed to `keep` (which stages it) and stays in
    `corpus`. Either way the groups start again at the candidate after
    it.

    On stderr, each line as it happens: `<leg>: <n> candidate(s)`; the
    first figure, once per target, as `<leg>: corpus reaches <percent>%
    of the lines it links` (#2090), information only, which nothing
    holds; then a line per measurement, naming how many candidates it
    added and the figure.

    A candidate that cannot be added is `add`'s refusal, and what
    `measure` or `keep` raises passes through.

    Returns:
        The first figure, the last, and how many were kept.

    """

    def reached(group: list[Path]) -> str:
        """Measure `corpus` with `group` added, and take it out again.

        Returns:
            The figure.

        """
        add(group, corpus)
        figure = measure()
        workflow_command.say(
            f"{leg}: {len(group)} candidate(s) added: {figure}%", stream=sys.stderr
        )
        for file in group:
            (corpus / file.name).unlink()
        return figure

    def first(group: list[Path], figure: str, current: str) -> tuple[Path, str]:
        """Halve a group whose `figure` is above `current` to one candidate.

        Returns:
            The first candidate at which the figure rises, and the
            figure it reaches by itself.

        """
        alone: str | None = figure
        while len(group) > 1:
            half = group[: len(group) // 2]
            found = reached(half)
            if higher(found, current):
                group, alone = half, found
            else:
                group, alone = group[len(half) :], None
        return group[0], reached(group) if alone is None else alone

    corpus.mkdir(parents=True, exist_ok=True)
    left = sorted(f for f in candidates if not (corpus / f.name).exists())
    workflow_command.say(f"{leg}: {len(left)} candidate(s)", stream=sys.stderr)
    before = measure()
    workflow_command.say(
        f"{leg}: corpus reaches {before}% of the lines it links", stream=sys.stderr
    )
    current = before
    kept = 0
    size = 1
    while left:
        group = left[:size]
        figure = reached(group)
        if not higher(figure, current):
            left = left[size:]
            size *= 2
            continue
        file, figure = first(group, figure, current)
        left = left[left.index(file) + 1 :]
        size = 1
        if higher(figure, current):
            keep(file)
            add([file], corpus)
            current = figure
            kept += 1
    return before, current, kept
