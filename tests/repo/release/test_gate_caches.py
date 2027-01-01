"""Only the default branch writes a gate cache; every other ref falls back (#1406).

GitHub scopes a cache to the ref that saved it and lets every ref read
only the default branch's, so each pull request and queue entry that saved
its own copy wrote an entry nothing else could read — and those copies held
every repository at the 10 GB limit, evicting the one copy every ref could
use. These rows hold each cache step in ci.yml, and in repo-mutants.yml,
the weekly mutation run (#3158), to the shape that fixes it:

- every cache WRITE is an `actions/cache/save` step of ci.yml's,
  conditioned on its ORG_GATE_CACHE_SAVE, which is true on a push to the
  default branch alone; repo-mutants.yml writes none (#3370);
  an action that writes on its own (combined
  `actions/cache`, a mise-action or setup action left caching) writes
  from every ref and is red;
- every restore carries its prefix fallback, conditioned on
  ORG_GATE_CACHE_FALLBACK — off the default branch only, because a
  fallback restored and saved back on the default branch is the growth
  #1285 and #1330 measured;
- the caches of what a row builds fall back on the default branch to a
  part of their own key's build (#3421), and to nothing else but the last
  entry of the same inputs where the key names the sources (#3934): what a row
  that ended red or was cut off had built, saved as `partial-<key>` by a
  step of its own. An entry is written once for its key, so the save of
  the whole never runs in such a row, and a part never takes its key;
- every restore is paired with a save of the same paths under the
  restore's own primary key, in the gate's own jobs (CACHE_JOBS), but for
  three entries more jobs restore than save;
- a job installs its tools by running its task (#3460), so each job that
  does restores a tool cache before anything installs;
- no two rows of a run save a tool cache under one key (#3460): each job
  that saves one names it alone, and a job of several rows names it by the
  row. An entry a job restores and does not save, as the mutation jobs of
  both workflows and a packed task's shards do, is one a job of a push to
  the default branch saves;
- the test leg's Go caches are restored by Go's mutation jobs, which
  never save them (#3158);
- every restore of a Go entry follows the step that names it, `belt
  gate-cache-key go`, and ends its key in the `content` that step wrote; the
  `gate` job's falls back on the default branch as its cargo entry does
  (#3934);
- the build cargo-mutants starts from is saved by the job that makes it
  (BUILD_SAVER) alone, which takes no fallback, and restored by the Rust
  mutation jobs of both workflows (#3370);
- the mutants mutmut starts from are saved by the job that makes them
  (KEPT_SAVER) alone, under its push's commit, which restores none, and
  restored by the Python mutation jobs of both workflows, behind the
  fallback; no other job names the entry (#3310);
- in the gate's matrix (#1740), the lint and test legs each keep their
  own cargo and Go caches, keyed by leg, and every leg its tool cache;
- every cargo cache in every workflow names the compiler that fills it
  (#1864): its key and fallback prefix carry the `rustc -vV` digest,
  from a step after the job's install; and its key ends in the digest
  of every other input that decides its contents (#2045), which the
  fallback off the default branch never carries;
- a row that keeps the build of the repository's own crates (OWN_CRATES)
  ends its key in their code too, and falls back on the default branch, after
  a part, to the last entry of the same inputs (#3934);
- every restore of a cargo `target`, in every workflow, is followed at
  once by the step that makes the checkout newer than what it restored
  (#3389);
- the build the nightly fuzz searches start from is saved by one job of
  repo-deep-tests.yml, FUZZ_SAVER, on a missed key, and restored by every
  Rust target's row; each restore of it is followed by the step that makes
  the toolchain's library source older than it too (#3530).

The shard times (#2664) keep a standing of their own, the one named
exception to the fallback above (ruled 2026-12-08): one small entry per
push to the default branch, `shard-times-<sha>`. The plan job restores the
newest once and uploads it as the run's artifact, and every row downloads
that, so every shard deals by the same times. Each push saves under its
own commit, so the default branch never has an exact hit, and the fallback
must be unconditional: conditioned on ORG_GATE_CACHE_FALLBACK, false there,
the plan would deal by count and the merge would lose every skipped or
cached unit's stored time. They are held by their own rows below, not the
pairing above: the save is the `shard-times` job's, under its commit, and
that job runs on every push to the default branch, whether or not a leg is
split (#3466); the plan's restore and that job's fall back to the newest
entry on every ref.

Every shard of a run must deal by the same times, so the file they are in is
the run's own, and not an entry another run may delete (#3970).
`source_findings` holds it in every tracked workflow: those two jobs of ci.yml
alone cache the file, and every step that is given ORG_SHARD_TIMES follows a
download of the run's artifact to that path, under the name the plan's output
carries. `handed_findings` holds the plan to the upload under that name.

What the cached lints found (#3462) keeps the fallback's rule. Its entry is
written by the job that saves the shard times, which joins every lint row's
results, so no job both restores it and saves it, and one row of its own
holds the two steps instead of the pairing above.

Mise's copy of the canon (#3594) is an entry of its own too, in more workflows
than these: `.github/actions/mise-includes` names it, every job that starts
mise under the repository's config restores it first and exactly, and the
`gate` job saves it once its tasks have run. Its rows are the last below, and
hold that no other workflow has it, and that the pinned mise keeps what it
fetches in the directories the action names (#3820).

What a save replaced, the next step deletes (#3951). `delete_findings` holds it
in ci.yml and test-platform.yml: on the save's condition, with the save's key;
and that the jobs that save, and no others but the prune's, may write to the
caches' API, and give the token to those steps and the merge queue's check of
its head alone, no install among them. What no save of the
gate's replaced, one job deletes (#3908). `prune_findings` holds when it runs
and after which jobs, and that nothing of the caller's runs in it.

The planted rows each break one property on the real file and assert the
message that names it.
"""

import os
import re
import subprocess
from itertools import pairwise
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

import pytest

from belt import decoded, gate_shard, gate_table, identity, tracked, workflow_yaml
from tests.repo import support as repo_support
from tests.repo.release import test_job_installs as job_installs
from tests.repo.release.test_job_installs import (
    JOB_TOKENS,
    Job,
    Step,
    field,
    inputs,
    parsed,
    table,
)
from tests.support import shared as support
from tests.support.workflow_command import read_back

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from tests.support import standins

CANON = repo_support.CANON
WORKFLOWS = CANON / ".github" / "workflows"
CI = "ci.yml"
WEEKLY = "repo-mutants.yml"
# A platform's packed Rust test tasks, which ci.yml calls (#3384).
PLATFORM = "test-platform.yml"


# The jobs #1406 names, less the coverage upload, which installs and
# builds nothing since #1528. A cache of its own anywhere else is a new
# cache, and the design conditions say no release, publish or continuous
# job gains one. The shard times' steps are held by rows of their own.
# `build` is test-platform.yml's, a packed Rust task's (#3384), whose shards
# restore the tools it saves.
PACKED = "build"
CACHE_JOBS = {"gate", "pgrx", PACKED}
# What a tool cache holds, and what says there is something to save (#3460).
BUILT_PATHS = "${{ steps.tool-key.outputs.paths }}"
BUILT_ANY = "steps.built.outputs.built == 'true'"
# What names a job's tool cache, and the name it gives: the text of a run,
# and in it the variables of the step or the job.
TOOL_NAME = re.compile(r'gate-cache-key tool "?(?P<name>mise-[^"\s]+)')
VARIABLE = re.compile(r"\$\{(\w+)\}")
# The first test row, as the plan names it for the jobs that restore its
# entry: a row of the `gate` job's matrix, or a packed task's build.
TEST_ROW = re.compile(r"needs\.(?:plan|adoption)\.outputs\.test-slot")
# What installs a tool in a step: a task run, a tool run, or an install.
INSTALLS = re.compile(r"\bmise (?:run|x|install)\b")
AUTO_INSTALL = "MISE_TASK_RUN_AUTO_INSTALL"
# The one job that installs by running and keeps no cache: it triages a
# release commit as the release's own job does, cold (#2727).
UNCACHED = {"release-triage"}
# The test leg's Go entry, as Go's mutation jobs name it (#3158): the
# gate's own key, under the slot the plan names for them.
TEST_GO = re.compile(
    r"^gate-go-v2-(?P<slot>\$\{\{ needs\.(?:plan|adoption)\.outputs\.test-slot \}\})-"
)
# The slot a gate row's own Go caches take: a lint shard's, which names the
# lints it was dealt (#3465), else the plan's.
ROW_SLOT = "steps.building.outputs.go || matrix.slot"
# And its tool cache's: a lint shard's names every lint it was dealt that builds.
DEALT_TOOLS = "steps.building.outputs.tools || "
ROW_TOOLS = f"{DEALT_TOOLS}matrix.slot"
# The build cargo-mutants starts from, and the one job that saves it (#3370).
BUILD = "mutants-cargo-"
BUILD_SAVER = "rust-mutants-build"
# The mutants mutmut starts from (#3310): the one entry, and the jobs of each
# workflow that save or restore it.
KEPT = "mutants-python-"
KEPT_PATH = "mutants"
KEPT_KEY = (
    "mutants-python-${{ runner.os }}-${{ steps.mutmut.outputs.digest }}"
    "-${{ github.sha }}"
)
KEPT_FALLBACK = (
    "${{ env.ORG_GATE_CACHE_FALLBACK == 'true' && format('mutants-python-{0}-{1}-',"
    " runner.os, steps.mutmut.outputs.digest) || '' }}"
)
KEPT_SAVER = "python-mutants-build"
KEPT_JOBS = {
    CI: {(KEPT_SAVER, "save"), ("python-mutants", "restore")},
    WEEKLY: {("mutants-python", "restore")},
}
# A workflow with nothing to report.
NONE: list[str] = []

# The shard times' file (#2664), and the restore the plan and the job that saves
# them make: a key that never exists, and the fallback to the newest entry, on
# every ref.
TIMES_PATH = "/shard-times.json"
TIMES_NEWEST = "shard-times-none"
TIMES_FALLBACK = "shard-times-"
# The run's artifact of them (#3970): the plan's output that names it where the
# restore found an entry, and how a job reads that output, from the plan or as
# what ci.yml hands a workflow it calls.
TIMES_ARTIFACT = "shard-times"
TIMES_FOUND = "steps.shard-times.outputs.cache-matched-key != ''"
TIMES_OUTPUT = f"${{{{ {TIMES_FOUND} && '{TIMES_ARTIFACT}' || '' }}}}"
TIMES_NAMES = ("needs.plan.outputs.shard-times", "inputs.shard-times")
# The variable a step that deals reads their path from (belt/shard.py).
TIMES_READ = "ORG_SHARD_TIMES"
# The one job that saves them.
TIMES_SAVER = "shard-times"
# The jobs of ci.yml that cache them: no other job does, in any workflow.
TIMES_CACHED = ("plan", TIMES_SAVER)
# The rows it waits for: the gate's, and a packed task's shards where there
# are any (#3384).
TIMES_ROWS_ENDED = (
    "needs.gate.result == 'success' && (needs.test-platform.result == 'success'"
    " || needs.plan.outputs.packed == 'false')"
)

# Where mise keeps what the cached lints found (#3462), and its entry.
RESULTS_PATH = "~/.cache/mise/task-artifacts"
RESULTS_KEY = "lint-results-${{ runner.os }}-${{ runner.arch }}-${{ github.sha }}"

# Mise's copy of the canon (#3594): the action that names its entry, and the
# key and paths of every step that restores or saves it.
COPY_ACTION = "$/.github/actions/mise-includes"
COPY_PATH = "${{ steps.includes.outputs.path }}"
COPY_KEY = "${{ steps.includes.outputs.key }}"
COPY_SAVED_KEY = "${{ steps.includes-cache.outputs.cache-primary-key }}"
# The workflows whose jobs run a repository's tasks, and sign and publish
# nothing.
COPIED = (
    CI,
    PLATFORM,
    "repo-deep-tests.yml",
    WEEKLY,
    "repo-dependencies.yml",
    "repo-own-audits.yml",
    "repo-public-api.yml",
    "repo-records.yml",
)
# The jobs in them that restore none: each writes a lock another job commits,
# and what mise reads of the canon decides what it resolves into one.
CLONING = {
    ("repo-dependencies.yml", "lock-follow"),
    ("repo-dependencies.yml", "lock-idempotent"),
}
# What starts mise under the repository's own config: a step that runs mise,
# one that leaves the gate's config, and the belt commands that ask mise of
# the tree from the canon's.
OWN_MISE = re.compile(r"\bown-config\b|CANON_PATH:\?\}\" (?:pgrx-plan|lock-follow)\b")

DEFAULT_REF = "format('refs/heads/{0}', github.event.repository.default_branch)"
SAVE = f"${{{{ github.event_name == 'push' && github.ref == {DEFAULT_REF} }}}}"
FALLBACK = f"${{{{ github.ref != {DEFAULT_REF} }}}}"

SAVE_IF = re.compile(
    r"^\$\{\{ env\.ORG_GATE_CACHE_SAVE == 'true' && (?P<rest>.*) \}\}$"
)
# A restore's fallback: a prefix off the default branch, and on it nothing,
# or the part of its own key's build (#3421) and then, on a line of its own,
# the last entry of the same inputs (#3934).
FALLBACK_KEYS = re.compile(
    r"^\$\{\{ env\.ORG_GATE_CACHE_FALLBACK == 'true' && (?P<prefix>(?:(?! \}\}).)+?)"
    r" \|\| (?:''|(?P<part>format\('partial-(?:(?! \}\}).)+\))) \}\}"
    r"(?: \$\{\{ env\.ORG_GATE_CACHE_FALLBACK != 'true'"
    r" && (?P<last>format\((?:(?! \}\}).)+\)) \|\| '' \}\})?$"
)
# A save's key: its restore's own, or a part's, which stands before it.
PRIMARY = re.compile(
    r"^(?P<part>partial-)?"
    r"\$\{\{ steps\.(?P<id>[\w-]+)\.outputs\.cache-primary-key \}\}$"
)
# When a part is saved: the row did not end well, and neither the whole nor
# this part is there already.
PART_IF = (
    "always() && job.status != 'success'",
    ".outcome != 'skipped'",
    "steps.{0}.outputs.cache-hit != 'true'",
    (
        "steps.{0}.outputs.cache-matched-key"
        " != format('partial-{{0}}', steps.{0}.outputs.cache-primary-key)"
    ),
)
FORMAT = re.compile(r"^format\('(?P<text>[^']*)', (?P<values>.+)\)$")


def flat(value: str) -> str:
    """Collapse a value's whitespace, as a folded scalar does.

    Returns:
        The value on one line.

    """
    return " ".join(value.split())


def writes(step: Step) -> str | None:
    """Say how a step writes a cache, if it does.

    Returns:
        `save` for an explicit save step, a reason for a step that writes
        on its own, or None for a step that writes nothing.

    """
    uses = field(step, "uses")
    cache = inputs(step).get("cache")
    if "actions/cache/save@" in uses:
        return "save"
    if "actions/cache@" in uses:
        return "combined actions/cache saves from every ref"
    if "jdx/mise-action@" in uses and cache != "false":
        return "mise-action with its cache on saves from every ref"
    if "actions/setup-" in uses and cache not in {None, "false"}:
        return "a setup action's cache saves from every ref"
    return None


def env_findings(document: dict[str, object], workflow: str) -> list[str]:
    """Hold the workflow's predicates to their decided text.

    The gate's two workflows state both: the weekly run writes no cache, and
    has the fallback's.

    Returns:
        One message per predicate that is not the decided one.

    """
    env = {k: flat(v) for k, v in table(document, "env").items()}
    out = []
    if workflow != WEEKLY and env.get("ORG_GATE_CACHE_SAVE") != SAVE:
        out.append(f"ORG_GATE_CACHE_SAVE is not {SAVE}")
    if env.get("ORG_GATE_CACHE_FALLBACK") != FALLBACK:
        out.append(f"ORG_GATE_CACHE_FALLBACK is not {FALLBACK}")
    return out


def tool_name(job: Job, step: Step) -> str:
    """Read the name a step gives a tool cache.

    Returns:
        The name, each variable in it spelled as the workflow sets it; ""
        for a step that names none.

    """
    named = TOOL_NAME.search(field(step, "run"))
    if named is None:
        return ""
    env = table(job, "env") | table(step, "env")
    return VARIABLE.sub(lambda m: env.get(m[1], m[0]), named["name"])


