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
  part of their own key's build and to nothing else (#3421): what a row
  that ended red or was cut off had built, saved as `partial-<key>` by a
  step of its own. An entry is written once for its key, so the save of
  the whole never runs in such a row, and a part never takes its key;
- every restore is paired with a save of the same paths under the
  restore's own primary key, in the gate's own jobs (CACHE_JOBS), but for
  three entries more jobs restore than save;
- the gate's tool cache is named and then restored by the same two steps
  (#3115, #3124), before the install, in every job whose install names no
  list, and so installs the whole toolset (#3158), each with rustup's
  home set inside it first (#1165); the `gate` job alone saves it, after
  it installs the lazy mutation tools its key names;
- the test leg's Go caches are restored by Go's mutation jobs, which
  never save them (#3158);
- the build cargo-mutants starts from is saved by the job that makes it
  (BUILD_SAVER) alone, which takes no fallback, and restored by the Rust
  mutation jobs of both workflows (#3370);
- in the gate's matrix (#1740), the lint and test legs each keep their
  own cargo and Go caches, keyed by leg, and the test leg alone saves
  the tool cache every leg restores;
- every cargo cache in every workflow names the compiler that fills it
  (#1864): its key and fallback prefix carry the `rustc -vV` digest,
  from a step after the job's install; and its key ends in the digest
  of every other input that decides its contents (#2045), which the
  fallback prefix never carries;
- every restore of a cargo `target`, in every workflow, is followed at
  once by the step that makes the checkout newer than what it restored
  (#3389).

The shard times (#2664) keep a standing of their own, the one named
exception to the fallback above (ruled 2026-12-08): one small entry per
push to the default branch, `shard-times-<sha>`, which the plan job finds
once and every row restores exactly, so every shard deals by the same
times. Each push saves under its own commit, so the default branch never
has an exact hit, and its fallback must be unconditional: conditioned on
ORG_GATE_CACHE_FALLBACK, false there, the plan would deal by count and
the merge would lose every skipped or cached unit's stored time. They are
held by their own rows below, not the pairing above: the save is the
`shard-times` job's, under its commit, and that job runs on every push to
the default branch, whether or not a leg is split (#3466); the plan's
lookup and that job's restore fall back to the newest entry on
every ref; every gate row restores the plan's one entry, exactly.

What the cached lints found (#3462) keeps the fallback's rule. Its entry is
written by the job that saves the shard times, which joins every lint row's
results, so no job both restores it and saves it, and one row of its own
holds the two steps instead of the pairing above.

The planted rows each break one property on the real file and assert the
message that names it.
"""

import re
from itertools import pairwise
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

import pytest

from belt import workflow_yaml
from tests.repo import support as repo_support
from tests.repo.release import test_job_installs as job_installs
from tests.repo.release.test_job_installs import Job, Step, field, inputs, parsed, table

if TYPE_CHECKING:
    from pathlib import Path

CANON = repo_support.CANON
WORKFLOWS = CANON / ".github" / "workflows"
CI = "ci.yml"
WEEKLY = "repo-mutants.yml"


# The jobs #1406 names, less the coverage upload, which installs and
# builds nothing since #1528. A cache of its own anywhere else is a new
# cache, and the design conditions say no release, publish or continuous
# job gains one. The shard times' steps are held by rows of their own.
CACHE_JOBS = {"gate", "pgrx"}
# The step that puts rustup's home where the cache holds it (#1165).
KEEP = "Keep the Rust toolchains inside the tool cache"
# What names the gate's tool cache; the pgrx legs name one of their own.
TOOL_NAME = (
    '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" gate-cache-key tool mise-v3 .org-canon'
)
# The test leg's Go entry, as Go's mutation jobs name it (#3158): the
# gate's own key, under the slot the plan names for them.
TEST_GO = re.compile(
    r"^gate-go-v2-(?P<slot>\$\{\{ needs\.(?:plan|adoption)\.outputs\.test-slot \}\})-"
)
# The build cargo-mutants starts from, and the one job that saves it (#3370).
BUILD = "mutants-cargo-"
BUILD_SAVER = "rust-mutants-build"
# A workflow with nothing to report.
NONE: list[str] = []

# The shard times' file (#2664), the one key every row restores, and the
# lookup the plan and the job that saves them make: a key that never exists, and
# the fallback to the newest entry, on every ref.
TIMES_PATH = "/shard-times.json"
TIMES_KEY = "${{ needs.plan.outputs.shard-times }}"
TIMES_NEWEST = "shard-times-none"
TIMES_FALLBACK = "shard-times-"
# The one job that saves them.
TIMES_SAVER = "shard-times"

# Where mise keeps what the cached lints found (#3462), and its entry.
RESULTS_PATH = "~/.cache/mise/task-artifacts"
RESULTS_KEY = "lint-results-${{ runner.os }}-${{ runner.arch }}-${{ github.sha }}"

DEFAULT_REF = "format('refs/heads/{0}', github.event.repository.default_branch)"
SAVE = f"${{{{ github.event_name == 'push' && github.ref == {DEFAULT_REF} }}}}"
FALLBACK = f"${{{{ github.ref != {DEFAULT_REF} }}}}"

SAVE_IF = re.compile(
    r"^\$\{\{ env\.ORG_GATE_CACHE_SAVE == 'true' && (?P<rest>.*) \}\}$"
)
# A restore's fallback: a prefix off the default branch, and on it nothing,
# or the part of its own key's build (#3421).
FALLBACK_KEYS = re.compile(
    r"^\$\{\{ env\.ORG_GATE_CACHE_FALLBACK == 'true' && (?P<prefix>.+?)"
    r" \|\| (?:''|(?P<part>format\('partial-.+\))) \}\}$"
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

    ci.yml's two: the weekly run writes no cache, and has the fallback's.

    Returns:
        One message per predicate that is not the decided one.

    """
    env = {k: flat(v) for k, v in table(document, "env").items()}
    out = []
    if workflow == CI and env.get("ORG_GATE_CACHE_SAVE") != SAVE:
        out.append(f"ORG_GATE_CACHE_SAVE is not {SAVE}")
    if env.get("ORG_GATE_CACHE_FALLBACK") != FALLBACK:
        out.append(f"ORG_GATE_CACHE_FALLBACK is not {FALLBACK}")
    return out


def tool_restores(job: Job) -> list[int]:
    """Find where a job restores the gate's tool cache.

    Returns:
        The place among the job's steps of each restore keyed by an
        earlier step that names that cache.

    """
    out = []
    keys = set()
    for i, step in enumerate(workflow_yaml.steps(job)):
        if field(step, "run") == TOOL_NAME:
            keys.add(f"${{{{ steps.{field(step, 'id')}.outputs.key }}}}")
        if (
            "actions/cache/restore@" in field(step, "uses")
            and inputs(step).get("key") in keys
        ):
            out.append(i)
    return out


def shared(job: Job) -> dict[int, str]:
    """Find the restores of an entry more jobs restore than save.

    Returns:
        Each one's place among the job's steps, and its entry: `tools`
        for the gate's tool cache, `go` for the test leg's Go caches,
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


def installs_everything(job: Job) -> bool:
    """Say whether a job installs the whole toolset (#3158).

    Returns:
        True where its mise-action step names no `install_args`.

    """
    return any(
        "install_args" not in inputs(step) for step in job_installs.mise_steps(job)
    )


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


def tool_cache_findings(jobs: dict[str, Job]) -> list[str]:
    """Hold every whole install to the gate's tool cache (#3115, #3158).

    Returns:
        One message per job that installs the whole toolset and does not
        restore it, or restores it and does not; per restore before
        rustup's home is set, or after the install; and per job but the
        gate that saves it, or the gate where it does not.

    """
    out = []
    for job_id, job in jobs.items():
        steps = workflow_yaml.steps(job)
        at = tool_restores(job)
        if bool(at) != installs_everything(job):
            out.append(
                f"{job_id}: installs the whole toolset without its cache, or"
                " restores that cache and does not"
            )
        for i in at:
            if KEEP not in [field(s, "name") for s in steps[:i]]:
                out.append(
                    f"{job_id}: restores the tool cache before its toolchains' home"
                    " is set"
                )
            if any("jdx/mise-action@" in field(s, "uses") for s in steps[:i]):
                out.append(f"{job_id}: restores the tool cache after its install")
        keys = {
            f"${{{{ steps.{field(steps[i], 'id')}.outputs.cache-primary-key }}}}"
            for i in at
        }
        saved = [s for s in steps if "actions/cache/save@" in field(s, "uses")]
        if any(inputs(s).get("key") in keys for s in saved) != (job_id == "gate"):
            out.append(f"{job_id}: saves the tool cache, or does not, unlike the gate")
    return out


def times(step: Step) -> bool:
    """Say whether a step is a shard-times cache step (#2664).

    Returns:
        True for a cache step over the shard times' file.

    """
    return flat(inputs(step).get("path", "")).endswith(TIMES_PATH)


def apart(step: Step) -> bool:
    """Say whether a step's entry is held apart from the job's own caches.

    Returns:
        True for a cache step over the shard times (`times_findings` holds
        them) or over what the cached lints found (a row of its own does).

    """
    return times(step) or flat(inputs(step).get("path", "")) == RESULTS_PATH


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
            if workflow != CI and writes(step) == "save":
                out.append(
                    f"{job_id}: '{field(step, 'name') or '?'}' saves a cache, which"
                    " ci.yml's push alone does"
                )
        out.extend(pair_findings(job_id, job))
    out.extend(tool_cache_findings(workflow_yaml.jobs(document)))
    out.extend(entry_findings(workflow_yaml.jobs(document)))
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
    "        if: >-\n"
    "          ${{ env.ORG_GATE_CACHE_SAVE == 'true' && matrix.leg == 'test'\n"
    "          && matrix.shard == 1"
    " && steps.tool-cache.outputs.cache-hit != 'true' }}\n"
)
GO_KEYS = (
    "restore-keys: >-\n"
    "            ${{ env.ORG_GATE_CACHE_FALLBACK == 'true'\n"
    "            && format('gate-go-v2-{0}-{1}-', matrix.slot, runner.os)\n"
    "            || format('partial-gate-go-v2-{0}-{1}-{2}', matrix.slot,"
    " runner.os, hashFiles('go.sum')) }}"
)
TOOL_KEYS = (
    "          restore-keys: ${{ env.ORG_GATE_CACHE_FALLBACK == 'true'"
    " && steps.tool-key.outputs.prefix || '' }}\n"
)
GO_SAVE_KEY = "          key: ${{ steps.go-cache.outputs.cache-primary-key }}\n"
TOOL_SAVE = "'Save the tool cache (default branch only)'"
TOOL_RESTORE = "'Restore the tool cache (unsigned gate only)'"
GO_SAVE = "'Save the Go caches (default branch only)'"
GO_RESTORE = "'Restore the Go caches (unsigned gate only)'"
EVERY_REF = "writes a cache from every ref"


# The tree's workflows conform, and their caches are where #1406 says.
@pytest.mark.parametrize("workflow", [CI, WEEKLY])
def test_the_real_workflow_conforms(workflow: str) -> None:
    """No breach in the gate, nor in the weekly mutation run (#3158)."""
    assert findings(real(workflow), workflow) == NONE


@pytest.mark.parametrize("job_id", sorted(CACHE_JOBS))
def test_every_job_has_its_caches(job_id: str) -> None:
    """Each job of CACHE_JOBS restores and saves its tool cache."""
    names = job_installs.names(workflow_yaml.jobs(parsed(real()))[job_id])
    assert TOOL_RESTORE.strip("'") in names
    assert TOOL_SAVE.strip("'") in names


@pytest.mark.parametrize("workflow", [CI, WEEKLY])
def test_every_whole_install_that_loses_its_cache_is_named(workflow: str) -> None:
    """The real file, one job at a time without its two steps (#3158).

    No list names a job: the rule finds each by its install.
    """
    cut = 0
    for job_id, job in workflow_yaml.jobs(parsed(real(workflow))).items():
        if not installs_everything(job):
            continue
        whole = job_text(real(workflow), job_id)
        without = whole
        for step in ("- name: Name the tool cache", "- name: Restore the tool cache"):
            without = without.replace(block(without, step), "")
        got = findings(plant(whole, without, workflow), workflow)
        assert any(
            g.startswith(f"{job_id}: installs the whole toolset without its cache")
            for g in got
        ), (job_id, got)
        cut += 1
    assert cut


NAMES_TOOLS = (
    "      # The `gate` job's name for it, so the entry its test leg saved.\n"
    "      - name: Name the tool cache\n"
    "        id: tool-key\n"
    f"        run: '{TOOL_NAME}'\n\n"
)
KEEPS_TOOLCHAINS = (
    "      # Same placement as the `gate` job's, for the same reason (#1165).\n"
    f"      - name: {KEEP}\n"
    "        env:\n"
    "          TOOLS: ${{ steps.tool-key.outputs.dir }}\n"
    '        run: echo "MISE_RUSTUP_HOME=${TOOLS}/rustup" >> "${GITHUB_ENV}"\n\n'
)


def restores_tools() -> str:
    """Cut the coverage job's restore of the tool cache from ci.yml.

    Returns:
        The step and its comment, at whatever commit the file pins.

    """
    return block(
        job_text(real(), "coverage"),
        "- name: Restore the tool cache (unsigned gate only)",
    )


def installs_tools() -> str:
    """Cut the coverage job's install, the step after that restore.

    Returns:
        The step, at whatever commit and version the file pins.

    """
    steps = blocks(job_text(real(), "coverage"))
    step = steps[steps.index(restores_tools()) + 1]
    assert "- name: Install mise and the pinned toolchain\n" in step
    return step


def test_a_job_that_drops_the_tool_cache_is_named() -> None:
    """Planted: the first job after the gate to restore it does not."""
    assert_named(
        plant(restores_tools(), ""),
        "coverage: installs the whole toolset without its cache",
    )


def test_a_tool_cache_restored_before_it_is_named_is_no_restore_of_it() -> None:
    """Planted: the restore's key is a step's that has not run."""
    assert_named(
        plant(
            NAMES_TOOLS + KEEPS_TOOLCHAINS + restores_tools(),
            restores_tools() + NAMES_TOOLS + KEEPS_TOOLCHAINS,
        ),
        "coverage: installs the whole toolset without its cache",
    )


def test_a_tool_cache_restored_after_the_install_is_named() -> None:
    """Planted: the install fetched every tool already."""
    assert_named(
        plant(restores_tools() + installs_tools(), installs_tools() + restores_tools()),
        "coverage: restores the tool cache after its install",
    )


def test_a_tool_cache_whose_toolchains_are_looked_for_elsewhere_is_named() -> None:
    """Planted: rustup's home is not the one the cache holds (#1165)."""
    assert_named(
        plant(NAMES_TOOLS + KEEPS_TOOLCHAINS, NAMES_TOOLS),
        "coverage: restores the tool cache before its toolchains' home is set",
    )


def test_a_second_save_of_the_tool_cache_is_named() -> None:
    """Planted: a job but the gate saves what it restored."""
    save = (
        "      - name: Save the tool cache (default branch only)\n"
        "        if: ${{ env.ORG_GATE_CACHE_SAVE == 'true' && always() }}\n"
        "        uses: actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9\n"
        "        with:\n"
        "          path: ${{ steps.tool-key.outputs.dir }}\n"
        "          key: ${{ steps.tool-cache.outputs.cache-primary-key }}\n\n"
    )
    assert_named(
        plant(restores_tools(), restores_tools() + save),
        "coverage: saves the tool cache, or does not, unlike the gate",
    )


def test_a_job_that_restores_the_tool_cache_and_installs_a_list_is_named() -> None:
    """Planted: a list's job would pay for every tool it does not install."""
    whole = restores_tools() + installs_tools()
    listed = whole.replace(
        "          cache: false\n",
        "          cache: false\n          install_args: jq\n",
    )
    assert_named(plant(whole, listed), "coverage: installs the whole toolset without")


LAZY = "Install the lazy mutation tools the cache is named for"


def test_the_saver_installs_the_mutation_tools_the_key_names() -> None:
    """Right before the save, on its condition, by the key's own list (#3158)."""
    steps = workflow_yaml.steps(workflow_yaml.jobs(parsed(real()))["gate"])
    (at,) = [i for i, s in enumerate(steps) if field(s, "name") == LAZY]
    install, save = steps[at], steps[at + 1]
    assert field(save, "name") == TOOL_SAVE.strip("'")
    tools = "steps.tool-key.outputs.mutation-tools"
    assert flat(field(install, "if")) == flat(field(save, "if")).replace(
        " }}", f" && {tools} != '' }}}}"
    )
    assert table(install, "env") == {"TOOLS": f"${{{{ {tools} }}}}"}
    assert field(install, "run") == 'xargs mise install <<< "${TOOLS}"'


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

    The gate's alone takes a part on the default branch (#3421): these
    restore the whole or build clean there.
    """
    gate = workflow_yaml.steps(workflow_yaml.jobs(parsed(real()))["gate"])
    (own,) = [s for s in gate if field(s, "id") == "go-cache"]
    job = workflow_yaml.jobs(parsed(real(workflow)))[job_id]
    ((at, _),) = [e for e in shared(job).items() if e[1] == "go"]
    step = workflow_yaml.steps(job)[at]
    slot = TEST_GO.match(inputs(step)["key"])
    assert slot is not None
    named = slot["slot"].removeprefix("${{ ").removesuffix(" }}")
    whole = re.compile(r"\|\| format\('partial-.+\) \}\}$")
    assert {k: flat(v) for k, v in inputs(step).items()} == {
        k: whole.sub("|| '' }}", flat(v)).replace("matrix.slot", named)
        for k, v in inputs(own).items()
    }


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
    restore, _fresh, make, save = workflow_yaml.steps(job)[-4:]
    assert restore == build_step(CI, BUILD_SAVER)
    missed = f"steps.{field(restore, 'id')}.outputs.cache-hit != 'true'"
    assert field(make, "if") == f"${{{{ {missed} }}}}"
    assert field(make, "run") == (
        '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" mutants-rust build'
    )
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
        "if: ${{ env.ORG_GATE_CACHE_SAVE == 'true' && steps.tool-cache",
        "if: ${{ github.event_name != 'schedule' && steps.tool-cache",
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
        " ['gate', 'pgrx']",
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
                "format('partial-gate-go-v2-{0}-{1}-{2}', matrix.slot, runner.os,"
                " hashFiles('go.sum'))"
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
# none. Every leg installs the same tools under the one key, so every leg
# restores the tool cache and one, the test leg, saves it.
BUILD_LEGS = "matrix.leg != 'properties'"
LEG_CACHES = {
    "Restore the Go caches (unsigned gate only)": BUILD_LEGS,
    "Save the Go caches (default branch only)": BUILD_LEGS,
    "Save a part of the Go caches (default branch only)": BUILD_LEGS,
    "Restore the cargo caches (unsigned gate only)": BUILD_LEGS,
    "Save the cargo caches (default branch only)": BUILD_LEGS,
    "Save a part of the cargo caches (default branch only)": BUILD_LEGS,
    "Install the lazy mutation tools the cache is named for": "matrix.leg == 'test'",
    "Save the tool cache (default branch only)": "matrix.leg == 'test'",
}
LEG_KEYS = {
    "go-cache": "gate-go-v2-${{ matrix.slot }}-",
    "cargo-cache": "gate-cargo-${{ matrix.slot }}-",
}
LEG_PREFIXES = {
    "go-cache": "format('gate-go-v2-{0}-{1}-', matrix.slot, runner.os)",
    "cargo-cache": (
        "format('gate-cargo-{0}-{1}-{2}-', matrix.slot, runner.os,"
        " steps.rustc.outputs.digest)"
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
    """Two build legs keyed by leg, one tool-cache saver."""
    assert leg_cache_findings(real()) == NONE


def test_planted_breaches_are_named() -> None:
    """Each property broken once on the real file, by its message."""
    rows = [
        (
            "a shared cargo key",
            (
                "key: gate-cargo-${{ matrix.slot }}-${{ runner.os }}",
                "key: gate-cargo-${{ runner.os }}",
            ),
            ("gate: the cargo-cache key does not start gate-cargo-${{ matrix.slot }}-"),
        ),
        (
            "a shared Go fallback",
            (GO_KEYS, GO_KEYS.replace("{0}-{1}-', matrix.slot, ", "{0}-', ")),
            (
                "gate: the go-cache fallback is not"
                " format('gate-go-v2-{0}-{1}-', matrix.slot, runner.os)"
            ),
        ),
        (
            "every leg saves the tools",
            (TOOL_SAVE_IF, TOOL_SAVE_IF.replace(" && matrix.leg == 'test'", "")),
            (
                f"gate: {TOOL_SAVE} runs on every leg, not only where"
                " matrix.leg == 'test'"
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
# AND EVERY OTHER INPUT (#2045). An entry is never written back, so the
# key ends in `inputs`, the same step's digest of the runner image, the
# canon ref and the tracked manifests, toolchain files and mise configs;
# the step is handed the canon ref the run resolved. The fallback
# prefix stops at the compiler's digest and never carries `inputs`.
CARGO_PATHS = ("target", "~/.cargo/registry")
DIGEST = "steps.rustc.outputs.digest"
INPUTS = "steps.rustc.outputs.inputs"
COMPILER_KEY = f"${{{{ {DIGEST} }}}}-${{{{ {INPUTS} }}}}"
CANON_REF = "${{ steps.canon.outputs.ref }}"


def holds_cargo(step: Step) -> bool:
    """Say whether a cache step holds a cargo path.

    Returns:
        True for an actions/cache step whose paths include one.

    """
    if "actions/cache" not in field(step, "uses"):
        return False
    paths = inputs(step).get("path", "").split()
    return any(p in CARGO_PATHS for p in paths)


def handed_the_canon_ref(step: Step) -> bool:
    """Say whether the cargo step is given the ref the run resolved (#2045).

    Returns:
        True when ORG_CANON_REF is the canon action's `ref` and the run
        passes it as `--canon-ref`.

    """
    ref = table(step, "env").get("ORG_CANON_REF", "")
    return ref == CANON_REF and "--canon-ref" in field(step, "run")


def restore_findings(label: str, restore: Step) -> list[str]:
    """Hold one cargo restore's key and fallback (#1864, #2045).

    Returns:
        One line per breach: a key not ending in the digest and the
        inputs, a fallback without the digest or with the inputs. No
        fallback crosses no compiler.

    """
    out = []
    if not flat(inputs(restore).get("key", "")).endswith(COMPILER_KEY):
        out.append(f"{label} key does not end {COMPILER_KEY}")
    keys = flat(inputs(restore).get("restore-keys", ""))
    m = FALLBACK_KEYS.match(keys)
    # A part of the key's own build carries what the key does (#3421).
    fallback = m["prefix"] if m else keys
    if fallback and DIGEST not in fallback:
        out.append(f"{label} fallback does not carry {DIGEST}")
    if INPUTS in fallback:
        out.append(f"{label} fallback carries {INPUTS}")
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
        installs = [i for i, s in enumerate(steps) if s in job_installs.mise_steps(job)]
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
        if not installs or at < installs[0]:
            out.append(f"{name}: the rustc digest is read before the install")
        if not handed_the_canon_ref(digest_step):
            out.append(f"{name}: the cargo step is not handed {CANON_REF}")
        for i, restore in restores:
            label = f"{name}: '{field(restore, 'name')}'"
            out += restore_findings(label, restore)
            if at > i:
                out.append(f"{label} restores before the rustc digest is read")
            if flat(field(digest_step, "if")) != flat(field(restore, "if")):
                out.append(f"{label} runs under another condition than its digest")
    return out


# The planted rows' anchors in the real ci.yml (#2045).
KEYED = f"${{{{ {DIGEST} }}}}-${{{{ {INPUTS} }}}}"
UNKEYED = f"${{{{ {DIGEST} }}}}"
LOCKED = f"{UNKEYED}-${{{{ hashFiles('Cargo.lock') }}}}"
RESTORE = (
    "\n          restore-keys: >-\n"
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
CARGO_RUN = (
    '\'"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" gate-cache-key cargo'
    ' --canon-ref "${ORG_CANON_REF}"\''
)
HANDED = (
    f"          ORG_CANON_REF: {CANON_REF}\n"
    f"        run: {CARGO_RUN}\n\n      # unattested"
)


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
                "${{ runner.os }}-${{ steps.rustc.outputs.digest }}-",
                "${{ runner.os }}-",
            ),
            f"{gate} key does not end {COMPILER_KEY}",
        ),
        (
            "the gate's key omits inputs",
            (f"{KEYED}{RESTORE}gate-cargo-", f"{LOCKED}{RESTORE}gate-cargo-"),
            f"{gate} key does not end {COMPILER_KEY}",
        ),
        (
            "the pgrx key omits inputs",
            (f"{KEYED}{RESTORE}gate-pgrx-", f"{UNKEYED}{RESTORE}gate-pgrx-"),
            f"{pgrx} key does not end {COMPILER_KEY}",
        ),
        (
            "a fallback carrying inputs",
            (FALLBACK_END, FALLBACK_INPUTS),
            f"{gate} fallback carries {INPUTS}",
        ),
        (
            "the cargo step not handed the canon ref",
            (HANDED, HANDED.replace(CANON_REF, "${{ github.sha }}")),
            f"ci.yml: gate: the cargo step is not handed {CANON_REF}",
        ),
        (
            "a fallback across compilers",
            (
                (
                    "format('gate-pgrx-{0}-{1}-{2}-', matrix.major, runner.os,"
                    " steps.rustc.outputs.digest)"
                ),
                "format('gate-pgrx-{0}-{1}-', matrix.major, runner.os)",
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


def test_a_digest_read_before_the_install_is_named() -> None:
    """Planted: the step moved above mise-action reads no toolchain."""
    step = (
        "      - name: Name the compiler the cargo caches hold\n"
        "        id: rustc\n"
        "        env:\n"
        f"          ORG_CANON_REF: {CANON_REF}\n"
        f"        run: {CARGO_RUN}\n"
        "\n"
    )
    install = "      - name: Install mise and the leg's tools\n"
    text = plant(step, "")
    text = text.replace(install, step + install, 1)
    assert compiler_findings(text) == [
        "ci.yml: pgrx: the rustc digest is read before the install"
    ]


# A RESTORED BUILD IS NEVER NEWER THAN THE CHECKOUT (#3389). cargo takes a
# crate for built when no source file is newer than the build, and an
# entry can hold a build another commit's run made after this job's
# checkout. So the step after each restore of a `target` gives the
# checkout's files the present time, wherever the restore runs.
FRESH = '"${ORG_PYTHON}" -I "${ORG_CANON_DIR:?}" fresh-sources'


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
        (CI, "pgrx"),
        (CI, "rust-mutants"),
        (CI, BUILD_SAVER),
        (WEEKLY, "mutants-rust"),
    ],
)
def test_a_restored_target_without_fresh_sources_is_named(
    workflow: str, job_id: str
) -> None:
    """Planted: each job that restores one, without the step after it."""
    job = job_text(real(workflow), job_id)
    without = job.replace(block(job, FRESH), "")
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


def install_key_findings(text: str) -> list[str]:
    """Name a listed job whose cache key digests a list it does not install.

    A job that installs a list (#1408) passes the list to the cache-name
    step as ORG_TOOL_INSTALL, and the key carries its digest. The two
    copies must be the same words, or the key names a cache of tools the
    job does not install.

    Returns:
        One line per job whose two copies differ.

    """
    out = []
    for job_id, job in workflow_yaml.jobs(parsed(text)).items():
        steps = workflow_yaml.steps(job)
        named = [s for s in steps if field(s, "id") == "tool-key"]
        installs = job_installs.mise_steps(job)
        if not named or not installs:
            continue
        listed = flat(inputs(installs[0]).get("install_args", ""))
        keyed = flat(table(named[0], "env").get("ORG_TOOL_INSTALL", ""))
        if listed != keyed:
            out.append(
                f"{job_id}: the cache key digests '{keyed}' and the job"
                f" installs '{listed}'"
            )
    return out


# A listed job's cache key digests what it installs (#1408).
def test_the_real_jobs_agree() -> None:
    """The legs key by their own install list."""
    assert install_key_findings(real()) == NONE


def test_the_listed_jobs_pass_their_list() -> None:
    """The listed job names a list; the gate names none."""
    jobs = workflow_yaml.jobs(parsed(real()))
    (named,) = [
        s for s in workflow_yaml.steps(jobs["pgrx"]) if field(s, "id") == "tool-key"
    ]
    assert table(named, "env").get("ORG_TOOL_INSTALL")
    assert "--install" in field(named, "run")
    (whole,) = [
        s for s in workflow_yaml.steps(jobs["gate"]) if field(s, "id") == "tool-key"
    ]
    assert "--install" not in field(whole, "run")


def test_a_list_the_key_does_not_carry_is_named() -> None:
    """Planted: the leg installs a tool its key's list leaves out."""
    listed = "jq aqua:taiki-e/cargo-llvm-cov"
    pins = "${{ steps.pins.outputs.install }}"
    text = plant(
        f"          install_args: {listed} {pins}",
        f"          install_args: {listed} typos {pins}",
    )
    assert [
        (
            f"pgrx: the cache key digests '{listed} {pins}'"
            " and the job installs"
            f" '{listed} typos {pins}'"
        )
    ] == install_key_findings(text)


# THE SHARD TIMES (#2664), on a standing of their own.
def times_step_findings(job_id: str, step: Step) -> list[str]:
    """Hold one shard-times step: the save, the plan's lookup, a restore.

    Returns:
        One message per breach in the step.

    """
    where = f"{job_id}: '{field(step, 'name') or '?'}'"
    given = inputs(step)
    key = flat(given.get("key", ""))
    out = []
    if "actions/cache/save@" in field(step, "uses"):
        if job_id != TIMES_SAVER:
            out.append(f"{where} saves the shard times outside {TIMES_SAVER}")
        if key != "shard-times-${{ github.sha }}":
            out.append(f"{where} saves the shard times under {key!r}")
    elif job_id in {"plan", TIMES_SAVER}:
        keys = flat(given.get("restore-keys", ""))
        if key != TIMES_NEWEST or keys != TIMES_FALLBACK:
            out.append(
                f"{where} does not fall back to the newest entry on every ref"
                f" (key {TIMES_NEWEST}, restore-keys {TIMES_FALLBACK})"
            )
        if job_id == "plan" and given.get("lookup-only") != "true":
            out.append(f"{where} does more than look the newest entry up")
    elif key != TIMES_KEY or "restore-keys" in given:
        out.append(f"{where} restores other than the plan's one entry")
    elif job_id != "gate":
        out.append(f"{where} restores the shard times outside the gate")
    return out


def times_findings(text: str) -> list[str]:
    """Hold the shard times' cache steps to their standing.

    Returns:
        One message per breach; empty when the workflow conforms.

    """
    jobs = workflow_yaml.jobs(parsed(text))
    out = []
    saves: list[str] = []
    for job_id, job in jobs.items():
        for step in (s for s in workflow_yaml.steps(job) if times(s)):
            out.extend(times_step_findings(job_id, step))
            if "actions/cache/save@" in field(step, "uses"):
                saves.append(f"{job_id}: '{field(step, 'name')}'")
    if saves != ["shard-times: 'Save the shard times'"]:
        out.append(f"the shard times are saved by {saves}, not {TIMES_SAVER} once")
    if flat(field(jobs.get(TIMES_SAVER, {}), "if")) != SAVE:
        out.append(f"{TIMES_SAVER} runs on other than every push to the default branch")
    plan = table(jobs["plan"], "outputs")
    if flat(plan.get("shard-times", "")) != (
        "${{ steps.shard-times.outputs.cache-matched-key }}"
    ):
        out.append("plan: the shard-times output is not the lookup's matched key")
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


def test_the_shard_times_conform() -> None:
    """The real workflow keeps the shard times on their standing."""
    assert times_findings(real()) == NONE


TIMES_SAVE = "'Save the shard times'"
TIMES_ROW = "'Restore the shard times the plan found'"
TIMES_LOOKUP = "'Find the shard times the default branch kept'"
TIMES_PREVIOUS = "'Restore the newest shard times'"
TIMES_NO_FALLBACK = (
    " does not fall back to the newest entry on every ref"
    " (key shard-times-none, restore-keys shard-times-)"
)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        pytest.param(
            "    needs: gate\n    # ORG_GATE_CACHE_SAVE's own terms: a job's `if:` is"
            " given no `env`.\n    if: >-\n      ${{ github.event_name == 'push'\n",
            "    needs: gate\n    if: >-\n      ${{ needs.plan.outputs.split == 'true'"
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
            "          key: ${{ needs.plan.outputs.shard-times }}\n",
            "          key: ${{ needs.plan.outputs.shard-times }}\n"
            "          restore-keys: shard-times-\n",
            f"gate: {TIMES_ROW} restores other than the plan's one entry",
            id="a-row-falls-back",
        ),
        pytest.param(
            "          key: ${{ needs.plan.outputs.shard-times }}\n",
            "          key: shard-times-${{ github.sha }}\n",
            f"gate: {TIMES_ROW} restores other than the plan's one entry",
            id="a-row-looks-for-its-own",
        ),
        pytest.param(
            "          restore-keys: shard-times-\n          lookup-only: true\n",
            "          restore-keys: shard-times-\n",
            f"plan: {TIMES_LOOKUP} does more than look the newest entry up",
            id="the-plan-downloads",
        ),
        pytest.param(
            "          restore-keys: shard-times-\n          lookup-only: true\n",
            "          lookup-only: true\n",
            f"plan: {TIMES_LOOKUP}{TIMES_NO_FALLBACK}",
            id="the-plan-without-its-fallback",
        ),
        pytest.param(
            "          restore-keys: shard-times-\n          lookup-only: true\n",
            "          restore-keys: >-\n"
            "            ${{ env.ORG_GATE_CACHE_FALLBACK == 'true'\n"
            "            && 'shard-times-' || '' }}\n"
            "          lookup-only: true\n",
            f"plan: {TIMES_LOOKUP}{TIMES_NO_FALLBACK}",
            id="the-plan-falls-back-off-the-default-branch-only",
        ),
        pytest.param(
            "          key: shard-times-none\n          restore-keys: shard-times-\n\n",
            "          key: shard-times-none\n\n",
            f"shard-times: {TIMES_PREVIOUS}{TIMES_NO_FALLBACK}",
            id="the-merge-without-its-fallback",
        ),
        pytest.param(
            "          key: shard-times-none\n          restore-keys: shard-times-\n\n",
            "          key: ${{ needs.plan.outputs.shard-times }}\n\n",
            f"shard-times: {TIMES_PREVIOUS}{TIMES_NO_FALLBACK}",
            id="the-merge-restores-the-plans-entry-exactly",
        ),
        pytest.param(
            "      shard-times: ${{ steps.shard-times.outputs.cache-matched-key }}",
            "      shard-times: ${{ steps.shard-times.outputs.cache-primary-key }}",
            "plan: the shard-times output is not the lookup's matched key",
            id="the-plan-names-its-own-key",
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
    """Saved once, by a job of their own: a gate row's save is named twice."""
    restore = (
        "      - name: Restore the shard times the plan found\n"
        "        if: ${{ needs.plan.outputs.shard-times != '' }}\n"
    )
    save = (
        "      - name: Save the shard times\n"
        "        if: ${{ env.ORG_GATE_CACHE_SAVE == 'true' }}\n"
        "        uses: actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9\n"
        "        with:\n"
        "          path: ${{ runner.temp }}/shard-times.json\n"
        "          key: shard-times-${{ github.sha }}\n\n"
    )
    got = times_findings(plant(restore, save + restore))
    assert (
        "gate: 'Save the shard times' saves the shard times outside shard-times" in got
    )
    assert any(g.startswith("the shard times are saved by") for g in got), got
