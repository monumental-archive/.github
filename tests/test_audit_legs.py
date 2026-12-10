"""The scheduled jobs' table holds every job to its task's guard (#1891).

Each reusable subject workflow's `applies` job decides from
`mise/audit-legs.toml` which jobs apply to the tree, and each
conditional job reads its one output in a job-level `if:`. The cost of
a table is that a task's guard widens and the row does not, so the job
is skipped where its task would have run. These rows move that into the
canon's own gate: for every job of every subject workflow they read the
`mise run audit:*` tasks its steps run, and every belt script those run,
with `tests/test_gate_tools.py`'s readers (#1410), find the guard each
skips on, and fail when the row is narrower than the guard or the job
carries no `if:` on it.

A GUARD is what a task tests before its first "skipped" exit (the
reading is test_gate_tools.py's). A task with no such exit, or one whose
guard names no pathspec, runs everywhere, and its job must be
unconditional. A job that runs no task (the seed draw) exists for the
jobs that need it and takes their guards.

The helper's rows are trees the scheduled runs meet: an empty tree, a
Rust-only tree shaped like edtf, a Go tree, and the canon's own. The
fuzz job's runner list (#1899) has rows of its own: every target a
planted tree declares, each with the leg name the search reports it
by.

The scheduled workflows that run a repository's own code
(repo-deep-tests.yml, repo-mutants.yml) are held to ci.yml's gate step
(#1927): every secret that step exports, they declare and export under
the same name on every step that runs `mise run`. A secret added to the
gate and not to them is named here.
"""

import ast
import copy
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pytest

from belt import (
    audit_legs,
    coverage_floor,
    decoded,
    gate_tools,
    python_runs,
    workflow_yaml,
)
from belt.testing.typed_pytest import fixture
from belt.tracked import tracked as git_tracked
from tests import support
from tests import test_gate_tools as reading

CANON = support.CANON
WORKFLOWS = CANON / ".github" / "workflows"

# The jobs that are the shape, not a subject: the decision itself, and
# the red-check report every scheduled workflow ends with (#1887).
STRUCTURAL = ("applies", "report")
# repo-mutants.yml gates each language on its own config file in its
# `adoption` job; rerouting it through the table was rejected (#1891).
EXEMPT = ("repo-mutants",)
TASK = re.compile(r"mise run (audit:[\w:-]+)")
FLOOR_LEG = re.compile(r"-I \S+ coverage-floor read --leg ([\w-]+)")
# The same read made in process by a belt module the task starts
# (#2191, #2444): `coverage_floor.floor_of(<path>, <leg>)`, the leg a
# literal or a module name bound to one.
FLOOR_OF = "floor_of"
LEG_ARG = 1


def module_floor_legs(source: str) -> frozenset[str]:
    """Read the floor legs a belt module asks coverage_floor for.

    Returns:
        The leg of each `coverage_floor.floor_of` call that names one.

    """
    tree = ast.parse(source)
    names = python_runs.constants(tree)
    out: set[str] = set()
    for node in ast.walk(tree):
        match node:
            case ast.Call(
                func=ast.Attribute(value=ast.Name(id="coverage_floor"), attr=attr),
                args=args,
            ) if attr == FLOOR_OF and len(args) > LEG_ARG:
                leg = python_runs.literal(args[LEG_ARG], names)
                if leg:
                    out.add(leg)
            case _:
                pass
    return frozenset(out)


Document = dict[str, object]
Table = dict[str, dict[str, audit_legs.Row]]


@dataclass(frozen=True)
class Guard:
    """What a job's tasks test before they skip."""

    who: str  # the tasks, or the jobs it exists for
    paths: frozenset[str] | None  # None: runs everywhere
    floors: frozenset[str] = frozenset()


def subject_workflows() -> dict[str, Document]:
    """Read every reusable subject workflow the table must cover.

    Returns:
        Workflow stem to its document: each repo-*.yml but EXEMPT.

    """
    return {
        path.stem: workflow_yaml.document(path)
        for path in sorted(WORKFLOWS.glob("repo-*.yml"))
        if path.stem not in EXEMPT
    }


def needs_of(job: Document) -> list[str]:
    """Read a job's `needs`, a string or a list.

    Returns:
        The job ids it needs.

    """
    needs = job.get("needs", [])
    if isinstance(needs, str):
        return [needs]
    return [decoded.as_str(n, "needs") for n in decoded.as_array(needs, "needs")]


def task_guard(name: str, tasks: reading.Tasks) -> Guard:
    """Read one task's guard.

    Returns:
        Its pathspecs, None where it runs everywhere, and the floor legs
        it reads.

    """
    lines = reading.expand(reading.REAL, reading.body(reading.REAL, tasks[name]), set())
    text = "\n".join(t for _, t in lines)
    floors = frozenset(reading.found(FLOOR_LEG, text)).union(
        *(
            module_floor_legs(support.source(support.PACKAGE / kind[3:]))
            for kind, _ in lines
            if kind.startswith("py:")
        )
    )
    skip = reading.first_skip(lines)
    paths = reading.guard_paths(lines[: skip + 1]) if skip is not None else set()
    if not paths or "*" in paths:
        return Guard(name, None, floors)
    return Guard(name, frozenset(paths), floors)


def union(who: str, guards: list[Guard]) -> Guard:
    """Join the guards of a job's parts: it applies where any part does.

    Returns:
        One guard; None paths when any part runs everywhere, or none.

    """
    floors = frozenset().union(*(g.floors for g in guards))
    if not guards or any(g.paths is None for g in guards):
        return Guard(who, None, floors)
    return Guard(who, frozenset().union(*(g.paths or () for g in guards)), floors)


