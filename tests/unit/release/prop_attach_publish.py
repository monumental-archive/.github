"""attach_publish.py's two readers, on any checksums list and manifest.

The properties of `test_attach_publish.py`'s fixed rows (#1556):

- T: `digests` reads back, for every asset name, exactly the digests a
  checksums list written as attach-release.yml writes it
  (`sha256sum ./*` with each `./` cut: `<digest>  <name>`) records for
  that name, in order, whatever other records surround them. The
  names are drawn from the alphabet a release asset name keeps (GitHub
  renames the rest on upload), so every name the converge step can ask
  about is one of them.
- R: `digests` answers on any text at all; `build_subjects` answers or
  refuses by name (`findings.RefusedError`) on any JSON document and any text.
- V: a published release is never uploaded to nor edited: the step ends 0
  exactly where the rebuilt digest of every build subject is the
  published one, or, where none is typed, where the two lists are the
  same bytes.
- V: a draft takes every asset that is not hidden, in one upload; a
  rehearsal leaves it a draft and records why, and any other run
  publishes it.
- V: a `gh` that fails ends the step with its status.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import os
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings
from belt.release import attach_publish as attach
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.support.prop_json import JSON, SCALAR

DIGEST = st.from_regex(r"[0-9a-f]{64}", fullmatch=True)
NAME = st.from_regex(r"[A-Za-z0-9._+-]{1,24}", fullmatch=True)
# A manifest shaped like one, with any value where a field goes.
TYPE: st.SearchStrategy[object] = st.sampled_from(["build-subject", "sbom"])
ENTRY: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
    {},
    optional={"type": TYPE | JSON, "name": JSON},
)
ENTRIES: st.SearchStrategy[object] = st.lists(ENTRY | JSON, max_size=4)
MANIFEST: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
    {}, optional={"entries": ENTRIES | SCALAR | JSON}
)
# A digest for a name and one for its signature.
SIGNED: list[tuple[str, str]] = [("a" * 64, "tool"), ("b" * 64, "tool.sig")]
# Entries that are not a list.
ENTRIES_TRUE: dict[str, object] = {"entries": True}
ENTRIES_ONE: dict[str, object] = {"entries": 1}


def written(text: str) -> Path:
    """Write text to a fresh scratch file; the caller unlinks it.

    Returns:
        Its path.

    """
    fd, name = tempfile.mkstemp(suffix=".txt")
    os.close(fd)
    path = Path(name)
    path.write_text(text)
    return path


# T: what the list records for a name is what `digests` reads.
@given(st.lists(st.tuples(DIGEST, NAME), max_size=8), NAME)
@example(SIGNED, "tool")
def test_every_name_reads_back(records: list[tuple[str, str]], probe: str) -> None:
    """Each name, and one maybe absent, reads back its digests."""
    path = written("".join(f"{d}  {n}\n" for d, n in records))
    try:
        for name in {n for _, n in records} | {probe}:
            want = [d for d, n in records if n == name]
            assert attach.digests(path, name) == want, name
    finally:
        path.unlink()


# R: the readers answer, or refuse by name, on anything.
@given(st.text(), st.text(max_size=12))
def test_digests_answers_on_any_text(text: str, name: str) -> None:
    """Any list, any name: an answer, never a raise."""
    path = written(text)
    try:
        assert isinstance(attach.digests(path, name), list)
    finally:
        path.unlink()


@given(MANIFEST | JSON)
@example(ENTRIES_TRUE)
@example(ENTRIES_ONE)
def test_build_subjects_answers_or_refuses(doc: object) -> None:
    """Any JSON: a list of names, or the step's own refusal."""
    read_manifest(json.dumps(doc))


@given(st.text())
def test_build_subjects_on_any_text(text: str) -> None:
    """Any text: a list of names, or the step's own refusal."""
    read_manifest(text)


def read_manifest(text: str) -> None:
    """Hold one manifest's reading to an answer or the refusal."""
    path = written(text)
    try:
        names = outcome(lambda: attach.build_subjects(path))
    finally:
        path.unlink()
    if isinstance(names, findings.RefusedError):
        said = names.said()
    else:
        assert isinstance(names, list)
        for name in names:
            assert isinstance(name, str)
        return
    # The path is the subject of a file that is not JSON, and in the words
    # of a document that is not a manifest.
    assert f": {path}: " in said or f": {path} is not " in said, said


SUBJECT = st.sampled_from(["tool", "tool.sig", "lib"])
SUM = st.sampled_from(["a" * 64, "b" * 64])
RECORDS = st.lists(st.tuples(SUM, SUBJECT), max_size=3)


def subject_entry(name: str) -> dict[str, object]:
    """Type one asset as a build subject.

    Returns:
        Its entry.

    """
    return {"type": "build-subject", "name": name}


TYPED: st.SearchStrategy[object] = st.lists(SUBJECT.map(subject_entry), max_size=2).map(
    lambda entries: {"entries": entries}
)
ENV = {
    "TAG": "v1.0.0",
    "GITHUB_REPOSITORY": "o/r",
    "GITHUB_SERVER_URL": "https://h",
    "GITHUB_RUN_ID": "7",
}
# How each `gh` call ends: all well most often, and any status.
ENDS = st.dictionaries(
    st.sampled_from(["view", "download", "upload", "edit"]),
    st.integers(1, 255),
    max_size=1,
)


