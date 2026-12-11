"""The scheduled jobs' table holds every job to its task's guard (#1891).

Each reusable subject workflow's `applies` job decides from
`mise/audit-legs.toml` which jobs apply to the tree, and each
conditional job reads its one output in a job-level `if:`. The cost of
a table is that a task's guard widens and the row does not, so the job
is skipped where its task would have run. These rows move that into the
canon's own gate: for every job of every subject workflow they read the
`mise run audit:*` tasks its steps run, and every belt script those run,
with `tests/repo/test_gate_tools.py`'s readers (#1410), find the guard each
skips on, and fail when the row is narrower than the guard or the job
carries no `if:` on it.

A GUARD is what a task tests before its first "skipped" exit, or, for
a task whose file is one command, what the command's `main` tests
before it returns `skipped(...)` (#2706; the reading is
test_gate_tools.py's `guard`). A task with neither, or one whose guard
names no pathspec, runs everywhere, and its job must be
unconditional. A job that runs no task (the seed draw) exists for the
jobs that need it and takes their guards. A belt command a task starts
is named by the launch line's one reader, `launcher.launched` (#2706).

The scheduled workflows that run a repository's own code
(repo-deep-tests.yml, repo-mutants.yml) are held to ci.yml's gate step
(#1927): every secret that step exports, they declare and export under
the same name on every step that runs `mise run`. A secret added to the
gate and not to them is named here.

The helper itself, on the trees the scheduled runs meet, is
tests/unit/test_audit_legs.py's; the canon's own tree is a row here.
"""

import ast
import copy
import re
from dataclasses import dataclass

import pytest

from belt import (
    audit_legs,
    decoded,
    gate_tools,
    launcher,
    python_runs,
    workflow_yaml,
)
from tests import support
from tests.repo import test_gate_tools as reading
from tests.unit.test_audit_legs import Table, applies

WORKFLOWS = support.CANON / ".github" / "workflows"

# The jobs that are the shape, not a subject: the decision itself, and
# the red-check report every scheduled workflow ends with (#1887).
STRUCTURAL = ("applies", "report")
# repo-mutants.yml gates each language on its own config file in its
# `adoption` job; rerouting it through the table was rejected (#1891).
EXEMPT = ("repo-mutants",)
TASK = re.compile(r"mise run (audit:[\w:-]+)")
# The leg a `coverage-floor` launch reads, in the words after the command.
FLOOR_LEG = re.compile(r"^read --leg ([\w-]+)", re.MULTILINE)
# The same read made in process by a belt module the task starts
# (#2191, #2444): `coverage_floor.floor_of(<path>, <leg>)`, or the one
# holder of a coverage audit, `coverage_floor.audited(<leg>, ...)`
# (#2706); each reader's name to its leg's place, the leg a literal or
# a module name bound to one.
LEG_ARGS = {"floor_of": 1, "audited": 0}


def after(text: str, command: str) -> list[str]:
    """Read what each launch of a belt command is handed.

    Returns:
        For each line that starts `command` (`launcher.launched`), the
        rest of the line after the command's name.

    """
    return [
        line.partition(f" {command}")[2].strip()
        for line in text.splitlines()
        if command in launcher.launched(line)
    ]


def module_floor_legs(source: str) -> frozenset[str]:
    """Read the floor legs a belt module asks coverage_floor for.

    Returns:
        The leg of each `coverage_floor.floor_of` or `audited` call
        that names one.

    """
    tree = ast.parse(source)
    names = python_runs.constants(tree)
    out: set[str] = set()
    for node in ast.walk(tree):
        match node:
            case ast.Call(
                func=ast.Attribute(value=ast.Name(id="coverage_floor"), attr=attr),
                args=args,
            ) if attr in LEG_ARGS and len(args) > LEG_ARGS[attr]:
                leg = python_runs.literal(args[LEG_ARGS[attr]], names)
                if leg:
                    out.add(leg)
            case _:
                pass
    return frozenset(out)


Document = dict[str, object]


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
    shell = reading.body(reading.REAL, tasks[name])
    lines = reading.expand(reading.REAL, shell, set())
    text = "\n".join(t for _, t in lines)
    read = "\n".join(after(text, "coverage-floor"))
    floors = frozenset(reading.found(FLOOR_LEG, read)).union(
        *(
            module_floor_legs((support.PACKAGE / kind[3:]).read_text())
            for kind, _ in lines
            if kind.startswith("py:")
        )
    )
    paths = reading.guard(reading.REAL, shell, lines).paths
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
    runs = "\n".join(
        decoded.as_str(s.get("run", ""), "run") for s in workflow_yaml.steps(applies)
    )
    if not any(words.split()[:1] == [stem] for words in after(runs, "audit-legs")):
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
    """Planted: regression-tests runs everywhere, so a `when` would skip it."""
    table = audit_legs.load_table()
    table["repo-records"]["regression-tests"] = audit_legs.Row(when=("*.md",))
    got = drift(table)
    assert (
        "repo-records.yml: regression-tests runs audit:regression-tests before"
        " any guard; its row must carry no `when`"
    ) in got
    assert (
        "repo-records.yml: applies declares bestpractices links; the"
        " conditional rows and lists are bestpractices links regression-tests"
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
        (
            'X = coverage_floor.audited("go-branches", M, measure)\n',
            {"go-branches"},
        ),
        (
            'LEG = "rust-branches"\nX = coverage_floor.audited(LEG, M, measure)\n',
            {"rust-branches"},
        ),
        ("X = coverage_floor.audited()\n", set()),
    ],
    ids=[
        "literal",
        "module name",
        "not floor_of",
        "no leg",
        "computed",
        "audited literal",
        "audited module name",
        "audited no leg",
    ],
)
def test_a_module_names_the_floor_it_reads(source: str, legs: set[str]) -> None:
    """A module's in-process `floor_of` or `audited` leg is a leg its task reads."""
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
    raise AssertionError(f"ci.yml has no step named {GATE_STEP!r}")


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


# The helper on the canon's own tree.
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
    root = support.CANON
    got: dict[str, bool] = {}
    for workflow in audit_legs.load_table():
        assert audit_legs.main(["--root", str(root), workflow]) == 0
        got.update(applies(capfd.readouterr().out))
    assert want == got[job]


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
