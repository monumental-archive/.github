"""Table tests for lint:release-phases and its helper (#349, #1280, #2191).

The barrier's nine rules are belt/release_phases.py. Every row but two
calls its `main` in this process, in a planted tree, and asserts the
exit status and the whole of stdout and stderr: a planted row scored
on exit alone can pass for the wrong reason (another rule tripping
instead). There is one red row per problem the helper can name, and
one per way a workflow is read (needs as one id, a flow list, a block
list; a marker under prose, a marker cut off by a blank line, a marker
below the last job). The green rows plant the canon's real publish.yml
and continuous.yml, so the orchestrators and the lint cannot drift
apart. Two rows run the task's own file: the skip when no orchestrator
is tracked, and a red graph end to end.

The tag-order rule (#1280): a registry tag is the last thing a release
does. edtf v1.3.2 and v1.3.3 burned at the crates.io upload while the
extension images' tag job, which needed only the commit point, had
already named their digests: pullable images of versions that were
never released. An orchestrator with no attach job (the continuous
archetype) holds its tag job to a job that calls the signer's sign.yml
instead.
"""

import re
import subprocess
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from belt import release_phases
from belt.testing.typed_pytest import fixture
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:release-phases"
INTACT = r"lint:release-phases: {}: \d+ jobs, barrier intact"
PUBLISH = ".github/workflows/publish.yml"
CONTINUOUS = ".github/workflows/continuous.yml"
FLOWS = support.CANON / ".github" / "workflows"
REAL_PUBLISH = (FLOWS / "publish.yml").read_text()
REAL_CONTINUOUS = (FLOWS / "continuous.yml").read_text()


@fixture
def _task(as_task: Callable[[str], None]) -> None:
    """Run every row as the task does, recording no finding."""
    as_task(TASK)


pytestmark = pytest.mark.usefixtures("_task")

# The smallest graph the barrier rules accept, with one tag job whose
# needs are filled in per row.
FIXTURE = """\
on:
  workflow_call:
jobs:
  # phase: admit
  guard:
    runs-on: ubuntu-26.04
  # phase: prove
  repro-gate:
    needs: guard
  # phase: commit-point
  commit-point:
    needs:
      - guard
      - repro-gate
  # phase: publish
  publish-crates:
    needs: commit-point
    if: ${{ needs.commit-point.result == 'success' }}
  # phase: attest
  attach:
    needs: publish-crates
  # phase: publish
  tag-extension-images:
    needs:
TAG_NEEDS
    if: ${{ needs.commit-point.result == 'success' }}
    uses: ./.github/workflows/tag-images.yml # zizmor: ignore[self-repository]
  # phase: publish
  level:
    needs:
      - commit-point
      - attach
      - tag-extension-images
    if: ${{ needs.commit-point.result == 'success' }}
"""

# The continuous shape: no attach, a signing job, and the tag job.
STREAM = """\
on:
  workflow_call:
jobs:
  # phase: admit
  guard:
    runs-on: ubuntu-26.04
  # phase: prove
  repro-gate:
    needs: guard
  # phase: commit-point
  commit-point:
    needs:
      - guard
      - repro-gate
  # phase: publish
  assemble:
    needs: commit-point
    if: ${{ needs.commit-point.result == 'success' }}
  # phase: attest
  sign:
    needs: assemble
    uses: monumental-archive/signer/.github/workflows/sign.yml@SHA # main
  # phase: publish
  tag:
    needs:
TAG_NEEDS
    if: ${{ needs.commit-point.result == 'success' }}
    uses: ./.github/workflows/tag-images.yml # zizmor: ignore[self-repository]
  # phase: publish
  level:
    needs:
      - commit-point
      - sign
      - tag
    if: ${{ needs.commit-point.result == 'success' }}
"""

# The fixture graph with its tag job wired correctly: every red row
# below is this graph with one thing broken.
GOOD = FIXTURE.replace("TAG_NEEDS", "      - commit-point\n      - attach")

