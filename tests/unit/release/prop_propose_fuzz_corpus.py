"""propose_fuzz_corpus.py, on artifacts, proposals and forges nobody wrote.

The properties of `test_propose_fuzz_corpus.py`'s fixed rows (#3257,
#3650), over generated paths and generated runs. The artifact and the
summaries were written by a job that ran the repository's code, and an
old proposal's branch can hold anything a person pushed; their paths
become files on the runner and entries of a commit:

- Containment (V): a path the rule accepts, joined to a directory, names
  a file inside it, at a corpus path of a target; and the refusal of any
  other path is said, never raised.
- Conservation (P): every file of an old proposal is carried with its own
  blob id, or dropped, or its target's to have judged again, and one of
  them alone; and only a target whose every leg reported has (#3910).
- Round trip (T): `corpora` gives each target of a matrix by a directory
  whose files are at a corpus path, and `read_summaries` each file's text
  by its leg, in name order.
- Model (O): `handover` says what a runner staged and whether it
  reported; `plan` leaves in the candidates what was staged tonight and
  files of the old proposal as they were, names each one it drops, and
  says there is something to write exactly where the default branch lacks
  one of them or an old proposal stands; `propose` then leaves the branch
  at the default branch's head plus those files, or gone.
- Refusal (R): on any matrix, summary, artifact and answer of the forge, a
  run ends or is refused by name, with nothing written to the forge by a
  plan or by a refused artifact.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import posixpath
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, fuzz_search
from belt.release import proposal, propose_fuzz_corpus
from tests.support import ended as endings
from tests.support import prop_artifact, prop_held_forge
from tests.support import shared as support
from tests.support.outcome import outcome
from tests.support.prop_json import JSON
from tests.support.workflow_command import read_back

# Segments the shapes are made of, those a path must never hold, and any
# text at all.
SEGMENTS: st.SearchStrategy[str] = (
    st.sampled_from(["fuzz", "corpus", "testdata", "FuzzX", "t", "a-1", "", ".", ".."])
    | st.text()
)
PATHS: st.SearchStrategy[str] = st.lists(SEGMENTS, max_size=7).map("/".join)
SHAPED: st.SearchStrategy[str] = st.builds(
    "{}/{}".format,
    st.sampled_from(["fuzz/corpus/t", "fuzz/corpus", "a/testdata/fuzz/FuzzX"]),
    SEGMENTS,
)

# Few enough directories and names that files share one, and a target
# reported, silent or gone each comes up.
DIRECTORIES: st.SearchStrategy[str] = st.sampled_from(["a", "b", "c", "d"])
NAMES: st.SearchStrategy[str] = st.builds(
    "{}{}".format, st.sampled_from(["", *fuzz_search.CRASHES]), st.integers(0, 9)
)
OLD: st.SearchStrategy[dict[str, str]] = st.dictionaries(
    st.builds("{}/{}".format, DIRECTORIES, NAMES), st.text("0123456789abcdef")
)


@given(PATHS | SHAPED)
@example("fuzz/corpus/t/..")
@example("fuzz/corpus/t/a\n")
@example("/fuzz/corpus/t/a")
def test_an_accepted_path_stays_inside_a_corpus_directory(path: str) -> None:
    """Accepted: normal, relative, and one name under a corpus directory."""
    if propose_fuzz_corpus.corpus_path_refusal(path):
        return
    assert posixpath.normpath(path) == path
    assert not posixpath.isabs(path)
    directory, name = posixpath.split(path)
    assert name
    parent = posixpath.dirname(directory)
    assert parent == "fuzz/corpus" or f"/{parent}".endswith("/testdata/fuzz")


# The legs that search each directory's target, one a platform, and whether
# each reported; a directory not named is no target's.
LEGS: st.SearchStrategy[dict[str, list[bool]]] = st.dictionaries(
    DIRECTORIES, st.lists(st.booleans(), min_size=1, max_size=3)
)


@given(OLD, LEGS)
def test_every_old_file_has_one_end(
    old: dict[str, str], tracked: dict[str, list[bool]]
) -> None:
    """Carried whole, dropped by name, or left to the search that judged it."""
    targets = {
        directory: propose_fuzz_corpus.Target(
            directory, tuple(f"fuzz-{directory} ({at})" for at in range(len(said)))
        )
        for directory, said in tracked.items()
    }
    legs = {
        f"fuzz-{directory} ({at})"
        for directory, said in tracked.items()
        for at, is_heard in enumerate(said)
        if is_heard
    }
    reported = {directory for directory, said in tracked.items() if all(said)}
    ends = propose_fuzz_corpus.ends(old, targets, legs)
    judged = {
        path
        for path in old
        if path[0] in reported and not path[2:].startswith(fuzz_search.CRASHES)
    }
    assert sorted([*ends.carried, *ends.dropped, *judged]) == sorted(old)
    assert ends.carried.items() <= old.items()
    assert {path[0] for path in ends.dropped}.isdisjoint(tracked)
    assert {target.name: {*target.legs} for target in ends.silent} == {
        path[0]: {*targets[path[0]].legs} - legs
        for path in old
        if path[0] in tracked.keys() - reported
    }


MAIN = "a" * 40
OLD_HEAD = "b" * 40
CUT = "d" * 40
# Two Rust targets and two Go ones, and the names a matrix gives them. The
# last package is a directory a corpus file of another target can stand at.
TARGET: st.SearchStrategy[dict[str, str]] = st.one_of(
    st.fixed_dictionaries({
        "kind": st.just("rust"),
        "target": st.sampled_from(["t", "u-1"]),
        "leg": st.sampled_from(["fuzz-t", "fuzz-u"]),
    }),
    st.fixed_dictionaries({
        "kind": st.just("go"),
        "target": st.sampled_from(["FuzzX", "Fuzz"]),
        "leg": st.sampled_from(["fuzz-x", "fuzz-y"]),
        "package": st.sampled_from([".", "a/b", "testdata/fuzz/FuzzX"]),
    }),
)
MATRIX: st.SearchStrategy[list[dict[str, str]]] = st.lists(TARGET, max_size=4)
FIELDS: st.SearchStrategy[object] = st.fixed_dictionaries(
    {},
    optional={
        "kind": st.sampled_from(["go", "rust"]) | JSON,
        "target": st.text() | JSON,
        "leg": st.text() | JSON,
        "package": st.text() | JSON,
    },
)
# Corpus paths, one of them a file where another's directory goes.
SEED: st.SearchStrategy[str] = st.sampled_from([
    "fuzz/corpus/t/a",
    "fuzz/corpus/t/crash-b",
    "fuzz/corpus/u-1/a",
    "a/b/testdata/fuzz/FuzzX/a",
    "testdata/fuzz/Fuzz/oom-c",
    "testdata/fuzz/FuzzX/testdata",
    "testdata/fuzz/FuzzX/testdata/fuzz/FuzzX/a",
])
FILES: st.SearchStrategy[dict[str, bytes]] = st.dictionaries(
    SEED | st.sampled_from(["README.md", ".github/workflows/x.yml"]),
    st.binary(max_size=2),
)
ONLY_FILES: st.SearchStrategy[prop_artifact.Kind] = st.just("file")
STAGED: st.SearchStrategy[prop_artifact.Download] = prop_artifact.downloads(
    prop_artifact.entries(SEED, ONLY_FILES)
    | prop_artifact.entries(SEED | prop_artifact.PATH)
)
REPORTS: st.SearchStrategy[list[prop_artifact.Entry]] = prop_artifact.entries(
    st.sampled_from(["fuzz-t.md", "fuzz-u.md", "fuzz-x.md", "notes.txt"]), ONLY_FILES
)
SUMMARIES: st.SearchStrategy[list[prop_artifact.Entry]] = REPORTS | (
    prop_artifact.entries(prop_artifact.NAME.map("{}.md".format) | prop_artifact.PATH)
)
# An input the step did not set, or set empty, by its name.
UNSET: st.SearchStrategy[dict[str, str | None]] = prop_held_forge.unset(
    "CANDIDATES",
    "SUMMARIES",
    "FUZZ_TARGETS",
    "BODY",
    "GH_TOKEN",
    "GITHUB_REPOSITORY",
    "DEFAULT_BRANCH",
    "GITHUB_OUTPUT",
    "SUMMARY",
    "GITHUB_STEP_SUMMARY",
)
HANDOVER = {"SUMMARY", "GITHUB_STEP_SUMMARY", "CANDIDATES", "GITHUB_OUTPUT"}
PLAN = {
    "CANDIDATES",
    "SUMMARIES",
    "FUZZ_TARGETS",
    "BODY",
    "GH_TOKEN",
    "GITHUB_REPOSITORY",
    "DEFAULT_BRANCH",
    "GITHUB_OUTPUT",
}
OUTPUTS = {False: "false", True: "true"}


def is_utf8(text: bytes) -> bool:
    """Say whether bytes are UTF-8.

    Returns:
        Whether they decode.

    """
    return text.decode(errors="replace").encode() == text


@given(MATRIX)
def test_each_target_is_given_by_the_directory_its_corpus_is_in(
    matrix: list[dict[str, str]],
) -> None:
    """With every leg it has, and a file in the directory is at a corpus path."""
    found = propose_fuzz_corpus.corpora(json.dumps(matrix))
    legs = [(target.name, leg) for target in found.values() for leg in target.legs]
    assert sorted(legs) == sorted((entry["target"], entry["leg"]) for entry in matrix)
    assert {target.name for target in found.values()} == {
        entry["target"] for entry in matrix
    }
    for directory, target in found.items():
        assert posixpath.basename(directory) == target.name
        assert not propose_fuzz_corpus.corpus_path_refusal(f"{directory}/seed")


@given((st.lists(FIELDS | JSON, max_size=3) | JSON).map(json.dumps) | st.text())
def test_any_matrix_is_read_or_refused(matrix: str) -> None:
    """A target by each directory, or the reader's own refusal."""
    found = outcome(lambda: propose_fuzz_corpus.corpora(matrix))
    if isinstance(found, findings.RefusedError):
        assert str(found)
    else:
        assert all(directory.endswith(t.name) for directory, t in found.items())


