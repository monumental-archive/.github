"""`belt propose-fuzz-corpus` against a stubbed forge (#1897).

The command turns the scheduled search's artifact into a pull request.
The artifact was written by the job that ran the repository's code, so
the rows that matter most are its refusals: a path outside the two
corpus shapes, a `..` segment and a symbolic link each refuse the whole
artifact, by name, with nothing committed. Each row runs `main` in
process against tests/unit/release/stub_forge.py's stubbed `gh`, first on
PATH, which answers every call and records each one, so a row asserts
exactly what was written.

How the branch is rebuilt, moved and closed is belt/release/proposal.py's,
whose rows are in test_proposal.py. The rows here hold what this command
hands it: what tonight's runners staged, and each end an old proposal's
directory comes to (#3257).

Each row asserts the message, not just the exit status.
"""

from __future__ import annotations

import json
import os
import shutil
from typing import TYPE_CHECKING

import pytest

from belt import commits, decoded
from belt.release import forge as release_forge
from belt.release import proposal, propose_fuzz_corpus
from tests.support import machine
from tests.support import shared as support
from tests.unit.release import stub_forge

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import standins

COMMAND = "propose-fuzz-corpus"
REPO = stub_forge.REPO
OID = stub_forge.OID
MAIN = stub_forge.MAIN
BRANCH_HEAD = stub_forge.BRANCH_HEAD
OUTSIDE = (
    "outside fuzz/corpus/<target>/<file> and <dirs>/testdata/fuzz/Fuzz<Name>/<file>"
)
TITLE = "test: add inputs that reach new code"
CORPUS = "fuzz/corpus/parse_marker"
SEEDS = "internal/policy/testdata/fuzz/FuzzLoad"
SUMMARY = "- `parse_marker`: corpus 10% to 11%"
REPORTED = f"`fuzz-parse-marker`:\n\n{SUMMARY}"
OPENING = (
    "The scheduled fuzz search kept these inputs (#1897):\n\n"
    "each raised its target's corpus coverage, or crashed it.\n\n"
)
CLOSING = (
    "This branch is rebuilt on every run, and a commit pushed to it is lost."
    " A `crash-` file is a failing input: fix it in a pull request of its own"
    " that carries the file."
)
# The fuzz job's matrix, as belt/audit_legs.py writes it.
MATRIX = (
    '[{"kind":"rust","target":"parse_marker","leg":"fuzz-parse-marker"},'
    '{"kind":"go","target":"FuzzLoad","leg":"fuzz-internal-policy-load",'
    '"package":"internal/policy","module":"."}]'
)
# The calls a plan makes: reads alone.
READS = [
    f"GET repos/{REPO}/git/matching-refs/heads/main",
    f"GET repos/{REPO}/git/trees/{MAIN}?recursive=1",
    f"GET repos/{REPO}/git/matching-refs/heads/fuzz-corpus",
]


class Forge(stub_forge.Forge):
    """The stubbed forge, with the summaries tree the fuzz job hands over."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        store: standins.Store,
    ) -> None:
        """Lay out the stub and the artifact, then one runner's summary."""
        super().__init__(tmp_path, monkeypatch, capfd, COMMAND, store)
        self.summaries = self.tmp / "summaries"
        self.summaries.mkdir()
        self.reports("fuzz-parse-marker", SUMMARY)
        self.words = self.tmp / "body.md"
        self.env |= {
            "SUMMARIES": str(self.summaries),
            "FUZZ_TARGETS": MATRIX,
            "BODY": str(self.words),
        }

    def reports(self, leg: str, line: str) -> None:
        """Hand over the summary of a runner whose search judged."""
        (self.summaries / f"{leg}.md").write_text(f"{line}\n")

    def held(self) -> dict[str, bytes]:
        """Read the candidates, which after a plan are the whole proposal.

        Returns:
            Each file's bytes by its repository path.

        """
        return {
            path.relative_to(self.artifact).as_posix(): path.read_bytes()
            for path in sorted(self.artifact.rglob("*"))
            if path.is_file()
        }

    def planned(self) -> str:
        """Run `plan`, which must pass, and read its step output.

        Returns:
            What it wrote to GITHUB_OUTPUT.

        """
        status, self.out, err = self.run("plan")
        assert status == 0, err
        return (self.tmp / "output").read_text()


@pytest.fixture
def forge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Forge:
    """Give each row its own Forge.

    Returns:
        The row's Forge.

    """
    return Forge(tmp_path, monkeypatch, capfd, store)


