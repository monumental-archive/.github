"""release_phases's helpers, shared by both suites (#2706).

tests/unit/test_release_phases.py and its tests/repo twin import them
from here: a helper two suites need lives in tests/support.
"""

PUBLISH = ".github/workflows/publish.yml"
CONTINUOUS = ".github/workflows/continuous.yml"
# The smallest graph the barrier rules accept, with one tag job whose
# needs are filled in per row.
FIXTURE = """\
on:
  workflow_call:
permissions: {}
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
permissions: {}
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


STREAM_RED = (
    "tag job tag calls tag-images.yml without needing a sign.yml job"
    " — with no attach, a tag names only signed bytes (#1280)"
)