@given(SUMMARIES)
def test_every_summary_is_read_or_the_tree_is_refused(
    drawn: list[prop_artifact.Entry],
) -> None:
    """Each file's text by its leg; a link is not read; no other kind is one."""
    with tempfile.TemporaryDirectory() as scratch:
        laid = prop_artifact.lay(Path(scratch), drawn)
        top = {path.name for path in Path(scratch).glob("*.md")}
        # A directory made for an entry below it stands at the top too.
        files = {e.path: e for e in laid if e.path in top and e.kind == "file"}
        links = {e.path for e in laid if e.path in top and e.kind == "link"}
        readable = all(is_utf8(entry.text) for entry in files.values())
        if top - links != files.keys() or not readable:
            with pytest.raises(findings.RefusedError):
                propose_fuzz_corpus.read_summaries(Path(scratch))
            return
        said = propose_fuzz_corpus.read_summaries(Path(scratch))
    assert list(said) == [name.removesuffix(".md") for name in sorted(files)]
    for leg, text in said.items():
        # The one reader of text ends a line at a CRLF as at an LF.
        read = files[f"{leg}.md"].text.decode()
        assert text.split() == read.split()


class Step:
    """One step of the propose job, or of a runner: its trees and inputs."""

    def __init__(
        self,
        scratch: str,
        staged: prop_artifact.Download,
        reports: list[prop_artifact.Entry],
        matrix: list[dict[str, str]],
    ) -> None:
        """Lay both downloads out, and set every input a mode reads."""
        self.tmp = Path(scratch)
        self.candidates = self.tmp / "candidates"
        self.place = staged.place
        self.laid = staged.lay(self.candidates)
        self.summaries = self.tmp / "summaries"
        self.summaries.mkdir()
        self.reports = prop_artifact.lay(self.summaries, reports)
        self.words = self.tmp / "body.md"
        self.output = self.tmp / "output"
        self.page = self.tmp / "page"
        self.summary = self.tmp / "summary.md"
        self.env = {
            "CANDIDATES": str(self.candidates),
            "SUMMARIES": str(self.summaries),
            "FUZZ_TARGETS": json.dumps(matrix),
            "BODY": str(self.words),
            "GH_TOKEN": support.FAKE_CREDENTIAL,
            "GITHUB_REPOSITORY": prop_held_forge.REPO,
            "DEFAULT_BRANCH": "main",
            "GITHUB_OUTPUT": str(self.output),
            "APP_SLUG": "org-propose",
            "GITHUB_SERVER_URL": "https://forge.example",
            "GITHUB_RUN_ID": "99",
            "SUMMARY": str(self.summary),
            "GITHUB_STEP_SUMMARY": str(self.page),
        }

    def run(
        self, forge: prop_held_forge.Held, mode: str, unset: dict[str, str | None]
    ) -> endings.Ended:
        """Run one mode on a forge, some inputs empty or not set.

        Returns:
            How it ended.

        """
        return forge.run(lambda: propose_fuzz_corpus.main([mode]), self.env | unset)

    def whole(self) -> bool:
        """Say whether every entry staged is a file at a corpus path.

        Returns:
            Whether the artifact is one to take.

        """
        return self.place in {None, "directory"} and all(
            entry.kind == "directory"
            or (
                entry.kind == "file"
                and not propose_fuzz_corpus.corpus_path_refusal(entry.path)
            )
            for entry in self.laid
        )

    def directories(self) -> set[str]:
        """Name the directories staged, where no old file can be written.

        Returns:
            Each one's path.

        """
        return {entry.path for entry in self.laid if entry.kind == "directory"}

    def held(self) -> dict[str, bytes]:
        """Read the candidates, which after a plan are the whole proposal.

        Returns:
            Each file's bytes by its path.

        """
        return {
            path.relative_to(self.candidates).as_posix(): path.read_bytes()
            for path in self.candidates.rglob("*")
            if path.is_file()
        }