# Each mode's inputs in the order it reads them, and each one's refusal.
MODE_INPUTS = {
    "handover": ("SUMMARY", "GITHUB_STEP_SUMMARY", "CANDIDATES", "GITHUB_OUTPUT"),
    "plan": (
        "CANDIDATES",
        "SUMMARIES",
        "FUZZ_TARGETS",
        "BODY",
        "GH_TOKEN",
        "GITHUB_REPOSITORY",
        "DEFAULT_BRANCH",
        "GITHUB_OUTPUT",
    ),
}
REFUSALS = {
    "SUMMARY": "SUMMARY must be set",
    "GITHUB_STEP_SUMMARY": "GITHUB_STEP_SUMMARY must be set",
    "CANDIDATES": (
        "CANDIDATES must be set (the downloaded fuzz-corpus-candidates artifact)"
    ),
    "SUMMARIES": "SUMMARIES must be set (the downloaded fuzz-corpus-summary-* tree)",
    "FUZZ_TARGETS": "FUZZ_TARGETS must be set (the fuzz job's matrix)",
    "BODY": "BODY must be set (where the pull request's body is written)",
    "GH_TOKEN": "GH_TOKEN must be set (the job's own token)",
    "GITHUB_REPOSITORY": "GITHUB_REPOSITORY must be set",
    "DEFAULT_BRANCH": "DEFAULT_BRANCH must be set",
    "GITHUB_OUTPUT": "GITHUB_OUTPUT must be set",
}


@pytest.mark.parametrize(
    ("mode", "first"),
    [(mode, name) for mode, names in MODE_INPUTS.items() for name in names],
)
def test_the_first_input_not_set_is_the_one_named(
    forge: Forge, mode: str, first: str
) -> None:
    """An input and every later one unset: it is named, before any other act."""
    summary = forge.tmp / "summary.md"
    summary.write_text("- `parse_marker`: 1 kept\n")
    page = forge.tmp / "page"
    forge.env |= {"SUMMARY": str(summary), "GITHUB_STEP_SUMMARY": str(page)}
    forge.plant("fuzz/corpus/parse_marker/abc")
    names = MODE_INPUTS[mode]
    status, out, err = forge.run(mode, *names[names.index(first) :])
    assert (status, out, err) == (1, "", f"{COMMAND}: {REFUSALS[first]}\n")
    assert forge.calls() == []
    assert not page.exists()
    assert not (forge.tmp / "output").exists()


@pytest.mark.parametrize(
    ("unset", "why"),
    [
        (("CANDIDATES", "BODY"), REFUSALS["CANDIDATES"]),
        (("BODY", "GH_TOKEN"), "BODY must be set (the body `plan` wrote)"),
        (("GH_TOKEN",), "GH_TOKEN must be set (the propose App token)"),
    ],
)
def test_propose_names_the_first_input_not_set(
    forge: Forge, unset: tuple[str, ...], why: str
) -> None:
    """Its own two, then the job's, before any call."""
    status, out, err = forge.run("propose", *unset)
    assert (status, out, err) == (1, "", f"{COMMAND}: {why}\n")
    assert forge.calls() == []


def test_a_mode_is_required(forge: Forge) -> None:
    """No mode is argparse's usage error, listing the three."""
    with pytest.raises(SystemExit) as stopped:
        propose_fuzz_corpus.main([])
    assert stopped.value.code == support.USAGE
    assert "{handover,plan,propose}" in forge.capfd.readouterr().err


def test_a_path_outside_the_corpus_shapes_is_refused_by_name(forge: Forge) -> None:
    """A workflow file beside a good seed: the whole artifact is refused."""
    forge.plant("fuzz/corpus/parse_marker/abc")
    forge.plant(".github/workflows/x.yml")
    status, out, err = forge.run("propose")
    assert status == 1, out
    assert err == (
        f"{COMMAND}: the artifact is refused whole; nothing is committed\n"
        f"  refused .github/workflows/x.yml: {OUTSIDE}\n"
    )
    assert forge.calls() == []


def test_every_refused_path_is_named(forge: Forge) -> None:
    """Two paths outside the shapes: each is said before the artifact goes."""
    forge.plant("fuzz/corpus/parse_marker/abc")
    forge.plant(".github/workflows/x.yml")
    forge.plant("src/lib.rs")
    status, out, err = forge.run("plan")
    assert status == 1, out
    assert err == (
        f"{COMMAND}: the artifact is refused whole; nothing is committed\n"
        f"  refused .github/workflows/x.yml: {OUTSIDE}\n"
        f"  refused src/lib.rs: {OUTSIDE}\n"
    )


def test_a_link_to_a_directory_is_refused_and_never_entered(forge: Forge) -> None:
    """A linked directory is one refused entry; what it holds is not listed."""
    outside = forge.tmp / "outside"
    outside.mkdir()
    (outside / "abc").write_text("x")
    (forge.artifact / "fuzz/corpus").mkdir(parents=True)
    (forge.artifact / "fuzz/corpus/t").symlink_to(outside)
    status, out, err = forge.run("plan")
    assert status == 1, out
    assert err == (
        f"{COMMAND}: the artifact is refused whole; nothing is committed\n"
        f"  refused fuzz/corpus/t: a symbolic link\n"
    )


def test_a_symbolic_link_is_refused_by_name(forge: Forge) -> None:
    """A link at a corpus path is refused, and nothing is committed."""
    (forge.artifact / "fuzz/corpus/t").mkdir(parents=True)
    (forge.artifact / "fuzz/corpus/t/abc").symlink_to("/etc/passwd")
    status, out, err = forge.run("propose")
    assert status == 1, out
    assert err == (
        f"{COMMAND}: the artifact is refused whole; nothing is committed\n"
        f"  refused fuzz/corpus/t/abc: a symbolic link\n"
    )
    assert forge.calls() == []


