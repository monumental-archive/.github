"""The release job derives the floor from the gate's figure (#1622).

`coverage_figures.py`'s decisions, row by row, each refusal asserted by
its message. `belt derive-coverage-floor`, which reads them, is run end
to end in tests/unit/release/test_derive_coverage_floor.py, on the helpers
below.

The forge's answers are shaped on real ones: the artifacts listing and
a merge-group run read from monumental-archive/.github on 2026-11-20
(`gh api .../actions/artifacts?name=coverage-reports`, `.../runs`), with
the ids, commits and outcomes each row needs.
"""

import io
import zipfile

import pytest

from belt import findings
from belt.release import coverage_figures as figures

SHA = "977d99f0ee27ca9d8a3c9c4cf5911105c88241bf"
OTHER = "2980f36dba6e88b75ecd97536850263c140a4103"
LEGS = "python 95.23\npython-branches 91.45\n"


def artifact(
    sha: str,
    head: str,
    *,
    ident: int = 14582536594,
    run: int = 44631546473,
    expired: bool = False,
) -> dict[str, object]:
    """Build one artifacts-listing entry, in GitHub's shape.

    Returns:
        The entry.

    """
    return {
        "expired": expired,
        "id": ident,
        "name": f"coverage-figures-{sha}",
        "workflow_run": {
            "head_branch": "main",
            "head_repository_id": 1328349227,
            "head_sha": head,
            "id": run,
            "repository_id": 1328349227,
        },
    }


def listing(*entries: dict[str, object]) -> dict[str, object]:
    """Build an artifacts listing.

    Returns:
        The listing.

    """
    return {"total_count": len(entries), "artifacts": list(entries)}


def run_record(
    head: str,
    *,
    event: str = "merge_group",
    status: str = "completed",
    conclusion: str | None = "success",
) -> dict[str, object]:
    """Build one workflow run, in GitHub's shape.

    Returns:
        The run.

    """
    return {
        "conclusion": conclusion,
        "event": event,
        "head_sha": head,
        "html_url": "https://github.com/monumental-archive/.github/actions/runs/44631546473",
        "id": 44631546473,
        "name": "gate",
        "status": status,
    }


def zipped(text: str | bytes | None, member: str = figures.FILE) -> bytes:
    """Zip a figures file as the artifact download does.

    Returns:
        The archive's bytes.

    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        if text is not None:
            archive.writestr(member, text)
    return buffer.getvalue()


# Which artifacts are this commit's.
def test_the_commits_own_artifact_is_named() -> None:
    """Named for the commit, kept by a run of the commit."""
    got = figures.choose(listing(artifact(SHA, SHA)), SHA)
    assert got == [figures.Candidate(44631546473, 14582536594)]


# monumental-archive/edtf's commit 4b38f429, read 2026-12-29 (#3640): the
# ids its merge-group run and its push run gave each major's artifact.
MERGE_GROUP = 52418244802
PUSH = 52419564318


@pytest.mark.parametrize(
    ("leg", "queued", "pushed"),
    [
        ("pgrx-pg15", 18101033052, 18103050602),
        ("pgrx-pg16", 18101372058, 18100899003),
        ("pgrx-pg17", 18102670243, 18100429982),
        ("pgrx-pg18", 18100972951, 18101469592),
        ("pgrx-pg19", 18100203898, 18102503217),
    ],
)
def test_both_runs_artifacts_are_named(leg: str, queued: int, pushed: int) -> None:
    """The queue's and the push's, by run id, whichever artifact id is higher."""
    named = {"name": figures.name(SHA, leg)}
    push = artifact(SHA, SHA, ident=pushed, run=PUSH) | named
    queue = artifact(SHA, SHA, ident=queued, run=MERGE_GROUP) | named
    assert figures.choose(listing(push, queue), SHA, leg) == [
        figures.Candidate(MERGE_GROUP, queued),
        figures.Candidate(PUSH, pushed),
    ]


def test_another_commits_artifact_beside_the_commits_own_is_left_out() -> None:
    """Only what a run of this commit kept is named."""
    got = figures.choose(
        listing(
            artifact(SHA, OTHER, ident=1, run=10), artifact(SHA, SHA, ident=2, run=20)
        ),
        SHA,
    )
    assert got == [figures.Candidate(20, 2)]


def kept(sha: str, head: object, **fields: object) -> dict[str, object]:
    """Build an artifacts-listing entry kept by a run of `head`.

    Returns:
        `artifact(sha, ...)`'s entry, its keeping run's head as given,
        and any of its own fields replaced.

    """
    run = {"head_sha": head, "id": 44631546473}
    return artifact(sha, SHA) | {"workflow_run": run} | fields


NONE = f"no unexpired gate artifact coverage-figures-{SHA}"


@pytest.mark.parametrize(
    ("given", "said"),
    [
        pytest.param(given, said, id=case)
        for case, given, said in [
            ("none", listing(), NONE),
            ("expired", listing(artifact(SHA, SHA, expired=True)), NONE),
            (
                "another commit",
                listing(artifact(SHA, OTHER)),
                (
                    f"the artifact coverage-figures-{SHA} was kept by a run of {OTHER},"
                    f" not {SHA}"
                ),
            ),
            (
                "two other commits",
                listing(artifact(SHA, SHA[::-1]), artifact(SHA, OTHER)),
                (
                    f"the artifact coverage-figures-{SHA} was kept by a run of {OTHER},"
                    f" {SHA[::-1]}, not {SHA}"
                ),
            ),
            (
                "not a listing",
                ["artifacts"],
                "the artifacts listing is not one GitHub writes",
            ),
            (
                "an id not a number",
                listing(kept(SHA, SHA, id="14582536594")),
                f"the artifact coverage-figures-{SHA}'s id is not an integer",
            ),
            (
                "a run id not a number",
                listing(
                    kept(SHA, SHA, workflow_run={"head_sha": SHA, "id": "44631546473"})
                ),
                f"the artifact coverage-figures-{SHA}'s run id is not an integer",
            ),
            (
                "an id not a number beside a good one",
                listing(artifact(SHA, SHA), kept(SHA, SHA, id=True)),
                f"the artifact coverage-figures-{SHA}'s id is not an integer",
            ),
            (
                "a run not an object",
                listing(kept(SHA, SHA, workflow_run=44631546473)),
                f"the artifact coverage-figures-{SHA}'s run is not an object",
            ),
            (
                "no head",
                listing(kept(SHA, None)),
                f"the artifact coverage-figures-{SHA}'s run head is not a string",
            ),
        ]
    ],
)
def test_refusals_say_why(given: object, said: str) -> None:
    """No artifact, an expired one, another commit's, a strange listing."""
    with pytest.raises(findings.RefusedError) as raised:
        figures.choose(given, SHA)
    assert (str(raised.value), raised.value.subject, raised.value.status) == (
        said,
        "",
        1,
    )


