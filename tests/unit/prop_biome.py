"""biome.py's three commands, on any tree and any report biome writes.

The properties of `test_biome.py`'s fixed rows (#3665), over generated
reports, statuses and lists of tracked files, git and biome answered in
this process and the config composed as an empty object (its own properties are
`prop_biome_config.py`'s):

- Round trip (T): the counts are read exactly from a summary of whole
  numbers, none below zero, and the files of the diagnostics by name.
- Conservation (C): a lint is clean exactly when biome found nothing and
  read every file; a run that read none is the skip; a fix ends 0
  exactly when it read a summary, else with biome's status.
- Refusal (R): any other report, and every config the belt does not
  read, is refused by name, never in a traceback.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import errno
import json
import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import biome, biome_config, types_lint
from belt.decoded import UndecodableError, as_object, load_json
from tests.support import git_lists
from tests.support.answering import Answer, Call, answering
from tests.support.ended import Ended, ended
from tests.support.prop_json import JSON

STATUS = st.integers(min_value=-15, max_value=255)
# How the system refuses to start a program, and the status the belt gives it.
UNSTARTED = st.sampled_from([
    (FileNotFoundError, 127),
    (NotADirectoryError, 126),
    (PermissionError, 126),
])
COUNT = st.just(0) | st.integers(min_value=0)
CLEAN = biome.Summary(0, 0, 0, 0, 0, 1)
COUNTS = st.one_of(
    st.builds(biome.Summary, *([COUNT] * len(CLEAN))),
    # Every count but the files read at zero.
    st.builds(biome.Summary, *([st.just(0)] * 4), COUNT, COUNT),
)
# A report that holds no summary of the shape read: none, or any other.
OTHER = st.one_of(
    st.none(),
    JSON.map(lambda value: json.dumps(value).encode()),
    JSON.map(lambda value: json.dumps({"summary": value}).encode()),
    st.binary(),
)


def report(counts: biome.Summary, more: object = None) -> bytes:
    """Write a report with this summary, as biome does: `bad.ts` where one is unread.

    Returns:
        The document.

    """
    summary = {**counts._asdict(), "duration": more}
    unread = {"category": "fs/io", "location": {"path": "bad.ts", "start": more}}
    finding = {"category": "format", "location": {"path": "red.ts"}}
    listed = [finding, *([unread] * min(counts.skipped, 2))]
    return json.dumps({"summary": summary, "diagnostics": listed}).encode()


@given(COUNTS, JSON)
def test_the_counts_are_read(counts: biome.Summary, more: object) -> None:
    """Whatever stands beside them."""
    assert biome.counts(as_object(load_json(report(counts, more)), "report")) == counts


@given(
    COUNTS,
    st.sampled_from(biome.Summary._fields),
    JSON,
    st.sampled_from(["drop", "replace"]),
)
def test_a_count_that_is_no_count_is_none(
    counts: biome.Summary, count: str, value: object, how: str
) -> None:
    """Never zero in its place."""
    summary: dict[str, object] = counts._asdict()
    if how == "drop":
        del summary[count]
    else:
        summary[count] = value
    fits = how == "replace" and type(value) is int and value >= 0
    assert (biome.counts({"summary": summary}) is not None) == fits


DIAGNOSTIC = st.tuples(
    st.sampled_from([
        biome.UNREAD,
        "format",
        "fs/cantRead",
        "lint/suspicious/noDebugger",
        "ci",
    ]),
    st.sampled_from(["a.ts", "b.ts", "c.ts"]) | st.text(),
)


@given(st.lists(DIAGNOSTIC))
def test_only_a_file_not_read_is_named(found: list[tuple[str, str]]) -> None:
    """In order, whatever findings stand beside it."""
    listed = [{"category": kind, "location": {"path": path}} for kind, path in found]
    paths = [path for kind, path in found if kind == biome.UNREAD]
    assert biome.unread({"diagnostics": listed}) == paths


@given(st.lists(DIAGNOSTIC), JSON)
def test_a_diagnostic_of_another_shape_is_refused_by_its_place(
    found: list[tuple[str, str]], location: object
) -> None:
    """One that says a file was not read, and does not say which."""
    listed: list[object] = [
        {"category": category, "location": {"path": path}} for category, path in found
    ]
    listed.append({"category": biome.UNREAD, "location": location})
    with pytest.raises(UndecodableError, match=rf"^diagnostics\[{len(found)}\]: loc"):
        biome.unread({"diagnostics": listed})


class Tree(NamedTuple):
    """What is tracked, and whether the dependencies are installed."""

    manifests: list[str]
    installed: list[str]
    nested: list[str]
    paths: list[str]

    def answer(self, call: Call) -> Answer:
        """Answer git: its exclude file, or the files a list of the belt's names.

        Returns:
            The answer.

        """
        if "rev-parse" in call.argv:
            return Answer(out=b"exclude\n")
        if "--literal-pathspecs" in call.argv:
            return git_lists.holds(call, tracked=False)
        listed = {
            biome.NESTED: self.nested,
            biome.FILES: self.paths,
            types_lint.MANIFESTS: self.manifests,
        }[tuple(call.argv[call.argv.index("--") + 1 :])]
        return git_lists.listed(call, listed)

    def plant(self) -> None:
        """Write the files where the command stands; `wide.ts` holds an ignore."""
        for name in self.paths:
            Path(name).parent.mkdir(exist_ok=True)
            wide = "// biome-ignore-all lint: x\n" if name == "wide.ts" else ""
            Path(name).write_text(wide)
        for name in self.installed:
            Path(name).mkdir()


type Said = biome.Summary | bytes | None


def ran(
    mode: str, tree: Tree, status: int | type[OSError], said: Said
) -> tuple[Ended, list[Call]]:
    """Run a command in a tree, biome ending with this status and report.

    A status that is an error is why biome cannot be started.

    Returns:
        How it ended, and each run of biome.

    """

    def answer(call: Call) -> Answer:
        if call.program == "git":
            return tree.answer(call)
        if not isinstance(status, int):
            raise status(errno.ENOENT, "gone")
        if "--reporter=json" in call.argv and said is not None:
            written = said if isinstance(said, bytes) else report(said)
            Path(call.after("--reporter-file")).write_bytes(written)
        return Answer(status)

    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
        answering(answer) as tools,
    ):
        patched.chdir(scratch)
        patched.setattr(biome_config, "text", lambda: "{}\n")
        tree.plant()
        got = ended(biome.TASKS[mode], lambda: biome.main([mode]))
        runs = [call for call in tools.calls if call.program == "biome"]
        kept = [path.read_text() for path in Path().glob(".belt/*")]
        assert kept == (["{}\n"] if runs else [])
    return got, runs


PATHS = st.lists(st.sampled_from(["a.ts", "é d/b.css", "wide.ts"]), unique=True)
MANIFESTS = st.sampled_from([[], ["package.json"]])
TREE = st.builds(
    Tree,
    MANIFESTS,
    st.sampled_from([[], ["node_modules"]]),
    st.lists(st.sampled_from(["biome.jsonc", "x/biome.json"]), unique=True),
    PATHS,
)


@given(st.sampled_from(sorted(biome.TASKS)), TREE)
def test_a_tree_is_skipped_refused_or_judged(mode: str, tree: Tree) -> None:
    """Biome runs exactly once where nothing of the tree stops it."""
    got, runs = ran(mode, tree, 0, CLEAN)
    types = mode == "types"
    wide = mode == "lint" and "wide.ts" in tree.paths
    if types and not tree.manifests:
        why = "no package.json tracked"
    elif types and not tree.installed:
        why = None
    elif not tree.paths:
        why = "nothing biome parses is tracked"
    elif tree.nested or wide:
        why = None
        assert all(f"  tracked: {name}\n" in got.err for name in tree.nested)
    else:
        assert (got.status, got.err, len(runs)) == (0, "", 1)
        return
    assert runs == []
    skipped = "" if why is None else f"{biome.TASKS[mode]}: {why}, skipped\n"
    assert (got.status, got.out) == (int(why is None), skipped)


JUDGED = PATHS.map(lambda paths: ["a.ts", *(p for p in paths if p == "é d/b.css")])


@given(st.sampled_from(["lint", "types"]), MANIFESTS, JUDGED, STATUS, COUNTS | OTHER)
def test_a_lint_is_clean_exactly_where_every_file_was_read_and_is(
    mode: str, manifests: list[str], paths: list[str], status: int, said: Said
) -> None:
    """Whatever biome's own status; no file read is the skip."""
    if mode == "types":
        manifests = ["package.json"]
    got, runs = ran(mode, Tree(manifests, ["node_modules"], [], paths), status, said)
    task = biome.TASKS[mode]
    skipped = ["--skip=project", "--skip=types"] if mode == "lint" and manifests else []
    counted = isinstance(said, biome.Summary) and any(said[:4])
    # A red shows the human report too.
    assert [[w for w in run.argv if w.startswith("--skip")] for run in runs] == [
        skipped
    ] * (1 + counted)
    if isinstance(said, biome.Summary) and not counted:
        read = said.changed + said.unchanged
        line = f"clean across {read} files" if read else f"{biome.NOTHING}, skipped"
        assert got == (0, f"{task}: {line}\n", "")
        return
    assert (got.status, got.out) == (1, "")
    if isinstance(said, biome.Summary):
        head = "{} error(s), {} warning(s), {} info(s) — ".format(*said)
        assert (f"{task}: {head}" in got.err) == any(said[:3])
        unread = f"{task}: biome could not read {said.skipped} file(s)"
        assert (unread in got.err) == ("\n  bad.ts\n" in got.err) == (said.skipped > 0)
        assert "red.ts" not in got.err


@given(JUDGED, STATUS, COUNTS | OTHER)
def test_a_fix_ends_0_exactly_where_it_read_a_summary(
    paths: list[str], status: int, said: Said
) -> None:
    """Else with biome's status; what it left is the lint's to say."""
    got, runs = ran("fix", Tree([], [], [], paths), status, said)
    line = f"fix:biome: {biome.NOTHING}, skipped\n"
    out = line if isinstance(said, biome.Summary) and not any(said) else ""
    assert got == (0 if isinstance(said, biome.Summary) else status, out, "")
    assert len(runs) == 1


@given(st.sampled_from(sorted(biome.TASKS)), JUDGED, UNSTARTED)
def test_a_biome_that_cannot_start_is_refused(
    mode: str, paths: list[str], unstarted: tuple[type[OSError], int]
) -> None:
    """By its name and the system's reason, from each command alike."""
    reason, status = unstarted
    tree = Tree(["package.json"], ["node_modules"], [], paths)
    got, runs = ran(mode, tree, reason, None)
    assert (got.status, got.out, len(runs)) == (status, "", 1)
    assert got.err.startswith(f"{biome.TASKS[mode]}: biome: gone\n")