def test_a_file_that_is_not_regular_is_refused_by_name(forge: Forge) -> None:
    """A named pipe at a corpus path is no file to commit."""
    (forge.artifact / "fuzz/corpus/t").mkdir(parents=True)
    os.mkfifo(forge.artifact / "fuzz/corpus/t/abc")
    status, out, err = forge.run("plan")
    assert status == 1, out
    assert err == (
        f"{COMMAND}: the artifact is refused whole; nothing is committed\n"
        f"  refused fuzz/corpus/t/abc: not a regular file\n"
    )


def test_a_candidates_path_that_is_a_link_is_refused(forge: Forge) -> None:
    """A link to a directory is never read as the artifact."""
    linked = forge.tmp / "linked"
    linked.symlink_to(forge.artifact)
    forge.env["CANDIDATES"] = str(linked)
    status, out, err = forge.run("plan")
    assert status == 1, out
    assert err == f"{COMMAND}: {linked} is not the downloaded artifact directory\n"
    assert forge.calls() == []


def test_an_artifact_that_is_a_file_is_refused_by_name(forge: Forge) -> None:
    """The job that wrote it put a file where its directory goes (#3650)."""
    handed = forge.tmp / "handed"
    handed.write_text("x")
    forge.env["CANDIDATES"] = str(handed)
    said = f"{COMMAND}: {handed} is not the downloaded artifact directory\n"
    assert forge.run("plan") == (1, "", said)
    assert forge.calls() == []


def test_an_artifact_that_cannot_be_listed_is_refused(forge: Forge) -> None:
    """A directory the reader cannot open fails by name, never as empty."""
    sealed = forge.artifact / "fuzz"
    sealed.mkdir()
    with machine.sealed(sealed):
        status, out, err = forge.run("plan")
    assert status == 1, out
    assert err == f"{COMMAND}: could not list {forge.artifact}\n"


def test_each_path_is_held_to_the_corpus_shapes() -> None:
    """No filesystem entry is named `..`, so the reader is held directly."""
    rows = (
        ("fuzz/corpus/../x", "a '..' segment"),
        ("fuzz/corpus/t/..", "a '..' segment"),
        ("a/./testdata/fuzz/FuzzX/f", "a '.' segment"),
        ("fuzz/corpus/t/a b", "a segment outside [A-Za-z0-9._-]"),
        ("fuzz/corpus/t/x/y", OUTSIDE),
        ("fuzz/corpus/t", OUTSIDE),
        ("testdata/fuzz/Fuzz-x/abc", OUTSIDE),
        ("fuzz/corpus/t/abc", ""),
        ("internal/policy/testdata/fuzz/FuzzLoad/crash-abc", ""),
        ("testdata/fuzz/FuzzLoad/abc", ""),
        ("testdata/fuzz/Fuzz/abc", ""),
    )
    for path, why in rows:
        assert why == propose_fuzz_corpus.corpus_path_refusal(path), path


def test_what_was_staged_is_planned_with_reads_alone(forge: Forge) -> None:
    """No old proposal: the staged files are the whole of it, and nothing written."""
    forge.plant(f"{CORPUS}/abc", "raise")
    forge.plant(f"{SEEDS}/crash-f00d", "go test fuzz v1\n")
    assert forge.planned() == "writes=true\n"
    assert forge.out == "2 corpus file(s) to propose, every one at a corpus path\n"
    assert forge.calls() == READS
    assert forge.held() == {
        f"{CORPUS}/abc": b"raise",
        f"{SEEDS}/crash-f00d": b"go test fuzz v1\n",
    }
    assert forge.words.read_text() == f"{OPENING}{REPORTED}\n\n{CLOSING}"


def test_a_target_that_reported_replaces_its_directory_and_keeps_its_old_crash_files(
    forge: Forge,
) -> None:
    """What it did not stage again is gone, but a crash no search replays stays."""
    forge.branch(
        "fuzz-corpus",
        BRANCH_HEAD,
        {
            f"{CORPUS}/kept": b"old",
            f"{CORPUS}/flat": b"flat",
            f"{CORPUS}/crash-a": b"boom",
            f"{CORPUS}/timeout-b": b"slow",
            f"{CORPUS}/oom-c": b"big",
        },
    )
    forge.plant(f"{CORPUS}/kept", "old")
    forge.plant(f"{CORPUS}/new", "raise")
    assert forge.planned() == "writes=true\n"
    assert forge.held() == {
        f"{CORPUS}/crash-a": b"boom",
        f"{CORPUS}/kept": b"old",
        f"{CORPUS}/new": b"raise",
        f"{CORPUS}/oom-c": b"big",
        f"{CORPUS}/timeout-b": b"slow",
    }
    assert forge.words.read_text() == f"{OPENING}{REPORTED}\n\n{CLOSING}"