@pytest.mark.parametrize(
    "stray",
    [
        pytest.param("an artifact", id="entry"),
        pytest.param(
            kept(SHA[::-1], SHA, workflow_run=44631546473),
            id="another name's, its run not an object",
        ),
        pytest.param(kept(SHA[::-1], SHA, id="x"), id="another name's, its id bad"),
        pytest.param(kept(SHA[::-1], None), id="another name's, no head"),
        pytest.param(kept(SHA, SHA, id="x", expired=True), id="expired, its id bad"),
    ],
)
def test_a_stray_entry_before_the_commits_own_is_passed_over(stray: object) -> None:
    """An entry not in GitHub's shape is no artifact; the next is read."""
    got = figures.choose({"artifacts": [stray, artifact(SHA, SHA)]}, SHA)
    assert got == [figures.Candidate(44631546473, 14582536594)]


# The run that kept the artifact judged the tree that lands.
@pytest.mark.parametrize("event", ["merge_group", "push"])
def test_a_green_merge_group_or_push_run_is_named(event: str) -> None:
    """Its address is what the step's log names."""
    assert (
        figures.judge(run_record(SHA, event=event), SHA)
        == "https://github.com/monumental-archive/.github/actions/runs/44631546473"
    )


@pytest.mark.parametrize(
    ("given", "said"),
    [
        pytest.param(given, said, id=case)
        for case, given, said in [
            (
                "another commit",
                run_record(OTHER),
                f"run 44631546473 is for {OTHER}, not {SHA}",
            ),
            (
                "pull request",
                run_record(SHA, event="pull_request"),
                "run 44631546473 is a pull_request run, not merge_group or push",
            ),
            (
                "in progress",
                run_record(SHA, status="in_progress", conclusion=None),
                "run 44631546473 is in_progress/None, not completed/success",
            ),
            (
                "failed",
                run_record(SHA, conclusion="failure"),
                "run 44631546473 is completed/failure, not completed/success",
            ),
            ("not a run", [SHA], "the run is not one GitHub writes"),
        ]
    ],
)
def test_judge_refusals_say_why(given: object, said: str) -> None:
    """Another commit, a pull request's run, a run not green, not a run."""
    with pytest.raises(findings.RefusedError) as raised:
        figures.judge(given, SHA)
    assert (str(raised.value), raised.value.subject, raised.value.status) == (
        said,
        "",
        1,
    )


def test_a_run_with_no_address_is_named_by_its_id() -> None:
    """The step's log names the run either way."""
    record = run_record(SHA)
    del record["html_url"]
    assert figures.judge(record, SHA) == "run 44631546473"


# The file holds `belt coverage-measure`'s leg lines and nothing else.
def test_the_lines_come_back_as_written() -> None:
    """Read out of the zip, newline-terminated."""
    assert figures.figures(figures.unpack(zipped(LEGS))) == LEGS