TRAILER = [
    "  every publish/attest job must reach commit-point (#349 finding 1);",
    "  see the PHASES header in the orchestrator named above",
]


def same[T](got: T, want: T, msg: str = "") -> None:
    """Assert two values equal, `want` typed by `got` (mypy.ini: no Any)."""
    assert got == want, msg or None


def red(*problems: str, name: str = PUBLISH) -> list[str]:
    """Build the red message for one orchestrator.

    Returns:
        Its stderr lines.

    """
    head = f"lint:release-phases: {name}: the commitment barrier is unwired:"
    return [head, *(f"  {p}" for p in problems), *TRAILER]


def intact(jobs: int, name: str = PUBLISH) -> list[str]:
    """Build the green line for one orchestrator.

    Returns:
        Its stdout lines.

    """
    return [f"lint:release-phases: {name}: {jobs} jobs, barrier intact"]


def fixture_graph(*needs: str, graph: str = FIXTURE) -> str:
    """Return a fixture graph with the tag job needing exactly these.

    Returns:
        The planted workflow text.

    """
    return graph.replace("TAG_NEEDS", "\n".join(f"      - {n}" for n in needs))


def planted(old: str, new: str, text: str = GOOD) -> str:
    """Return an orchestrator with one block swapped.

    Returns:
        The orchestrator text with the swap made.

    Raises:
        ValueError: the block to swap is not in the file exactly once, so
            the row would plant nothing.

    """
    if text.count(old) != 1:
        msg = f"the orchestrator no longer carries exactly one {old!r}"
        raise ValueError(msg)
    return text.replace(old, new)


@dataclass(frozen=True)
class Tree:
    """A planted repository; the lint's verdict on its orchestrators."""

    root: Path
    run_task: Callable[[Path], subprocess.CompletedProcess[str]]
    capfd: pytest.CaptureFixture[str]
    monkeypatch: pytest.MonkeyPatch

    def plant(self, text: str, name: str = PUBLISH) -> str:
        """Write one workflow.

        Returns:
            Its path from the tree's top.

        """
        (self.root / name).write_text(text)
        return name

    def task(self) -> subprocess.CompletedProcess[str]:
        """Run the task's own file in the planted tree.

        Returns:
            The finished process.

        """
        return self.run_task(self.root)

    def judged(self, *names: str) -> tuple[int, list[str], list[str]]:
        """Call the helper in the planted tree on the workflows named.

        Returns:
            Its status, then its stdout and stderr lines.

        """
        self.monkeypatch.chdir(self.root)
        status = release_phases.main(list(names))
        out, err = self.capfd.readouterr()
        return status, out.splitlines(), err.splitlines()


@fixture
def run_task(
    env: support.Env, track: support.Track, task_run: support.TaskRunner
) -> Callable[[Path], subprocess.CompletedProcess[str]]:
    """Give a row the task's own file, run as mise runs it in a tree.

    Returns:
        The runner: it tracks the tree, then runs the task there.

    """
    environ = env(ORG_BELT_DIR=str(support.MISE), ORG_PYTHON=sys.executable)

    def run(root: Path) -> subprocess.CompletedProcess[str]:
        track(root)
        as_mise = task_run(TASK)
        return subprocess.run(
            as_mise.argv,
            cwd=root,
            env=environ | as_mise.env,
            capture_output=True,
            text=True,
        )

    return run


