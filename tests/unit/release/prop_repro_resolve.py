"""repro_resolve.py's manifest reader, on any JSON.

The properties of `test_repro_resolve.py`'s fixed rows (#1556), over
generated evidence manifests:

- V: `types_its_entries` reads the first entry and only the first: what
  follows it, and the order of what follows it, never moves the answer,
  and the answer is whether `jq -r '.entries[0].name // empty'` prints
  anything (null, false and "" print nothing, as does a first entry
  that is not an object).
- R: on any JSON document and any bytes, it answers or refuses by name
  (`findings.RefusedError`); it never dies with anything else.
- T: what the step writes to `GITHUB_OUTPUT` reads back, as the runner
  reads it, as the release's own checksums, tag and version, and as its
  manifest exactly where that types its entries, whatever any of them
  holds; a release that is refused, and a `gh` that fails, write nothing.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings
from belt.release import repro_resolve as resolve
from tests.support import shared as support
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.support.prop_json import JSON, SCALAR

if TYPE_CHECKING:
    import random

SUBJECT: st.SearchStrategy[object] = st.just("build-subject")
ENTRY: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
    {}, optional={"name": JSON, "type": SUBJECT | JSON}
)
# A manifest whose entries are anything.
ENTRIES: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
    {}, optional={"entries": SCALAR | JSON}
)
# Entries that are not a list.
ENTRIES_TRUE: dict[str, object] = {"entries": True}
ENTRIES_OBJECT: dict[str, object] = {"entries": {"a": 1}}


def model(first: object) -> bool:
    """Say whether `jq -r '.entries[0].name // empty'` prints anything.

    Returns:
        True when it prints the first entry's name.

    """
    if not decoded.is_object(first):
        return False
    name = first.get("name")
    if name is None or name is False:
        return False
    return bool(name if isinstance(name, str) else json.dumps(name))


def read(doc: object) -> bool:
    """Read one manifest's typing.

    Returns:
        The answer.

    """
    return resolve.types_its_entries(doc)


# V: the first entry decides; the rest, in any order, do not.
@given(ENTRY | JSON, st.lists(ENTRY | JSON, max_size=4), st.randoms())
def test_the_rest_never_moves_it(
    first: object, rest: list[object], shuffle: random.Random
) -> None:
    """Same first entry, any tail in any order: the same answer."""
    alone = read({"entries": [first]})
    assert alone == model(first)
    shuffle.shuffle(rest)
    assert read({"entries": [first, *rest]}) == alone


# R: answered or refused by name on anything.
@given(ENTRIES | JSON)
@example(ENTRIES_TRUE)
@example(ENTRIES_OBJECT)
def test_any_json(doc: object) -> None:
    """Any JSON document: an answer, or the step's own refusal."""
    typed = outcome(lambda: resolve.types_its_entries(doc))
    if isinstance(typed, findings.RefusedError):
        said = str(typed)
    else:
        assert isinstance(typed, bool)
        return
    assert said.startswith(f"{resolve.MANIFEST} is not "), said


@given(st.binary())
def test_any_bytes(manifest: bytes) -> None:
    """Any bytes: a document, or the refusal naming the file."""
    got = outcome(lambda: support.from_file(resolve.document, manifest))
    if isinstance(got, findings.RefusedError):
        named = got.subject
    else:
        return
    assert Path(named).name == "document"


TAG = st.from_regex(r"v[0-9]{1,2}\.[0-9](-[a-z.]{1,4})?", fullmatch=True)
# A checksums list as `sha256sum` writes one: each line ended.
LIST = st.lists(
    st.sampled_from(["tag=v9", "a  b", ""])
    | st.text(st.characters(codec="utf-8", exclude_characters="\r"), max_size=8),
    max_size=4,
).map(lambda lines: "".join(f"{line}\n" for line in lines))
NAMED: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries({
    "name": st.sampled_from(["tool", "tool.sig"])
})
TYPED: st.SearchStrategy[object] = st.fixed_dictionaries(
    {"entries": st.lists(NAMED | ENTRY, min_size=1, max_size=2)},
    optional={"note": st.sampled_from(["MANIFEST_EOF", "x\nMANIFEST_EOF\ny"])},
)


def dumped(value: object) -> str:
    """Write a manifest as a release publishes it.

    Returns:
        Its text.

    """
    return json.dumps(value, indent=2) + "\n"


ASSET = LIST.map(str.encode) | st.sampled_from([b"\xff\n", b""])
PUBLISHED = st.one_of(
    TYPED.map(dumped).map(str.encode),
    (ENTRIES | JSON).map(dumped).map(str.encode),
    st.none() | ASSET,
)


def runner_reads(output: str) -> list[tuple[str, str]]:
    """Read `GITHUB_OUTPUT` back as the runner does.

    Returns:
        Each output and its value, in order.

    """
    values: list[tuple[str, str]] = []
    lines = iter(output.removesuffix("\n").split("\n"))
    for line in lines:
        block = re.fullmatch(r"([a-z]+)<<(.+)", line)
        if block is None:
            name, equals, value = line.partition("=")
            assert equals, line
        else:
            name = block[1]
            value = "\n".join(iter(lambda: next(lines), block[2]))
        values.append((name, value))
    return values


def types(manifest: bytes) -> bool:
    """Say whether a published manifest types its entries.

    Returns:
        True where it does; an empty one types nothing.

    """
    return bool(manifest) and resolve.types_its_entries(decoded.load_json(manifest))


def text_of(raw: bytes) -> str:
    """Read a published asset's text.

    Returns:
        It, its line breaks as the belt reads them.

    """
    return decoded.load_text(raw)


# T: the runner reads back what the release holds.
@given(
    st.one_of(TAG, TAG, st.text(st.characters(codec="utf-8"), max_size=6)),
    st.one_of(LIST.map(str.encode), LIST.map(str.encode), st.none() | ASSET),
    PUBLISHED,
    st.sampled_from([0, 0, 0, 4]),
)
@example("v1.0\nversion=9", b"a  b\n", None, 0)
@example("v1.0", b"", None, 0)
def test_the_outputs_read_back(
    tag: str, checksums: bytes | None, manifest: bytes | None, viewed: int
) -> None:
    """Whole, or not at all."""
    assets = {"checksums.txt": checksums, "evidence-manifest.json": manifest}

    def answer(call: Call) -> Answer:
        if call.argv[1:3] == ["release", "view"]:
            return Answer(viewed, f"{tag}\n".encode())
        held = assets[call.after("--pattern")]
        if held is None:
            return Answer(1)
        Path(call.after("--output")).write_bytes(held)
        return Answer()

    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
        answering(
            answer, GITHUB_REPOSITORY="o/r", GITHUB_OUTPUT=str(Path(tmp) / "output")
        ) as tools,
    ):
        patched.chdir(tmp)
        output = Path("output")
        status = outcome(lambda: resolve.main([]))
        if isinstance(status, findings.RefusedError):
            assert not output.exists()
            return
        if status:
            assert status == (viewed or 1)
            assert not output.exists()
            return
        values = runner_reads(output.read_bytes().decode())
    assert re.match(r"v[0-9]", tag)
    assert checksums
    typed = manifest is not None and types(manifest)
    assert values == [
        ("checksums", text_of(checksums).removesuffix("\n")),
        ("manifest", text_of(manifest or b"").rstrip("\n") if typed else ""),
        ("tag", tag.strip()),
        ("version", tag.strip().removeprefix("v")),
    ]
    assert ("types its entries" in tools.out) == typed