def tool_restores(job: Job) -> dict[int, str]:
    """Find where a job restores a tool cache.

    Returns:
        The place among the job's steps of each restore keyed by an
        earlier step that names a tool cache, and the name.

    """
    out: dict[int, str] = {}
    names: dict[str, str] = {}
    for i, step in enumerate(workflow_yaml.steps(job)):
        if name := tool_name(job, step):
            names[f"${{{{ steps.{field(step, 'id')}.outputs.key }}}}"] = name
        key = inputs(step).get("key", "")
        if "actions/cache/restore@" in field(step, "uses") and key in names:
            out[i] = names[key]
    return out


def tool_saves(job: Job) -> dict[int, str]:
    """Find where a job saves a tool cache.

    Returns:
        The place among the job's steps of each save, and the name.

    """
    steps = workflow_yaml.steps(job)
    restored = {
        f"${{{{ steps.{field(steps[i], 'id')}.outputs.cache-primary-key }}}}": name
        for i, name in tool_restores(job).items()
    }
    keys = {
        i: inputs(s).get("key", "")
        for i, s in enumerate(steps)
        if "actions/cache/save@" in field(s, "uses")
    }
    return {i: restored[key] for i, key in keys.items() if key in restored}


def installs(job: Job, step: Step) -> bool:
    """Say whether a step installs what it runs (#3460).

    Returns:
        True where it runs mise and neither it nor its job turns a task's
        own install off.

    """
    env = table(job, "env") | table(step, "env")
    return (
        bool(INSTALLS.search(field(step, "run"))) and env.get(AUTO_INSTALL) != "false"
    )


def shared(job: Job) -> dict[int, str]:
    """Find the restores of an entry more jobs restore than save.

    Returns:
        Each one's place among the job's steps, and its entry: `tools`
        for a tool cache, `go` for the test leg's Go caches,
        `build` for the build cargo-mutants starts from.

    """
    out = dict.fromkeys(tool_restores(job), "tools")
    for i, step in enumerate(workflow_yaml.steps(job)):
        key = inputs(step).get("key", "")
        if "actions/cache/restore@" not in field(step, "uses"):
            continue
        if TEST_GO.match(key):
            out[i] = "go"
        elif key.startswith(BUILD):
            out[i] = "build"
    return out


def spelled(call: str) -> str:
    """Write a `format(...)` call as the text of a key that says the same.

    Returns:
        The text, each placeholder as the `${{ }}` of its value.

    """
    m = FORMAT.match(call)
    if m is None:
        return call
    values = re.split(r", (?![^(]*\))", m["values"])
    return re.sub(
        r"\{(\d+)\}", lambda at: f"${{{{ {values[int(at[1])]} }}}}", m["text"]
    )


def saved_from(step: Step) -> str:
    """Name the restore whose primary key a save step writes under.

    Returns:
        The restore's id, or "" for a step that saves under no such key.

    """
    if "actions/cache/save@" not in field(step, "uses"):
        return ""
    m = PRIMARY.match(flat(inputs(step).get("key", "")))
    return m["id"] if m else ""


def step_findings(job_id: str, step: Step, entry: str) -> list[str]:
    """Hold one step: where its cache is, how it writes, how it falls back.

    `entry` is the shared entry the step restores or saves, "" for a
    cache of the job's own.

    Returns:
        One message per breach in the step.

    """
    where = f"{job_id}: '{field(step, 'name') or '?'}'"
    kind = writes(step)
    restore = "actions/cache/restore@" in field(step, "uses")
    out = []
    if kind and kind != "save":
        out.append(f"{where} writes a cache from every ref: {kind}")
    if apart(step):
        # The named exception to the fallback's condition (#2664): the
        # shard times fall back on every ref. times_findings holds them,
        # and a row of its own what the lints found.
        return out
    if (kind or restore) and not entry and job_id not in CACHE_JOBS:
        out.append(f"{where} is a cache outside {sorted(CACHE_JOBS)}")
    if kind == "save" and not SAVE_IF.match(flat(field(step, "if"))):
        out.append(
            f"{where} saves a cache without the default-branch condition"
            " (env.ORG_GATE_CACHE_SAVE == 'true' && ...)"
        )
    keys = flat(inputs(step).get("restore-keys", ""))
    if entry == "build" and job_id == BUILD_SAVER:
        # What it restores it saves: no fallback at all, so no older build
        # rides along.
        if keys:
            out.append(f"{where} falls back, and saves what it restored")
    elif restore and not keys:
        out.append(f"{where} restores off the default branch with no fallback")
    elif restore and not FALLBACK_KEYS.match(keys):
        out.append(
            f"{where} carries a fallback on the default branch"
            " (restore-keys not conditioned on env.ORG_GATE_CACHE_FALLBACK)"
        )
    return out


def part_findings(where: str, save: Step, source: Step, *, part: bool) -> list[str]:
    """Hold a save to when it runs: the whole's green, a part's not (#3421).

    `source` is the restore whose key the step saves under.

    Returns:
        One message per breach: the whole saved from a row that did not end
        well, a part saved without one of its conditions, and a part no
        default-branch restore takes.

    """
    condition = flat(field(save, "if"))
    if not part:
        if re.search(r"\b(?:always|failure|cancelled)\(\)", condition):
            return [f"{where} writes the whole's key from a row that did not end well"]
        return []
    out = [
        f"{where} saves a part without {want}"
        for each in PART_IF
        if (want := each.format(field(source, "id"))) not in condition
    ]
    m = FALLBACK_KEYS.match(flat(inputs(source).get("restore-keys", "")))
    if m is None or spelled(m["part"] or "") != f"partial-{inputs(source)['key']}":
        out.append(f"{where} saves a part '{field(source, 'name')}' does not take")
    return out


def pair_findings(job_id: str, job: Job) -> list[str]:
    """Pair each save with the restore whose key it writes.

    A shared entry is restored in more jobs than save it: who saves the
    tool cache is `tool_cache_findings`', and the others `entry_findings`'.

    Returns:
        One message per save with no restore, per save of other paths, per
        save at the wrong time, per restore nothing saves, and per restore
        that takes a part nothing saves.

    """
    steps = workflow_yaml.steps(job)
    uses = [(s, field(s, "uses")) for s in steps if not apart(s)]
    restores = {field(s, "id"): s for s, u in uses if "actions/cache/restore@" in u}
    others = {field(steps[i], "id") for i in shared(job)}
    out = []
    paired: set[str] = set()
    parts: set[str] = set()
    for save in (s for s, u in uses if "actions/cache/save@" in u):
        where = f"{job_id}: '{field(save, 'name') or '?'}'"
        m = PRIMARY.match(flat(inputs(save).get("key", "")))
        src = restores.get(m.group("id")) if m else None
        if m is None or src is None:
            out.append(f"{where} saves under a key no restore in the job computed")
            continue
        (parts if m["part"] else paired).add(m["id"])
        out.extend(part_findings(where, save, src, part=bool(m["part"])))
        if flat(inputs(src).get("path", "")) != flat(inputs(save).get("path", "")):
            out.append(
                f"{where} saves other paths than '{field(src, 'name')}' restores"
            )
    out.extend(
        f"{job_id}: '{field(src, 'name') or '?'}' is restored and never saved,"
        " even on the default branch"
        for sid, src in restores.items()
        if sid not in paired | others
    )
    out.extend(
        f"{job_id}: '{field(src, 'name')}' takes a part nothing saves"
        for sid, src in restores.items()
        if sid not in parts and "'partial-" in inputs(src).get("restore-keys", "")
    )
    return out


def has_a_compiler(step: Step) -> bool:
    """Say whether a step can ask rustc its version (#3460).

    Returns:
        True where its own environment installs Rust as it starts.

    """
    return "rust" in table(step, "env").get("MISE_ENV", "").split(",")


def entry_findings(jobs: dict[str, Job]) -> list[str]:
    """Hold who saves the test leg's Go caches and the mutation build (#3158).

    Returns:
        One message per job that saves the Go caches it restores as the
        test leg's; and per job but BUILD_SAVER that saves the mutation
        build, or BUILD_SAVER where it does not.

    """
    out = []
    for job_id, job in jobs.items():
        steps = workflow_yaml.steps(job)
        saves = {saved_from(s) for s in steps}
        for i, entry in shared(job).items():
            sid = field(steps[i], "id")
            saved = bool(sid) and sid in saves
            if entry == "go" and saved:
                out.append(f"{job_id}: saves the test leg's Go caches")
            if entry == "build" and saved != (job_id == BUILD_SAVER):
                out.append(
                    f"{job_id}: saves the mutation build, or does not, unlike"
                    f" {BUILD_SAVER}"
                )
    return out


def of_the_row(job: Job, name: str) -> bool:
    """Say whether a name tells one row of its job's matrix from another.

    Returns:
        True where it reads the matrix, or an output of a step that does.

    """
    said = [name]
    said += [
        value
        for step in workflow_yaml.steps(job)
        if f"steps.{field(step, 'id')}.outputs." in name
        for value in table(step, "env").values()
    ]
    return any(re.search(r"\bmatrix[.\[]", text) for text in said)


def tool_save_findings(pushed: dict[str, Job]) -> list[str]:
    """Hold each save of a tool cache, by one workflow's jobs (#3460).

    Two workflows of one push may both name an entry by the row: the plan
    gives each row to one of them, and its own row below holds it to that.

    Returns:
        One message per save of more than what the job built, and per save
        by a job that may have built nothing; per job of several rows whose
        entry does not name the row; and per entry two jobs save.

    """
    out: list[str] = []
    savers: dict[str, list[str]] = {}
    for job_id, job in pushed.items():
        strategy = decoded.as_object(job.get("strategy") or {}, "strategy")
        for i, name in tool_saves(job).items():
            savers.setdefault(name, []).append(job_id)
            save = workflow_yaml.steps(job)[i]
            if flat(inputs(save).get("path", "")) != BUILT_PATHS:
                out.append(f"{job_id}: saves more than the tools it built")
            if BUILT_ANY not in field(save, "if"):
                out.append(f"{job_id}: saves its tool cache though it built nothing")
            if "matrix" in strategy and not of_the_row(job, name):
                out.append(f"{job_id}: every row saves its tool cache as {name}")
    out += [
        f"{' and '.join(ids)}: save one tool cache, {name}"
        for name, ids in savers.items()
        if len(ids) > 1
    ]
    return out


def tool_cache_findings(
    jobs: dict[str, Job], pushed: list[dict[str, Job]]
) -> list[str]:
    """Hold each job that installs to a tool cache of its own (#3115, #3460).

    `pushed` is each workflow's jobs whose push saves an entry.

    Returns:
        What `tool_save_findings` says; one message per job that installs
        and restores no tool cache; per restore of more than what a job
        built, or after something installed; and per entry restored that no
        job saves.

    """
    out = [line for each in pushed for line in tool_save_findings(each)]
    # Each name as a row that is dealt no lints gives it.
    savers = {
        name.replace(DEALT_TOOLS, "")
        for each in pushed
        for job in each.values()
        for name in tool_saves(job).values()
    }
    for job_id, job in jobs.items():
        steps = workflow_yaml.steps(job)
        at = tool_restores(job)
        installing = [i for i, step in enumerate(steps) if installs(job, step)]
        if installing and not at and job_id not in UNCACHED:
            out.append(f"{job_id}: installs its tools and restores no cache of them")
        for i, name in at.items():
            if flat(inputs(steps[i]).get("path", "")) != BUILT_PATHS:
                out.append(f"{job_id}: restores more than the tools it built")
            if any(place < i for place in installing):
                out.append(f"{job_id}: installs its tools before it restores them")
            named = TEST_ROW.sub("matrix.slot", name).replace(DEALT_TOOLS, "")
            if named not in savers:
                out.append(f"{job_id}: restores {name}, which no push saves")
    return out


def times(step: Step) -> bool:
    """Say whether a step is a shard-times cache step (#2664).

    Returns:
        True for a cache step with the shard times' file among its paths.

    """
    return "actions/cache" in field(step, "uses") and any(
        path.strip().endswith(TIMES_PATH)
        for path in inputs(step).get("path", "").splitlines()
    )


def apart(step: Step) -> bool:
    """Say whether a step's entry is held apart from the job's own caches.

    Returns:
        True for a cache step over the shard times (`times_findings` holds
        them), over what the cached lints found (a row of its own does),
        over mise's copy of the canon (`copy_findings` does) or over the
        mutants mutmut starts from (`kept_findings` does).

    """
    return (
        times(step)
        or kept(step)
        or flat(inputs(step).get("path", ""))
        in {
            RESULTS_PATH,
            COPY_PATH,
        }
    )


def kept(step: Step) -> bool:
    """Say whether a step is a cache step over what mutmut starts from (#3310).

    Returns:
        True for one that names its entry, or its directory.

    """
    given = inputs(step)
    return "actions/cache" in field(step, "uses") and (
        KEPT in given.get("key", "") or flat(given.get("path", "")) == KEPT_PATH
    )


def kept_findings(jobs: dict[str, Job], workflow: str) -> list[str]:
    """Hold who saves and who restores what mutmut starts from (#3310).

    Returns:
        One message per step that names another entry, saves off a push to
        the default branch or falls back on it; and per job that saves or
        restores the entry and should not, or should and does not.

    """
    out = []
    found = set()
    for job_id, job in jobs.items():
        for step in filter(kept, workflow_yaml.steps(job)):
            where = f"{job_id}: '{field(step, 'name') or '?'}'"
            given = {name: flat(value) for name, value in inputs(step).items()}
            kind = "restore" if "/restore@" in field(step, "uses") else "save"
            found.add((job_id, kind))
            if (given.get("path"), given.get("key")) != (KEPT_PATH, KEPT_KEY):
                out.append(f"{where} names another entry than {KEPT_KEY}")
            if kind == "restore" and given.get("restore-keys") != KEPT_FALLBACK:
                out.append(f"{where} has another fallback than {KEPT_FALLBACK}")
            if kind == "save" and field(step, "if") != (
                "${{ env.ORG_GATE_CACHE_SAVE == 'true' }}"
            ):
                out.append(
                    f"{where} saves a cache without the default-branch condition"
                )
    due = KEPT_JOBS.get(workflow, set())
    out += [f"{job}: {kind}s the kept mutants" for job, kind in sorted(found - due)]
    out += [
        f"{job}: does not {kind} the kept mutants" for job, kind in sorted(due - found)
    ]
    return out


def findings(text: str, workflow: str = CI) -> list[str]:
    """Hold every cache step in a workflow to #1406's shape.

    The shard times' steps are held here only to save explicitly; the
    rest of their standing is `times_findings`'.

    Returns:
        One message per breach; empty when the workflow conforms.

    """
    document = parsed(text)
    out = env_findings(document, workflow)
    for job_id, job in workflow_yaml.jobs(document).items():
        entries = shared(job)
        steps = workflow_yaml.steps(job)
        by_id = {
            sid: entry for i, entry in entries.items() if (sid := field(steps[i], "id"))
        }
        for i, step in enumerate(steps):
            entry = entries.get(i) or by_id.get(saved_from(step), "")
            out.extend(step_findings(job_id, step, entry))
            if workflow == WEEKLY and writes(step) == "save":
                out.append(
                    f"{job_id}: '{field(step, 'name') or '?'}' saves a cache, which"
                    " ci.yml's push alone does"
                )
        out.extend(pair_findings(job_id, job))
    pushed = [
        workflow_yaml.jobs(document if workflow == each else parsed(real(each)))
        for each in (CI, PLATFORM)
    ]
    out.extend(tool_cache_findings(workflow_yaml.jobs(document), pushed))
    out.extend(entry_findings(workflow_yaml.jobs(document)))
    out.extend(kept_findings(workflow_yaml.jobs(document), workflow))
    return out


def real(workflow: str = CI) -> str:
    """Read a workflow.

    Returns:
        It as the tree holds it.

    """
    return (WORKFLOWS / workflow).read_text()


def plant(old: str, new: str, workflow: str = CI) -> str:
    """Replace, in the real workflow, text that must be there.

    Returns:
        The file with the first `old` replaced.

    Raises:
        AssertionError: `old` is not in the file — a plant that missed
            would prove nothing.

    """
    text = real(workflow)
    if old not in text:
        raise AssertionError(old)
    return text.replace(old, new, 1)