def derivation(
    documents: dict[str, Document], tasks: reading.Tasks | None = None
) -> dict[str, dict[str, Guard]]:
    """Find every subject job's guard.

    Returns:
        Workflow stem to job id to its guard, STRUCTURAL jobs left out.

    """
    tasks = tasks if tasks is not None else reading.belt_tasks(reading.REAL)
    out: dict[str, dict[str, Guard]] = {}
    for stem, document in documents.items():
        jobs = {
            k: v for k, v in workflow_yaml.jobs(document).items() if k not in STRUCTURAL
        }
        own: dict[str, Guard] = {}
        for job_id, job in jobs.items():
            text = "\n".join(
                decoded.as_str(step.get("run", ""), f"{job_id} run")
                for step in workflow_yaml.steps(job)
            )
            named = [t for t in reading.found(TASK, text) if t in tasks]
            if named:
                parts = [task_guard(t, tasks) for t in named]
                own[job_id] = union(" and ".join(named), parts)
        guards = dict(own)
        for job_id in jobs:
            if job_id in own:
                continue
            users = [k for k, v in jobs.items() if job_id in needs_of(v) and k in own]
            guards[job_id] = union(
                f"nothing (it exists for {', '.join(users) or 'no job'})",
                [own[u] for u in users],
            )
        out[stem] = guards
    return out


def condition(job: Document) -> str:
    """Read a job's `if:` without its `${{ }}`.

    Returns:
        The expression, "" where the job has none.

    """
    text = decoded.as_str(job.get("if", ""), "if").strip()
    return text.removeprefix("${{").removesuffix("}}").strip()


def table_drift(
    stem: str, rows: dict[str, audit_legs.Row], guards: dict[str, Guard]
) -> list[str]:
    """Hold one workflow's rows to its jobs' guards.

    Returns:
        One line per job with no row, row with no job, and row narrower
        or wider than its job's guard allows.

    """
    out = [
        f"{stem}.yml: {job} has no row in mise/audit-legs.toml"
        for job in guards
        if job not in rows
    ]
    out += [
        f"mise/audit-legs.toml: {stem}.{job} names no job of {stem}.yml"
        for job in rows
        if job not in guards
    ]
    for job, row in rows.items():
        guard = guards.get(job)
        if guard is None:
            continue
        if guard.paths is None and row.when is not None:
            out.append(
                f"{stem}.yml: {job} runs {guard.who} before any guard;"
                " its row must carry no `when`"
            )
        if row.floor is not None and row.floor not in guard.floors:
            out.append(f"{stem}.{job}: its floor {row.floor} is no leg its tasks read")
        if guard.paths is None or row.when is None:
            continue
        when = row.when
        missing = sorted(
            p
            for p in guard.paths
            if not any(w == p or gate_tools.matches(w, p) for w in when)
        )
        if missing:
            out.append(
                f"{stem}.yml: {job} runs {guard.who} on a tree tracking"
                f" {' '.join(missing)}; its row's `when` does not run it there"
            )
    return out


def job_drift(
    stem: str,
    document: Document,
    rows: dict[str, audit_legs.Row],
    guards: dict[str, Guard],
) -> list[str]:
    """Hold one workflow's jobs to their guards and rows.

    Returns:
        One line per guarded job with no `if:` on its output, per `if:`
        with no row to answer it, and per wrong `applies` or `report`.

    """
    out: list[str] = []
    jobs = workflow_yaml.jobs(document)
    conditional = [j for j, r in rows.items() if r.when is not None and j in jobs]
    for job, guard in guards.items():
        want = f"needs.applies.outputs.{job} == 'true'"
        gated = condition(jobs[job]) == want and "applies" in needs_of(jobs[job])
        row = rows.get(job)
        if guard.paths is not None and not gated:
            out.append(
                f"{stem}.yml: {job} runs {guard.who}, which skips on a tree"
                f" tracking none of {' '.join(sorted(guard.paths))}; the job"
                f" carries no `if: ${{{{ {want} }}}}`"
            )
        if gated and (row is None or row.when is None):
            out.append(
                f"{stem}.yml: {job} reads its applies output; its row carries no `when`"
            )
    applies = jobs.get("applies")
    if applies is None:
        if conditional:
            out.append(
                f"{stem}.yml: rows {' '.join(conditional)} are conditional;"
                " no `applies` job"
            )
        return out
    outputs = sorted(decoded.as_object(applies.get("outputs", {}), "outputs"))
    lists = [output for output, _, _ in audit_legs.MATRICES.get(stem, {}).values()]
    if outputs != sorted(conditional + lists):
        out.append(
            f"{stem}.yml: applies declares {' '.join(outputs)}; the conditional"
            f" rows and lists are {' '.join(sorted(conditional + lists))}"
        )
    runs = " ".join(
        decoded.as_str(s.get("run", ""), "run") for s in workflow_yaml.steps(applies)
    )
    if f'ORG_CANON_DIR:?}}" audit-legs {stem} ' not in runs:
        out.append(f"{stem}.yml: applies runs no `belt audit-legs {stem}`")
    report = jobs.get("report")
    if report is not None and "applies" not in needs_of(report):
        out.append(f"{stem}.yml: report does not need applies")
    return out


def drift(
    table: Table,
    documents: dict[str, Document] | None = None,
    tasks: reading.Tasks | None = None,
) -> list[str]:
    """Hold the table and the workflows to the derivation.

    Returns:
        Every line `table_drift` and `job_drift` find, and one per
        subject workflow with no table, or table with no workflow.

    """
    documents = documents if documents is not None else subject_workflows()
    found = derivation(documents, tasks)
    out = [
        f"{s}.yml has no table in mise/audit-legs.toml"
        for s in documents
        if s not in table
    ]
    out += [
        f"mise/audit-legs.toml: {s} is no subject workflow"
        for s in table
        if s not in documents
    ]
    for stem, document in documents.items():
        rows = table.get(stem, {})
        out += table_drift(stem, rows, found[stem])
        out += job_drift(stem, document, rows, found[stem])
    return out


# The table and the `if:`s cover every guard every job's task tests.
def test_the_table_holds_the_workflows() -> None:
    """The real table against the real workflows and task bodies."""
    none: list[str] = []
    assert none == drift(audit_legs.load_table())


def test_a_narrow_row_is_named() -> None:
    """Planted: go-vulns's row forgets the nested go.mod form."""
    table = audit_legs.load_table()
    table["repo-dependencies"]["go-vulns"] = audit_legs.Row(when=("go.mod",))
    assert (
        "repo-dependencies.yml: go-vulns runs audit:go-vulns on a tree"
        " tracking */go.mod; its row's `when` does not run it there"
    ) in drift(table)