@given(STAGED, st.none() | st.binary(), UNSET)
def test_a_runner_says_what_it_hands_on(
    staged: prop_artifact.Download,
    summary: bytes | None,
    unset: dict[str, str | None],
) -> None:
    """Whether a file was staged, and a summary written, which its page shows."""
    forge = prop_held_forge.Held({}, {})
    with tempfile.TemporaryDirectory() as scratch:
        step = Step(scratch, staged, [], [])
        if summary is not None:
            step.summary.write_bytes(summary)
        ended = step.run(forge, "handover", unset)
        assert not forge.made
        if HANDOVER & unset.keys() or not is_utf8(summary or b""):
            assert ended.status == 1
            assert ended.err
            assert not step.output.exists()
            return
        assert (ended.status, ended.err) == (0, "")
        files = any(entry.kind in {"file", "sealed"} for entry in step.laid)
        assert dict(read_back(step.output.read_text())) == {
            "staged": OUTPUTS[files],
            "reported": OUTPUTS[summary is not None],
        }
        shown = step.page.read_bytes() if step.page.exists() else b""
        assert shown.split() == (summary or b"").split()


def proposed(
    main: dict[str, bytes],
    old: dict[str, bytes] | None,
    cut: dict[str, bytes],
    broken: prop_held_forge.Broken | None,
) -> prop_held_forge.Held:
    """Hold a repository, its old proposal cut from a commit that held `cut`.

    Returns:
        The repository.

    """
    forge = prop_held_forge.Held({"main": MAIN}, {MAIN: main, CUT: cut}, CUT)
    if old is not None:
        forge.refs[propose_fuzz_corpus.BRANCH] = OLD_HEAD
        forge.commits[OLD_HEAD] = old
        forge.pulls[propose_fuzz_corpus.BRANCH] = prop_held_forge.Pull("17")
    forge.broken = broken
    return forge