def test_a_target_that_did_not_report_keeps_every_old_file(forge: Forge) -> None:
    """The bytes are the forge's, and the body says whose word is missing."""
    text = bytes(range(256))
    forge.branch(
        "fuzz-corpus", BRANCH_HEAD, {f"{SEEDS}/a": text, f"{SEEDS}/crash-b": b"boom"}
    )
    assert forge.planned() == "writes=true\n"
    assert forge.held() == {f"{SEEDS}/a": text, f"{SEEDS}/crash-b": b"boom"}
    assert forge.out == (
        "fuzz-internal-policy-load did not report:"
        " what was proposed for FuzzLoad is carried\n"
        "2 corpus file(s) to propose, every one at a corpus path\n"
    )
    assert forge.words.read_text() == (
        f"{OPENING}{REPORTED}\n\n"
        "- `FuzzLoad` (fuzz-internal-policy-load): did not report on this run;"
        " what was proposed for it is carried as it was\n\n"
        f"{CLOSING}"
    )


# One target on two platforms, as belt/audit_legs.py plans it (#3910).
BOTH = ("fuzz-parse-marker (linux-x64)", "fuzz-parse-marker (linux-arm64)")
TWO_LEGS = json.dumps([
    {"kind": "rust", "target": "parse_marker", "leg": leg} for leg in BOTH
])


@pytest.mark.parametrize("silent", [BOTH[:1], BOTH[1:], BOTH])
def test_a_target_with_a_silent_leg_keeps_every_old_file(
    forge: Forge, silent: tuple[str, ...]
) -> None:
    """Whichever leg it is: an input may reach new code on that platform alone."""
    (forge.summaries / "fuzz-parse-marker.md").unlink()
    forge.env["FUZZ_TARGETS"] = TWO_LEGS
    reported = [leg for leg in BOTH if leg not in silent]
    for leg in reported:
        forge.reports(leg, SUMMARY)
    forge.branch("fuzz-corpus", BRANCH_HEAD, {f"{CORPUS}/a": b"one"})
    forge.plant(f"{CORPUS}/new", "raise")
    assert forge.planned() == "writes=true\n"
    assert forge.held() == {f"{CORPUS}/a": b"one", f"{CORPUS}/new": b"raise"}
    said = ", ".join(silent)
    assert forge.out.startswith(
        f"{said} did not report: what was proposed for parse_marker is carried\n"
    )
    assert (
        f"- `parse_marker` ({said}): did not report on this run;"
        in forge.words.read_text()
    )


def test_a_target_whose_every_leg_reported_was_judged_again(forge: Forge) -> None:
    """What neither staged is gone, and no leg is said to be silent."""
    (forge.summaries / "fuzz-parse-marker.md").unlink()
    forge.env["FUZZ_TARGETS"] = TWO_LEGS
    for leg in BOTH:
        forge.reports(leg, SUMMARY)
    forge.branch("fuzz-corpus", BRANCH_HEAD, {f"{CORPUS}/a": b"one"})
    forge.plant(f"{CORPUS}/new", "raise")
    assert forge.planned() == "writes=true\n"
    assert forge.held() == {f"{CORPUS}/new": b"raise"}
    assert "did not report" not in forge.words.read_text()


def test_each_leg_s_summary_says_which_leg_wrote_it(forge: Forge) -> None:
    """Two platforms of one target: what each reached stands under its name."""
    (forge.summaries / "fuzz-parse-marker.md").unlink()
    forge.env["FUZZ_TARGETS"] = TWO_LEGS
    x64, arm = BOTH
    forge.reports(x64, "- `parse_marker`: corpus 10% to 11%")
    forge.reports(arm, "- `parse_marker`: corpus 10% to 14%")
    forge.plant(f"{CORPUS}/new", "raise")
    assert forge.planned() == "writes=true\n"
    assert forge.words.read_text() == (
        f"{OPENING}"
        f"`{arm}`:\n\n- `parse_marker`: corpus 10% to 14%\n\n"
        f"`{x64}`:\n\n- `parse_marker`: corpus 10% to 11%\n\n"
        f"{CLOSING}"
    )


def test_a_leg_s_name_that_is_not_utf_8_is_written_as_its_escape() -> None:
    """A runner names its file, so the body can be written whatever it names."""
    none = propose_fuzz_corpus.Ends({}, [], [])
    said = propose_fuzz_corpus.body({"fuzz-\udcff": "- kept\n"}, none)
    assert said == f"{OPENING}`fuzz-\\udcff`:\n\n- kept\n\n{CLOSING}"