def test_a_guarded_job_with_no_if_is_named() -> None:
    """Planted: a job runs a guarded task with no `if:` on applies."""
    documents = subject_workflows()
    planted = copy.deepcopy(documents["repo-dependencies"])
    jobs = decoded.as_object(planted["jobs"], "jobs")
    jobs["planted"] = {
        "runs-on": "ubuntu-26.04",
        "steps": [{"run": "mise run audit:deny"}],
    }
    documents["repo-dependencies"] = planted
    table = audit_legs.load_table()
    table["repo-dependencies"]["planted"] = audit_legs.Row(
        when=("Cargo.lock", "*/Cargo.lock")
    )
    assert (
        "repo-dependencies.yml: planted runs audit:deny, which skips on a"
        " tree tracking none of */Cargo.lock Cargo.lock; the job carries no"
        " `if: ${{ needs.applies.outputs.planted == 'true' }}`"
    ) in drift(table, documents)


def test_a_row_on_an_unguarded_job_is_named() -> None:
    """Planted: links runs everywhere, so a `when` would skip it."""
    table = audit_legs.load_table()
    table["repo-records"]["links"] = audit_legs.Row(when=("*.md",))
    got = drift(table)
    assert (
        "repo-records.yml: links runs audit:links before any guard;"
        " its row must carry no `when`"
    ) in got
    assert (
        "repo-records.yml: applies declares bestpractices; the conditional"
        " rows and lists are bestpractices links"
    ) in got


def test_a_task_free_job_takes_its_users_guards() -> None:
    """The seed draw applies where the property job does."""
    guards = derivation(subject_workflows())["repo-deep-tests"]
    seed = guards["python-properties-seed"]
    assert guards["python-properties"].paths == seed.paths
    assert seed.who == "nothing (it exists for python-properties)"


def test_a_floor_no_task_reads_is_named() -> None:
    """Planted: semver's row names a floor its task never reads."""
    table = audit_legs.load_table()
    row = table["repo-public-api"]["semver"]
    table["repo-public-api"]["semver"] = audit_legs.Row(
        when=row.when, floor="rust-branches"
    )
    assert (
        "repo-public-api.semver: its floor rust-branches is no leg its tasks read"
        in drift(table)
    )


@pytest.mark.parametrize(
    ("source", "legs"),
    [
        ('X = coverage_floor.floor_of(P, "rust-branches")\n', {"rust-branches"}),
        (
            'LEG = "go-branches"\nX = coverage_floor.floor_of(P, LEG)\n',
            {"go-branches"},
        ),
        ('X = coverage_floor.gate_legs(P, "rust-branches")\n', set()),
        ("X = coverage_floor.floor_of(P)\n", set()),
        ("X = coverage_floor.floor_of(P, name)\n", set()),
    ],
    ids=["literal", "module name", "not floor_of", "no leg", "computed"],
)
def test_a_module_names_the_floor_it_reads(source: str, legs: set[str]) -> None:
    """A belt module's in-process `floor_of(<path>, <leg>)` is a leg its task reads."""
    assert set(module_floor_legs(source)) == legs


def test_rows_and_jobs_match_one_for_one() -> None:
    """A job with no row, a row with no job, and the wiring are named."""
    table = audit_legs.load_table()
    del table["repo-records"]["regression-tests"]
    table["repo-records"]["gone"] = audit_legs.Row()
    table["nowhere"] = {}
    documents = subject_workflows()
    records = copy.deepcopy(documents["repo-records"])
    jobs = decoded.as_object(records["jobs"], "jobs")
    report = decoded.as_object(jobs["report"], "report")
    report["needs"] = ["links"]
    applies = decoded.as_object(jobs["applies"], "applies")
    applies["steps"] = []
    documents["repo-records"] = records
    public = copy.deepcopy(documents["repo-public-api"])
    del decoded.as_object(public["jobs"], "jobs")["applies"]
    documents["repo-public-api"] = public
    got = drift(table, documents)
    for line in (
        "repo-records.yml: regression-tests has no row in mise/audit-legs.toml",
        "mise/audit-legs.toml: repo-records.gone names no job of repo-records.yml",
        "mise/audit-legs.toml: nowhere is no subject workflow",
        "repo-records.yml: report does not need applies",
        "repo-records.yml: applies runs no `belt audit-legs repo-records`",
        "repo-public-api.yml: rows semver are conditional; no `applies` job",
    ):
        assert line in got
    del table["repo-records"]
    assert "repo-records.yml has no table in mise/audit-legs.toml" in drift(table)


def test_an_if_with_no_row_is_named() -> None:
    """Planted: regression-tests reads an output no row declares."""
    documents = subject_workflows()
    records = copy.deepcopy(documents["repo-records"])
    job = decoded.as_object(
        decoded.as_object(records["jobs"], "jobs")["regression-tests"], "job"
    )
    job["needs"] = "applies"
    job["if"] = "${{ needs.applies.outputs.regression-tests == 'true' }}"
    documents["repo-records"] = records
    assert (
        "repo-records.yml: regression-tests reads its applies output;"
        " its row carries no `when`"
    ) in drift(audit_legs.load_table(), documents)


# The scheduled workflows that run a repository's own code, which must
# hand it every secret the gate's step hands it (#1927).
TESTS_RUN = ("repo-deep-tests", "repo-mutants")
GATE_STEP = "Run the gate"
SECRET = re.compile(r"^\$\{\{ secrets\.([\w-]+) \}\}$")
MISE_RUN = re.compile(r"\bmise run ")


def gate_secrets(ci: Document) -> dict[str, str]:
    """Read the secrets ci.yml's gate step exports.

    Returns:
        Each secret to the variable it is exported as, in file order.

    Raises:
        AssertionError: no job carries the step.

    """
    for job in workflow_yaml.jobs(ci).values():
        for step in workflow_yaml.steps(job):
            if step.get("name") != GATE_STEP:
                continue
            env = decoded.as_object(step.get("env", {}), "env")
            exported: dict[str, str] = {}
            for variable, value in env.items():
                found = SECRET.match(decoded.as_str(value, variable))
                if found:
                    exported[found.group(1)] = variable
            return exported
    msg = f"ci.yml has no step named {GATE_STEP!r}"
    raise AssertionError(msg)