def job_text(text: str, job_id: str) -> str:
    """Cut one job out of a workflow's text.

    Returns:
        The job, from its id's line to the last line under it.

    Raises:
        AssertionError: the workflow has no such job.

    """
    job = re.search(
        rf"^  {re.escape(job_id)}:\n(?:(?: {{4}}.*)?\n)+", text, re.MULTILINE
    )
    if job is None:
        raise AssertionError(job_id)
    return job[0]


def blocks(text: str) -> list[str]:
    """Cut `text` into its runs of lines between blank lines.

    Returns:
        Each run, with the blank line that ends it.

    """
    return re.findall(r"(?:.+\n)+\n?", text)


def block(text: str, marker: str) -> str:
    """Cut the one block of `text` that holds `marker`.

    Returns:
        The block, whole.

    Raises:
        AssertionError: no block holds `marker`, or more than one does.

    """
    held = [run for run in blocks(text) if marker in run]
    if len(held) != 1:
        raise AssertionError(marker)
    return held[0]


def test_a_block_is_cut_whatever_its_pins() -> None:
    """A bot moves a step's commit and version, never what cuts it."""
    commit = "0" * 40
    restore = (
        "      # The `gate` job alone saves it (#3115).\n"
        "      - name: Restore the tool cache (unsigned gate only)\n"
        f"        uses: actions/cache/restore@{commit} # v9.8.7\n\n"
    )
    install = (
        "      - name: Install mise and the pinned toolchain\n"
        f"        uses: jdx/mise-action@{commit} # v9.8.7\n"
        "        with:\n"
        "          version: 9.8.7\n\n"
    )
    coverage = f"  coverage:\n    steps:\n\n{restore}{install}"
    mutants = f"  rust-mutants:\n    steps:\n\n{restore}{install}"
    text = f"jobs:\n{coverage}  # What a change touches.\n{mutants}"
    job = job_text(text, "coverage")
    assert job == coverage
    assert block(job, "- name: Restore the tool cache") == restore
    assert block(job, "- name: Install mise") == install
    with pytest.raises(AssertionError, match=r"^- name: Install mise$"):
        block(text, "- name: Install mise")
    with pytest.raises(AssertionError, match=r"^- name: Save$"):
        block(text, "- name: Save")


def test_a_job_that_is_not_there_is_named() -> None:
    """Another job's text is never cut in its place."""
    with pytest.raises(AssertionError, match=r"^coverage$"):
        job_text("jobs:\n  coverage-upload:\n    steps:\n", "coverage")


TOOL_SAVE_IF = (
    f"        if: ${{{{ env.ORG_GATE_CACHE_SAVE == 'true' && {BUILT_ANY} }}}}\n"
)
GO_KEYS = (
    "restore-keys: |\n"
    "            ${{ env.ORG_GATE_CACHE_FALLBACK == 'true'\n"
    "            && format('gate-go-v2-{0}-{1}-',"
    " steps.building.outputs.go || matrix.slot, runner.os)\n"
    "            || format('partial-gate-go-v2-{0}-{1}-{2}',"
    " steps.building.outputs.go || matrix.slot,\n"
    "            runner.os, steps.go-key.outputs.content) }}\n"
)
TOOL_KEYS = (
    "          restore-keys: ${{ env.ORG_GATE_CACHE_FALLBACK == 'true'"
    " && steps.tool-key.outputs.prefix || '' }}\n"
)
GO_SAVE_KEY = "          key: ${{ steps.go-cache.outputs.cache-primary-key }}\n"
TOOL_SAVE = "'Save the tool cache (default branch only)'"
TOOL_RESTORE = "'Restore the tool cache (unsigned gate only)'"
GO_SAVE = "'Save the Go caches (default branch only)'"
GO_DELETE = "'Delete the entry the Go caches replaced (default branch only)'"
GO_RESTORE = "'Restore the Go caches (unsigned gate only)'"
EVERY_REF = "writes a cache from every ref"


# The tree's workflows conform, and their caches are where #1406 says.
@pytest.mark.parametrize("workflow", [CI, PLATFORM, WEEKLY])
def test_the_real_workflow_conforms(workflow: str) -> None:
    """No breach in the gate, nor in the weekly mutation run (#3158)."""
    assert findings(real(workflow), workflow) == NONE


@pytest.mark.parametrize(
    ("workflow", "job_id"), [(CI, "gate"), (CI, "pgrx"), (PLATFORM, PACKED)]
)
def test_every_job_has_its_caches(workflow: str, job_id: str) -> None:
    """Each job of CACHE_JOBS restores its tool cache, and saves its own."""
    names = job_installs.names(workflow_yaml.jobs(parsed(real(workflow)))[job_id])
    assert TOOL_RESTORE.strip("'") in names
    assert TOOL_SAVE.strip("'") in names


def test_no_two_rows_of_a_run_save_a_tool_cache_under_one_key(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each saver's name is its own, and each row of the gate has its slot.

    The key carries the platform beside the name (belt/gate_cache_key.py),
    so two rows are apart where either is. A packed task's shards save
    none, and each names the entry of the row that built for it (#3384).
    """
    for workflow, own in ((CI, ROW_TOOLS), (PLATFORM, "matrix.slot")):
        jobs = workflow_yaml.jobs(parsed(real(workflow)))
        saved = [name for job in jobs.values() for name in tool_saves(job).values()]
        assert len(saved) == len(set(saved))
        assert f"mise-v4-${{{{ {own} }}}}" in saved
    for name, text in {
        "Cargo.toml": '[package]\nname = "x"\n',
        "mise.toml": "".join(
            f'[tasks."{t}"]\nrun = "x"\n' for t in ("test:a", "test:b")
        )
        + '[tasks.test]\ndepends = ["test:a", "test:b"]\nrun = "x"\n',
        "mise.lock": "",
        gate_table.FILE: 'platforms = ["linux-x64", "linux-arm64"]\n',
    }.items():
        (tmp_path / name).write_text(text)
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    rows = gate_shard.plan(
        gate_shard.load(),
        'lint = 3\n[test]\n"test:a" = 2\n',
        tracked.tracked(root=tmp_path),
        tmp_path,
    )
    by_job = {
        job: [(row["slot"], row["platform"]) for row in rows if row["job"] == job]
        for job in ("legs", *gate_shard.JOBS)
    }
    keys = by_job["legs"] + by_job["builds"]
    assert len(keys) == len(set(keys))
    assert len(keys) > len({slot for slot, _ in keys})
    assert set(by_job["shards"]) == set(by_job["builds"]) != set()


NAMES_TOOLS = (
    "      # This job's own entry, as each row of the `gate` job has (#3460).\n"
    "      - name: Name the tool cache\n"
    "        id: tool-key\n"
    "        env:\n"
    "          # Before the cache is restored: this step installs nothing.\n"
    '          MISE_TASK_RUN_AUTO_INSTALL: "false"\n'
    "        run: mise run belt -- gate-cache-key tool mise-v4-coverage\n\n"
)
NO_CACHE = "coverage: installs its tools and restores no cache of them"


def coverage_step(name: str) -> str:
    """Cut one step of the coverage job from ci.yml.

    Returns:
        The step and its comment, at whatever commit the file pins.

    """
    return block(job_text(real(), "coverage"), f"- name: {name}")


def restores_tools() -> str:
    """Cut the coverage job's restore of its tool cache.

    Returns:
        The step.

    """
    return coverage_step("Restore the tool cache")


def test_a_job_that_drops_the_tool_cache_is_named() -> None:
    """Planted: the first job after the gate to restore one does not."""
    assert_named(plant(restores_tools(), ""), NO_CACHE)


def test_a_tool_cache_restored_before_it_is_named_is_no_restore_of_it() -> None:
    """Planted: the restore's key is a step's that has not run."""
    assert_named(
        plant(
            NAMES_TOOLS + restores_tools(),
            restores_tools() + NAMES_TOOLS,
        ),
        NO_CACHE,
    )


def test_a_tool_cache_restored_after_an_install_is_named() -> None:
    """Planted: the step that names the cache installs every base tool."""
    installs_first = NAMES_TOOLS.replace('"false"', '"true"')
    assert_named(
        plant(NAMES_TOOLS, installs_first),
        "coverage: installs its tools before it restores them",
    )


WHOLE = "/home/runner/.local/share/mise"


def test_a_tool_cache_that_restores_a_download_is_named() -> None:
    """Planted: the whole of mise's directory, toolchains and all (#3460)."""
    step = restores_tools()
    assert_named(
        plant(step, step.replace(BUILT_PATHS, WHOLE)),
        "coverage: restores more than the tools it built",
    )


def test_a_tool_cache_that_saves_a_download_is_named() -> None:
    """Planted: the same in the step that saves (#3460)."""
    step = coverage_step("Save the tool cache")
    assert_named(
        plant(step, step.replace(BUILT_PATHS, WHOLE)),
        "coverage: saves more than the tools it built",
    )


def test_a_job_that_would_save_an_empty_entry_is_named() -> None:
    """Planted: the save asks only whether the restore missed (#3460)."""
    step = coverage_step("Save the tool cache")
    missed = "steps.tool-cache.outputs.cache-hit != 'true'"
    assert_named(
        plant(step, step.replace(BUILT_ANY, missed)),
        "coverage: saves its tool cache though it built nothing",
    )


def test_two_jobs_that_save_one_tool_cache_are_named() -> None:
    """Planted: the race of #3460, whose loser could not reserve the key."""
    build = "mise-v4-rust-mutants"
    text = plant("tool mise-v4-coverage\n", f"tool {build}\n")
    assert_named(text, f"coverage and rust-mutants-build: save one tool cache, {build}")


def test_a_lint_shards_tool_cache_names_its_building_lints() -> None:
    """Every lint row is dealt its slot before its tool cache is named (#3465).

    A step that ran later, or on fewer rows, would leave the cache the
    shard's number alone.
    """
    steps = workflow_yaml.steps(workflow_yaml.jobs(parsed(real()))["gate"])
    ids = [field(s, "id") for s in steps]
    dealt, named = ids.index("building"), ids.index("tool-key")
    assert dealt < named
    assert field(steps[dealt], "if") == "${{ matrix.task == 'ci:lint' }}"
    assert table(steps[named], "env")["SLOT"] == f"${{{{ {ROW_TOOLS} }}}}"


def test_rows_that_save_one_tool_cache_are_named() -> None:
    """Planted: the gate's name without its row."""
    text = plant('gate-cache-key tool "mise-v4-${SLOT}"', "gate-cache-key tool mise-v4")
    assert_named(text, "gate: every row saves its tool cache as mise-v4")


def test_a_major_that_is_not_the_rows_names_no_row() -> None:
    """Planted: the pgrx job's major, read from no matrix (#3463)."""
    version = "VERSION: ${{ matrix['aqua:theseus-rs/postgresql-binaries'] }}"
    assert_named(
        plant(version, "VERSION: 18.7.0"),
        "pgrx: every row saves its tool cache as"
        " mise-pgrx-v2-pg${{ steps.cell.outputs.major }}",
    )


@pytest.mark.parametrize(
    ("workflow", "job_id"), [(CI, "go-mutants"), (WEEKLY, "mutants-go")]
)
def test_an_entry_no_push_saves_is_named(workflow: str, job_id: str) -> None:
    """Planted: a mutation job restores an entry nothing ever fills."""
    job = job_text(real(workflow), job_id)
    lone = job.replace("tool mise-v4-go-mutants\n", "tool mise-v4-lone\n")
    assert lone != job
    assert_named(
        plant(job, lone, workflow),
        f"{job_id}: restores mise-v4-lone, which no push saves",
        workflow,
    )


# The entries more jobs restore than save (#3158).
GO_JOBS = [
    (CI, "go-mutants"),
    (CI, "go-mutants-listing"),
    (CI, "go-mutants-verdict"),
    (WEEKLY, "mutants-go"),
    (WEEKLY, "mutants-go-totals"),
]


@pytest.mark.parametrize(("workflow", "job_id"), GO_JOBS)
def test_gos_mutation_restores_the_entry_the_test_leg_saves(
    workflow: str, job_id: str
) -> None:
    """The gate's own Go restore, under the slot the plan names.

    The gate's alone takes a part on the default branch (#3421), or the last
    of the same inputs (#3934): these restore the whole or build clean there.
    """
    gate = workflow_yaml.steps(workflow_yaml.jobs(parsed(real()))["gate"])
    (own,) = [s for s in gate if field(s, "id") == "go-cache"]
    job = workflow_yaml.jobs(parsed(real(workflow)))[job_id]
    ((at, _),) = [e for e in shared(job).items() if e[1] == "go"]
    step = workflow_yaml.steps(job)[at]
    slot = TEST_GO.match(inputs(step)["key"])
    assert slot is not None
    named = slot["slot"].removeprefix("${{ ").removesuffix(" }}")
    whole = re.compile(r"\|\| format\('partial-.+$")
    assert {k: flat(v) for k, v in inputs(step).items()} == {
        k: whole.sub("|| '' }}", flat(v)).replace(ROW_SLOT, named)
        for k, v in inputs(own).items()
    }


# THE GO ENTRY NAMES THE CODE IT IS A BUILD OF (#3934), in every job that
# restores one: by a step of the job's own, under the restore's condition.
GO_ENTRY = "gate-go-"
GO_NAMED = "steps.go-key.outputs"
GO_CONTENT = f"${{{{ {GO_NAMED}.content }}}}"


def go_findings(text: str, where: str = CI) -> list[str]:
    """Hold each restore of a Go entry to the step that names its code.

    Returns:
        One line per restore whose key does not end in the content, that no
        such step comes before or one under another condition does, and per
        restore of the `gate` job's that falls back on the default branch to
        another entry than the last of the same inputs.

    """
    out = []
    for job_id, job in workflow_yaml.jobs(parsed(text)).items():
        named: list[str] = []
        for step in workflow_yaml.steps(job):
            asked = job_installs.started(field(step, "run"), "gate-cache-key")
            if field(step, "id") == "go-key" and [a.split() for a in asked] == [["go"]]:
                named = [
                    flat(field(step, "if")),
                    table(step, "env").get("MISE_ENV", ""),
                ]
            key = flat(inputs(step).get("key", ""))
            if "/restore@" not in field(step, "uses") or GO_ENTRY not in key:
                continue
            label = f"{where}: {job_id}: '{field(step, 'name')}'"
            if not key.endswith(f"-{GO_CONTENT}") or "hashFiles" in key:
                out.append(f"{label} key does not end {GO_CONTENT}")
            if named != [flat(field(step, "if")), "go"]:
                out.append(f"{label} follows no step that names its code")
            m = FALLBACK_KEYS.match(flat(inputs(step).get("restore-keys", "")))
            last = spelled(m["last"] or "") if m else ""
            own = f"{key.replace('.content', '.inputs')}_" if job_id == "gate" else ""
            if key.endswith(GO_CONTENT) and last != own:
                out.append(
                    f"{label} falls back on the default branch to '{last}', not '{own}'"
                )
    return out


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")))
def test_every_go_entry_names_its_code(path: Path) -> None:
    """No workflow keys one on go.sum alone."""
    assert go_findings(path.read_text(), path.name) == NONE


def test_the_go_entry_is_restored_by_these_jobs() -> None:
    """The gate's rows, and Go's mutation in both workflows."""
    found = {
        (path.name, job_id)
        for path in WORKFLOWS.glob("*.yml")
        for job_id, job in workflow_yaml.jobs(parsed(path.read_text())).items()
        for step in workflow_yaml.steps(job)
        if "/restore@" in field(step, "uses")
        and inputs(step).get("key", "").startswith(GO_ENTRY)
    }
    assert found == {(CI, "gate"), *GO_JOBS}


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (
            f"-{GO_CONTENT}\n",
            "-${{ hashFiles('go.sum') }}\n",
            f"key does not end {GO_CONTENT}",
        ),
        (
            "-- gate-cache-key go\n",
            "-- gate-cache-key built\n",
            "follows no step that names its code",
        ),
        (
            "          MISE_ENV: go\n        run: mise run belt -- own-config",
            "        run: mise run belt -- own-config",
            "follows no step that names its code",
        ),
        (
            (
                "format('gate-go-v2-{0}-{1}-{2}_', steps.building.outputs.go"
                " || matrix.slot,\n            runner.os, steps.go-key.outputs.inputs)"
            ),
            (
                "format('gate-go-v2-{0}-{1}-', steps.building.outputs.go"
                " || matrix.slot,\n            runner.os)"
            ),
            (
                "falls back on the default branch to"
                " 'gate-go-v2-${{ steps.building.outputs.go || matrix.slot }}-"
                "${{ runner.os }}-', not"
                " 'gate-go-v2-${{ steps.building.outputs.go || matrix.slot }}-"
                "${{ runner.os }}-${{ steps.go-key.outputs.inputs }}_'"
            ),
        ),
    ],
    ids=["go.sum alone", "no step", "no Go", "a fallback before the inputs"],
)
def test_a_go_entry_named_otherwise_is_named(old: str, new: str, message: str) -> None:
    """Planted in the `gate` job, each property broken once."""
    assert go_findings(plant(old, new)) == [f"ci.yml: gate: {GO_RESTORE} {message}"]