def test_the_proposals_title_passes_a_list_of_own_parts(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The real committed takes it where `core` alone is allowed (#3292)."""
    config = tmp_path / "committed.toml"
    config.write_text(decoded.text_file(commits.RULES) + 'allowed_scopes = ["core"]\n')
    title = propose_fuzz_corpus.TITLE.encode()
    status = commits.run(config, "--commit-file", "-", stdin=title)
    out, err = capfd.readouterr()
    assert status == 0, out + err


def test_each_silent_target_has_a_line_of_its_own(forge: Forge) -> None:
    """No runner reported: two targets carried, two lines, one paragraph."""
    (forge.summaries / "fuzz-parse-marker.md").unlink()
    forge.branch(
        "fuzz-corpus", BRANCH_HEAD, {f"{CORPUS}/a": b"one", f"{SEEDS}/b": b"two"}
    )
    assert forge.planned() == "writes=true\n"
    carried = (
        "did not report on this run; what was proposed for it is carried as it was"
    )
    assert forge.words.read_text() == (
        f"{OPENING}"
        f"- `parse_marker` (fuzz-parse-marker): {carried}\n"
        f"- `FuzzLoad` (fuzz-internal-policy-load): {carried}\n\n"
        f"{CLOSING}"
    )


def test_a_carried_file_the_forge_will_not_give_is_named(forge: Forge) -> None:
    """Its path is what a reader knows; nothing is said to be written."""
    forge.branch("fuzz-corpus", BRANCH_HEAD, {f"{SEEDS}/a": b"one"})
    oid = proposal.blob_id(b"one")
    (forge.state / "refuse").write_text(f"GET repos/{REPO}/git/blobs/{oid}\n")
    status, out, err = forge.run("plan")
    assert status == 1, out
    assert f"{COMMAND}: could not read {SEEDS}/a, blob {oid}\n" in err
    assert not (forge.tmp / "output").exists()


@pytest.mark.parametrize(
    ("staged", "old"),
    [
        ("testdata", "testdata/fuzz/FuzzX/a"),
        ("testdata/fuzz/FuzzX/a", "testdata"),
    ],
)
def test_a_carried_file_that_cannot_stand_beside_a_staged_one_is_named(
    forge: Forge, staged: str, old: str
) -> None:
    """One's path is the other's directory: no tree holds both (#3650)."""
    seeds = "testdata/fuzz/FuzzX"
    forge.env["FUZZ_TARGETS"] = (
        '[{"kind":"go","target":"FuzzX","leg":"fuzz-x","package":"."},'
        '{"kind":"go","target":"FuzzX","leg":"fuzz-y",'
        f'"package":"{seeds}"}}]'
    )
    forge.plant(f"{seeds}/{staged}")
    forge.branch("fuzz-corpus", BRANCH_HEAD, {f"{seeds}/{old}": b"one"})
    status, out, err = forge.run("plan")
    assert status == 1, out
    assert err == f"{COMMAND}: could not write {seeds}/{old} from the old proposal\n"
    assert not (forge.tmp / "output").exists()


def test_what_a_silent_target_staged_stands_over_its_old_file(forge: Forge) -> None:
    """A crash staged by a run that never judged: tonight's bytes, not read again."""
    forge.branch("fuzz-corpus", BRANCH_HEAD, {f"{SEEDS}/crash-a": b"old"})
    forge.plant(f"{SEEDS}/crash-a", "tonight")
    assert forge.planned() == "writes=true\n"
    assert forge.held() == {f"{SEEDS}/crash-a": b"tonight"}
    assert not any("/git/blobs/" in call for call in forge.calls())


def test_a_directory_no_target_reads_is_dropped_and_the_body_names_each_path(
    forge: Forge,
) -> None:
    """A renamed target's inputs, its crash included, and a gone Go target's."""
    forge.branch(
        "fuzz-corpus",
        BRANCH_HEAD,
        {
            "fuzz/corpus/gone/a": b"one",
            "fuzz/corpus/gone/crash-b": b"boom",
            "testdata/fuzz/FuzzLoad/c": b"three",
        },
    )
    forge.plant(f"{CORPUS}/abc")
    assert forge.planned() == "writes=true\n"
    assert forge.held() == {f"{CORPUS}/abc": b"x"}
    assert forge.out == (
        "dropped fuzz/corpus/gone/a: no target reads it\n"
        "dropped fuzz/corpus/gone/crash-b: no target reads it\n"
        "dropped testdata/fuzz/FuzzLoad/c: no target reads it\n"
        "1 corpus file(s) to propose, every one at a corpus path\n"
    )
    assert forge.words.read_text() == (
        f"{OPENING}{REPORTED}\n\n"
        "Dropped: no target reads these\n\n"
        "- `fuzz/corpus/gone/a`\n"
        "- `fuzz/corpus/gone/crash-b`\n"
        "- `testdata/fuzz/FuzzLoad/c`\n\n"
        f"{CLOSING}"
    )


def test_an_old_proposal_is_only_what_the_default_branch_lacks(forge: Forge) -> None:
    """A merged input, a seed main has since changed, and a file outside: neither.

    Main took both paths after the branch was cut, so the branch added them.
    """
    forge.cut_from({})
    forge.branch(
        "main", MAIN, {f"{SEEDS}/merged": b"one", f"{SEEDS}/changed": b"today"}
    )
    forge.branch(
        "fuzz-corpus",
        BRANCH_HEAD,
        {
            f"{SEEDS}/merged": b"one",
            f"{SEEDS}/changed": b"yesterday",
            ".github/workflows/x.yml": b"pushed by hand",
        },
    )
    assert forge.planned() == "writes=true\n"
    assert forge.held() == {}
    assert "did not report" not in forge.words.read_text()
    assert forge.out == "0 corpus file(s) to propose, every one at a corpus path\n"


def test_a_file_the_default_branch_has_since_removed_is_not_the_old_proposal_s(
    forge: Forge,
) -> None:
    """It is on the branch because the branch was cut from an older main.

    A crash of a target that reported and a seed of a silent one, each
    beside one of its kind the branch did add.
    """
    older = {f"{CORPUS}/crash-fixed": b"boom", f"{SEEDS}/renamed": b"seed"}
    added = {f"{CORPUS}/crash-new": b"bang", f"{SEEDS}/kept": b"raise"}
    forge.cut_from(older)
    forge.branch("fuzz-corpus", BRANCH_HEAD, older | added)
    assert forge.planned() == "writes=true\n"
    assert forge.held() == added


def test_a_repository_with_no_target_left_ends_its_old_proposal(forge: Forge) -> None:
    """An empty matrix is an answer: every input dropped, and the PR closed."""
    (forge.summaries / "fuzz-parse-marker.md").unlink()
    forge.env["FUZZ_TARGETS"] = "[]"
    forge.branch("fuzz-corpus", BRANCH_HEAD, {f"{CORPUS}/a": b"one"})
    (forge.state / "open").write_text("17\n")
    assert forge.planned() == "writes=true\n"
    assert forge.out == (
        f"dropped {CORPUS}/a: no target reads it\n"
        "0 corpus file(s) to propose, every one at a corpus path\n"
    )
    status, out, err = forge.run("propose")
    assert status == 0, err
    assert out == ("closed PR #17\ndeleted fuzz-corpus: nothing is left to propose\n")


def test_a_truncated_tree_is_refused_and_nothing_is_written(forge: Forge) -> None:
    """Any of the three: a file it holds could read as absent, so the plan ends."""
    forge.plant(f"{CORPUS}/abc")
    forge.cut_from({})
    forge.branch("fuzz-corpus", BRANCH_HEAD, {})
    for oid in (BRANCH_HEAD, stub_forge.OLD_MAIN, MAIN):
        (forge.state / f"tree-{oid}").write_text('{"truncated": true, "tree": []}')
        status, out, err = forge.run("plan")
        assert status == 1, out
        assert err == (
            f"{COMMAND}: the forge returned the tree of {oid} truncated;"
            " nothing is written\n"
        )
        assert not (forge.tmp / "output").exists()
        assert not forge.words.exists()


def test_the_job_reads_the_forge_with_its_own_token_on_contents_alone(
    forge: Forge,
) -> None:
    """Every call before the mint reads git, which `contents: read` allows.

    With an old proposal, a carried blob and a pull request open: a call
    that asked about pull requests would need every caller's stub to grant
    it (docs/release.md).
    """
    forge.branch("fuzz-corpus", BRANCH_HEAD, {f"{SEEDS}/a": b"old"})
    (forge.state / "open").write_text("17\n")
    forge.planned()
    assert forge.calls() == [
        *READS,
        f"GET repos/{REPO}/compare/{MAIN}...{BRANCH_HEAD}",
        f"GET repos/{REPO}/git/trees/{MAIN}?recursive=1",
        f"GET repos/{REPO}/git/trees/{BRANCH_HEAD}?recursive=1",
        f"GET repos/{REPO}/git/blobs/{proposal.blob_id(b'old')}",
    ]


def test_the_app_s_token_is_not_asked_for_with_nothing_to_commit_and_no_branch(
    forge: Forge,
) -> None:
    """Nothing staged, or only what main holds, and no old proposal: writes=false.

    The step that mints is gated on this output (tests/repo/
    test_fuzz_search.py).
    """
    forge.branch("main", MAIN, {f"{CORPUS}/abc": b"x"})
    forge.env["CANDIDATES"] = str(forge.tmp / "never" / "downloaded")
    assert forge.planned() == "writes=false\n"
    forge.env["CANDIDATES"] = str(forge.artifact)
    forge.plant(f"{CORPUS}/abc")
    assert forge.planned() == "writes=false\nwrites=false\n"


def test_an_old_proposal_with_nothing_left_is_one_to_end(forge: Forge) -> None:
    """Its inputs raise nothing now: no file, but the branch is there to end."""
    forge.branch("fuzz-corpus", BRANCH_HEAD, {f"{CORPUS}/flat": b"flat"})
    assert forge.planned() == "writes=true\n"
    assert forge.held() == {}
    assert forge.calls()[-1] == READS[-1]


@pytest.mark.parametrize(
    ("matrix", "why"),
    [
        ("{}", "FUZZ_TARGETS is not a list"),
        ("[1]", "an entry of FUZZ_TARGETS is not an object"),
        ('[{"kind":"rust"}]', "a target of FUZZ_TARGETS is not a string"),
        ('[{"kind":"rust","target":"t"}]', "t's leg is not a string"),
        (
            '[{"kind":"go","target":"FuzzX","leg":"x"}]',
            "FuzzX's package is not a string",
        ),
    ],
)
def test_a_matrix_of_another_shape_is_refused(
    forge: Forge, matrix: str, why: str
) -> None:
    """Never read as a tree with fewer targets, which would drop their inputs."""
    forge.env["FUZZ_TARGETS"] = matrix
    status, out, err = forge.run("plan")
    assert (status, out, err) == (1, "", f"{COMMAND}: {why}\n")
    assert forge.calls() == []


def test_a_root_package_s_seeds_are_its_target_s(forge: Forge) -> None:
    """`.` is the root: the directory has no package in front."""
    forge.env["FUZZ_TARGETS"] = (
        '[{"kind":"go","target":"FuzzX","leg":"fuzz-x","package":"."}]'
    )
    forge.branch("fuzz-corpus", BRANCH_HEAD, {"testdata/fuzz/FuzzX/a": b"one"})
    assert forge.planned() == "writes=true\n"
    assert forge.held() == {"testdata/fuzz/FuzzX/a": b"one"}


def test_what_is_planned_is_what_is_proposed(forge: Forge) -> None:
    """The plan's files and words, under this command's branch and title."""
    forge.branch("fuzz-corpus", BRANCH_HEAD, {f"{SEEDS}/a": b"old"})
    forge.plant(f"{CORPUS}/abc", "raise")
    assert forge.planned() == "writes=true\n"
    status, out, err = forge.run("propose")
    assert status == 0, err
    assert forge.added() == {f"{CORPUS}/abc": b"raise", f"{SEEDS}/a": b"old"}
    message = decoded.as_object(forge.commit()["message"], "message")
    assert message["headline"] == TITLE
    assert (forge.state / "body").read_text() == forge.words.read_text()
    assert forge.argv()[-1] == (
        f"pr create --repo {REPO} --head fuzz-corpus --base main"
        f" --title {TITLE} --body-file -"
    )
    assert out == (
        f"fuzz-corpus is {MAIN} plus {OID}, signature verified\n"
        f"opened https://github.com/{REPO}/pull/18\n"
    )


def test_a_plan_that_holds_nothing_closes_the_open_pull_request(forge: Forge) -> None:
    """No file left: `propose` ends the proposal and commits nothing."""
    forge.branch("fuzz-corpus", BRANCH_HEAD, {f"{CORPUS}/flat": b"flat"})
    (forge.state / "open").write_text("17\n")
    assert forge.planned() == "writes=true\n"
    status, out, err = forge.run("propose")
    assert status == 0, err
    assert forge.calls()[-2:] == [
        "pr close",
        f"DELETE repos/{REPO}/git/refs/heads/fuzz-corpus",
    ]
    assert "graphql createCommitOnBranch" not in forge.calls()
    assert out == ("closed PR #17\ndeleted fuzz-corpus: nothing is left to propose\n")


def test_a_refused_call_names_itself_and_stops_there(forge: Forge) -> None:
    """A 403 says which call was refused, and nothing after it is made."""
    forge.plant(f"{CORPUS}/abc")
    for made, what in enumerate(
        (
            "read the head of main",
            f"read the tree of {MAIN}",
            "read the head of fuzz-corpus",
        ),
        1,
    ):
        (forge.state / "calls").unlink(missing_ok=True)
        (forge.state / "refuse").write_text(READS[made - 1] + "\n")
        status, out, err = forge.run("plan")
        assert status == 1, out
        assert err == (
            "gh: Resource not accessible by integration (HTTP 403)\n"
            f"{COMMAND}: could not {what}\n"
            "  HTTP/2.0 403 Forbidden\n"
            "  X-Github-Request-Id: STUB:633\n"
        )
        assert forge.calls() == READS[:made]


def test_no_commit_in_the_answer_is_refused(forge: Forge) -> None:
    """An empty oid is never read back as a commit, nor the branch moved to it."""
    forge.plant(f"{CORPUS}/abc")
    forge.words.write_text("the body")
    (forge.state / "oid").write_text("")
    status, out, err = forge.run("propose")
    assert status == 1, out
    assert err == f"{COMMAND}: the API returned no commit\n"
    assert forge.calls()[-1] == "graphql createCommitOnBranch"


class Runners(Forge):
    """One runner per target (#1899): every staging runner reaches the PR."""

    def runner(self, name: str, files: dict[str, str]) -> None:
        """Run one fuzz runner's hand-over, then its two uploads' `if:`.

        A runner whose hand-over says `staged=true` uploads its stage
        into the candidates tree, and one that says `reported=true` its
        summary into the summaries tree, as the propose job's merged
        downloads lay them out.

        """
        stage = self.tmp / "runners" / name / "stage"
        stage.mkdir(parents=True)
        for path, text in files.items():
            (stage / path).parent.mkdir(parents=True, exist_ok=True)
            (stage / path).write_text(text)
        summary = self.tmp / "runners" / name / f"{name}.md"
        summary.write_text(f"- `{name}`: {len(files)} kept\n")
        output = self.tmp / "runners" / name / "output"
        for key, value in {
            "CANDIDATES": str(stage),
            "SUMMARY": str(summary),
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(self.tmp / "runners" / name / "page"),
        }.items():
            self.monkeypatch.setenv(key, value)
        assert propose_fuzz_corpus.main(["handover"]) == 0
        said = output.read_text().splitlines()
        if "staged=true" in said:
            shutil.copytree(stage, self.artifact, dirs_exist_ok=True)
        if "reported=true" in said:
            shutil.copy(summary, self.summaries / summary.name)


@pytest.fixture
def runners(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    store: standins.Store,
) -> Runners:
    """Give each row its own Runners.

    Returns:
        The row's Runners.

    """
    return Runners(tmp_path, monkeypatch, capfd, store)


def test_two_staging_runners_and_one_quiet_one_make_one_proposal(
    runners: Runners,
) -> None:
    """Both staging runners' files are planned, and all three summaries said."""
    (runners.summaries / "fuzz-parse-marker.md").unlink()
    runners.runner("go-FuzzLoad", {f"{SEEDS}/f1": "g"})
    runners.runner("rust-parse_date", {})
    runners.runner("rust-parse_marker", {f"{CORPUS}/abc": "r"})
    assert runners.planned() == "writes=true\n"
    assert runners.held() == {f"{CORPUS}/abc": b"r", f"{SEEDS}/f1": b"g"}
    assert runners.words.read_text() == (
        f"{OPENING}"
        "`go-FuzzLoad`:\n\n- `go-FuzzLoad`: 1 kept\n\n"
        "`rust-parse_date`:\n\n- `rust-parse_date`: 0 kept\n\n"
        "`rust-parse_marker`:\n\n- `rust-parse_marker`: 1 kept\n\n"
        f"{CLOSING}"
    )


def test_the_commit_lists_its_files_in_byte_order(forge: Forge) -> None:
    """`t-x` before `t/`: the order of the path's bytes, not its parts'."""
    forge.plant("fuzz/corpus/t/abc")
    forge.plant("fuzz/corpus/t-x/abc")
    forge.words.write_text("the body")
    status, _, err = forge.run("propose")
    assert status == 0, err
    assert list(forge.added()) == ["fuzz/corpus/t-x/abc", "fuzz/corpus/t/abc"]


@pytest.mark.parametrize(
    "summary",
    ["- `FuzzX`: crashed in FuzzX\n\n", "- `t`: kept, line broken here  \n"],
)
def test_a_summary_loses_only_its_trailing_newlines(forge: Forge, summary: str) -> None:
    """The summary's own last characters stay; a link before or after it is not read."""
    only = forge.summaries / "fuzz-parse-marker.md"
    only.write_text(summary)
    for beside in ("a.md", "z.md"):
        (forge.summaries / beside).symlink_to(only)
    forge.planned()
    assert forge.words.read_text() == (
        f"{OPENING}`fuzz-parse-marker`:\n\n{summary.rstrip(chr(10))}\n\n{CLOSING}"
    )


def test_a_summary_that_is_no_file_is_refused(forge: Forge) -> None:
    """A directory or a pipe by a summary's name ends the plan by name (#3650)."""
    strange = forge.summaries / "fuzz-x.md"
    said = f"{COMMAND}: {strange} is not a runner's summary; nothing is committed\n"
    strange.mkdir()
    assert forge.run("plan") == (1, "", said)
    strange.rmdir()
    os.mkfifo(strange)
    assert forge.run("plan") == (1, "", said)
    assert forge.calls() == []


def test_a_summary_that_cannot_be_read_is_refused(forge: Forge) -> None:
    """Named before any call; it ended in a `PermissionError` (#3650)."""
    sealed = forge.summaries / "fuzz-parse-marker.md"
    machine.seal(sealed)
    said = f"{COMMAND}: {sealed} cannot be read; nothing is committed\n"
    assert forge.run("plan") == (1, "", said)
    assert forge.calls() == []


def test_no_summaries_tree_is_no_target_reporting(forge: Forge) -> None:
    """A summaries download that made no directory: the body has none."""
    forge.plant(f"{CORPUS}/abc")
    forge.env["SUMMARIES"] = str(forge.tmp / "never-downloaded")
    assert forge.planned() == "writes=true\n"
    assert forge.words.read_text() == f"{OPENING}{CLOSING}"


def test_a_runner_that_staged_says_so_and_pages_its_summary(
    forge: Forge,
) -> None:
    """handover: the summary onto the job's page, and both outputs true."""
    summary = forge.tmp / "summary.md"
    summary.write_text("- `parse_marker`: 1 kept\n")
    page = forge.tmp / "page"
    page.write_text("before\n")
    forge.plant(f"{CORPUS}/abc")
    forge.env |= {"SUMMARY": str(summary), "GITHUB_STEP_SUMMARY": str(page)}
    status, out, err = forge.run("handover")
    assert status == 0, err
    assert out == "the search staged inputs; the propose job proposes them\n"
    assert page.read_text() == "before\n- `parse_marker`: 1 kept\n"
    assert (forge.tmp / "output").read_text() == "staged=true\nreported=true\n"


def test_a_runner_that_never_judged_reports_nothing(forge: Forge) -> None:
    """handover: directories alone staged and no summary, so no page either."""
    page = forge.tmp / "page"
    (forge.artifact / CORPUS).mkdir(parents=True)
    forge.env |= {
        "SUMMARY": str(forge.tmp / "never-written.md"),
        "GITHUB_STEP_SUMMARY": str(page),
    }
    status, out, err = forge.run("handover")
    assert status == 0, err
    assert out == "the search staged nothing\n"
    assert not page.exists()
    assert (forge.tmp / "output").read_text() == "staged=false\nreported=false\n"


def test_a_pr_call_without_the_repository_is_refused_by_the_stub(
    forge: Forge,
) -> None:
    """The stub answers as gh does outside a git repository."""
    forge.inputs()
    forge.capfd.readouterr()
    done = release_forge.gh("pr", "edit", "17", "--title", "t")
    assert done.returncode == 1, done.stdout
    assert forge.capfd.readouterr().err == (
        "failed to run git: fatal: not a git repository\n"
    )