def secret_drift(ci: Document, documents: dict[str, Document]) -> list[str]:
    """Hold each test-running workflow to the gate's secrets.

    Returns:
        One line per secret a workflow does not declare, and per
        `mise run` step that does not export it under the gate's name.

    """
    found: list[str] = []
    exported = gate_secrets(ci)
    for stem in TESTS_RUN:
        document = documents[stem]
        on = decoded.as_object(document.get("on", {}), "on")
        call = decoded.as_object(on.get("workflow_call") or {}, "workflow_call")
        declared = decoded.as_object(call.get("secrets") or {}, "secrets")
        for secret, variable in exported.items():
            if secret not in declared:
                found.append(f"{stem}.yml does not declare the gate's secret {secret}")
            want = f"${{{{ secrets.{secret} }}}}"
            for job_id, job in workflow_yaml.jobs(document).items():
                for step in workflow_yaml.steps(job):
                    run = decoded.as_str(step.get("run", ""), "run")
                    if not MISE_RUN.search(run):
                        continue
                    env = decoded.as_object(step.get("env", {}), "env")
                    if env.get(variable) != want:
                        name = decoded.as_str(step.get("name", run), "name")
                        found.append(
                            f"{stem}.yml: {job_id} step {name!r} runs `mise run`"
                            f" without {variable}: {want}"
                        )
    return found


def read_ci() -> Document:
    """Read ci.yml.

    Returns:
        Its document.

    """
    return workflow_yaml.document(WORKFLOWS / "ci.yml")


def read_tests_run() -> dict[str, Document]:
    """Read the workflows that run a repository's tests outside the gate.

    Returns:
        Workflow stem to its document.

    """
    return {
        stem: workflow_yaml.document(WORKFLOWS / f"{stem}.yml") for stem in TESTS_RUN
    }


# The scheduled runs hand the tests what the gate hands them.
def test_the_gate_exports_the_atlas_token() -> None:
    """The reading finds what #830 put on the gate's step."""
    want = {"atlas-token": "ATLAS_TOKEN"}
    assert want == gate_secrets(read_ci())


def test_every_test_run_carries_the_gate_secrets() -> None:
    """The real workflows declare and export every gate secret."""
    none: list[str] = []
    assert none == secret_drift(read_ci(), read_tests_run())


def test_a_second_gate_secret_is_named() -> None:
    """Planted: the gate's step exports a secret no other declares."""
    ci = read_ci()
    for job in workflow_yaml.jobs(ci).values():
        for step in workflow_yaml.steps(job):
            if step.get("name") == GATE_STEP:
                env = decoded.as_object(step["env"], "env")
                env["PLANTED"] = "${{ secrets.planted-token }}"
    got = secret_drift(ci, read_tests_run())
    assert (
        got[0] == "repo-deep-tests.yml does not declare the gate's secret planted-token"
    )
    assert "repo-mutants.yml does not declare the gate's secret planted-token" in got


def test_a_step_without_the_export_is_named() -> None:
    """Planted: one `mise run` step loses its ATLAS_TOKEN."""
    documents = read_tests_run()
    job = workflow_yaml.jobs(documents["repo-deep-tests"])["coverage-branches"]
    for step in workflow_yaml.steps(job):
        if "env" in step:
            del decoded.as_object(step["env"], "env")["ATLAS_TOKEN"]
    want = [
        (
            "repo-deep-tests.yml: coverage-branches step 'Hold the Rust"
            " branch-coverage floor' runs `mise run` without ATLAS_TOKEN:"
            " ${{ secrets.atlas-token }}"
        )
    ]
    assert want == secret_drift(read_ci(), documents)


# A workflow step runs the helper outside mise, so its findings carry the
# command's own name, which the launcher makes argv[0]
# (findings.task_name, #1934).
STEP = "audit-legs"