@pytest.mark.parametrize(("workflow", "job_id"), GO_JOBS)
def test_a_save_of_the_test_legs_go_caches_is_named(workflow: str, job_id: str) -> None:
    """Planted: a mutation job writes back what it restored."""
    job = job_text(real(workflow), job_id)
    restore = block(job, "- name: Restore the test leg's Go caches")
    with_id = restore.replace("        if:", "        id: go-cache\n        if:")
    save = (
        "      - name: Save the Go caches\n"
        "        if: ${{ env.ORG_GATE_CACHE_SAVE == 'true' && always() }}\n"
        "        uses: actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9\n"
        "        with:\n"
        "          path: |\n"
        "            ~/go/pkg/mod\n"
        "            ~/.cache/go-build\n"
        "          key: ${{ steps.go-cache.outputs.cache-primary-key }}\n\n"
    )
    assert_named(
        plant(job, job.replace(restore, with_id + save), workflow),
        f"{job_id}: saves the test leg's Go caches",
        workflow,
    )


BUILD_RESTORE = "- name: Restore the mutation build"
BUILD_SAVE = "- name: Save the mutation build"


def build_step(workflow: str, job_id: str) -> Step:
    """Find where a job restores the mutation build.

    Returns:
        The step.

    """
    job = workflow_yaml.jobs(parsed(real(workflow)))[job_id]
    ((at, _),) = [e for e in shared(job).items() if e[1] == "build"]
    return workflow_yaml.steps(job)[at]


def test_the_mutation_build_is_saved_whole_and_on_a_miss() -> None:
    """Restored, made and then saved, the last two only on a miss (#3370)."""
    job = workflow_yaml.jobs(parsed(real()))[BUILD_SAVER]
    restore, _fresh, make, save, _delete = workflow_yaml.steps(job)[-5:]
    assert restore == build_step(CI, BUILD_SAVER)
    missed = f"steps.{field(restore, 'id')}.outputs.cache-hit != 'true'"
    assert field(make, "if") == f"${{{{ {missed} }}}}"
    assert field(make, "run") == ("mise run belt -- mutants-rust build")
    assert field(save, "if") == (
        f"${{{{ env.ORG_GATE_CACHE_SAVE == 'true' && {missed} }}}}"
    )
    assert saved_from(save) == field(restore, "id")


@pytest.mark.parametrize(
    ("workflow", "job_id"), [(CI, "rust-mutants"), (WEEKLY, "mutants-rust")]
)
def test_rusts_mutation_restores_the_build_the_push_saves(
    workflow: str, job_id: str
) -> None:
    """One key and one list of paths, which GitHub finds an entry by."""
    saver, runner = inputs(build_step(CI, BUILD_SAVER)), build_step(workflow, job_id)
    assert {name: inputs(runner)[name] for name in ("path", "key")} == saver


def test_the_build_job_that_drops_its_save_is_named() -> None:
    """Planted: no run would ever fill the mutation build."""
    job = job_text(real(), BUILD_SAVER)
    assert_named(
        plant(block(job, BUILD_SAVE), ""),
        f"{BUILD_SAVER}: saves the mutation build, or does not, unlike {BUILD_SAVER}",
    )


@pytest.mark.parametrize(
    ("workflow", "job_id"), [(CI, "rust-mutants"), (WEEKLY, "mutants-rust")]
)
def test_a_mutation_job_that_saves_the_build_is_named(
    workflow: str, job_id: str
) -> None:
    """Planted: a job that judges mutants writes back what it restored."""
    job = job_text(real(workflow), job_id)
    restore = block(job, BUILD_RESTORE)
    with_id = restore.replace("        uses:", "        id: cargo-cache\n        uses:")
    save = block(job_text(real(), BUILD_SAVER), BUILD_SAVE)
    assert_named(
        plant(job, job.replace(restore, with_id + save), workflow),
        f"{job_id}: saves the mutation build, or does not, unlike {BUILD_SAVER}",
        workflow,
    )


def test_a_cache_the_weekly_run_saves_is_named() -> None:
    """Planted: the push is the one writer of every entry (#3370)."""
    save = block(job_text(real(), BUILD_SAVER), BUILD_SAVE)
    job = job_text(real(WEEKLY), "mutants-rust")
    restore = block(job, BUILD_RESTORE)
    assert_named(
        plant(job, job.replace(restore, restore + save), WEEKLY),
        "mutants-rust: 'Save the mutation build (default branch only)' saves a"
        " cache, which ci.yml's push alone does",
        WEEKLY,
    )


def test_a_saver_of_the_mutation_build_that_falls_back_is_named() -> None:
    """Planted: an older build restored would be saved beside the new one."""
    job = job_text(real(), BUILD_SAVER)
    restore = block(job, BUILD_RESTORE)
    falling = restore.replace(
        "inputs }}\n",
        "inputs }}\n          restore-keys: mutants-cargo-\n",
    )
    assert_named(
        plant(job, job.replace(restore, falling)),
        f"{BUILD_SAVER}: 'Restore the mutation build (unsigned gate only)' falls"
        " back, and saves what it restored",
    )


# The mutants mutmut starts from (#3310).
KEPT_RESTORE = "- name: Restore the kept mutants"
KEPT_SAVE = "- name: Save the kept mutants"
RESTORERS = [(CI, "python-mutants"), (WEEKLY, "mutants-python")]


@pytest.mark.parametrize(("workflow", "job_id"), RESTORERS)
def test_a_python_mutation_job_that_saves_what_it_ran_is_named(
    workflow: str, job_id: str
) -> None:
    """Planted: a job that judges mutants keeps its own results for the next."""
    job = job_text(real(workflow), job_id)
    restore = block(job, KEPT_RESTORE)
    save = block(job_text(real(), KEPT_SAVER), KEPT_SAVE)
    assert_named(
        plant(job, job.replace(restore, restore + save), workflow),
        f"{job_id}: saves the kept mutants",
        workflow,
    )


@pytest.mark.parametrize(("workflow", "job_id"), RESTORERS)
@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("env.ORG_GATE_CACHE_FALLBACK == 'true'", "github.ref != ''"),
        ("&& format('mutants-python-{0}-{1}-'", "&& format('mutants-python-{0}-'"),
    ],
    ids=["on the default branch", "to another mutmut's"],
)
def test_a_kept_directory_taken_by_another_fallback_is_named(
    workflow: str, job_id: str, old: str, new: str
) -> None:
    """Planted: the weekly run would start from another commit's or lock's."""
    job = job_text(real(workflow), job_id)
    restore = block(job, KEPT_RESTORE)
    assert old in restore
    assert_named(
        plant(job, job.replace(restore, restore.replace(old, new)), workflow),
        f"{job_id}: 'Restore the kept mutants (unsigned"
        f" {'gate' if workflow == CI else 'run'} only)' has another fallback than",
        workflow,
    )


@pytest.mark.parametrize(
    ("workflow", "job_id", "marker", "kind"),
    [
        (CI, KEPT_SAVER, KEPT_SAVE, "save"),
        *((*each, KEPT_RESTORE, "restore") for each in RESTORERS),
    ],
)
def test_a_job_that_drops_its_half_of_the_kept_mutants_is_named(
    workflow: str, job_id: str, marker: str, kind: str
) -> None:
    """Planted: nothing fills the entry, or a runner measures the whole suite."""
    job = job_text(real(workflow), job_id)
    assert_named(
        plant(job, job.replace(block(job, marker), ""), workflow),
        f"{job_id}: does not {kind} the kept mutants",
        workflow,
    )


def test_a_build_of_the_mutants_that_starts_from_an_older_one_is_named() -> None:
    """Planted: each entry would rest on every one before it."""
    job = job_text(real(), KEPT_SAVER)
    restore = block(job_text(real(), "python-mutants"), KEPT_RESTORE)
    make = block(job, "- name: Make the mutants")
    assert_named(
        plant(job, job.replace(make, restore + make)),
        f"{KEPT_SAVER}: restores the kept mutants",
    )


def test_kept_mutants_that_name_no_lock_are_named() -> None:
    """Planted: two commits of mutmut would share an entry."""
    job = job_text(real(), KEPT_SAVER)
    save = block(job, KEPT_SAVE)
    lone = save.replace("${{ steps.mutmut.outputs.digest }}-", "")
    assert lone != save
    assert_named(
        plant(job, job.replace(save, lone)),
        f"{KEPT_SAVER}: 'Save the kept mutants (default branch only)' names"
        " another entry than",
    )


def test_a_save_of_the_mutants_from_any_ref_is_named() -> None:
    """Planted: the condition of the step gone."""
    job = job_text(real(), KEPT_SAVER)
    save = block(job, KEPT_SAVE)
    condition = "        if: ${{ env.ORG_GATE_CACHE_SAVE == 'true' }}\n"
    assert condition in save
    assert_named(
        plant(job, job.replace(save, save.replace(condition, ""))),
        f"{KEPT_SAVER}: 'Save the kept mutants (default branch only)' saves a"
        " cache without the default-branch condition",
    )


def test_the_weekly_run_names_the_mutmut_the_gate_does() -> None:
    """One step gives both their digest, and the leg runs right after the restore."""
    named = []
    for workflow, job_id in RESTORERS:
        steps = workflow_yaml.steps(workflow_yaml.jobs(parsed(real(workflow)))[job_id])
        (at,) = [i for i, step in enumerate(steps) if kept(step)]
        assert field(steps[at + 1], "run").startswith("mise run ")
        named.append(steps[at - 1])
    assert named[0] == named[1]
    assert field(named[0], "id") == "mutmut"
    assert field(named[0], "run") == "mise run belt -- gate-cache-key mutmut"


def test_a_mutation_build_without_its_compiler_is_named() -> None:
    """Planted: a key that omits the compiler's digest, in either workflow."""
    for workflow, job_id in ((CI, "rust-mutants"), (WEEKLY, "mutants-rust")):
        key = "mutants-cargo-${{ runner.os }}-"
        text = plant(f"{key}${{{{ steps.rustc.outputs.digest }}}}-", key, workflow)
        (got,) = compiler_findings(text, workflow)
        assert got.startswith(f"{workflow}: {job_id}: 'Restore the mutation build")
        assert got.endswith(f"key does not end {COMPILER_KEY}")


# Each property, broken once on the real file, is named.
def assert_named(text: str, message: str, workflow: str = CI) -> None:
    """Assert the breach is reported with its message."""
    got = findings(text, workflow)
    assert any(message in g for g in got), f"{message!r} not in {got}"


def test_an_unconditioned_save() -> None:
    """A save with its condition dropped writes from every ref."""
    assert_named(
        plant(TOOL_SAVE_IF, ""),
        f"gate: {TOOL_SAVE} saves a cache without the default-branch condition",
    )


def test_a_save_conditioned_on_something_else() -> None:
    """A condition that is not the default branch's is no condition."""
    text = plant(
        f"if: ${{{{ env.ORG_GATE_CACHE_SAVE == 'true' && {BUILT_ANY}",
        f"if: ${{{{ github.event_name != 'schedule' && {BUILT_ANY}",
    )
    assert_named(text, "saves a cache without the default-branch condition")


def test_a_save_in_another_job() -> None:
    """A save step added to the plan job is a cache outside CACHE_JOBS."""
    # The plan job's last step ends where the gate job's header begins:
    # the save goes in as the plan job's final step, after whatever
    # its run block holds.
    gate = "  # Everything the gate runs except the extension's own suite"
    save = (
        "      - name: Save the plan cache (default branch only)\n"
        "        if: ${{ env.ORG_GATE_CACHE_SAVE == 'true' && always() }}\n"
        "        uses: actions/cache/save@"
        "55cc8345863c7cc4c66a329aec7e433d2d1c52a9\n"
        "        with:\n"
        "          path: target\n"
        "          key: ${{ steps.plan-cache.outputs.cache-primary-key }}\n"
    )
    assert_named(
        plant(gate, save + gate),
        "plan: 'Save the plan cache (default branch only)' is a cache outside"
        " ['build', 'gate', 'pgrx']",
    )


def test_a_fallback_on_the_default_branch() -> None:
    """An unconditioned restore-keys falls back on the default branch too."""
    assert_named(
        plant(
            GO_KEYS,
            "restore-keys: gate-go-v2-${{ matrix.slot }}-${{ runner.os }}-",
        ),
        f"gate: {GO_RESTORE} carries a fallback on the default branch",
    )


def test_the_unconditional_fallback_is_the_shard_times_alone() -> None:
    """The shard times' exception (#2664) leaves every other cache held."""
    assert_named(
        plant(TOOL_KEYS, "          restore-keys: shard-times-\n"),
        f"gate: {TOOL_RESTORE} carries a fallback on the default branch",
    )


def test_a_restore_without_its_fallback() -> None:
    """A restore with no restore-keys leaves a pull request cold."""
    assert_named(
        plant(TOOL_KEYS, ""),
        f"gate: {TOOL_RESTORE} restores off the default branch with no fallback",
    )


def test_the_combined_action_returns() -> None:
    """The combined actions/cache saves in its post step from any ref."""
    assert_named(
        plant("actions/cache/restore@", "actions/cache@"),
        f"{EVERY_REF}: combined actions/cache saves from every ref",
    )


def test_mise_action_caching_again() -> None:
    """mise-action's own cache saves from every ref."""
    assert_named(
        plant("          cache: false\n", "          cache: true\n"),
        f"{EVERY_REF}: mise-action with its cache on",
    )


def test_mise_action_cache_by_default() -> None:
    """mise-action caches unless told not to."""
    assert_named(
        plant("          cache: false\n", ""),
        f"{EVERY_REF}: mise-action with its cache on",
    )


def test_a_restore_never_saved() -> None:
    """A restore with no save starves the default branch's copy."""
    text = plant(
        GO_SAVE_KEY,
        "          key: gate-go-v2-${{ matrix.slot }}-${{ runner.os }}-\n",
    )
    assert_named(text, f"gate: {GO_RESTORE} is restored and never saved")
    assert_named(
        text, f"gate: {GO_SAVE} saves under a key no restore in the job computed"
    )


def test_a_save_of_other_paths() -> None:
    """A save must write what its restore reads, or the next hit misses."""
    paths = "            ~/go/pkg/mod\n            ~/.cache/go-build\n"
    assert_named(
        plant(paths + GO_SAVE_KEY, "            ~/go/pkg/mod\n" + GO_SAVE_KEY),
        f"gate: {GO_SAVE} saves other paths than",
    )


PART_SAVE = "'Save a part of the Go caches (default branch only)'"


def test_the_whole_saved_from_a_red_row_is_named() -> None:
    """Planted: a part would hold the whole's key, written once (#3421)."""
    whole = (
        "${{ env.ORG_GATE_CACHE_SAVE == 'true'"
        " && steps.go-cache.outputs.cache-hit != 'true'\n"
    )
    assert_named(
        plant(whole, whole.replace("'true' && ", "'true' && always() && ", 1)),
        f"gate: {GO_SAVE} writes the whole's key from a row that did not end well",
    )


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (
            (
                "always() && job.status != 'success'\n"
                "          && steps.gate.outcome != 'skipped' && steps.go-cache"
            ),
            "always()\n          && steps.gate.outcome != 'skipped' && steps.go-cache",
            "saves a part without always() && job.status != 'success'",
        ),
        (
            "          && steps.gate.outcome != 'skipped' && steps.go-cache",
            "          && steps.go-cache",
            "saves a part without .outcome != 'skipped'",
        ),
        (
            (
                "          && steps.go-cache.outputs.cache-matched-key\n"
                "          != format('partial-{0}',"
                " steps.go-cache.outputs.cache-primary-key)\n"
            ),
            "",
            "saves a part without steps.go-cache.outputs.cache-matched-key",
        ),
        (
            (
                "format('partial-gate-go-v2-{0}-{1}-{2}',"
                " steps.building.outputs.go || matrix.slot,\n"
                "            runner.os, steps.go-key.outputs.content)"
            ),
            "format('partial-gate-go-v2-{0}-{1}-', matrix.slot, runner.os)",
            f"saves a part {GO_RESTORE} does not take",
        ),
    ],
    ids=["a green row", "no build", "the same part again", "a part of another key"],
)
def test_a_part_saved_or_taken_otherwise_is_named(
    old: str, new: str, message: str
) -> None:
    """Planted: each condition of a part, and the one key that takes it."""
    assert_named(plant(old, new), f"gate: {PART_SAVE} {message}")


