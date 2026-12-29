"""biome.py's three commands, on any tree and any report biome writes.

The properties of `test_biome.py`'s fixed rows (#3665), over generated
reports, statuses and lists of tracked files, git and biome answered in
this process and the generated config left empty (its own properties are
`prop_biome_config.py`'s):

- Round trip (T): the counts are read exactly from a summary of three
  whole numbers, none below zero.
- Conservation (C): a lint is clean exactly when it read three zeros; a
  fix ends 0 exactly when it read a summary, else with biome's status.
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
COUNT = st.integers(min_value=0) | st.just(0)
COUNTS = st.tuples(COUNT, COUNT, COUNT) | st.just((0, 0, 0))
# A report that holds no summary of the shape read: none, or any other.
OTHER = st.one_of(
    st.none(),
    JSON.map(lambda value: json.dumps(value).encode()),
    JSON.map(lambda value: json.dumps({"summary": value}).encode()),
    st.binary(),
)


def report(counts: tuple[int, int, int], more: object = None) -> bytes:
    """Write a report with this summary, as biome does.

    Returns:
        The document.

    """
    summary = dict(zip(biome.SEVERITIES, counts, strict=True)) | {"changed": more}
    return json.dumps({"summary": summary, "diagnostics": more}).encode()


@given(COUNTS, JSON)
def test_the_counts_are_read(counts: tuple[int, int, int], more: object) -> None:
    """Whatever stands beside them."""
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "report.json"
        path.write_bytes(report(counts, more))
        assert biome.counts(path) == list(counts)


@given(
    COUNTS,
    st.sampled_from(biome.SEVERITIES),
    JSON,
    st.sampled_from(["drop", "replace"]),
)
def test_a_count_that_is_no_count_is_none(
    counts: tuple[int, int, int], severity: str, value: object, how: str
) -> None:
    """Never zero in its place."""
    summary: dict[str, object] = dict(zip(biome.SEVERITIES, counts, strict=True))
    if how == "drop":
        del summary[severity]
    else:
        summary[severity] = value
    fits = how == "replace" and type(value) is int and value >= 0
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "report.json"
        path.write_text(json.dumps({"summary": summary}))
        assert (biome.counts(path) is not None) == fits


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
        if "--error-unmatch" in call.argv:
            return Answer(1)
        listed = {
            biome.NESTED: self.nested,
            biome.FILES: self.paths,
            types_lint.MANIFESTS: self.manifests,
        }[tuple(call.argv[call.argv.index("--") + 1 :])]
        return Answer(out="".join(f"{name}\0" for name in listed).encode())

    def plant(self) -> None:
        """Write the files where the command stands; `wide.ts` holds an ignore."""
        for name in self.paths:
            Path(name).parent.mkdir(exist_ok=True)
            wide = "// biome-ignore-all lint: x\n" if name == "wide.ts" else ""
            Path(name).write_text(wide)
        for name in self.installed:
            Path(name).mkdir()


type Said = tuple[int, int, int] | bytes | None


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
        patched.setattr(biome_config, "write_config", lambda args: args.out.touch())
        tree.plant()
        got = ended(biome.TASKS[mode], lambda: biome.main([mode]))
        assert not list(Path().glob(".belt-*"))
    return got, [call for call in tools.calls if call.program == "biome"]


PATHS = st.lists(st.sampled_from(["a.ts", "é d/b.css", "wide.ts"]), unique=True)
MANIFESTS = st.sampled_from([[], ["package.json"]])
TREE = st.builds(
    Tree,
    MANIFESTS,
    st.sampled_from([[], ["node_modules"]]),
    st.lists(st.sampled_from(["biome.jsonc", "x/biome.json"]), unique=True),
    PATHS,
)
CLEAN = (0, 0, 0)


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
def test_a_lint_is_clean_exactly_at_three_zeros(
    mode: str, manifests: list[str], paths: list[str], status: int, said: Said
) -> None:
    """Whatever biome's own status; a red shows the human report too."""
    if mode == "types":
        manifests = ["package.json"]
    tree = Tree(manifests, ["node_modules"], [], paths)
    got, runs = ran(mode, tree, status, said)
    skipped = ["--skip=project", "--skip=types"] if mode == "lint" and manifests else []
    counted = isinstance(said, tuple) and said != CLEAN
    assert [[w for w in run.argv if w.startswith("--skip")] for run in runs] == [
        skipped
    ] * (1 + counted)
    task = biome.TASKS[mode]
    if said == CLEAN:
        assert got == (0, f"{task}: clean across {len(paths)} files\n", "")
        return
    assert (got.status, got.out) == (1, "")
    if isinstance(said, tuple):
        head = "{} error(s), {} warning(s), {} info(s) — ".format(*said)
        assert got.err.startswith(f"{task}: {head}")


@given(JUDGED, STATUS, COUNTS | OTHER)
def test_a_fix_ends_0_exactly_where_it_read_a_summary(
    paths: list[str], status: int, said: Said
) -> None:
    """Else with biome's status, and it says nothing of its own."""
    got, runs = ran("fix", Tree([], [], [], paths), status, said)
    assert got == (0 if isinstance(said, tuple) else status, "", "")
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