@fixture
def _step(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run as a workflow step does: no task name, no findings file."""
    monkeypatch.setenv("MISE_TASK_NAME", "")
    monkeypatch.setenv("ORG_FINDINGS", "")
    monkeypatch.setattr(sys, "argv", [STEP])


def git_tree(files: dict[str, str], *, env: support.Env) -> Path:
    """Plant a git tree with the files tracked.

    Returns:
        The tree's root, removed at process exit by tempfile.

    """
    root = Path(tempfile.mkdtemp(prefix="audit-legs-"))
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    environ = env()
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, env=environ)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, env=environ)
    return root


def floor_file(*legs: str) -> str:
    """Write a .coverage-floor holding the given legs read off the gate.

    Returns:
        The file, as the derivation writes it.

    """
    measured = {"python": Decimal(95)} | dict.fromkeys(legs, Decimal(80))
    return coverage_floor.render(
        {leg: coverage_floor.fresh(m) for leg, m in measured.items()}, "v1.0.0"
    )


def applies(out: str) -> dict[str, bool]:
    """Read what the helper wrote, as $GITHUB_OUTPUT would read it.

    Returns:
        Job id to whether it applies.

    """
    pairs = [line.split("=", 1) for line in out.splitlines()]
    return {job: value == "true" for job, value in pairs}


def written(out: str) -> dict[str, str]:
    """Read what the helper wrote, as $GITHUB_OUTPUT would read it.

    Returns:
        Each output to its value.

    """
    return dict(line.split("=", 1) for line in out.splitlines())


# edtf's shape (run 44825163551): a Rust workspace with a pgrx crate,
# its fuzz crate, locks, workflows and records, and no Python,
# TypeScript or Go.
def fuzz_manifest(*targets: str) -> str:
    """Write a fuzz crate's manifest with one `[[bin]]` per target.

    Returns:
        The manifest.

    """
    bins = "".join(
        f'\n[[bin]]\nname = "{t}"\npath = "fuzz_targets/{t}.rs"\n' for t in targets
    )
    return f'[package]\nname = "x-fuzz"\n\n[workspace]\n{bins}'


GO_FUZZ_TEST = """\
package policy

import "testing"

func FuzzLoad(f *testing.F) {
\tf.Fuzz(func(t *testing.T, b []byte) {})
}
"""

EDTF = {
    "Cargo.toml": "[workspace]\n",
    "Cargo.lock": "",
    "crates/edtf/Cargo.toml": "[package]\n",
    "crates/edtf-pg/Cargo.toml": "[package]\n",
    "fuzz/Cargo.toml": fuzz_manifest("parse", "roundtrip"),
    "fuzz/Cargo.lock": "",
    "deny.toml": "",
    "mise.toml": "",
    "mise.lock": "",
    ".github/workflows/ci.yml": "on: push\n",
    "README.md": "# x\n",
    ".bestpractices.json": "{}\n",
    ".coverage-floor": floor_file("rust-branches"),
}
GO = {
    "go.mod": "module x\n",
    "cmd/x/main.go": "package main\n",
    "internal/policy/x_test.go": GO_FUZZ_TEST,
    ".github/workflows/ci.yml": "on: push\n",
    ".coverage-floor": floor_file("go-branches"),
}
# The twelve jobs edtf ran for a language it does not have: eight
# property shards are one job id here.
NOT_EDTF = (
    "python-properties-seed",
    "python-properties",
    "typescript-properties",
    "coverage-go-branches",
    "go-vulns",
)


# The helper's outputs for the trees the scheduled runs meet.
def test_an_empty_tree_runs_the_unconditional_jobs_only(
    env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing tracked: every conditional job is skipped."""
    root = git_tree({}, env=env)
    got: dict[str, bool] = {}
    for workflow in audit_legs.load_table():
        assert audit_legs.main(["--root", str(root), workflow]) == 0
        got.update(applies(capfd.readouterr().out))
    for rows in audit_legs.load_table().values():
        for job, row in rows.items():
            assert (row.when is None) == got[job]


def test_a_rust_only_tree_shaped_like_edtf(
    env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """The jobs edtf ran for languages it lacks come out false."""
    root = git_tree(EDTF, env=env)
    got: dict[str, bool] = {}
    for workflow in audit_legs.load_table():
        assert audit_legs.main(["--root", str(root), workflow]) == 0
        got.update(applies(capfd.readouterr().out))
    for job in NOT_EDTF:
        assert not got[job]
    for job in (
        "deny",
        "fuzz",
        "semver",
        "coverage-branches",
        "actions",
        "action-pins",
        "lock-arch",
        "bestpractices",
    ):
        assert got[job]


@pytest.mark.parametrize(
    ("job", "want"),
    [
        ("go-vulns", True),
        ("coverage-go-branches", True),
        ("fuzz", True),
        ("deny", False),
        ("semver", False),
        ("coverage-branches", False),
        ("python-properties", False),
    ],
)
def test_a_go_tree(
    *, job: str, want: bool, env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """go.mod brings the Go jobs and fuzz, and nothing Rust."""
    root = git_tree(GO, env=env)
    got: dict[str, bool] = {}
    for workflow in audit_legs.load_table():
        assert audit_legs.main(["--root", str(root), workflow]) == 0
        got.update(applies(capfd.readouterr().out))
    assert want == got[job]


@pytest.mark.parametrize(
    ("job", "want"),
    [
        ("python-properties-seed", True),
        ("python-properties", True),
        ("lock-idempotent", True),
        ("bestpractices", True),
        ("deny", False),
        ("go-vulns", False),
        ("fuzz", False),
        ("coverage-branches", False),
        ("coverage-go-branches", False),
        ("typescript-properties", False),
    ],
)
def test_the_canon_tree(
    *, job: str, want: bool, capfd: pytest.CaptureFixture[str]
) -> None:
    """The canon has Python properties, workflows and a lock; no Rust or Go."""
    root = CANON
    got: dict[str, bool] = {}
    for workflow in audit_legs.load_table():
        assert audit_legs.main(["--root", str(root), workflow]) == 0
        got.update(applies(capfd.readouterr().out))
    assert want == got[job]


def test_a_floor_leg_must_be_recorded(env: support.Env) -> None:
    """A floor job applies only where .coverage-floor records its leg."""
    for files, want in (
        (
            {**GO, ".coverage-floor": floor_file()},
            "skipped: no go-branches line in .coverage-floor",
        ),
        (
            {k: v for k, v in GO.items() if k != ".coverage-floor"},
            "skipped: no .coverage-floor is tracked",
        ),
        ({**GO, ".coverage-floor": "not a floor\n"}, "applies: go.mod is tracked"),
        (GO, "applies: go.mod is tracked"),
    ):
        root = git_tree(files, env=env)
        rows = audit_legs.load_table()["repo-deep-tests"]
        reasons = audit_legs.applies(rows, root, git_tracked(root=root))
        assert want == reasons["coverage-go-branches"]


def test_a_floor_not_utf8_applies_the_job(env: support.Env) -> None:
    """A floor that is not UTF-8 will not parse: the job applies, its task names it."""
    root = git_tree(GO, env=env)
    (root / ".coverage-floor").write_bytes(b"go-branches \xff\n")
    rows = audit_legs.load_table()["repo-deep-tests"]
    reasons = audit_legs.applies(rows, root, git_tracked(root=root))
    assert reasons["coverage-go-branches"] == "applies: go.mod is tracked"


def test_a_go_test_not_utf8_is_refused_by_name(env: support.Env) -> None:
    """A `_test.go` that is not UTF-8 is refused naming the file, as the manifest is."""
    root = git_tree(GO, env=env)
    (root / "internal" / "policy" / "x_test.go").write_bytes(b"package policy\n\xff\n")
    with pytest.raises(decoded.UndecodableError) as refused:
        audit_legs.fuzz_targets(root, git_tracked(root=root))
    want = "internal/policy/x_test.go: not UTF-8: byte 15 cannot be decoded"
    assert str(refused.value) == want


PROPTEST_LOCK = 'version = 4\n\n[[package]]\nname = "proptest"\nversion = "1.12.0"\n'
RAND_LOCK = 'version = 4\n\n[[package]]\nname = "rand"\nversion = "0.9.0"\n'


# The rust-properties job runs where a lock holds proptest (#1930).
@pytest.mark.parametrize("name", ["Cargo.lock", "crates/a/Cargo.lock"])
def test_a_lock_holding_proptest_runs_the_job(
    name: str, env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """At the root, or a workspace member's own lock."""
    status = audit_legs.main([
        "--root",
        str(git_tree({name: PROPTEST_LOCK}, env=env)),
        "repo-deep-tests",
    ])
    assert status == 0
    got = applies(capfd.readouterr().out)
    assert got["rust-properties"]


@pytest.mark.parametrize(
    "files",
    [
        {"Cargo.lock": RAND_LOCK},
        {"Cargo.lock": RAND_LOCK, "vendor/x/Cargo.lock": PROPTEST_LOCK},
        {},
    ],
)
def test_a_lock_without_proptest_skips_the_job(
    files: dict[str, str], env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """A Cargo.lock alone is not a property, nor a vendored proptest."""
    status = audit_legs.main([
        "--root",
        str(git_tree(files, env=env)),
        "repo-deep-tests",
    ])
    assert status == 0
    got = applies(capfd.readouterr().out)
    assert not got["rust-properties"]


def test_the_skip_names_what_was_read(env: support.Env) -> None:
    """The reason says the lock was read and held no proptest."""
    root = git_tree({"Cargo.lock": RAND_LOCK}, env=env)
    tracked = git_tracked(root=root)
    rows = audit_legs.load_table()["repo-deep-tests"]
    reasons = audit_legs.refine(
        "repo-deep-tests", audit_legs.applies(rows, root, tracked), root, tracked
    )
    assert reasons["rust-properties"] == "skipped: no tracked Cargo.lock locks proptest"


def test_the_job_is_gated_and_runs_the_audit() -> None:
    """repo-deep-tests.yml's job reads the output and runs the task."""
    document = workflow_yaml.document(WORKFLOWS / "repo-deep-tests.yml")
    job = workflow_yaml.jobs(document)["rust-properties"]
    assert condition(job) == "needs.applies.outputs.rust-properties == 'true'"
    assert "applies" in needs_of(job)
    runs = [
        decoded.as_str(step.get("run", ""), "run") for step in workflow_yaml.steps(job)
    ]
    assert "mise run audit:rust-properties" in runs
    report = workflow_yaml.jobs(document)["report"]
    assert "rust-properties" in needs_of(report)


# Every shape the enumeration meets: two Rust targets, a root-package
# and a nested-package Go target, the bare `Fuzz` name, a helper that
# takes no *testing.F, a nested module's target (#1899), a vendored one
# at the root and one in the nested module, and an untracked one. All
# but the vendored, the helper and the untracked are measured, so run.
PLANTED_TARGETS = {
    "fuzz/Cargo.toml": fuzz_manifest("parse", "roundtrip"),
    "go.mod": "module example.com/x\n",
    "x_test.go": "package x\n\nfunc Fuzz(f *testing.F) {}\n",
    "internal/policy/x_test.go": GO_FUZZ_TEST
    + "\nfunc FuzzHelper(t *testing.T) {}\nfunc FuzzSave(f *testing.F) {}\n",
    "tools/go.mod": "module example.com/x/tools\n",
    "tools/gen/gen_test.go": "package gen\n\nfunc FuzzGen(f *testing.F) {}\n",
    "vendor/y/y_test.go": "package y\n\nfunc FuzzY(f *testing.F) {}\n",
    "tools/vendor/z/z_test.go": "package z\n\nfunc FuzzZ(f *testing.F) {}\n",
}


# One target as the list names it: leg, kind, package, name and module.
Record = tuple[str, str, str, str, str]


# The fuzz job runs one runner per fuzz target (#1899).
def test_two_bins_and_one_go_target_emit_three_entries(
    env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """Two [[bin]]s and FuzzLoad in internal/policy: three entries, fuzz on.

    Against the helper before #1899 there is no `fuzz-targets`
    output, so this row fails there.
    """
    status = audit_legs.main([
        "--root",
        str(
            git_tree(
                {
                    "fuzz/Cargo.toml": fuzz_manifest("parse", "roundtrip"),
                    "go.mod": "module example.com/x\n",
                    "internal/policy/x_test.go": GO_FUZZ_TEST,
                },
                env=env,
            )
        ),
        "repo-deep-tests",
    ])
    assert status == 0
    got = written(capfd.readouterr().out)
    want: list[audit_legs.Target] = [
        {"kind": "rust", "target": "parse", "leg": "fuzz-parse"},
        {"kind": "rust", "target": "roundtrip", "leg": "fuzz-roundtrip"},
        {
            "kind": "go",
            "target": "FuzzLoad",
            "leg": "fuzz-internal-policy-load",
            "package": "internal/policy",
            "module": ".",
        },
    ]
    entries = decoded.as_array(decoded.load_json(got["fuzz-targets"].encode()), "list")
    got_entries: list[dict[str, object]] = [
        decoded.as_object(e, "entry") for e in entries
    ]
    assert want == got_entries
    assert got["fuzz"] == "true"


def test_a_tree_with_neither_emits_an_empty_list(
    env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """No fuzz crate and no Go fuzz target: `[]`, and fuzz is off."""
    trees: list[dict[str, str]] = [
        {},
        {**GO, "internal/policy/x_test.go": "package policy\n"},
    ]
    for files in trees:
        status = audit_legs.main([
            "--root",
            str(git_tree(files, env=env)),
            "repo-deep-tests",
        ])
        assert status == 0
        got = written(capfd.readouterr().out)
        assert got["fuzz-targets"] == "[]"
        assert got["fuzz"] == "false"


def test_a_fuzz_crate_with_no_bin_is_skipped_by_name(env: support.Env) -> None:
    """fuzz/ applies by the table, but no [[bin]] means no runner."""
    root = git_tree({"fuzz/Cargo.toml": fuzz_manifest()}, env=env)
    rows = audit_legs.load_table()["repo-deep-tests"]
    tracked = git_tracked(root=root)
    reasons, lists = audit_legs.matrices(
        "repo-deep-tests", audit_legs.applies(rows, root, tracked), root, tracked
    )
    assert reasons["fuzz"] == "skipped: no fuzz target is declared"
    names: list[str] = list(lists)
    want: list[str] = ["fuzz-targets"]
    assert want == names
    assert len(lists["fuzz-targets"]) == 0


@pytest.mark.usefixtures("_step")
def test_an_unreadable_fuzz_manifest_is_red_naming_it(
    env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """A fuzz/Cargo.toml that will not parse fails the applies job by name."""
    for text, message in (
        ("[[bin]\n", "fuzz/Cargo.toml: "),
        ("[[bin]]\npath = 'x.rs'\n", "fuzz/Cargo.toml: [[bin]] 1.name is not"),
    ):
        root = git_tree({"fuzz/Cargo.toml": text}, env=env)
        status = audit_legs.main(["--root", str(root), "repo-deep-tests"])
        err = capfd.readouterr().err
        assert status == 1
        assert err.startswith(f"::error::{STEP}: {message}"), err


def test_the_list_names_every_target_and_its_leg(env: support.Env) -> None:
    """Every Rust and Go target of one tree, each with its leg name."""
    root = git_tree(PLANTED_TARGETS, env=env)
    (root / "internal" / "policy" / "y_test.go").write_text(
        "package policy\n\nfunc FuzzUntracked(f *testing.F) {}\n"
    )
    listed: list[Record] = [
        (
            t["leg"],
            t["kind"],
            t.get("package", "-"),
            t["target"],
            t.get("module", "-"),
        )
        for t in audit_legs.fuzz_targets(root, git_tracked(root=root))
    ]
    want: list[Record] = [
        ("fuzz-parse", "rust", "-", "parse", "-"),
        ("fuzz-roundtrip", "rust", "-", "roundtrip", "-"),
        ("fuzz-internal-policy-load", "go", "internal/policy", "FuzzLoad", "."),
        ("fuzz-internal-policy-save", "go", "internal/policy", "FuzzSave", "."),
        ("fuzz-tools-gen-gen", "go", "tools/gen", "FuzzGen", "tools"),
        ("fuzz-", "go", ".", "Fuzz", "."),
    ]
    assert want == listed


def test_two_packages_sharing_a_fuzz_name_get_two_legs(env: support.Env) -> None:
    """a/FuzzLoad and b/FuzzLoad: two entries, two legs, two artifacts."""
    root = git_tree(
        {
            "go.mod": "module example.com/x\n",
            "a/a_test.go": GO_FUZZ_TEST,
            "b/b_test.go": GO_FUZZ_TEST,
        },
        env=env,
    )
    entries = audit_legs.fuzz_targets(root, git_tracked(root=root))
    legs: list[str] = [t["leg"] for t in entries]
    targets: list[str] = [t["target"] for t in entries]
    want_legs: list[str] = ["fuzz-a-load", "fuzz-b-load"]
    want_targets: list[str] = ["FuzzLoad", "FuzzLoad"]
    assert want_legs == legs
    assert want_targets == targets


class Refusals:
    """A table of the wrong shape, or a workflow it lacks, is refused by name."""

    def __init__(self, tmp_path: Path) -> None:
        """Give the row's scratch directories one home, removed after it."""
        self.tmp = tmp_path

    def table(self, text: str) -> Path:
        """Write a table here.

        Returns:
            Its path.

        """
        table = Path(tempfile.mkdtemp(dir=self.tmp)) / "audit-legs.toml"
        table.write_text(text)
        return table


@fixture
def refusals(tmp_path: Path) -> Refusals:
    """Give each row its own Refusals.

    Returns:
        The row's Refusals.

    """
    return Refusals(tmp_path)


@pytest.mark.usefixtures("_step")
def test_wrong_shapes_in_the_table(
    refusals: Refusals, capfd: pytest.CaptureFixture[str]
) -> None:
    """Each shape the decoder refuses, with the field it names."""
    rows = [
        ("[w\n", "Expected ']'"),
        ("w = 1\n", "w is not an object"),
        ("[w]\nx = 1\n", "w.x is not an object"),
        ('[w.x]\nwhen = "a"\n', "w.x.when is not a list of strings"),
        ("[w.x]\nwhen = [1]\n", "w.x.when is not a list of strings"),
        ('[w.x]\nfloor = "python"\n', "w.x.floor is not a leg read off the gate"),
        ('[w.x]\nfor = ["a"]\n', "w.x carries for: a row has `when` and `floor`"),
    ]
    for text, message in rows:
        table = refusals.table(text)
        status = audit_legs.main(["--root", str(CANON), "--table", str(table), "w"])
        err = capfd.readouterr().err
        assert status == 1
        assert err.startswith(f"::error::{STEP}: {table}: "), err
        assert message in err


@pytest.mark.usefixtures("_step")
def test_an_unknown_workflow(
    refusals: Refusals, capfd: pytest.CaptureFixture[str]
) -> None:
    """A workflow the table has no section for is refused, not run."""
    table = refusals.table("[w.x]\n")
    status = audit_legs.main(["--root", str(CANON), "--table", str(table), "v"])
    err = capfd.readouterr().err
    assert status == 1
    assert f"::error::{STEP}: {table} has no table for v\n" == err


@pytest.mark.usefixtures("refusals")
def test_a_well_formed_table_decodes() -> None:
    """Absent fields take their defaults."""
    with tempfile.TemporaryDirectory() as d:
        table = Path(d) / "t.toml"
        table.write_text('[w.a]\nwhen = ["x"]\nfloor = "go-branches"\n[w.b]\n')
        got = audit_legs.load_table(table)
    want: Table = {
        "w": {
            "a": audit_legs.Row(when=("x",), floor="go-branches"),
            "b": audit_legs.Row(),
        }
    }
    assert want == got


# Each decoder message whole, and the helpers' edges (#1872).
def test_every_unknown_field_is_named_in_order() -> None:
    """Two fields a row does not have: both named, sorted, comma-joined."""
    with pytest.raises(decoded.UndecodableError) as refused:
        audit_legs.row_of("w.x", {"for": 1, "by": 1})
    want = "w.x carries by, for: a row has `when` and `floor`"
    assert str(refused.value) == want


def test_a_floor_off_the_gate_names_both_legs() -> None:
    """The refusal of an unknown floor lists the legs read off the gate."""
    with pytest.raises(decoded.UndecodableError) as refused:
        audit_legs.row_of("w.x", {"floor": "python"})
    want = (
        "w.x.floor is not a leg read off the gate in .coverage-floor"
        " (rust-branches or go-branches)"
    )
    assert str(refused.value) == want


def test_a_row_whose_paths_are_untracked_says_so(tmp_path: Path) -> None:
    """A `when` no tracked file matches: the job is skipped, and why."""
    rows = {"j": audit_legs.Row(when=("x",))}
    got = audit_legs.applies(rows, tmp_path, ["y"])
    assert got == {"j": "skipped: nothing it reads is tracked"}


@pytest.mark.parametrize(
    ("manifest", "message"),
    [
        pytest.param(b"bin = 1\n", "[[bin]] is not a list", id="bin not a list"),
        pytest.param(b"bin = [1]\n", "[[bin]] 1 is not an object", id="a bare bin"),
    ],
)
def test_a_bin_of_the_wrong_shape_is_named(manifest: bytes, message: str) -> None:
    """The fuzz manifest's decoder names the field it refuses."""
    with pytest.raises(decoded.UndecodableError) as refused:
        audit_legs.bin_names(manifest)
    assert str(refused.value) == message


def test_a_test_no_module_owns_does_not_end_the_search(env: support.Env) -> None:
    """An unowned `_test.go` before an owned one: the owned target is listed."""
    root = git_tree(
        {
            "a/x_test.go": "package a\n\nfunc FuzzA(f *testing.F) {}\n",
            "b/go.mod": "module example.com/b\n",
            "b/y_test.go": "package b\n\nfunc FuzzB(f *testing.F) {}\n",
        },
        env=env,
    )
    targets: list[str] = [
        t["target"] for t in audit_legs.fuzz_targets(root, git_tracked(root=root))
    ]
    want: list[str] = ["FuzzB"]
    assert want == targets


@pytest.mark.parametrize(
    ("path", "want"),
    [
        pytest.param("vendor/x_test.go", True, id="the root's vendor"),
        pytest.param("a/vendor/b/x_test.go", True, id="a nested vendor"),
        pytest.param("vendor", False, id="a file named vendor"),
        pytest.param("a/vendor", False, id="a file named vendor in a dir"),
    ],
)
def test_vendored_reads_the_directories_only(path: str, *, want: bool) -> None:
    """`vendor` as any directory of the path, never its file name."""
    assert audit_legs.vendored(path) is want


@pytest.mark.parametrize(
    ("package", "modules", "want"),
    [
        pytest.param("x", [".", "x"], "x", id="a nested module beats the root"),
        pytest.param("a", ["b"], None, id="no module owns it"),
    ],
)
def test_the_owner_is_the_deepest_module(
    package: str, modules: list[str], want: str | None
) -> None:
    """The deepest module at or above the package, or none."""
    assert audit_legs.owner(package, modules) == want


def nothing(_root: Path, _tracked: list[str]) -> list[audit_legs.Target]:
    """List no entries, as a matrix with nothing to run does.

    Returns:
        An empty list.

    """
    return []


def test_a_matrix_job_the_workflow_lacks_skips_only_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A matrix whose job has no reason is passed over; the next is read."""
    monkeypatch.setitem(
        audit_legs.MATRICES,
        "w",
        {
            "gone": ("gone-list", nothing, "never read"),
            "here": ("here-list", nothing, "nothing to run"),
        },
    )
    reasons, lists = audit_legs.matrices(
        "w", {"here": "applies: every repository"}, tmp_path, []
    )
    assert reasons == {"here": "skipped: nothing to run"}
    want: dict[str, list[audit_legs.Target]] = {"here-list": []}
    assert lists == want


def test_a_refined_job_the_workflow_lacks_is_left_out(tmp_path: Path) -> None:
    """A refining job with no reason is neither refined nor added."""
    got = audit_legs.refine("repo-deep-tests", {}, tmp_path, [])
    assert got == {}


# argparse's exit status on a usage error.
USAGE = 2


def test_a_bad_call_names_the_command(capfd: pytest.CaptureFixture[str]) -> None:
    """The usage error names `belt audit-legs`."""
    with pytest.raises(SystemExit) as ended:
        audit_legs.main(["--x"])
    _out, err = capfd.readouterr()
    assert ended.value.code == USAGE
    assert err.startswith("usage: belt audit-legs "), err


def test_the_root_defaults_to_the_working_directory(
    env: support.Env,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With no --root, the tree read is the one the command stands in."""
    root = git_tree({"fuzz/Cargo.toml": fuzz_manifest("parse")}, env=env)
    assert audit_legs.main(["--root", str(root), "repo-deep-tests"]) == 0
    named = capfd.readouterr()
    monkeypatch.chdir(root)
    assert audit_legs.main(["repo-deep-tests"]) == 0
    assert capfd.readouterr() == named


def test_each_reason_and_the_list_are_printed_whole(
    env: support.Env, capfd: pytest.CaptureFixture[str]
) -> None:
    """A reason per job on stderr; the list on stdout, compact JSON."""
    root = git_tree({"fuzz/Cargo.toml": fuzz_manifest("parse")}, env=env)
    assert audit_legs.main(["--root", str(root), "repo-deep-tests"]) == 0
    out, err = capfd.readouterr()
    jobs = [line.partition("=")[0] for line in out.splitlines()[:-1]]
    reasons = [line.removeprefix("audit-legs: ") for line in err.splitlines()]
    assert [r.partition(": ")[0] for r in reasons] == jobs
    assert "fuzz: applies: fuzz/Cargo.toml is tracked" in reasons
    listed = '[{"kind":"rust","target":"parse","leg":"fuzz-parse"}]'
    assert out.splitlines()[-1] == f"fuzz-targets={listed}"