@fixture
def tree(
    tmp_path: Path,
    run_task: Callable[[Path], subprocess.CompletedProcess[str]],
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> Tree:
    """Give each row its own tree, an empty workflows directory planted.

    Returns:
        The row's tree.

    """
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    return Tree(root=tmp_path, run_task=run_task, capfd=capfd, monkeypatch=monkeypatch)


# The task's own file.
def test_no_orchestrator_tracked_is_skipped_by_name(tree: Tree) -> None:
    """Neither orchestrator tracked: the task says it skipped."""
    done = tree.task()
    same(done.returncode, 0, done.stderr)
    same(
        done.stdout.splitlines(),
        ["lint:release-phases: no workflow_call release orchestrator here, skipped"],
    )
    same(done.stderr, "")


def test_a_red_graph_is_red_through_the_task(tree: Tree) -> None:
    """The task hands the helper each tracked orchestrator; both are judged."""
    tree.plant(fixture_graph("commit-point"))
    tree.plant(fixture_graph("commit-point", "sign", graph=STREAM), CONTINUOUS)
    done = tree.task()
    same(done.returncode, release_phases.EXIT_RED)
    same(done.stdout.splitlines(), intact(7, CONTINUOUS))
    same(
        done.stderr.splitlines(),
        red(
            "tag job tag-extension-images calls tag-images.yml without needing"
            " attach — a registry tag is the last thing a release does (#1280)"
        ),
    )


# The shapes the rules pass.
@pytest.mark.parametrize(
    ("name", "text", "jobs"),
    [
        pytest.param(PUBLISH, REAL_PUBLISH, None, id="the canon's publish graph"),
        pytest.param(CONTINUOUS, REAL_CONTINUOUS, None, id="the canon's stream graph"),
        pytest.param(PUBLISH, GOOD, 7, id="a tag job needing attach"),
        pytest.param(
            CONTINUOUS,
            fixture_graph("commit-point", "sign", graph=STREAM),
            7,
            id="a stream tag job needing its signer",
        ),
        pytest.param(
            PUBLISH,
            planted(
                "    needs:\n      - guard\n      - repro-gate\n",
                "    needs: [guard, repro-gate]\n",
            ),
            7,
            id="needs as a flow list",
        ),
        pytest.param(
            PUBLISH,
            planted(
                "  # phase: admit\n", "  # Prose above the marker.\n  # phase: admit\n"
            ),
            7,
            id="a marker under prose",
        ),
        pytest.param(
            PUBLISH,
            planted("on:\n  workflow_call:\n", "on: workflow_call\n"),
            7,
            id="on as the one trigger's name",
        ),
        pytest.param(
            PUBLISH,
            planted("on:\n  workflow_call:\n", "on: [push, workflow_call]\n"),
            7,
            id="on as a list of triggers",
        ),
        pytest.param(
            PUBLISH,
            planted(
                "    needs: publish-crates\n", "    needs: [publish-crates, ghost]\n"
            ),
            7,
            id="a need naming no job",
        ),
    ],
)
def test_an_intact_barrier_passes(
    tree: Tree,
    name: str,
    text: str,
    jobs: int | None,
) -> None:
    """Each shape the rules accept is clean, its jobs counted.

    The canon's own graphs grow, so their count is any count.
    """
    status, out, err = tree.judged(tree.plant(text, name))
    same(status, 0, "\n".join(err))
    if jobs is None:
        assert re.fullmatch(INTACT.format(re.escape(name)), "\n".join(out)), out
    else:
        same(out, intact(jobs, name))
    same(err, [])


def test_a_caller_stub_is_not_judged(tree: Tree) -> None:
    """A publish.yml that declares no workflow_call is a caller: skipped."""
    stub = tree.plant("on:\n  push:\njobs:\n  publish:\n    uses: x/y@z\n")
    status, out, err = tree.judged(stub)
    same(status, 0, "\n".join(err))
    same(
        out,
        ["lint:release-phases: no workflow_call release orchestrator here, skipped"],
    )
    same(err, [])


def test_a_caller_stub_does_not_end_the_judging(tree: Tree) -> None:
    """A caller named first is skipped, and the orchestrator after it judged."""
    stub = tree.plant("on: push\njobs:\n  publish:\n    uses: x/y@z\n", CONTINUOUS)
    status, out, err = tree.judged(stub, tree.plant(GOOD))
    same(status, 0, "\n".join(err))
    same(out, intact(7))
    same(err, [])


@pytest.mark.parametrize(
    ("old", "new", "refusal"),
    [
        pytest.param(
            "    needs: guard\n",
            "    needs:\n      guard: true\n",
            "jobs.repro-gate.needs is not a list",
            id="needs as a mapping",
        ),
        pytest.param(
            "    needs: guard\n",
            "    needs: [guard, 1]\n",
            "jobs.repro-gate.needs[1] is not a string",
            id="a need that is not a string",
        ),
    ],
)
def test_needs_that_are_not_ids_are_an_error(
    tree: Tree, old: str, new: str, refusal: str
) -> None:
    """A `needs` that holds no list of ids is refused by where it is, exit 2."""
    status, out, err = tree.judged(tree.plant(planted(old, new)))
    same(status, release_phases.EXIT_ERROR)
    same(out, [])
    same(err, [f"lint:release-phases: {refusal}"])


def test_a_workflow_yq_cannot_read_is_an_error(tree: Tree) -> None:
    """A file yq refuses is named, exit 2, never read as empty."""
    bad = tree.plant("on: [\n")
    status, out, err = tree.judged(bad)
    same(status, release_phases.EXIT_ERROR)
    same(out, [])
    assert err, "no refusal printed"
    assert err[0].startswith(f"lint:release-phases: {bad}: "), err


# One row per problem the helper names.
RED = [
    pytest.param(
        fixture_graph("commit-point"),
        [
            (
                "tag job tag-extension-images calls tag-images.yml without needing"
                " attach — a registry tag is the last thing a release does (#1280)"
            )
        ],
        id="a tag job needing only commit-point",
    ),
    pytest.param(
        planted("  # phase: attest\n", "  # phase: sideways\n"),
        ['attach: unknown phase "sideways"'],
        id="an unknown phase",
    ),
    pytest.param(
        planted("  # phase: admit\n", ""),
        ['guard: unknown phase ""', "jobs with no # phase: marker: guard"],
        id="a job with no marker",
    ),
    pytest.param(
        planted("  # phase: admit\n", "  # phase: admit\n  # trailing prose\n"),
        [
            'guard: unknown phase ""',
            "jobs with no # phase: marker: guard",
            "markers not directly above a job id: admit",
        ],
        id="a marker above prose",
    ),
    pytest.param(
        planted("  # phase: admit\n", "  # phase: admit\n\n"),
        [
            'guard: unknown phase ""',
            "jobs with no # phase: marker: guard",
            "markers not directly above a job id: admit",
        ],
        id="a marker cut off by a blank line",
    ),
    pytest.param(
        GOOD + "  # phase: record\n",
        ["markers not directly above a job id: record"],
        id="a marker below the last job",
    ),
    pytest.param(
        planted("  # phase: admit\n", "  # phase: sideways admit\n"),
        ['guard: unknown phase "sideways admit"'],
        id="a marker that says more than its phase",
    ),
    pytest.param(
        planted(
            "  # phase: admit\n",
            "  # phase: build\n  # phase: prove\n  # phase: admit\n",
        ),
        ["markers not directly above a job id: build prove"],
        id="markers stacked above a job's own",
    ),
    pytest.param(
        planted("  # phase: prove\n", "", planted("  # phase: admit\n", "")),
        [
            'guard: unknown phase ""',
            'repro-gate: unknown phase ""',
            "jobs with no # phase: marker: guard repro-gate",
            "commit-point needs repro-gate, which is neither guard nor a prove job",
        ],
        id="two jobs with no marker",
    ),
    pytest.param(
        GOOD.replace(
            "commit-point:\n    needs:\n      - guard",
            "barrier:\n    needs:\n      - guard",
        ),
        ["the commit-point job must be named commit-point, got barrier"],
        id="a commit-point job by another name",
    ),
    pytest.param(
        planted("  # phase: prove\n", "  # phase: commit-point\n"),
        [
            "commit-point: second commit-point (repro-gate already is)",
            "commit-point needs repro-gate, which is neither guard nor a prove job",
        ],
        id="a second commit-point",
    ),
    pytest.param(
        planted("  # phase: commit-point\n", "  # phase: prove\n"),
        ["no commit-point job"],
        id="no commit-point",
    ),
    pytest.param(
        planted("      - repro-gate\n", ""),
        ["commit-point needs is missing repro-gate"],
        id="a proof commit-point does not need",
    ),
    pytest.param(
        planted("      - repro-gate\n", "      - repro-gate\n      - attach\n"),
        [
            "commit-point needs attach, which is neither guard nor a prove job",
        ],
        id="commit-point needing a non-proof",
    ),
    pytest.param(
        planted("    needs: commit-point\n", "    needs: guard\n"),
        [
            "publish job publish-crates does not need commit-point directly",
            "publish job publish-crates cannot reach commit-point through needs",
            "attest job attach cannot reach commit-point through needs",
        ],
        id="a publish job off the barrier",
    ),
    pytest.param(
        planted(
            "    needs: commit-point\n    if: ${{ needs.commit-point.result =="
            " 'success' }}\n",
            "    needs: commit-point\n",
        ),
        ["publish job publish-crates never tests needs.commit-point.result"],
        id="a publish job that never tests the result",
    ),
    pytest.param(
        planted(
            "  repro-gate:\n    needs: guard\n",
            "  repro-gate:\n    needs: guard\n    permissions:\n"
            "      id-token: write\n",
        ),
        [
            (
                "prove job repro-gate holds id-token or contents write"
                " — pre-barrier jobs sign and publish nothing"
            )
        ],
        id="a proof holding id-token",
    ),
    pytest.param(
        planted(
            "    runs-on: ubuntu-26.04\n",
            "    runs-on: ubuntu-26.04\n    permissions:\n      contents: write\n",
        ),
        [
            (
                "admit job guard holds id-token or contents write"
                " — pre-barrier jobs sign and publish nothing"
            )
        ],
        id="an admit job holding contents write",
    ),
    pytest.param(
        GOOD + "  # phase: record\n  burn:\n    permissions:\n      id-token: write\n",
        [
            (
                "record job burn holds id-token"
                " — a record writes down what happened, it signs nothing"
            )
        ],
        id="a record holding id-token",
    ),
    pytest.param(
        planted("    needs: publish-crates\n", "    needs: [publish-crates, burn]\n")
        + "  # phase: record\n  burn:\n    needs: commit-point\n",
        [
            (
                "attach needs record job burn"
                " — a record is terminal and cannot gate anything"
            )
        ],
        id="a job needing a record",
    ),
    pytest.param(
        planted(
            "  # phase: publish\n  level:\n    needs:\n      - commit-point\n"
            "      - attach\n      - tag-extension-images\n"
            "    if: ${{ needs.commit-point.result == 'success' }}\n",
            "",
        ),
        ["no level job — nothing re-judges the levels after this publish (#2397)"],
        id="no level job",
    ),
    pytest.param(
        planted(
            "      - attach\n      - tag-extension-images\n",
            "      - attach\n",
        ),
        [
            (
                "level cannot reach publish job tag-extension-images through needs"
                " — the levels would be re-judged before it finishes (#2397)"
            )
        ],
        id="a publish job the level job does not follow",
    ),
    pytest.param(
        planted(
            "      - vsa-extension-images\n      - doi\n",
            "      - vsa-extension-images\n",
            REAL_PUBLISH,
        ),
        [
            (
                "level cannot reach attest job doi through needs"
                " — the levels would be re-judged before it finishes (#2397)"
            )
        ],
        id="the canon's level job without doi",
    ),
]


@pytest.mark.parametrize(("text", "problems"), RED)
def test_a_broken_barrier_is_red_and_named(
    tree: Tree,
    text: str,
    problems: list[str],
) -> None:
    """Each problem is named in the one finding, with the remedy."""
    status, out, err = tree.judged(tree.plant(text))
    same(status, release_phases.EXIT_RED)
    same(out, [])
    same(err, red(*problems))


STREAM_RED = (
    "tag job tag calls tag-images.yml without needing a sign.yml job"
    " — with no attach, a tag names only signed bytes (#1280)"
)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(
            fixture_graph("commit-point", graph=STREAM), id="only commit-point"
        ),
        pytest.param(
            fixture_graph("commit-point", "assemble", graph=STREAM),
            id="a non-signer",
        ),
    ],
)
def test_a_stream_tag_job_not_after_its_signer_is_red(
    tree: Tree,
    text: str,
) -> None:
    """With no attach, the tag job must need the job that signs."""
    status, out, err = tree.judged(tree.plant(text, CONTINUOUS))
    same(status, release_phases.EXIT_RED)
    same(out, [])
    same(err, red(STREAM_RED, name=CONTINUOUS))