def test_a_part_nothing_saves_is_named() -> None:
    """Planted: the restore would look for an entry no row writes."""
    part = block(job_text(real(), "gate"), "- name: Save a part of the Go caches")
    assert_named(plant(part, ""), f"gate: {GO_RESTORE} takes a part nothing saves")


def test_a_loosened_save_predicate() -> None:
    """A SAVE that is true off the default branch is named."""
    assert_named(
        plant(
            "    ${{ github.event_name == 'push'\n",
            "    ${{ github.event_name != 'schedule'\n",
        ),
        "ORG_GATE_CACHE_SAVE is not",
    )


def test_a_loosened_fallback_predicate() -> None:
    """A FALLBACK that is true on the default branch is named."""
    assert_named(
        plant("    ${{ github.ref != format(", "    ${{ github.ref == format("),
        "ORG_GATE_CACHE_FALLBACK is not",
    )


# WHICH LEG HOLDS WHICH CACHE (#1740). The gate is a matrix of three
# legs. Clippy's `target` and the test build's are different contents,
# so the lint and test legs each keep a cargo and a Go cache under a name
# carrying the leg, and the properties leg, which builds neither, keeps
# none. Every leg installs its own tools, so every leg restores a tool cache
# and saves it, under its row's name (#3460).
BUILD_LEGS = "matrix.leg != 'properties'"
LEG_CACHES = {
    "Restore the Go caches (unsigned gate only)": BUILD_LEGS,
    "Save the Go caches (default branch only)": BUILD_LEGS,
    "Save a part of the Go caches (default branch only)": BUILD_LEGS,
    "Restore the cargo caches (unsigned gate only)": BUILD_LEGS,
    "Save the cargo caches (default branch only)": BUILD_LEGS,
    "Save a part of the cargo caches (default branch only)": BUILD_LEGS,
}
LEG_KEYS = {
    "go-cache": "gate-go-v2-${{ steps.building.outputs.go || matrix.slot }}-",
    "cargo-cache": "gate-cargo-${{ steps.building.outputs.rust || matrix.slot }}-",
}
LEG_PREFIXES = {
    "go-cache": (
        "format('gate-go-v2-{0}-{1}-', steps.building.outputs.go || matrix.slot,"
        " runner.os)"
    ),
    "cargo-cache": (
        "format('gate-cargo-{0}-{1}-{2}-', steps.building.outputs.rust || matrix.slot,"
        " runner.os, steps.rustc.outputs.digest)"
    ),
}


def leg_cache_findings(text: str) -> list[str]:
    """Hold the gate's caches to the legs that build them.

    Returns:
        One line per cache step run on a leg it does not belong to, per
        build cache whose key or fallback prefix omits the leg, and for a
        tool cache restored on fewer than every leg.

    """
    gate = workflow_yaml.steps(workflow_yaml.jobs(parsed(text))["gate"])
    by_name = {field(s, "name"): s for s in gate}
    by_id = {field(s, "id"): s for s in gate if field(s, "id")}
    out = []
    for name, leg in LEG_CACHES.items():
        if leg not in flat(field(by_name.get(name, {}), "if")):
            out.append(f"gate: '{name}' runs on every leg, not only where {leg}")
    for sid, key in LEG_KEYS.items():
        step = by_id.get(sid, {})
        if not inputs(step).get("key", "").startswith(key):
            out.append(f"gate: the {sid} key does not start {key}")
        if LEG_PREFIXES[sid] not in flat(inputs(step).get("restore-keys", "")):
            out.append(f"gate: the {sid} fallback is not {LEG_PREFIXES[sid]}")
    if "matrix.leg" in field(by_name.get(TOOL_RESTORE.strip("'"), {}), "if"):
        out.append(f"gate: {TOOL_RESTORE} is not restored by every leg")
    return out


# Each gate leg holds the caches it builds (#1740).
def test_the_real_gate_conforms() -> None:
    """Two build legs keyed by leg, a tool cache for every leg."""
    assert leg_cache_findings(real()) == NONE


def test_planted_breaches_are_named() -> None:
    """Each property broken once on the real file, by its message."""
    rows = [
        (
            "a shared cargo key",
            (
                "gate-cargo-${{ steps.building.outputs.rust || matrix.slot }}-",
                "gate-cargo-",
            ),
            (
                "gate: the cargo-cache key does not start"
                " gate-cargo-${{ steps.building.outputs.rust || matrix.slot }}-"
            ),
        ),
        (
            "a shared Go fallback",
            (GO_KEYS, GO_KEYS.replace(f"{{0}}-{{1}}-', {ROW_SLOT}, ", "{0}-', ")),
            (
                "gate: the go-cache fallback is not"
                " format('gate-go-v2-{0}-{1}-', steps.building.outputs.go"
                " || matrix.slot, runner.os)"
            ),
        ),
        (
            "the properties leg restores cargo",
            (
                (
                    "id: cargo-cache\n        if: ${{ matrix.leg != 'properties'"
                    " && hashFiles('Cargo.lock')"
                ),
                "id: cargo-cache\n        if: ${{ hashFiles('Cargo.lock')",
            ),
            (
                "gate: 'Restore the cargo caches (unsigned gate only)' runs on"
                " every leg, not only where matrix.leg != 'properties'"
            ),
        ),
        (
            "one leg restores the tools",
            (
                "        id: tool-cache\n",
                "        id: tool-cache\n        if: ${{ matrix.leg == 'test' }}\n",
            ),
            f"gate: {TOOL_RESTORE} is not restored by every leg",
        ),
    ]
    for _label, (old, new), message in rows:
        assert [message] == leg_cache_findings(plant(old, new))


# THE CARGO CACHES NAME THEIR COMPILER (#1864). `target` is what the
# compiler that built it made, so a key on Cargo.lock alone restored the
# previous toolchain's objects after a bump and coverage read both. Every
# cache holding a cargo path, in any workflow, keys on the digest
# `belt gate-cache-key cargo` writes, and its fallback prefix carries the
# digest too. The step runs after the job's install, so the `rustc` it
# reads is the one the tasks build with, and under the restore's own
# condition, so it runs wherever the restore does.
#
# AND EVERY OTHER INPUT (#2045). An entry is saved by a run that missed its
# key alone, so the key ends in `inputs`, the same step's digest of the
# runner image, the tracked manifests, toolchain files and mise configs, the
# commit the belt is included at among them (#3459). Off the default branch
# the fallback stops at the compiler's digest and never carries `inputs`.
#
# AND THE CRATES' OWN CODE, WHERE THE ENTRY HOLDS THEIR BUILD (#3934). The
# jobs of OWN_CRATES end their key in `content`, and pass the option that puts
# the code in it: the `gate` job in its test rows alone. On the default branch
# they fall back to the last entry of the same inputs.
CARGO_PATHS = ("target", "~/.cargo/registry")
DIGEST = "steps.rustc.outputs.digest"
INPUTS = "steps.rustc.outputs.inputs"
CONTENT = "steps.rustc.outputs.content"
COMPILER_KEY = f"${{{{ {DIGEST} }}}}-${{{{ {INPUTS} }}}}"
CONTENT_KEY = f"${{{{ {DIGEST} }}}}-${{{{ {CONTENT} }}}}"
# The jobs whose entry holds that build, and what each hands the command.
TEST_ROWS = "${OWN_CRATES:+--own-crates}"
OWN_CRATES = {
    (CI, "gate"): TEST_ROWS,
    (CI, "pgrx"): "--own-crates",
    (PLATFORM, PACKED): "--own-crates",
}
ONLY_TEST_ROWS = "${{ matrix.leg == 'test' && 'true' || '' }}"


def holds_cargo(step: Step) -> bool:
    """Say whether a cache step holds a cargo path.

    Returns:
        True for an actions/cache step whose paths include one.

    """
    if "actions/cache" not in field(step, "uses"):
        return False
    paths = inputs(step).get("path", "").split()
    return any(p in CARGO_PATHS for p in paths)


def restore_findings(label: str, restore: Step, ending: str) -> list[str]:
    """Hold one cargo restore's key and fallback (#1864, #2045, #3934).

    `ending` is what its key ends in: CONTENT_KEY or COMPILER_KEY.

    Returns:
        One line per breach: a key with another end, a fallback without the
        digest or with the inputs, and one on the default branch to another
        entry than the last of the same inputs. No fallback crosses no
        compiler.

    """
    out = []
    key = flat(inputs(restore).get("key", ""))
    if not key.endswith(ending):
        out.append(f"{label} key does not end {ending}")
    keys = flat(inputs(restore).get("restore-keys", ""))
    m = FALLBACK_KEYS.match(keys)
    # A part of the key's own build carries what the key does (#3421).
    fallback = m["prefix"] if m else keys
    if fallback and DIGEST not in fallback:
        out.append(f"{label} fallback does not carry {DIGEST}")
    if INPUTS in fallback:
        out.append(f"{label} fallback carries {INPUTS}")
    last = spelled(m["last"] or "") if m else ""
    own = f"{key.replace(CONTENT, INPUTS)}_" if ending == CONTENT_KEY else ""
    # Read from the key, so only where the key is right.
    if key.endswith(ending) and last != own:
        out.append(f"{label} falls back on the default branch to '{last}', not '{own}'")
    return out


def option_findings(name: str, step: Step, want: str) -> list[str]:
    """Hold which rows have the crates' code named in their key (#3934).

    Returns:
        One line where the step hands the command another option than `want`,
        and one where the `gate` job's would reach a row that is no test row.

    """
    out = []
    asked = job_installs.started(field(step, "run"), "gate-cache-key")
    if [f"cargo {want}".strip()] != [" ".join(after.split()) for after in asked]:
        out.append(f"{name}: the cargo key is not named with '{want}'")
    if want == TEST_ROWS and table(step, "env").get("OWN_CRATES") != ONLY_TEST_ROWS:
        out.append(f"{name}: --own-crates is not the test rows' alone")
    return out


def compiler_findings(text: str, where: str = "ci.yml") -> list[str]:
    """Hold each cargo cache restore to the compiler's digest.

    Returns:
        One line per restore whose key or fallback omits the digest, and
        per job whose digest step is missing, misplaced or conditioned
        otherwise than the restore.

    """
    out = []
    for job_id, job in workflow_yaml.jobs(parsed(text)).items():
        steps = workflow_yaml.steps(job)
        restores = [
            (i, s)
            for i, s in enumerate(steps)
            if holds_cargo(s) and "/save@" not in field(s, "uses")
        ]
        if not restores:
            continue
        name = f"{where}: {job_id}"
        named = [(i, s) for i, s in enumerate(steps) if field(s, "id") == "rustc"]
        if not named or not any(
            after.split()[:1] == ["cargo"]
            for after in job_installs.started(
                field(named[0][1], "run"), "gate-cache-key"
            )
        ):
            out.append(f"{name}: no `belt gate-cache-key cargo` step with id rustc")
            continue
        at, digest_step = named[0]
        option = OWN_CRATES.get((where, job_id), "")
        out += option_findings(name, digest_step, option)
        if not has_a_compiler(digest_step):
            out.append(f"{name}: the rustc digest's step installs no Rust")
        for i, restore in restores:
            label = f"{name}: '{field(restore, 'name')}'"
            out += restore_findings(
                label, restore, CONTENT_KEY if option else COMPILER_KEY
            )
            if at > i:
                out.append(f"{label} restores before the rustc digest is read")
            if flat(field(digest_step, "if")) != flat(field(restore, "if")):
                out.append(f"{label} runs under another condition than its digest")
    return out


# The planted rows' anchors in the real ci.yml (#2045).
UNKEYED = f"${{{{ {DIGEST} }}}}"
LOCKED = f"{UNKEYED}-${{{{ hashFiles('Cargo.lock') }}}}"
RESTORE = (
    "\n          restore-keys: |\n"
    "            ${{ env.ORG_GATE_CACHE_FALLBACK == 'true'\n"
    "            && format('"
)
FALLBACK_END = (
    "runner.os, steps.rustc.outputs.digest)\n            || format('partial-gate-cargo-"
)
FALLBACK_INPUTS = FALLBACK_END.replace(
    "steps.rustc.outputs.digest)",
    "format('{0}-{1}', steps.rustc.outputs.digest, steps.rustc.outputs.inputs))",
)
# The restore on the default branch of the last entry of the same inputs (#3934).
LAST_GATE = (
    "format('gate-cargo-{0}-{1}-{2}-{3}_',"
    " steps.building.outputs.rust || matrix.slot,\n"
    f"            runner.os, {DIGEST}"
)
LAST_PGRX = (
    "            ${{ env.ORG_GATE_CACHE_FALLBACK != 'true'\n"
    "            && format('gate-pgrx-{0}-{1}-{2}-{3}_', steps.cell.outputs.major,"
    " runner.os,\n"
    f"            {DIGEST}, {INPUTS}) || '' }}}}\n"
)
GATE_KEY = (
    "gate-cargo-${{ steps.building.outputs.rust || matrix.slot }}-${{ runner.os }}-"
)
PGRX_KEY = "gate-pgrx-${{ steps.cell.outputs.major }}-${{ runner.os }}-"
CARGO_RUN = f"mise run belt -- gate-cache-key cargo {TEST_ROWS}"


# Every cargo cache names the compiler that fills it (#1864).
def test_compiler_the_real_gate_conforms() -> None:
    """Every job's cargo caches key on the digest."""
    assert compiler_findings(real()) == NONE


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")))
def test_every_workflow_conforms(path: Path) -> None:
    """No workflow holds a cargo cache keyed otherwise."""
    text = path.read_text()
    assert compiler_findings(text, path.name) == NONE


def test_the_gates_cargo_caches_are_four_jobs() -> None:
    """The surface today: the build legs, the pgrx legs and Rust's mutation."""
    assert {"gate", "pgrx", "rust-mutants", BUILD_SAVER} == {
        job_id
        for job_id, job in workflow_yaml.jobs(parsed(real())).items()
        for s in workflow_yaml.steps(job)
        if holds_cargo(s)
    }


def test_compiler_planted_breaches_are_named() -> None:
    """Each property broken once on the real file, by its message."""
    gate = "ci.yml: gate: 'Restore the cargo caches (unsigned gate only)'"
    pgrx = "ci.yml: pgrx: 'Restore the cargo caches (unsigned gate only)'"
    rows = [
        (
            "a key on Cargo.lock alone",
            (
                "            runner.os }}-${{ steps.rustc.outputs.digest }}-",
                "            runner.os }}-",
            ),
            f"{gate} key does not end {CONTENT_KEY}",
        ),
        (
            "a test row's key that ends in the inputs",
            (
                f"{CONTENT_KEY}{RESTORE}gate-cargo-",
                f"{COMPILER_KEY}{RESTORE}gate-cargo-",
            ),
            f"{gate} key does not end {CONTENT_KEY}",
        ),
        (
            "a default-branch fallback that stops before the inputs",
            (f"{LAST_GATE}, {INPUTS})", f"{LAST_GATE})".replace("-{3}_", "-")),
            (
                f"{gate} falls back on the default branch to '{GATE_KEY}{UNKEYED}-',"
                f" not '{GATE_KEY}{COMPILER_KEY}_'"
            ),
        ),
        (
            "no default-branch fallback",
            (LAST_PGRX, ""),
            (
                f"{pgrx} falls back on the default branch to '',"
                f" not '{PGRX_KEY}{COMPILER_KEY}_'"
            ),
        ),
        (
            "the lint rows name the crates too",
            (ONLY_TEST_ROWS, "true"),
            "ci.yml: gate: --own-crates is not the test rows' alone",
        ),
        (
            "a pgrx row that names no crates",
            ("gate-cache-key cargo --own-crates\n", "gate-cache-key cargo\n"),
            "ci.yml: pgrx: the cargo key is not named with '--own-crates'",
        ),
        (
            "the gate's key omits inputs",
            (f"{CONTENT_KEY}{RESTORE}gate-cargo-", f"{LOCKED}{RESTORE}gate-cargo-"),
            f"{gate} key does not end {CONTENT_KEY}",
        ),
        (
            "the pgrx key omits inputs",
            (f"{CONTENT_KEY}{RESTORE}gate-pgrx-", f"{UNKEYED}{RESTORE}gate-pgrx-"),
            f"{pgrx} key does not end {CONTENT_KEY}",
        ),
        (
            "a fallback carrying inputs",
            (FALLBACK_END, FALLBACK_INPUTS),
            f"{gate} fallback carries {INPUTS}",
        ),
        (
            "a fallback across compilers",
            (
                (
                    "format('gate-pgrx-{0}-{1}-{2}-', steps.cell.outputs.major,"
                    " runner.os, steps.rustc.outputs.digest)"
                ),
                "format('gate-pgrx-{0}-{1}-', steps.cell.outputs.major, runner.os)",
            ),
            f"{pgrx} fallback does not carry {DIGEST}",
        ),
        (
            "the digest on the properties leg too",
            (
                (
                    "        id: rustc\n"
                    "        if: ${{ matrix.leg != 'properties'"
                    " && hashFiles('Cargo.lock') != '' }}\n"
                ),
                "        id: rustc\n",
            ),
            f"{gate} runs under another condition than its digest",
        ),
        (
            "no digest step",
            (f"{CARGO_RUN}\n\n      # unattested", "'true'\n\n      # unattested"),
            "ci.yml: gate: no `belt gate-cache-key cargo` step with id rustc",
        ),
    ]
    for _label, (old, new), message in rows:
        assert [message] == compiler_findings(plant(old, new))