@pytest.mark.parametrize(
    ("data", "said"),
    [
        pytest.param(data, said, id=case)
        for case, data, said in [
            ("empty", zipped(""), "coverage-figures.txt holds no leg"),
            (
                "stray line",
                zipped("python 95.23\nupload lcov.info\n"),
                "holds a line that is not a leg: 'upload lcov.info'",
            ),
            (
                "no member",
                zipped(None),
                "the artifact holds no readable coverage-figures.txt",
            ),
            (
                "not a zip",
                b"not a zip",
                "the artifact holds no readable coverage-figures.txt",
            ),
            (
                "not UTF-8",
                zipped(b"python \xff\n"),
                (
                    "the artifact holds no readable coverage-figures.txt"
                    " (not UTF-8: byte 7 cannot be decoded)"
                ),
            ),
        ]
    ],
)
def test_figures_refusals_say_why(data: bytes, said: str) -> None:
    """Empty, a stray line, no file in the zip, not a zip, not UTF-8."""
    with pytest.raises(findings.RefusedError) as raised:
        figures.figures(figures.unpack(data))
    assert said in str(raised.value)


def damaged(packing: int, offset: int, value: int) -> bytes:
    """Zip a figures file, then change one byte of it.

    `offset` counts from the member's data, or back from its directory
    entry's end where it is negative.

    Returns:
        The archive's bytes.

    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", packing) as archive:
        archive.writestr(figures.FILE, LEGS)
    data = bytearray(buffer.getvalue())
    entry = data.index(b"PK\x01\x02")
    at = 30 + len(figures.FILE) + offset if offset >= 0 else entry - offset
    data[at] = value
    return bytes(data)


# Where a directory entry holds the member's flags, and the version of the
# format it needs.
FLAGS, NEEDS = -8, -6
ENCRYPTED, LATER = 1, 250


@pytest.mark.parametrize(
    "data",
    [
        pytest.param((zipfile.ZIP_DEFLATED, 0, 0xFF), id="deflate"),
        pytest.param((zipfile.ZIP_BZIP2, 0, 0xFF), id="bzip2"),
        pytest.param((zipfile.ZIP_LZMA, 4, 0xFF), id="lzma"),
        pytest.param((zipfile.ZIP_ZSTANDARD, 0, 0xFF), id="zstandard"),
        pytest.param((zipfile.ZIP_STORED, FLAGS, ENCRYPTED), id="encrypted"),
        pytest.param((zipfile.ZIP_STORED, NEEDS, LATER), id="a later format"),
    ],
)
def test_a_zip_whose_file_does_not_read_is_refused(data: tuple[int, int, int]) -> None:
    """The caller measures on a refusal, and never meets a codec's error (#3651)."""
    with pytest.raises(findings.RefusedError, match="holds no readable"):
        figures.unpack(damaged(*data))


def test_a_directory_that_points_outside_the_file_is_refused() -> None:
    """The end record's offset, too large: `zipfile` seeks below zero."""
    data = bytearray(zipped(LEGS))
    data[-3] = 0xFF
    with pytest.raises(findings.RefusedError, match="holds no readable"):
        figures.unpack(bytes(data))


# A pgrx job's figure: its own name, and exactly its leg (#1692).
def test_the_name_carries_the_leg() -> None:
    """`coverage-figures-pgrx-pg17-<sha>` beside the gate's own."""
    assert f"coverage-figures-{SHA}" == figures.name(SHA)
    assert f"coverage-figures-pgrx-pg17-{SHA}" == figures.name(SHA, "pgrx-pg17")


def test_choose_reads_the_legs_name_only() -> None:
    """The gate's artifact is not pg17's, and pg17's is."""
    gate = artifact(SHA, SHA, ident=1, run=10)
    pg17 = {
        **artifact(SHA, SHA, ident=2, run=20),
        "name": figures.name(SHA, "pgrx-pg17"),
    }
    got = figures.choose(listing(gate, pg17), SHA, "pgrx-pg17")
    assert got == [figures.Candidate(20, 2)]
    with pytest.raises(findings.RefusedError) as raised:
        figures.choose(listing(gate), SHA, "pgrx-pg17")
    assert f"no unexpired gate artifact coverage-figures-pgrx-pg17-{SHA}" in str(
        raised.value
    )


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("pgrx-pg18 96.5\n", "holds pgrx-pg18, not exactly pgrx-pg17"),
        (
            "pgrx-pg17 96.5\npython 90.0\n",
            "holds pgrx-pg17 python, not exactly pgrx-pg17",
        ),
    ],
)
def test_exactly_the_leg(text: str, said: str) -> None:
    """Its line alone; another major's, or a second line, is refused."""
    assert figures.figures("pgrx-pg17 96.5\n", "pgrx-pg17") == "pgrx-pg17 96.5\n"
    with pytest.raises(findings.RefusedError) as raised:
        figures.figures(text, "pgrx-pg17")
    assert said in str(raised.value)
