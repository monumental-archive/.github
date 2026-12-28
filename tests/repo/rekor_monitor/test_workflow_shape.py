"""rekor-monitor.yml holds the shape the legs depend on (#1339).

The checkpoint passes between legs and between runs through one
mechanism, the Actions cache. That only works if every leg restores the
newest save by one prefix and saves under a key no other leg uses, the
legs run one at a time, the run's starting checkpoint is kept aside
before the first leg, and the gaining job runs once after the last,
reading every leg's report and counting all the legs. None of it
can run here, so this reads the workflow and names each part that is not
as built; a planted copy per rule proves the message.

The workflow is read through belt/workflow_yaml.py (#1840), the belt's
one YAML parser; a planted copy is written to a scratch file and read
the same way.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from belt import decoded, workflow_yaml
from tests.repo import support as repo_support

WORKFLOW = repo_support.CANON / ".github" / "workflows" / "rekor-monitor.yml"

RUN = "${{ github.run_id }}-${{ github.run_attempt }}"
LEG_KEY = f"ct-watch-{RUN}-${{{{ matrix.leg }}}}"
START_KEY = f"ct-start-{RUN}"
NEWEST = "ct-watch-"
REPORT = "watch-report-${{ matrix.leg }}"
REPORTS = "watch-report-*"
LEGS = 14
# A leg's bound, longer than its 40-minute read and inside its token's hour.
TIMEOUT = 50
OVERSTEPS = "a job can start workflows, or one but a leg can mint an identity"

Mapping = dict[str, object]


def mapping(node: Mapping, key: str) -> Mapping:
    """Read one mapping under a node.

    Returns:
        The mapping; empty where the key is absent or null.

    """
    return decoded.as_object(node.get(key) or {}, key)


def inputs(step: Mapping) -> Mapping:
    """Read a step's `with:` inputs.

    Returns:
        The inputs; empty where there are none.

    """
    return mapping(step, "with")


def using(job: Mapping, action: str) -> list[Mapping]:
    """Name a job's steps that use an action.

    Returns:
        Each step whose `uses:` names the action, in order.

    """
    return [s for s in workflow_yaml.steps(job) if action in str(s.get("uses", ""))]


def runs(job: Mapping) -> str:
    """Read every `run:` value in a job.

    Returns:
        The values, joined.

    """
    return "\n".join(str(s.get("run", "")) for s in workflow_yaml.steps(job))


def oversteps(document: Mapping) -> bool:
    """Say whether a job can start workflows, or one but a leg has an identity.

    A leg exchanges its identity for the audit App's token, which has no
    key (#3543).

    Returns:
        True where the workflow or a job grants `actions` write, any but
        `watch` grants `id-token` write, or a step runs `gh workflow run`.

    """
    granted = {"": mapping(document, "permissions")} | {
        name: mapping(j, "permissions")
        for name, j in workflow_yaml.jobs(document).items()
    }
    if any(
        g.get("actions") == "write"
        or (g.get("id-token") == "write" and name != "watch")
        for name, g in granted.items()
    ):
        return True
    return any(
        "gh workflow run" in runs(j) for j in workflow_yaml.jobs(document).values()
    )


def run_wide(document: Mapping) -> list[str]:
    """Name what is wrong across the whole workflow.

    Returns:
        One line per problem.

    """
    found = []
    if oversteps(document):
        found.append(OVERSTEPS)
    if mapping(document, "concurrency").get("cancel-in-progress") is not False:
        found.append("a delivered run can overlap a running one")
    return found


def leg_wide(watch: Mapping) -> list[str]:
    """Name what is wrong with the legs.

    Returns:
        One line per problem.

    """
    found = []
    strategy = mapping(watch, "strategy")
    if strategy.get("max-parallel") != 1 or strategy.get("fail-fast") is not False:
        found.append("the legs do not run one at a time to the last")
    if mapping(strategy, "matrix").get("leg") != list(range(1, LEGS + 1)):
        found.append(f"the legs are not 1 to {LEGS}")
    if watch.get("needs") != "start":
        found.append("a leg can start before the run's checkpoint is kept aside")
    minted = using(watch, "actions/create-github-app-token")
    if not minted or mapping(watch, "permissions").get("id-token") != "write":
        found.append("a leg reads with a token it did not mint")
    if "--budget 40m" not in runs(watch) or watch.get("timeout-minutes") != TIMEOUT:
        found.append("a leg reads longer than its token lives")
    envs = [mapping(s, "env") for s in workflow_yaml.steps(watch)]
    if not any(
        "matrix.leg == 1 && inputs.start-at" in str(v) for e in envs for v in e.values()
    ):
        found.append("start-at reaches a leg other than the first")
    restores = [inputs(s) for s in using(watch, "actions/cache/restore")]
    saves = using(watch, "actions/cache/save")
    if not (
        restores
        and restores[0].get("key") == LEG_KEY
        and restores[0].get("restore-keys") == NEWEST
    ):
        found.append("a leg does not restore the newest save by its prefix")
    if not (saves and inputs(saves[0]).get("key") == LEG_KEY):
        found.append("a leg does not save under its own key")
    elif "steps.findings.outcome == 'success'" not in str(saves[0].get("if", "")):
        found.append("a leg saves before its findings are filed")
    return found


def ends(start: Mapping, gaining: Mapping, watch: Mapping) -> list[str]:
    """Name what is wrong with the start job and the gaining job.

    Returns:
        One line per problem.

    """
    found = []
    kept = [inputs(s).get("key") for s in using(start, "actions/cache/save")]
    newest = [
        inputs(s).get("restore-keys") for s in using(start, "actions/cache/restore")
    ]
    if not (START_KEY in kept and NEWEST in newest):
        found.append("the run's starting checkpoint is not kept aside")
    after_legs = gaining.get("needs") == ["start", "watch"]
    if not after_legs or gaining.get("if") != "${{ always() }}":
        found.append("the gaining job does not run once after the last leg")
    restores = [inputs(s) for s in using(gaining, "actions/cache/restore")]
    aside = [
        r for r in restores if r.get("key") == START_KEY and "restore-keys" not in r
    ]
    if not aside or not any(r.get("restore-keys") == NEWEST for r in restores):
        found.append("the gaining job does not read both checkpoints")
    if using(gaining, "actions/cache/save"):
        found.append("the gaining job saves a checkpoint")
    handed = [inputs(s).get("name") for s in using(watch, "actions/upload-artifact")]
    taken = [
        inputs(s).get("pattern") for s in using(gaining, "actions/download-artifact")
    ]
    if REPORT not in handed or REPORTS not in taken:
        found.append("the legs' reports do not reach the gaining job")
    if f"--legs {LEGS}" not in runs(gaining):
        found.append(f"the gaining job does not count {LEGS} legs")
    return found


def problems(text: str) -> list[str]:
    """Name every part of the shape that is not as built.

    Returns:
        One line per problem; none when the shape holds.

    """
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "rekor-monitor.yml"
        path.write_text(text)
        document = workflow_yaml.document(path)
    found = run_wide(document)
    by_id = workflow_yaml.jobs(document)
    # `report` is every scheduled workflow's last job (#1887), held by
    # tests/repo/test_report_job.py; this file holds the legs' shape.
    if sorted(by_id) != ["gaining", "report", "start", "watch"]:
        expected = "start, watch, gaining and report"
        return [*found, f"the jobs are {sorted(by_id)}, not {expected}"]
    found += leg_wide(by_id["watch"])
    return found + ends(by_id["start"], by_id["gaining"], by_id["watch"])


# The gaining job's `needs:` and the line after it; the report job's
# (#1887) lists more jobs, so this reaches the gaining job's alone.
AFTER_LEGS = "    if: ${{ always() }}\n    runs-on"

# Each row: what is planted (old, new) and the one message it must earn.
ROWS = [
    (
        "      contents: read # the helper",
        "      id-token: write\n      contents: read # the helper",
        OVERSTEPS,
    ),
    (
        "      contents: read # the canon's policy",
        "      actions: write\n      contents: read # the canon's policy",
        OVERSTEPS,
    ),
    (
        "cancel-in-progress: false",
        "cancel-in-progress: true",
        "a delivered run can overlap a running one",
    ),
    (
        "max-parallel: 1",
        "max-parallel: 2",
        "the legs do not run one at a time to the last",
    ),
    (
        "fail-fast: false",
        "fail-fast: true",
        "the legs do not run one at a time to the last",
    ),
    ("          - 14\n", "", f"the legs are not 1 to {LEGS}"),
    (
        "    needs: start\n",
        "",
        "a leg can start before the run's checkpoint is kept aside",
    ),
    (
        "uses: actions/create-github-app-token",
        "uses: example/other-token",
        "a leg reads with a token it did not mint",
    ),
    (
        "      id-token: write # exchanged",
        "      checks: read # exchanged",
        "a leg reads with a token it did not mint",
    ),
    ("--budget 40m", "--budget 90m", "a leg reads longer than its token lives"),
    (
        "matrix.leg == 1 && inputs.start-at",
        "inputs.start-at",
        "start-at reaches a leg other than the first",
    ),
    (
        f"restore-keys: {NEWEST}\n\n      # Read-only",
        "\n      # Read-only",
        "a leg does not restore the newest save by its prefix",
    ),
    (
        f"key: {LEG_KEY}\n\n      # The leg's report",
        f"key: ct-watch-{RUN}\n\n      # The leg's report",
        "a leg does not save under its own key",
    ),
    (
        "steps.findings.outcome == 'success' && ",
        "",
        "a leg saves before its findings are filed",
    ),
    (
        f"path: run-start.json\n          key: {START_KEY}\n\n      # This job's",
        "path: run-start.json\n          key: x\n\n      # This job's",
        "the run's starting checkpoint is not kept aside",
    ),
    (
        f"    needs:\n      - start\n      - watch\n{AFTER_LEGS}",
        f"    needs:\n      - watch\n{AFTER_LEGS}",
        "the gaining job does not run once after the last leg",
    ),
    (
        f"key: {START_KEY}\n\n      # unattested-path: the newest checkpoint, the last",
        "key: x\n\n      # unattested-path: the newest checkpoint, the last",
        "the gaining job does not read both checkpoints",
    ),
    (
        f"--legs {LEGS}\n",
        f"--legs {LEGS}\n      - uses: actions/cache/save@x\n",
        "the gaining job saves a checkpoint",
    ),
    (
        f"--legs {LEGS}\n",
        f"--legs {LEGS - 1}\n",
        f"the gaining job does not count {LEGS} legs",
    ),
    (
        f"name: {REPORT}\n",
        "name: watch-report\n",
        "the legs' reports do not reach the gaining job",
    ),
    (
        f"pattern: {REPORTS}\n",
        "pattern: findings-*\n",
        "the legs' reports do not reach the gaining job",
    ),
    (
        "\n  gaining:\n",
        "\n  gains:\n",
        (
            "the jobs are ['gains', 'report', 'start', 'watch'],"
            " not start, watch, gaining and report"
        ),
    ),
]


class Shape:
    """The workflow as built, and one planted copy per rule."""

    def __init__(self) -> None:
        """Read the workflow."""
        self.text = WORKFLOW.read_text()


@pytest.fixture
def shape() -> Shape:
    """Give each row its own Shape.

    Returns:
        The row's Shape.

    """
    return Shape()


def test_the_workflow_holds(shape: Shape) -> None:
    """The workflow as built names no problem.

    The gaining job's `always()` is #1149's: a leg ended by its timeout is
    cancelled, which `failure()` does not match, and nothing was filed.
    """
    assert problems(shape.text) == []


@pytest.mark.parametrize(("old", "new", "message"), ROWS)
def test_rows(shape: Shape, old: str, new: str, message: str) -> None:
    """Each planted change is named by its own message, and only it."""
    assert shape.text.count(old) == 1
    assert problems(shape.text.replace(old, new)) == [message]