def test_the_canons_stream_tag_job_without_sign_is_red(tree: Tree) -> None:
    """The real stream graph, the tag job's sign edge dropped.

    The level job follows `sign` only through `tag`, so the same cut
    takes the signer out from behind it and both rules name it.
    """
    text = planted(
        "      - assemble\n      - commit-point\n      - sign\n",
        "      - assemble\n      - commit-point\n",
        REAL_CONTINUOUS,
    )
    status, out, err = tree.judged(tree.plant(text, CONTINUOUS))
    same(status, release_phases.EXIT_RED)
    same(out, [])
    same(
        err,
        red(
            STREAM_RED,
            "level cannot reach attest job sign through needs"
            " — the levels would be re-judged before it finishes (#2397)",
            name=CONTINUOUS,
        ),
    )


@pytest.mark.parametrize(
    ("old", "new", "job"),
    [
        pytest.param(
            "      - build-extension-images\n      - commit-point\n      - attach\n",
            "      - build-extension-images\n      - commit-point\n",
            "tag-extension-images",
            id="the pgrx tag job",
        ),
        pytest.param(
            "      - assemble-oci\n      - commit-point\n      - attach\n",
            "      - assemble-oci\n      - commit-point\n",
            "tag-image",
            id="the oci-image tag job",
        ),
    ],
)
def test_the_canons_tag_jobs_without_attach_are_red(
    tree: Tree,
    old: str,
    new: str,
    job: str,
) -> None:
    """The real publish graph, one tag job's attach edge dropped."""
    text = planted(old, new, REAL_PUBLISH)
    status, out, err = tree.judged(tree.plant(text))
    same(status, release_phases.EXIT_RED)
    same(out, [])
    same(
        err,
        red(
            f"tag job {job} calls tag-images.yml without needing attach"
            " — a registry tag is the last thing a release does (#1280)"
        ),
    )


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        pytest.param(
            [],
            "belt release-phases: error: the following arguments are required:"
            " WORKFLOW",
            id="no workflows",
        ),
    ],
)
def test_usage_errors_exit_2(
    capfd: pytest.CaptureFixture[str], argv: list[str], error: str
) -> None:
    """A call with no workflow is a usage error, argparse's."""
    with pytest.raises(SystemExit) as exited:
        release_phases.main(argv)
    same(exited.value.code, support.USAGE)
    _out, err = capfd.readouterr()
    same(err.splitlines()[-1], error)


def test_the_help_says_what_the_command_judges(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, then the description."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as exited:
        release_phases.main(["--help"])
    out, err = capfd.readouterr()
    same((exited.value.code, err), (0, ""))
    same(
        out.splitlines()[:3],
        [
            "usage: belt release-phases [-h] WORKFLOW [WORKFLOW ...]",
            "",
            "Judge each release orchestrator's commitment barrier",
        ],
    )