@pytest.mark.parametrize(
    ("workflow", "job_id"), [(CI, "gate"), (PLATFORM, PACKED), (CI, "pgrx")]
)
def test_a_digest_no_install_gives_a_compiler_is_named(
    workflow: str, job_id: str
) -> None:
    """Planted: the step's environments install none (#3460)."""
    job = job_text(real(workflow), job_id)
    bare = job.replace("          MISE_ENV: rust\n", "          MISE_ENV: go\n")
    assert bare != job
    assert compiler_findings(plant(job, bare, workflow), workflow) == [
        f"{workflow}: {job_id}: the rustc digest's step installs no Rust"
    ]


# A RESTORED BUILD IS NEVER NEWER THAN THE CHECKOUT (#3389). cargo takes a
# crate for built when no source file is newer than the build, and an
# entry can hold a build another commit's run made after this job's
# checkout. So the step after each restore of a `target` gives the
# checkout's files the present time, wherever the restore runs.
FRESH = "mise run belt -- fresh-sources"


def fresh_findings(text: str, where: str = CI) -> list[str]:
    """Hold each restore of a cargo `target` to the step that follows it.

    Returns:
        One line per restore whose next step is not `fresh-sources`, or
        runs under another condition than the restore.

    """
    out = []
    for job_id, job in workflow_yaml.jobs(parsed(text)).items():
        steps = workflow_yaml.steps(job)
        for restore, after in pairwise([*steps, {}]):
            paths = [PurePosixPath(p) for p in inputs(restore).get("path", "").split()]
            if "actions/cache/restore@" not in field(restore, "uses") or not any(
                path.name == "target" for path in paths
            ):
                continue
            label = f"{where}: {job_id}: '{field(restore, 'name')}'"
            if field(after, "run") != FRESH:
                out.append(f"{label} is not followed by fresh-sources")
            elif flat(field(after, "if")) != flat(field(restore, "if")):
                out.append(f"{label} runs under another condition than fresh-sources")
    return out


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")))
def test_every_restored_target_is_older_than_the_checkout(path: Path) -> None:
    """No workflow lets cargo take a restored build for the commit's."""
    assert fresh_findings(path.read_text(), path.name) == NONE


@pytest.mark.parametrize(
    ("workflow", "job_id"),
    [
        (CI, "gate"),
        (PLATFORM, PACKED),
        (CI, "pgrx"),
        (CI, "rust-mutants"),
        (CI, BUILD_SAVER),
        (WEEKLY, "mutants-rust"),
        ("repo-deep-tests.yml", "fuzz-build"),
        ("repo-deep-tests.yml", "fuzz"),
    ],
)
def test_a_restored_target_without_fresh_sources_is_named(
    workflow: str, job_id: str
) -> None:
    """Planted: each job that restores one, without the step after it."""
    job = job_text(real(workflow), job_id)
    without = job.replace(block(job, f"{FRESH}\n"), "")
    (got,) = fresh_findings(plant(job, without, workflow), workflow)
    assert got.startswith(f"{workflow}: {job_id}: 'Restore the ")
    assert got.endswith("is not followed by fresh-sources")


def test_fresh_sources_under_another_condition_is_named() -> None:
    """Planted: a row that restores a build and leaves its times."""
    step = block(job_text(real(), "gate"), FRESH)
    other = step.replace("matrix.leg != 'properties'", "matrix.leg == 'test'")
    (got,) = fresh_findings(plant(step, other))
    assert got == (
        "ci.yml: gate: 'Restore the cargo caches (unsigned gate only)' runs under"
        " another condition than fresh-sources"
    )


# ONE FUZZ BUILD A REPOSITORY (#3530): its saver, its rows, and the times
# cargo judges it by.
DEEP = "repo-deep-tests.yml"
FUZZ_SAVER = "fuzz-build"
FUZZ_ROWS = "fuzz"
FUZZ_KEY = f"fuzz-cargo-${{{{ runner.os }}}}-{COMPILER_KEY}"


def fuzz_restores() -> dict[str, tuple[int, list[Step]]]:
    """Find each restore of the fuzz build.

    Returns:
        By job, its place and the job's steps.

    """
    return {
        job_id: (at, steps)
        for job_id, job in workflow_yaml.jobs(parsed(real(DEEP))).items()
        for steps in [workflow_yaml.steps(job)]
        for at, step in enumerate(steps)
        if "actions/cache/restore@" in field(step, "uses") and not apart(step)
    }


def test_one_job_saves_the_fuzz_entry_and_every_fuzz_row_restores_it() -> None:
    """One key and one list of paths, saved whole and on a miss alone."""
    jobs = workflow_yaml.jobs(parsed(real(DEEP)))
    restores = fuzz_restores()
    assert list(restores) == [FUZZ_SAVER, FUZZ_ROWS]
    entries = [inputs(steps[at]) for at, steps in restores.values()]
    assert entries[0] == entries[1]
    assert entries[0]["key"] == FUZZ_KEY
    # With no fallback, no older build rides along.
    assert set(entries[0]) == {"path", "key"}
    # Every Rust row, and each waits for the job that saves.
    at, steps = restores[FUZZ_ROWS]
    assert field(steps[at], "if") == "${{ matrix.kind == 'rust' }}"
    assert jobs[FUZZ_ROWS]["needs"] == ["applies", FUZZ_SAVER]
    saves = {
        job_id: step
        for job_id, job in jobs.items()
        for step in workflow_yaml.steps(job)
        if writes(step)
    }
    assert list(saves) == [FUZZ_SAVER]
    at, steps = restores[FUZZ_SAVER]
    make, save = steps[at + 3 : at + 5]
    assert save == saves[FUZZ_SAVER]
    assert saved_from(save) == field(steps[at], "id")
    assert inputs(save)["path"] == entries[0]["path"]
    missed = f"${{{{ steps.{field(steps[at], 'id')}.outputs.cache-hit != 'true' }}}}"
    assert (field(make, "if"), field(save, "if")) == (missed, missed)
    assert field(make, "run") == "mise run belt -- fuzz-search-rust build"


def test_each_restore_of_it_is_followed_by_both_fresh_sources_calls() -> None:
    """The checkout made newer and the library older, wherever it is restored."""
    for at, steps in fuzz_restores().values():
        restore, checkout, library = steps[at : at + 3]
        assert field(checkout, "run") == FRESH
        assert field(library, "run") == f"{FRESH} --library"
        assert table(library, "env") == {"MISE_ENV": "rust,fuzz"}
        for step in (checkout, library):
            assert field(step, "if") == field(restore, "if")


def test_the_searches_run_without_the_kept_build() -> None:
    """A tree of Go targets skips the build; one that fails stops no search."""
    jobs = workflow_yaml.jobs(parsed(real(DEEP)))
    assert flat(field(jobs[FUZZ_SAVER], "if")) == (
        "${{ contains(fromJSON(needs.applies.outputs.fuzz-targets).*.kind, 'rust') }}"
    )
    assert flat(field(jobs[FUZZ_ROWS], "if")) == (
        "${{ !cancelled() && needs.applies.result == 'success'"
        " && needs.applies.outputs.fuzz != 'false' }}"
    )


# THE SHARD TIMES (#2664), on a standing of their own.
def times_step_findings(job_id: str, step: Step) -> list[str]:
    """Hold one cache step of TIMES_CACHED's jobs: the save, or a restore.

    Returns:
        One message per breach in the step.

    """
    where = f"{job_id}: '{field(step, 'name') or '?'}'"
    given = inputs(step)
    key = flat(given.get("key", ""))
    out = []
    if "actions/cache/save@" in field(step, "uses"):
        if key != "shard-times-${{ github.sha }}":
            out.append(f"{where} saves the shard times under {key!r}")
    else:
        keys = flat(given.get("restore-keys", ""))
        if key != TIMES_NEWEST or keys != TIMES_FALLBACK:
            out.append(
                f"{where} does not fall back to the newest entry on every ref"
                f" (key {TIMES_NEWEST}, restore-keys {TIMES_FALLBACK})"
            )
        if "lookup-only" in given:
            out.append(f"{where} looks the newest entry up and restores nothing")
    return out


def handed_findings(plan: Job) -> list[str]:
    """Hold the plan to handing on the times it restored (#3970).

    Returns:
        One message where the output does not name the artifact, and one where
        the step after the restore does not upload what it restored under that
        name.

    """
    out = []
    if flat(table(plan, "outputs").get("shard-times", "")) != TIMES_OUTPUT:
        out.append("plan: the shard-times output does not name the run's artifact")
    steps = workflow_yaml.steps(plan)
    restored = [
        (inputs(step).get("path"), after)
        for step, after in pairwise([*steps, {}])
        if times(step) and field(step, "id") == "shard-times"
    ]
    if [
        (
            path,
            field(after, "uses").partition("@")[0],
            flat(field(after, "if")),
            inputs(after),
        )
        for path, after in restored
    ] != [
        (
            f"${{{{ runner.temp }}}}{TIMES_PATH}",
            "actions/upload-artifact",
            f"${{{{ {TIMES_FOUND} }}}}",
            {
                "name": TIMES_ARTIFACT,
                "path": f"${{{{ runner.temp }}}}{TIMES_PATH}",
                "if-no-files-found": "error",
                "retention-days": "1",
            },
        )
    ]:
        out.append("plan: the times it restored are not uploaded as the run's artifact")
    return out


def source_findings(text: str, workflow: str) -> list[str]:
    """Hold where a workflow's jobs have the shard times' file from (#3970).

    A job that caches the file is named for that alone: what it reads is then
    that entry's, and a download is what replaces it.

    Returns:
        One message per step that caches the file outside TIMES_CACHED; and in
        a job with none, one per step that reads the file with no step before
        it that downloads the run's artifact there, where the plan named one.

    """
    out = []
    for job_id, job in workflow_yaml.jobs(parsed(text)).items():
        if workflow == CI and job_id in TIMES_CACHED:
            continue
        steps = workflow_yaml.steps(job)
        where = f"{workflow}: {job_id}"
        if cached := [field(step, "name") for step in steps if times(step)]:
            out += [f"{where}: '{name}' caches the shard times" for name in cached]
            continue
        taken: set[str] = set()
        for step in steps:
            given = inputs(step)
            if "actions/download-artifact@" in field(step, "uses") and (
                given.get("name"),
                flat(field(step, "if")),
            ) in {
                (f"${{{{ {name} }}}}", f"${{{{ {name} != '' }}}}")
                for name in TIMES_NAMES
            }:
                taken.add(f"{given.get('path')}{TIMES_PATH}")
            read = table(step, "env").get(TIMES_READ)
            if read is not None and read not in taken:
                out.append(
                    f"{where}: '{field(step, 'name')}' deals by other times than"
                    " the run's artifact"
                )
    return out


def times_findings(text: str) -> list[str]:
    """Hold the two jobs that cache the shard times to their standing.

    Returns:
        One message per breach; empty when the workflow conforms.

    """
    jobs = workflow_yaml.jobs(parsed(text))
    out = []
    saves: list[str] = []
    for job_id in TIMES_CACHED:
        steps = workflow_yaml.steps(jobs.get(job_id, {}))
        for step in (s for s in steps if times(s)):
            out.extend(times_step_findings(job_id, step))
            if "actions/cache/save@" in field(step, "uses"):
                saves.append(f"{job_id}: '{field(step, 'name')}'")
    if saves != ["shard-times: 'Save the shard times'"]:
        out.append(f"the shard times are saved by {saves}, not {TIMES_SAVER} once")
    on_every_push = SAVE.replace("{{ ", "{{ !cancelled() && ").replace(
        " }}", f" && {TIMES_ROWS_ENDED} }}}}"
    )
    if flat(field(jobs.get(TIMES_SAVER, {}), "if")) != on_every_push:
        out.append(f"{TIMES_SAVER} runs on other than every push to the default branch")
    out.extend(handed_findings(jobs["plan"]))
    return out


def test_what_the_lints_found_is_saved_by_the_default_branch_alone() -> None:
    """Every other ref restores the newest; the default branch runs each lint."""
    jobs = workflow_yaml.jobs(parsed(real()))
    steps = {
        (job_id, field(step, "uses").partition("@")[0]): (
            flat(field(step, "if")),
            {k: flat(v) for k, v in inputs(step).items() if k != "path"},
        )
        for job_id, job in jobs.items()
        for step in workflow_yaml.steps(job)
        if "actions/cache" in field(step, "uses")
        and flat(inputs(step).get("path", "")) == RESULTS_PATH
    }
    fallback = (
        "${{ env.ORG_GATE_CACHE_FALLBACK == 'true'"
        " && format('lint-results-{0}-{1}-', runner.os, runner.arch) || '' }}"
    )
    assert steps == {
        ("gate", "actions/cache/restore"): (
            "${{ matrix.task == 'ci:lint' }}",
            {"key": RESULTS_KEY, "restore-keys": fallback},
        ),
        ("shard-times", "actions/cache/save"): ("", {"key": RESULTS_KEY}),
    }
    (run,) = [s for s in workflow_yaml.steps(jobs["gate"]) if s.get("id") == "gate"]
    assert table(run, "env")["MISE_TASK_CACHE"] == (
        "${{ env.ORG_GATE_CACHE_SAVE == 'true' && 'write-only' || 'read-only' }}"
    )


def test_every_job_takes_the_times_from_the_runs_artifact() -> None:
    """Another run may delete the entry, so no row of this one reads it."""
    workflows = tracked.tracked(".github/workflows/*.yml", root=CANON)
    names = [PurePosixPath(path).name for path in workflows]
    assert {CI, PLATFORM} <= set(names)
    assert [f for name in names for f in source_findings(real(name), name)] == NONE


def test_a_packed_tasks_shards_are_handed_the_plans_name() -> None:
    """The artifact ci.yml names to them: every shard deals alike (#3384)."""
    called = workflow_yaml.jobs(parsed(real()))["test-platform"]
    assert table(called, "with")["shard-times"] == (
        "${{ needs.plan.outputs.shard-times }}"
    )


# The steps that deal, each by its job, in each workflow that has one.
TIMES_TAKE = "- name: Take the shard times the plan found"
TIMES_DEALING = {
    CI: [
        "gate: 'Run the lints that start only the belt's tools'",
        "gate: 'Run the gate'",
    ],
    PLATFORM: ["shards: 'Run this shard's share of the build'"],
}


@pytest.mark.parametrize("workflow", sorted(TIMES_DEALING))
@pytest.mark.parametrize(
    ("old", "new"),
    [
        pytest.param("!= '' }}", "== '' }}", id="under-another-condition"),
        pytest.param("          name: ${{", "          pattern: ${{", id="by-no-name"),
        pytest.param("runner.temp }}", "runner.temp }}/times", id="to-another-path"),
        pytest.param("download-artifact@", "upload-artifact@", id="not-downloaded"),
    ],
)
def test_times_taken_otherwise_are_named(workflow: str, old: str, new: str) -> None:
    """Planted: each property of the download, broken in each workflow."""
    take = block(real(workflow), TIMES_TAKE)
    assert old in take
    planted = plant(take, take.replace(old, new), workflow)
    assert source_findings(planted, workflow) == [
        f"{workflow}: {step} deals by other times than the run's artifact"
        for step in TIMES_DEALING[workflow]
    ]


