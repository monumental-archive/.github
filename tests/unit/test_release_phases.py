"""Table tests for lint:release-phases and its helper (#349, #1280, #2191).

The barrier's nine rules are belt/release_phases.py. Every row calls
its `main` in this process, in a planted tree it tracks, ended as the
launcher ends it, and asserts the exit status and the whole of stdout
and stderr: a planted row scored on exit alone can pass for the wrong
reason (another rule tripping instead). There is one red row per
problem the helper can name, and one per way a workflow is read (needs
as one id, a flow list, a block list; a marker under prose, a marker
cut off by a blank line, a marker below the last job), and the skip
when no orchestrator is tracked. The rows on the canon's real
publish.yml and continuous.yml, so the orchestrators and the lint
cannot drift apart, and the row that runs the task's own file are
tests/repo/test_release_phases.py's.

The tag-order rule (#1280): a registry tag is the last thing a release
does. edtf v1.3.2 and v1.3.3 burned at the crates.io upload while the
extension images' tag job, which needed only the commit point, had
already named their digests: pullable images of versions that were
never released. An orchestrator with no attach job (the continuous
archetype) holds its tag job to a job that calls the signer's sign.yml
instead.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, release_phases
from tests import support

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TASK = "lint:release-phases"
PUBLISH = ".github/workflows/publish.yml"
CONTINUOUS = ".github/workflows/continuous.yml"
SKIPPED = "lint:release-phases: no workflow_call release orchestrator here, skipped"


@pytest.fixture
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
    track: support.Track
    capfd: pytest.CaptureFixture[str]

    def plant(self, text: str, name: str = PUBLISH) -> None:
        """Write one workflow."""
        (self.root / name).write_text(text)

    def judged(self) -> tuple[int, list[str], list[str]]:
        """Track the planted tree and call the helper in it, ended.

        Returns:
            Its status, then its stdout and stderr lines.

        """
        self.track(self.root)
        status = launcher.ended(lambda: release_phases.main([]))
        out, err = self.capfd.readouterr()
        return status, out.splitlines(), err.splitlines()


@pytest.fixture
def tree(
    tmp_path: Path,
    track: support.Track,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> Tree:
    """Give each row its own tree to stand in, a workflows directory planted.

    Returns:
        The row's tree.

    """
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    return Tree(root=tmp_path, track=track, capfd=capfd)


# The skip, before anything is read.
def test_no_orchestrator_tracked_is_the_task_s_skip(tree: Tree) -> None:
    """Neither orchestrator tracked: the task's skip line, status 0."""
    tree.plant(GOOD, ".github/workflows/release.yml")
    assert tree.judged() == (0, [SKIPPED], [])


# The shapes the rules pass.
@pytest.mark.parametrize(
    ("name", "text", "jobs"),
    [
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
    jobs: int,
) -> None:
    """Each shape the rules accept is clean, its jobs counted."""
    tree.plant(text, name)
    status, out, err = tree.judged()
    assert status == 0, "\n".join(err)
    assert out == intact(jobs, name)
    assert err == []


def test_a_caller_stub_is_not_judged(tree: Tree) -> None:
    """A publish.yml that declares no workflow_call is a caller: skipped."""
    tree.plant("on:\n  push:\njobs:\n  publish:\n    uses: x/y@z\n")
    status, out, err = tree.judged()
    assert status == 0, "\n".join(err)
    assert out == [SKIPPED]
    assert err == []


def test_a_caller_stub_does_not_end_the_judging(tree: Tree) -> None:
    """A caller named first is skipped, and the orchestrator after it judged."""
    tree.plant("on: push\njobs:\n  publish:\n    uses: x/y@z\n", CONTINUOUS)
    tree.plant(GOOD)
    status, out, err = tree.judged()
    assert status == 0, "\n".join(err)
    assert out == intact(7)
    assert err == []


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
    tree.plant(planted(old, new))
    status, out, err = tree.judged()
    assert status == release_phases.EXIT_ERROR
    assert out == []
    assert err == [f"lint:release-phases: {refusal}"]


def test_a_workflow_yq_cannot_read_is_an_error(tree: Tree) -> None:
    """A file yq refuses is named, exit 2, never read as empty."""
    tree.plant("on: [\n")
    status, out, err = tree.judged()
    assert status == release_phases.EXIT_ERROR
    assert out == []
    assert err, "no refusal printed"
    assert err[0].startswith(f"lint:release-phases: {PUBLISH}: "), err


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
]


@pytest.mark.parametrize(("text", "problems"), RED)
def test_a_broken_barrier_is_red_and_named(
    tree: Tree,
    text: str,
    problems: list[str],
) -> None:
    """Each problem is named in the one finding, with the remedy."""
    tree.plant(text)
    status, out, err = tree.judged()
    assert status == 1
    assert out == []
    assert err == red(*problems)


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
    tree.plant(text, CONTINUOUS)
    status, out, err = tree.judged()
    assert status == 1
    assert out == []
    assert err == red(STREAM_RED, name=CONTINUOUS)


def test_a_broken_barrier_raises_the_refusal(tree: Tree) -> None:
    """One broken orchestrator: a group of its one refusal, by subject."""
    tree.plant(fixture_graph("commit-point"))
    tree.track(tree.root)
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        release_phases.main([])
    [refused] = raised.value.exceptions
    assert isinstance(refused, findings.RefusedError)
    assert (str(refused), refused.subject, refused.status) == (
        "the commitment barrier is unwired:",
        PUBLISH,
        1,
    )


def test_both_orchestrators_broken_are_two_refusals_in_git_s_order(
    tree: Tree,
) -> None:
    """Each orchestrator is judged on its own: continuous.yml, then publish.yml."""
    tree.plant(fixture_graph("commit-point"))
    tree.plant(fixture_graph("commit-point", graph=STREAM), CONTINUOUS)
    status, out, err = tree.judged()
    assert (status, out) == (1, [])
    assert err == [
        *red(STREAM_RED, name=CONTINUOUS),
        *red(
            "tag job tag-extension-images calls tag-images.yml without needing"
            " attach — a registry tag is the last thing a release does (#1280)"
        ),
    ]


def test_a_workflow_yq_cannot_read_raises_the_input_refusal(tree: Tree) -> None:
    """A file yq refuses: one refusal at EXIT_ERROR, and no orchestrator after it."""
    tree.plant("on: [\n", CONTINUOUS)
    tree.plant(GOOD)
    tree.track(tree.root)
    with pytest.RaisesGroup(findings.RefusedError) as raised:
        release_phases.main([])
    [refused] = raised.value.exceptions
    assert isinstance(refused, findings.RefusedError)
    assert (refused.subject, refused.status) == ("", release_phases.EXIT_ERROR)
    assert str(refused).startswith(f"{CONTINUOUS}: ")


def test_an_argument_is_a_usage_error(capfd: pytest.CaptureFixture[str]) -> None:
    """The command reads its own files: a workflow named is argparse's error."""
    with pytest.raises(SystemExit) as exited:
        release_phases.main([PUBLISH])
    assert exited.value.code == support.USAGE
    _out, err = capfd.readouterr()
    assert err.splitlines()[-1] == (
        f"belt release-phases: error: unrecognized arguments: {PUBLISH}"
    )


def test_the_help_says_what_the_command_judges(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help: the usage, then the description."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as exited:
        release_phases.main(["--help"])
    out, err = capfd.readouterr()
    assert (exited.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt release-phases [-h]",
        "",
        "Judge each release orchestrator's commitment barrier",
    ]
