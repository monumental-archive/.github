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

import json
import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import biome, biome_config, types_lint
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.prop_json import JSON

STATUS = st.integers(min_value=-15, max_value=255)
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


@given(COUNTS, st.sampled_from(biome.SEVERITIES), JSON, st.booleans())
def test_a_count_that_is_no_count_is_none(
    counts: tuple[int, int, int], severity: str, value: object, dropped: bool
) -> None:
    """Never zero in its place."""
    summary: dict[str, object] = dict(zip(biome.SEVERITIES, counts, strict=True))
    if dropped:
        del summary[severity]
    else:
        summary[severity] = value
    fits = not dropped and type(value) is int and value >= 0
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "report.json"
        path.write_text(json.dumps({"summary": summary}))
        assert (biome.counts(path) is not None) == fits


# The tracked files each question of git's is answered with.
@given(
    st.sampled_from(sorted(biome.TASKS)),
    st.tuples(st.booleans(), st.booleans()),
    st.lists(st.sampled_from(["biome.jsonc", "x/biome.json"]), unique=True),
    st.lists(st.sampled_from(["a.ts", "é d/b.css", "wide.ts"]), unique=True),
    st.tuples(STATUS, COUNTS | OTHER),
)
def test_each_command_ends_as_the_tree_and_the_report_say(
    mode: str,
    packages: tuple[bool, bool],
    nested: list[str],
    paths: list[str],
    ran: tuple[int, tuple[int, int, int] | bytes | None],
) -> None:
    """A skip, a refusal of the tree, or what the report decides."""
    manifest, installed = packages
    status, said = ran
    task = biome.TASKS[mode]
    skips: list[list[str]] = []

    def answer(call: Call) -> Answer:
        if call.program == "git" and "rev-parse" in call.argv:
            return Answer(out=b"exclude\n")
        if call.program == "git":
            asked = tuple(call.argv[call.argv.index("--") + 1 :])
            tracked = {
                biome.NESTED: nested,
                biome.FILES: paths,
                types_lint.MANIFESTS: ["package.json"] if manifest else [],
            }[asked]
            return Answer(out="".join(f"{name}\0" for name in tracked).encode())
        skips.append([word for word in call.argv if word.startswith("--skip")])
        if "--reporter=json" in call.argv and said is not None:
            Path(call.after("--reporter-file")).write_bytes(
                said if isinstance(said, bytes) else report(said)
            )
        return Answer(status)

    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
        answering(answer),
    ):
        patched.chdir(scratch)
        patched.setattr(biome_config, "write_config", lambda args: args.out.touch())
        for path in paths:
            Path(path).parent.mkdir(exist_ok=True)
            wide = "// biome-ignore-all lint: x\n" if path == "wide.ts" else ""
            Path(path).write_text(wide)
        if installed:
            Path("node_modules").mkdir()
        got = ended(task, lambda: biome.main([mode]))
        assert not list(Path().glob(".belt-*"))
    if mode == "types" and not manifest:
        assert got == (0, f"{task}: no package.json tracked, skipped\n", "")
        return
    if mode == "types" and not installed:
        assert (got.status, got.out, skips) == (1, "", [])
        return
    if not paths:
        assert got == (0, f"{task}: nothing biome parses is tracked, skipped\n", "")
        return
    if nested or (mode == "lint" and "wide.ts" in paths):
        assert (got.status, got.out, skips) == (1, "", [])
        assert all(f"  tracked: {name}\n" in got.err for name in nested)
        return
    if mode == "fix":
        assert got.status == (0 if isinstance(said, tuple) else status)
        assert (got.out, got.err, len(skips)) == ("", "", 1)
        return
    skipped = ["--skip=project", "--skip=types"] if mode == "lint" and manifest else []
    assert skips == [skipped] * (2 if isinstance(said, tuple) and any(said) else 1)
    if said == (0, 0, 0):
        assert got == (0, f"{task}: clean across {len(paths)} files\n", "")
    else:
        assert (got.status, got.out) == (1, "")
        if isinstance(said, tuple):
            errors, warnings, infos = said
            counted = f"{errors} error(s), {warnings} warning(s), {infos} info(s) — "
            assert got.err.startswith(f"{task}: {counted}")