@pytest.mark.parametrize(
    ("workflow", "job_id"), [(CI, "gate"), (PLATFORM, "shards"), (WEEKLY, "adoption")]
)
@pytest.mark.parametrize("kind", ["restore", "save"])
@pytest.mark.parametrize("beside", ["", "            target\n"])
def test_a_job_that_caches_the_times_is_named(
    workflow: str, job_id: str, kind: str, beside: str
) -> None:
    """Planted: a row's own restore or save, alone or beside another path."""
    job = job_text(real(workflow), job_id)
    step = (
        "    steps:\n"
        "      - name: Cache the times\n"
        f"        uses: actions/cache/{kind}@55cc8345863c7cc4c66a329aec7e433d2d1c52a9\n"
        "        with:\n"
        "          path: |\n"
        "            ${{ runner.temp }}/shard-times.json\n"
        f"{beside}"
        "          key: shard-times-none\n"
    )
    planted = plant(job, job.replace("    steps:\n", step, 1), workflow)
    assert source_findings(planted, workflow) == [
        f"{workflow}: {job_id}: 'Cache the times' caches the shard times"
    ]


def test_the_jobs_that_cache_the_times_are_ci_ymls() -> None:
    """Planted: jobs of the same names in another workflow are named."""
    assert source_findings(real(), WEEKLY) == [
        f"{WEEKLY}: plan: {TIMES_RESTORE} caches the shard times",
        f"{WEEKLY}: shard-times: {TIMES_PREVIOUS} caches the shard times",
        f"{WEEKLY}: shard-times: {TIMES_SAVE} caches the shard times",
    ]


def test_a_step_elsewhere_that_deals_with_no_download_is_named() -> None:
    """Planted: a job of another workflow is told where the times are."""
    job = job_text(real(WEEKLY), "adoption")
    step = (
        "    steps:\n"
        "      - name: Deal\n"
        "        env:\n"
        "          ORG_SHARD_TIMES: ${{ runner.temp }}/shard-times.json\n"
        "        run: mise run test\n"
    )
    planted = plant(job, job.replace("    steps:\n", step, 1), WEEKLY)
    assert source_findings(planted, WEEKLY) == [
        f"{WEEKLY}: adoption: 'Deal' deals by other times than the run's artifact"
    ]


def test_the_shard_times_conform() -> None:
    """The plan and the job that saves keep the shard times' standing."""
    assert times_findings(real()) == NONE


TIMES_SAVE = "'Save the shard times'"
TIMES_RESTORE = "'Restore the shard times the default branch kept'"
TIMES_PREVIOUS = "'Restore the newest shard times'"
TIMES_NO_FALLBACK = (
    " does not fall back to the newest entry on every ref"
    " (key shard-times-none, restore-keys shard-times-)"
)


# The restore's key and fallback, in the plan and in the job that saves.
TIMES_KEYS = "          key: shard-times-none\n          restore-keys: shard-times-\n"


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        pytest.param(
            "      ${{ !cancelled() && github.event_name == 'push'\n",
            "      ${{ !cancelled() && needs.plan.outputs.split == 'true'"
            " && github.event_name == 'push'\n",
            "shard-times runs on other than every push to the default branch",
            id="kept-only-where-a-leg-is-split",
        ),
        pytest.param(
            "key: shard-times-${{ github.sha }}",
            "key: shard-times-${{ github.run_id }}",
            f"shard-times: {TIMES_SAVE} saves the shard times under"
            " 'shard-times-${{ github.run_id }}'",
            id="saved-under-another-key",
        ),
        pytest.param(
            f"{TIMES_KEYS}\n      # THE RUN'S OWN COPY",
            f"{TIMES_KEYS}          lookup-only: true\n\n      # THE RUN'S OWN COPY",
            f"plan: {TIMES_RESTORE} looks the newest entry up and restores nothing",
            id="the-plan-only-looks",
        ),
        pytest.param(
            f"{TIMES_KEYS}\n      # THE RUN'S OWN COPY",
            "          key: shard-times-none\n\n      # THE RUN'S OWN COPY",
            f"plan: {TIMES_RESTORE}{TIMES_NO_FALLBACK}",
            id="the-plan-without-its-fallback",
        ),
        pytest.param(
            f"{TIMES_KEYS}\n      # THE RUN'S OWN COPY",
            "          key: shard-times-none\n"
            "          restore-keys: >-\n"
            "            ${{ env.ORG_GATE_CACHE_FALLBACK == 'true'\n"
            "            && 'shard-times-' || '' }}\n\n      # THE RUN'S OWN COPY",
            f"plan: {TIMES_RESTORE}{TIMES_NO_FALLBACK}",
            id="the-plan-falls-back-off-the-default-branch-only",
        ),
        pytest.param(
            f"{TIMES_KEYS}\n      - name: Lay",
            "          key: shard-times-none\n\n      - name: Lay",
            f"shard-times: {TIMES_PREVIOUS}{TIMES_NO_FALLBACK}",
            id="the-merge-without-its-fallback",
        ),
        pytest.param(
            f"{TIMES_KEYS}\n      - name: Lay",
            "          key: ${{ needs.plan.outputs.shard-times }}\n"
            "          restore-keys: shard-times-\n\n      - name: Lay",
            f"shard-times: {TIMES_PREVIOUS}{TIMES_NO_FALLBACK}",
            id="the-merge-restores-what-the-plan-names",
        ),
        pytest.param(
            TIMES_OUTPUT,
            "${{ steps.shard-times.outputs.cache-matched-key }}",
            "plan: the shard-times output does not name the run's artifact",
            id="the-plan-names-the-entry",
        ),
        pytest.param(
            f"        if: ${{{{ {TIMES_FOUND} }}}}\n",
            "",
            "plan: the times it restored are not uploaded as the run's artifact",
            id="uploaded-where-none-was-found",
        ),
        pytest.param(
            "          name: shard-times\n",
            "          name: times\n",
            "plan: the times it restored are not uploaded as the run's artifact",
            id="uploaded-under-another-name",
        ),
    ],
)
def test_the_shard_times_planted_breaches_are_named(
    old: str, new: str, message: str
) -> None:
    """Each property broken once on the real file, by its message."""
    got = times_findings(plant(old, new))
    assert message in got, got


def test_a_second_save_of_the_shard_times_is_named() -> None:
    """Planted: the plan saves what it restored, and so the entry is two jobs'."""
    hand = block(real(), "- name: Hand the shard times to every row")
    save = (
        "      - name: Save them again\n"
        "        uses: actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9\n"
        "        with:\n"
        "          path: ${{ runner.temp }}/shard-times.json\n"
        "          key: shard-times-${{ github.sha }}\n\n"
    )
    both = ["plan: 'Save them again'", f"{TIMES_SAVER}: {TIMES_SAVE}"]
    assert times_findings(plant(hand, hand + save)) == [
        f"the shard times are saved by {both}, not {TIMES_SAVER} once"
    ]


def reads_own_config(job: Job) -> bool:
    """Say whether a job starts mise under the repository's own config (#3594).

    jdx/mise-action does whatever its `install` says: it runs `mise ls`.

    Returns:
        True where a step does.

    """
    return any(
        "jdx/mise-action@" in field(step, "uses") or OWN_MISE.search(field(step, "run"))
        for step in workflow_yaml.steps(job)
    )


def starts_mise(step: Step) -> bool:
    """Say whether a step starts mise, under whichever config.

    Returns:
        True for an install, the canon action's too, and a run of mise's or
        of the belt's.

    """
    uses, run = field(step, "uses"), field(step, "run")
    return (
        "jdx/mise-action@" in uses
        or uses == job_installs.CANON_ACTION
        or bool(re.search(r"\bmise |CANON_PATH", run))
    )


def copy_findings(workflow: str, job_id: str, job: Job) -> list[str]:
    """Hold a job to restoring mise's copy of the canon, or to cloning it.

    Returns:
        One message per breach: an entry the job should not have; and where
        it should, one it does not name and then restore, exactly and on
        every row, between its checkout and the first step that starts mise.

    """
    steps = workflow_yaml.steps(job)
    names = [i for i, s in enumerate(steps) if field(s, "uses") == COPY_ACTION]
    restores = [
        i
        for i, s in enumerate(steps)
        if "actions/cache/restore@" in field(s, "uses")
        and flat(inputs(s).get("path", "")) == COPY_PATH
    ]
    due = workflow in COPIED and (workflow, job_id) not in CLONING
    if not (due and reads_own_config(job)):
        had = names or restores
        return [f"{job_id}: has mise's copy of the canon, and is to clone"] * bool(had)
    if len(names) != 1 or len(restores) != 1:
        return [f"{job_id}: does not name and restore mise's copy of the canon"]
    (name,), (restore,) = names, restores
    checkout = next(
        i for i, s in enumerate(steps) if "actions/checkout@" in field(s, "uses")
    )
    first = next(i for i, step in enumerate(steps) if starts_mise(step))
    out = []
    if not checkout < name < restore < first:
        out.append(f"{job_id}: starts mise before it restores the copy")
    if inputs(steps[restore]) != {"path": COPY_PATH, "key": COPY_KEY}:
        out.append(f"{job_id}: takes another entry than the one it names")
    if field(steps[name], "if") or field(steps[restore], "if"):
        out.append(f"{job_id}: restores the copy on some of its rows")
    return out


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")))
def test_every_job_that_reads_its_own_config_has_the_copy(path: Path) -> None:
    """And no job that signs, publishes or writes a lock (#3594)."""
    jobs = workflow_yaml.jobs(parsed(path.read_text()))
    found = [copy_findings(path.name, job_id, job) for job_id, job in jobs.items()]
    assert [line for lines in found for line in lines] == []


def test_the_jobs_that_have_the_copy_are_these() -> None:
    """The plan, the rows held to the gate's config, a fuzz search, and the rest."""
    has = {
        (workflow, job_id)
        for workflow in COPIED
        for job_id, job in workflow_yaml.jobs(parsed(real(workflow))).items()
        if COPY_ACTION in {field(step, "uses") for step in workflow_yaml.steps(job)}
    }
    assert {workflow for workflow, _ in has} == set(COPIED)
    assert {(CI, "plan"), (CI, "gate"), (CI, "coverage"), (DEEP, "fuzz")} <= has
    clones = {
        (workflow, job_id)
        for workflow, job_id in CLONING
        if reads_own_config(workflow_yaml.jobs(parsed(real(workflow)))[job_id])
    }
    assert clones == CLONING


COPY_NAME = "- name: Name mise's copy of the canon"
COPY_RESTORE = "- name: Restore mise's copy of the canon"


@pytest.mark.parametrize("dropped", [COPY_NAME, COPY_RESTORE])
@pytest.mark.parametrize(
    ("workflow", "job_id"), [(CI, "coverage"), ("repo-records.yml", "links")]
)
def test_a_job_that_drops_the_copy_is_named(
    workflow: str, job_id: str, dropped: str
) -> None:
    """Planted: one of the two steps is gone, and the job clones again."""
    text = job_text(real(workflow), job_id)
    job = workflow_yaml.jobs(parsed(f"jobs:\n{text.replace(block(text, dropped), '')}"))
    assert copy_findings(workflow, job_id, job[job_id]) == [
        f"{job_id}: does not name and restore mise's copy of the canon"
    ]


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (
            f"          key: {COPY_KEY}\n",
            f"          key: {COPY_KEY}\n          restore-keys: mise-includes-\n",
            "takes another entry than the one it names",
        ),
        (
            f"      {COPY_RESTORE}\n",
            f"      {COPY_RESTORE}\n        if: ${{{{ matrix.first }}}}\n",
            "restores the copy on some of its rows",
        ),
        (
            "      # Before any step that starts mise (#3594).\n",
            "      - name: Early\n        run: mise ls\n\n",
            "starts mise before it restores the copy",
        ),
    ],
    ids=["a fallback", "a condition", "mise first"],
)
def test_a_copy_restored_otherwise_is_named(old: str, new: str, message: str) -> None:
    """Planted: each property broken once in a job of the gate."""
    text = job_text(real(), "pgrx")
    assert old in text
    job = workflow_yaml.jobs(parsed(f"jobs:\n{text.replace(old, new, 1)}"))["pgrx"]
    assert copy_findings(CI, "pgrx", job) == [f"pgrx: {message}"]


@pytest.mark.parametrize(
    ("workflow", "job_id"), [("publish.yml", "sbom"), *sorted(CLONING)]
)
def test_a_copy_where_a_job_is_to_clone_is_named(workflow: str, job_id: str) -> None:
    """Planted: a job that publishes, or whose locks are committed, has it."""
    job = workflow_yaml.jobs(parsed(real(workflow)))[job_id]
    planted = job_installs.appended(job, {"uses": COPY_ACTION})
    assert copy_findings(workflow, job_id, planted) == [
        f"{job_id}: has mise's copy of the canon, and is to clone"
    ]


def test_the_gate_saves_the_copy_once_its_tasks_have_run() -> None:
    """On a push that missed, and nowhere else; what it keeps, every run holds."""
    saves = [
        (path.name, job_id, i)
        for path in WORKFLOWS.glob("*.yml")
        for job_id, job in workflow_yaml.jobs(parsed(path.read_text())).items()
        for i, step in enumerate(workflow_yaml.steps(job))
        if "actions/cache/save@" in field(step, "uses")
        and flat(inputs(step).get("path", "")) == COPY_PATH
    ]
    ((workflow, job_id, at),) = saves
    assert (workflow, job_id) == (CI, "gate")
    steps = workflow_yaml.steps(workflow_yaml.jobs(parsed(real()))["gate"])
    ids = [field(step, "id") for step in steps]
    held = ids.index("includes-kept")
    assert ids.index("includes-cache") < ids.index("gate") < held < at
    assert field(steps[held], "if") == "${{ matrix.first }}"
    assert table(steps[held], "env") == {"DIRECTORIES": COPY_PATH}
    assert field(steps[held], "run") == "mise run belt -- gate-cache-key includes"
    assert flat(field(steps[at], "if")) == (
        "${{ env.ORG_GATE_CACHE_SAVE == 'true'"
        " && steps.includes-cache.outputs.cache-hit != 'true'"
        " && steps.includes-kept.outputs.kept == 'true' }}"
    )
    assert inputs(steps[at]) == {"path": COPY_PATH, "key": COPY_SAVED_KEY}


@pytest.mark.parametrize("crate", [True, False], ids=["a crate", "no crate"])
def test_every_platform_has_a_row_that_saves_the_copy(
    tmp_path: Path,
    track: support.Track,
    monkeypatch: pytest.MonkeyPatch,
    *,
    crate: bool,
) -> None:
    """A packed test task leaves the `gate` job, and clippy's row stays (#3384)."""
    platforms = ["linux-x64", "linux-arm64", "macos-arm64", "windows-x64"]
    files = {
        "mise.toml": '[tasks.test]\nrun = "x"\n',
        "mise.lock": "",
        gate_table.FILE: f"platforms = {platforms}\n",
    }
    if crate:
        files["Cargo.toml"] = '[package]\nname = "x"\n'
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    track(tmp_path)
    monkeypatch.chdir(tmp_path)
    rows = gate_shard.plan(
        gate_shard.load(),
        "[test]\ntest = 2\n",
        tracked.tracked(root=tmp_path),
        tmp_path,
    )
    saving = {row["platform"] for row in rows if row["job"] == "legs" and row["first"]}
    assert saving == set(platforms)


def copy_action() -> Step:
    """Read the one step of the action that names the entry.

    Returns:
        The step.

    """
    path = CANON / ".github" / "actions" / "mise-includes" / "action.yml"
    runs = decoded.as_object(workflow_yaml.document(path)["runs"], "runs")
    (step,) = workflow_yaml.steps(runs)
    return step


def test_the_key_of_the_copy_names_the_system_and_the_mise_configs() -> None:
    """Every config that can include the canon, the commit in it (#3594)."""
    step = copy_action()
    assert table(step, "env") == {
        "KEY": (
            "mise-includes-${{ runner.os }}-${{ runner.arch }}-${{"
            " hashFiles('mise.toml', 'mise.*.toml', '.config/mise/**') }}"
        )
    }
    assert "uses" not in step