def cannot_stand(paths: set[str]) -> bool:
    """Say whether one of the paths is a directory of another.

    Returns:
        Whether no one tree can hold a file at each.

    """
    return any(other.startswith(f"{path}/") for path in paths for other in paths)


@given(st.dictionaries(SEED, st.binary()), st.dictionaries(SEED, st.binary()))
def test_a_carried_file_is_written_or_named(
    staged: dict[str, bytes], old: dict[str, bytes]
) -> None:
    """Beside tonight's files, or refused where no tree can hold both."""
    # No tree of the forge's holds a file where it holds a directory.
    staged, old = tree_of(staged), tree_of(old)
    forge = prop_held_forge.Held({}, {OLD_HEAD: old})
    carried = {path: proposal.blob_id(text) for path, text in old.items()}
    with tempfile.TemporaryDirectory() as scratch:
        entries = [prop_artifact.Entry(p, "file", text) for p, text in staged.items()]
        root = Path(scratch)
        assert prop_artifact.lay(root, entries) == entries
        ended = forge.run(
            lambda: propose_fuzz_corpus.carry(prop_held_forge.REPO, carried, root), {}
        )
        if cannot_stand(staged.keys() | old.keys()):
            assert ended.status == 1
            assert "could not write " in ended.err
        else:
            assert (ended.status, ended.err) == (0, "")
            for path, text in (staged | old).items():
                assert (root / path).read_bytes() == text


def tree_of(files: dict[str, bytes]) -> dict[str, bytes]:
    """Leave out each file whose path is another's directory.

    Returns:
        The files one tree can hold.

    """
    return {
        path: text
        for path, text in files.items()
        if not any(other.startswith(f"{path}/") for other in files)
    }