def list_of(records: list[tuple[str, str]]) -> str:
    """Write a checksums list.

    Returns:
        Its text.

    """
    return "".join(f"{digest}  {name}\n" for digest, name in records)


def same(call: Call, status: int = 0) -> Answer:
    """Answer `diff -u` of two files by their bytes.

    Returns:
        Status 0 where they are the same.

    """
    one, other = (Path(path).read_bytes() for path in call.argv[-2:])
    return Answer(status or int(one != other))


def differing(
    published: list[tuple[str, str]], rebuilt: list[tuple[str, str]], typed: list[str]
) -> str:
    """Say how the rebuilt assets differ from the published ones.

    Returns:
        The end of the refusal's words, or "" where they do not.

    """

    def held(records: list[tuple[str, str]], name: str) -> list[str]:
        return [digest for digest, asset in records if asset == name]

    names = [name for name in typed if name]
    if not names:
        return "" if published == rebuilt else "differ from the published set"
    differs = [
        name
        for name in names
        if not held(published, name) or held(published, name) != held(rebuilt, name)
    ]
    return f"differ from the published bytes: {' '.join(differs)}" if differs else ""


# V: a published release is compared and never written.
@given(RECORDS, RECORDS, st.none() | TYPED | MANIFEST | JSON, ENDS)
def test_a_published_release_is_proven_or_refused(
    published: list[tuple[str, str]],
    rebuilt: list[tuple[str, str]],
    manifest: object,
    ends: dict[str, int],
) -> None:
    """The subjects' digests decide, or the two lists whole."""

    def answer(call: Call) -> Answer:
        if call.program == "diff":
            return same(call)
        verb = call.argv[2]
        if verb == "view":
            return Answer(ends.get(verb, 0), b"false\n")
        name = call.after("--pattern")
        if name == "evidence-manifest.json":
            if manifest is None:
                return Answer(1)
            Path(call.after("--output")).write_text(json.dumps(manifest))
            return Answer()
        Path(call.after("--output")).write_text(list_of(published))
        return Answer(ends.get(verb, 0))

    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
        answering(answer, **ENV, DRY_RUN="false") as tools,
    ):
        patched.chdir(tmp)
        Path("dist").mkdir()
        (Path("dist") / "checksums.txt").write_text(list_of(rebuilt))
        got = outcome(lambda: attach.main([]))
        path = Path(attach.PUBLISHED_MANIFEST)
        typed = outcome(lambda: attach.build_subjects(path))
    assert not {"upload", "edit"} & {call.argv[2] for call in tools.calls}
    failed = ends.get("view") or ends.get("download")
    if failed:
        assert got == failed
    elif isinstance(typed, findings.RefusedError):
        assert str(got) == str(typed)
    elif why := differing(published, rebuilt, typed):
        assert isinstance(got, findings.RefusedError)
        assert str(got).endswith(f"{why} — this is not a resume")
    else:
        assert got == 0
        assert "converging" in tools.out


# V: a draft is filled, then published or kept.
@given(
    # macOS holds one file where two names differ in case alone.
    st.lists(NAME, max_size=4, unique_by=str.casefold),
    st.sampled_from(["true", "false", "TRUE", "1"]),
    st.sampled_from([b"true\n", b"", b"null\n"]),
    ENDS,
)
def test_a_draft_is_published_or_kept(
    assets: list[str], dry_run: str, draft: bytes, ends: dict[str, int]
) -> None:
    """A rehearsal is `true` and nothing else, and never publishes."""

    def answer(call: Call) -> Answer:
        verb = call.argv[2]
        if verb == "view" and "isDraft,body" in call.argv:
            return Answer(0, b'{"isDraft": true, "body": ""}')
        return Answer(ends.get(verb, 0), draft)

    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
        answering(answer, **ENV, DRY_RUN=dry_run) as tools,
    ):
        patched.chdir(tmp)
        for name in assets:
            # A name of dots alone is a directory's.
            if name.strip("."):
                (Path("dist") / name).parent.mkdir(exist_ok=True)
                (Path("dist") / name).write_bytes(b"")
        Path("dist").mkdir(exist_ok=True)
        rehearsal = dry_run == "true"
        if rehearsal and "edit" in ends:
            with pytest.raises(findings.RefusedError) as refused:
                attach.main([])
            assert refused.value.status == ends["edit"]
        else:
            failed = ends.get("view") or ends.get("upload") or ends.get("edit", 0)
            assert attach.main([]) == failed
    verbs = [call.argv[2] for call in tools.calls]
    if "view" in ends:
        assert verbs == ["view"]
        return
    upload = tools.calls[1].argv
    shipped = sorted(f"dist/{n}" for n in assets if not n.startswith("."))
    assert upload[1:] == [
        *("release", "upload", "v1.0.0"),
        *shipped,
        *("--clobber", "--repo", "o/r"),
    ]
    edits = [call.argv for call in tools.calls if call.argv[2] == "edit"]
    assert len(edits) == int("upload" not in ends)
    assert all(("--draft=false" in argv) != rehearsal for argv in edits)