def named(out: Path, **given: str) -> str:
    """Run the action's one step.

    Returns:
        What it wrote to its outputs, `out`.

    """
    env = {"PATH": os.environ["PATH"], "KEY": "a-key", "GITHUB_OUTPUT": str(out)}
    script = field(copy_action(), "run")
    subprocess.run(["bash", "-c", script], env=env | given, check=True)
    return out.read_text()


CYGPATH = '#!/bin/sh\n[ "$1" = --mixed ] && echo "C:/short$2"\n'


@pytest.mark.parametrize(
    ("system", "directory"),
    [
        ("Linux", "/home/me/.cache/mise"),
        ("macOS", "/home/me/Library/Caches/mise"),
        ("Windows", "C:/short/temp/mise"),
    ],
)
def test_the_path_of_the_copy_is_mises_default_for_the_system(
    system: str, directory: str, tmp_path: Path, store: standins.Store
) -> None:
    """The two directories mise keeps what it fetched in, and the key."""
    store.plant(tmp_path / "cygpath", CYGPATH)
    written = named(
        tmp_path / "out",
        PATH=f"{tmp_path}:{os.environ['PATH']}",
        HOME="/home/me",
        TEMP="/temp",
        RUNNER_OS=system,
    )
    assert written == (
        "key=a-key\npath<<DIRECTORIES\n"
        f"{directory}/config-includes\n{directory}/remote-git-tasks-cache\n"
        "DIRECTORIES\n"
    )


def test_the_pinned_mise_keeps_what_it_fetches_where_the_action_says(
    tmp_path: Path, track: support.Track
) -> None:
    """A name mise no longer uses is red with the pin that moves mise (#3820).

    A repository's config takes a file and the tasks from the canon's address,
    which git reads from a scratch repository.
    """
    canon, repo, cache = (tmp_path / name for name in ("canon", "repo", "cache"))
    address = f"https://github.com/{identity.repository()}.git"
    env = support.environment(
        tmp_path / "home",
        GIT_CONFIG_COUNT="1",
        GIT_CONFIG_KEY_0=f"url.file://{canon}.insteadOf",
        GIT_CONFIG_VALUE_0=address,
        MISE_CACHE_DIR=str(cache),
        MISE_TRUSTED_CONFIG_PATHS=str(tmp_path),
        MISE_YES="1",
    )

    def run(tree: Path, *command: str) -> str:
        done = subprocess.run(
            command, cwd=tree, env=env, capture_output=True, text=True
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    task = canon / "mise" / "tasks" / "hello"
    task.parent.mkdir(parents=True)
    task.write_text('#!/usr/bin/env bash\necho "${INCLUDED}"\n')
    task.chmod(0o755)
    (canon / "base.toml").write_text('[env]\nINCLUDED = "from the canon"\n')
    track(canon)
    run(canon, "git", "commit", "-q", "--no-gpg-sign", "-m", "planted")
    at = run(canon, "git", "rev-parse", "HEAD").strip()
    repo.mkdir()
    (repo / "mise.toml").write_text(
        f'include = ["git::{address}//base.toml?ref={at}"]\n'
        "[settings]\nexperimental = true\n"
        f'[task_config]\nincludes = ["git::{address}//mise/tasks?ref={at}"]\n'
    )
    assert run(repo, support.tool("mise"), "run", "hello") == "from the canon\n"
    written = named(tmp_path / "out", HOME="/home/me", RUNNER_OS="Linux")
    names = [PurePosixPath(p).name for p in dict(read_back(written))["path"].split()]
    assert names
    assert [name for name in names if not (cache / name).is_dir()] == []


# The entries a push replaced: the step after each save, which deletes its own
# (#3951), and the job that deletes the rest (#3908).
PRUNER = "cache-prune"
PRUNE_IF = f"${{{{ always() && {SAVE.removeprefix('${{ ')}"
PRUNE_HOLDS = {"actions": "write", "contents": "read"}
PRUNE_RUN = 'python -I "${CANON_PATH:?}" gate-cache-prune'
LOCAL_CALL = "$/.github/workflows/"
# The delete after a save, where the belt comes through mise and where it is the
# canon's tree.
DELETE_RUNS = {
    'mise run belt -- gate-cache-prune "${SAVED}"',
    f'{PRUNE_RUN} "${{SAVED}}"',
}
# The one other step given the token: it reads the pull request's head, in a row
# whose mise is held to the canon's config.
QUEUE_HEAD = "A merge group is the pull request's current head"
GRANT = "    permissions:\n      actions: write\n      contents: read\n"


def saves_any(job: Job) -> bool:
    """Say whether a job writes a cache, itself or in the workflow it calls.

    Returns:
        True where one of its steps saves an entry.

    """
    called = field(job, "uses")
    if called.startswith(LOCAL_CALL):
        jobs = workflow_yaml.jobs(parsed(real(called.removeprefix(LOCAL_CALL))))
        return any(map(saves_any, jobs.values()))
    return any(writes(step) for step in workflow_yaml.steps(job))


def holds(document: dict[str, object], job: Job) -> dict[str, str]:
    """Read what a job may do: its own block, or the workflow's where it has none.

    Returns:
        Each scope it holds, and how.

    """
    return table(job if "permissions" in job else document, "permissions")


def deletes(step: Step) -> bool:
    """Say whether a step deletes what the key it is given replaced.

    Returns:
        True for the command, in either way a job has the belt.

    """
    return field(step, "run") in DELETE_RUNS


def given_token(given: Mapping[str, object]) -> bool:
    """Say whether a step, or an `env`, names the job's token.

    Returns:
        True where any value under it does.

    """
    return any(token in str(given) for token in JOB_TOKENS)


def delete_step_findings(job_id: str, job: Job) -> list[str]:
    """Hold each save of a job to its delete, and the token to those steps.

    Returns:
        One message per save whose next step is not its delete, and per other
        step that is given the token.

    """
    out = []
    after: list[int] = []
    steps = workflow_yaml.steps(job)
    for at, step in enumerate(steps):
        where = f"{job_id}: '{field(step, 'name') or '?'}'"
        if writes(step) == "save":
            (following,) = steps[at + 1 : at + 2] or [{}]
            if not deletes(following):
                out.append(f"{where} is followed by no delete of what it replaced")
                continue
            after.append(at + 1)
            if flat(field(following, "if")) != flat(field(step, "if")):
                out.append(f"{where} is followed by a delete on another condition")
            if table(following, "env").get("SAVED") != inputs(step)["key"]:
                out.append(f"{where} is followed by a delete with another key")
        elif (
            at not in after
            and given_token(step)
            and (job_id, field(step, "name")) != ("gate", QUEUE_HEAD)
        ):
            out.append(f"{where} is given the job's token")
    return out


def delete_findings(text: str) -> list[str]:
    """Hold every save to the delete of what it replaced (#3951).

    Returns:
        One message per breach of `delete_step_findings`, per job that may
        write to the caches' API and saves nothing, or saves and may not, per
        install of a job that saves that takes the token (its default), and per
        `env` that gives it to more than a step.

    """
    document = parsed(text)
    out = []
    if given_token(table(document, "env")):
        out.append("every job is given the token")
    for job_id, job in workflow_yaml.jobs(document).items():
        if job_id == PRUNER:
            continue
        may = holds(document, job).get("actions") == "write"
        if may and not saves_any(job):
            out.append(f"{job_id}: holds actions: write and saves nothing")
        if saves_any(job) and not may:
            out.append(f"{job_id}: saves an entry and does not hold actions: write")
        if saves_any(job):
            out.extend(
                f"{job_id}: '{field(step, 'name')}' takes the job's token by default"
                for step in workflow_yaml.steps(job)
                if "jdx/mise-action@" in field(step, "uses")
                and inputs(step).get("github_token") != ""
            )
        if given_token(table(job, "env")):
            out.append(f"{job_id}: every step is given the token")
        out.extend(delete_step_findings(job_id, job))
    return out


def prune_findings(text: str) -> list[str]:
    """Hold the job that deletes what a push replaced (#3908).

    Returns:
        One message per breach in when it runs, what it waits for, what it
        holds and what it runs.

    """
    jobs = workflow_yaml.jobs(parsed(text))
    if PRUNER not in jobs:
        return [f"{PRUNER}: no such job"]
    out = []
    job = jobs[PRUNER]
    if flat(field(job, "if")) != PRUNE_IF:
        out.append(f"{PRUNER}: does not run on {PRUNE_IF}")
    needs = {
        decoded.as_str(each, "a job needed")
        for each in decoded.as_array(job["needs"], "needs")
    }
    out.extend(
        f"{PRUNER}: does not wait for {job_id}, which saves an entry"
        for job_id, other in jobs.items()
        if saves_any(other) and job_id not in needs
    )
    if table(job, "permissions") != PRUNE_HOLDS:
        out.append(f"{PRUNER}: holds other permissions than {PRUNE_HOLDS}")
    ran = [
        field(step, "run") or field(step, "uses") for step in workflow_yaml.steps(job)
    ]
    if ran != ["$/.github/actions/canon", PRUNE_RUN]:
        out.append(f"{PRUNER}: runs more than the canon's own command")
    return out


def test_the_push_deletes_what_it_replaced() -> None:
    """After every job that saves, by the canon's own code, with the one grant."""
    assert prune_findings(real()) == NONE
    job = workflow_yaml.jobs(parsed(real()))[PRUNER]
    assert field(job, "name") == "gate (cache prune)"
    assert "timeout-minutes" in job


@pytest.mark.parametrize("workflow", [CI, PLATFORM])
def test_each_save_deletes_what_it_replaced(workflow: str) -> None:
    """In the next step, with the token, in a job that may (#3951)."""
    assert delete_findings(real(workflow)) == NONE


@pytest.mark.parametrize(
    ("workflow", "job_id"), [(CI, "rust-mutants"), (PLATFORM, "shards")]
)
def test_a_job_that_saves_nothing_and_may_delete_is_named(
    workflow: str, job_id: str
) -> None:
    """Planted: a pull request's code beside a grant it has no use for."""
    job = job_text(real(workflow), job_id)
    held = job.replace("    steps:\n", f"{GRANT}    steps:\n", 1)
    assert held != job
    assert delete_findings(plant(job, held, workflow)) == [
        f"{job_id}: holds actions: write and saves nothing"
    ]


@pytest.mark.parametrize(
    ("workflow", "job_id"), [(CI, "gate"), (CI, "test-platform"), (PLATFORM, PACKED)]
)
def test_a_job_that_saves_and_may_not_delete_is_named(
    workflow: str, job_id: str
) -> None:
    """Planted: the grant gone, from a job that saves and from a call of one."""
    job = job_text(real(workflow), job_id)
    bare = re.sub(r"      actions: write .*\n", "", job)
    assert bare != job
    assert delete_findings(plant(job, bare, workflow)) == [
        f"{job_id}: saves an entry and does not hold actions: write"
    ]


def test_a_workflow_that_lets_every_job_delete_entries_is_named() -> None:
    """Planted: the grant at the top, which each job with no block of its own takes."""
    top = "\npermissions:\n"
    jobs = workflow_yaml.jobs(parsed(real()))
    taking = [job_id for job_id, job in jobs.items() if "permissions" not in job]
    assert {"rust-mutants", "python-mutants"} <= set(taking)
    assert delete_findings(plant(top, f"{top}  actions: write\n")) == [
        f"{job_id}: holds actions: write and saves nothing" for job_id in taking
    ]


def deletion(job_id: str, entry: str) -> str:
    """Cut the delete after one save out of the real ci.yml.

    Returns:
        The step's text.

    """
    return block(job_text(real(), job_id), f"- name: Delete the entry {entry} replaced")


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (None, "", "is followed by no delete of what it replaced"),
        (
            "env.ORG_GATE_CACHE_SAVE == 'true' && ",
            "",
            "is followed by a delete on another condition",
        ),
        (
            "SAVED: ${{ steps.go-cache.",
            "SAVED: partial-${{ steps.go-cache.",
            "is followed by a delete with another key",
        ),
        (
            'gate-cache-prune "${SAVED}"',
            "gate-cache-prune",
            "is followed by no delete of what it replaced",
        ),
    ],
    ids=["none", "a condition", "a key", "every key"],
)
def test_a_save_whose_delete_is_otherwise_is_named(
    old: str | None, new: str, message: str
) -> None:
    """Planted: each property of the step after a save, broken once."""
    step = deletion("gate", "the Go caches")
    text = plant(step, new if old is None else step.replace(old, new, 1))
    assert text != real()
    assert f"gate: {GO_SAVE} {message}" in delete_findings(text)


def test_a_delete_apart_from_its_save_is_named() -> None:
    """Planted: a step between the two, which the entry and its old one outlive."""
    step = deletion("gate", "the Go caches")
    between = "      - name: Wait\n        run: sleep 600\n\n"
    assert delete_findings(plant(step, between + step)) == [
        f"gate: {GO_SAVE} is followed by no delete of what it replaced",
        f"gate: {GO_DELETE} is given the job's token",
    ]


@pytest.mark.parametrize("token", JOB_TOKENS)
def test_a_task_given_the_token_is_named(token: str) -> None:
    """Planted: on the step that runs the repository's tasks."""
    env = "          LEG: ${{ matrix.leg }}\n"
    text = plant(env, f"{env}          GH_TOKEN: ${{{{ {token} }}}}\n")
    assert delete_findings(text) == ["gate: 'Run the gate' is given the job's token"]


@pytest.mark.parametrize(
    ("workflow", "job_id"),
    [
        (CI, "gate"),
        (CI, "pgrx"),
        (CI, BUILD_SAVER),
        (CI, "go-mutants-build"),
        (CI, KEPT_SAVER),
        (PLATFORM, PACKED),
    ],
)
def test_an_install_that_takes_the_token_is_named(workflow: str, job_id: str) -> None:
    """Planted: the action's default, which a pull request's mise config could read."""
    job = job_text(real(workflow), job_id)
    bare = job.replace('          github_token: ""\n', "")
    (got,) = delete_findings(plant(job, bare, workflow))
    assert got.startswith(f"{job_id}: 'Install mise and the belt's Python")
    assert got.endswith("' takes the job's token by default")


def test_the_queues_step_is_given_the_token_in_its_own_job_alone() -> None:
    """Planted: a step of that name in another job that saves."""
    job = job_text(real(), "pgrx")
    step = block(job_text(real(), "gate"), f"- name: {QUEUE_HEAD}")
    moved = job.replace("    steps:\n", f"    steps:\n{step}", 1)
    assert delete_findings(plant(job, moved)) == [
        f"pgrx: '{QUEUE_HEAD}' is given the job's token"
    ]


def test_a_token_every_step_is_given_is_named() -> None:
    """Planted: in the environment of the job, and of the workflow."""
    job = job_text(real(), "gate")
    env = "    env:\n"
    given = job.replace(env, f"{env}      GH_TOKEN: ${{{{ github.token }}}}\n", 1)
    assert delete_findings(plant(job, given)) == ["gate: every step is given the token"]
    top = "\nenv:\n"
    text = plant(top, f"{top}  GH_TOKEN: ${{{{ github.token }}}}\n")
    assert delete_findings(text) == ["every job is given the token"]


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("always() && github", "github", "does not run on"),
        ("== 'push'", "!= 'pull_request'", "does not run on"),
        ("      - pgrx\n", "", "does not wait for pgrx, which saves an entry"),
        (
            "      - test-platform\n",
            "",
            "does not wait for test-platform, which saves an entry",
        ),
        (
            "      contents: read",
            "      contents: write",
            f"holds other permissions than {PRUNE_HOLDS}",
        ),
        (
            f"        run: {PRUNE_RUN}\n",
            f"        run: {PRUNE_RUN}\n\n      - run: mise run test\n",
            "runs more than the canon's own command",
        ),
    ],
    ids=["a red gate", "a queue", "a job", "a called workflow", "a grant", "a task"],
)
def test_a_prune_that_is_otherwise_is_named(old: str, new: str, message: str) -> None:
    """Planted: each property of the job, broken once."""
    job = job_text(real(), PRUNER)
    assert old in job
    (got,) = prune_findings(plant(job, job.replace(old, new, 1)))
    assert got.startswith(f"{PRUNER}: {message}")


def test_a_gate_without_its_prune_is_named() -> None:
    """Planted: the job gone, so nothing is ever deleted."""
    job = job_text(real(), PRUNER)
    assert prune_findings(plant(job, "")) == [f"{PRUNER}: no such job"]