@given(
    st.builds(proposed, FILES, st.none() | FILES, FILES, prop_held_forge.BROKEN),
    STAGED,
    REPORTS | SUMMARIES,
    MATRIX,
    UNSET,
)
# An old file whose target did not report tonight, carried as it was.
@example(
    proposed({}, {"fuzz/corpus/t/a": b"one"}, {}, None),
    prop_artifact.Download("directory", []),
    [],
    [{"kind": "rust", "target": "t", "leg": "fuzz-t"}],
    {},
)
# A runner whose summary holds a NUL.
@example(
    proposed({}, None, {}, None),
    prop_artifact.Download(
        "directory", [prop_artifact.Entry("fuzz/corpus/t/a", "file", b"one")]
    ),
    [prop_artifact.Entry("fuzz-t.md", "file", b"a\0b\n")],
    [{"kind": "rust", "target": "t", "leg": "fuzz-t"}],
    {},
)
# A directory staged where an old file goes.
@example(
    proposed({}, {"fuzz/corpus/t/a": b""}, {}, None),
    prop_artifact.Download(
        "directory", [prop_artifact.Entry("fuzz/corpus/t/a", "directory", b"")]
    ),
    [],
    [{"kind": "rust", "target": "t", "leg": "fuzz-t"}],
    {},
)
# A summary that ends in a carriage return alone, and one that holds a NUL.
@example(
    proposed({}, None, {}, None),
    prop_artifact.Download(
        "directory", [prop_artifact.Entry("fuzz/corpus/t/a", "file", b"")]
    ),
    [
        prop_artifact.Entry("fuzz-t.md", "file", b"\r"),
        prop_artifact.Entry("fuzz-u.md", "file", b"\0"),
    ],
    [],
    {},
)
def test_what_is_planned_is_what_is_proposed(
    forge: prop_held_forge.Held,
    staged: prop_artifact.Download,
    reports: list[prop_artifact.Entry],
    matrix: list[dict[str, str]],
    unset: dict[str, str | None],
) -> None:
    """Tonight's files and the old proposal's, as they were, and nothing else."""
    main = dict(forge.commits[MAIN])
    before = dict(forge.refs)
    old = dict(forge.commits.get(OLD_HEAD, {}))
    with tempfile.TemporaryDirectory() as scratch:
        step = Step(scratch, staged, reports, matrix)
        tonight = step.held() if step.whole() else {}
        planned = step.run(forge, "plan", unset)
        assert not forge.wrote
        assert forge.refs == before
        if planned.status:
            assert planned.err
            assert not step.output.exists()
            assert (
                PLAN & unset.keys()
                or not step.whole()
                or isinstance(
                    outcome(lambda: propose_fuzz_corpus.read_summaries(step.summaries)),
                    findings.RefusedError,
                )
                or forge.struck
                or cannot_stand(tonight.keys() | old.keys())
                or step.directories() & old.keys()
            )
            return
        assert not PLAN & unset.keys()
        assert step.whole()
        assert planned.err == ""
        kept = step.held()
        assert tonight.items() <= kept.items()
        fresh = {path: text for path, text in kept.items() if main.get(path) != text}
        if not forge.struck:
            carried = {path: kept[path] for path in kept.keys() - tonight.keys()}
            assert carried.items() <= old.items()
            assert carried.keys().isdisjoint(main)
            writes = bool(fresh) or propose_fuzz_corpus.BRANCH in before
            assert dict(read_back(step.output.read_text())) == {
                "writes": OUTPUTS[writes]
            }
        words = decoded.text_file(step.words)
        for line in planned.out.splitlines():
            if line.startswith("dropped "):
                path = line.removeprefix("dropped ").partition(":")[0]
                assert path in old
                assert path not in kept or path in tonight
                assert f"- `{path}`" in words
        ended = step.run(forge, "propose", {})
    assert forge.files("main") == main
    if forge.struck:
        assert ended.status in {0, 1}
        return
    assert (ended.status, ended.err) == (0, "")
    if fresh:
        assert forge.files(propose_fuzz_corpus.BRANCH) == main | kept
        # GitHub shows a NUL as U+FFFD, and takes the body with it there.
        shown = words.replace("\0", "\ufffd")
        assert forge.pulls[propose_fuzz_corpus.BRANCH].body == shown
    else:
        assert propose_fuzz_corpus.BRANCH not in forge.refs
        assert not forge.pulls
