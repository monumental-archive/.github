"""canon_pins.py, the canon's references, on files nobody wrote down.

The properties of `test_canon_pins.py`'s fixed rows (#3655), a surface at a
time, over generated files:

- V: a lefthook config that names the canon is counted, and is an offender
  exactly when no line of it is a `ref:` of a version.
- V: a Renovate config that names the canon is counted once, and is an
  offender where a reference to it carries no version.
- V: each entry of a mise config is judged by itself: a path of the canon's
  is counted, and is an offender where its commit is not the one the gate
  stubs pin, and where its line does not end in its version; any other
  entry from another tree is one.
- V: each `uses` of the canon in a YAML file is counted, and is an offender
  where it is not on a line Renovate reads, or not at a full commit with its
  version beside it; so is a step that checks the canon out.
- R: any bytes are read on each of the three or refused by name, and a file
  that is not there is.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import re
import tempfile
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import canon_pins, findings
from belt.publish_stub import inner
from tests.support import prop_toml, trees
from tests.support import prop_workflows as drawn
from tests.support import shared as support
from tests.support.ended import ended
from tests.support.prop_damaged import broken

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.support.prop_workflows import Workflow

CANON = "monumental-archive/.github"
FULL = "0123456789abcdef0123456789abcdef01234567"
SHA = st.from_regex(r"[0-9a-f]{40}", fullmatch=True)
VERSION = st.from_regex(r"v[0-9]{1,2}\.[0-9]\.[0-9]", fullmatch=True)
BLANKS = st.text(" \t", max_size=3)
# A line of anything, UTF-8 or not.
NOISE = st.binary(max_size=8).map(lambda line: line.replace(b"\n", b""))
SURFACES = ("lefthook", "renovate", "mise")


def checked(surface: str, content: bytes, gates: set[str]) -> canon_pins.Lint:
    """Judge one file on one surface, under the gate stubs' commits.

    Returns:
        The lint, holding what it counted and its offenders, the file's
        name left off each.

    """
    lint = canon_pins.Lint(CANON)
    lint.gates = gates

    def judge(path: Path) -> None:
        check: dict[str, Callable[[str], None]] = {
            "lefthook": lint.lefthook,
            "renovate": lint.renovate,
            "mise": lint.mise,
        }
        check[surface](str(path))
        lint.bad = [each.removeprefix(str(path)) for each in lint.bad]

    support.from_file(judge, content)
    return lint


class Line(NamedTuple):
    """A line of a lefthook config, and the version its `ref:` names."""

    text: bytes
    version: str = ""


def draw_ref(draw: st.DrawFn) -> Line:
    """Write a line that names a ref, or nearly.

    Returns:
        The line.

    """
    key = draw(st.sampled_from(["ref", "ref", "ref", "xref", "# ref", "- ref"]))
    blanks = draw(BLANKS), draw(BLANKS)
    if draw(st.booleans()):
        version = draw(VERSION)
        text = f"{blanks[0]}{key}:{blanks[1]}{version}"
        return Line(text.encode(), version if key == "ref" else "")
    ref = draw(st.sampled_from(["main", "vnext", "1.2.3"]))
    return Line(f"{blanks[0]}{key}:{blanks[1]}{ref}".encode())


@given(
    lines=st.lists(st.composite(draw_ref)() | NOISE.map(Line), max_size=4),
    named=st.booleans(),
    at=st.integers(0, 4),
)
def test_a_lefthook_config_refs_a_version(
    *, lines: list[Line], named: bool, at: int
) -> None:
    """Counted where it names the canon, and red with no line that does."""
    written = [line.text for line in lines]
    if named:
        written.insert(at, f"  - git_url: github.com/{CANON}".encode())
    lint = checked("lefthook", b"\n".join(written), set())
    tagged = any(line.version for line in lines)
    red = ["(lefthook canon remote must ref a v* tag, not a branch)"]
    assert (lint.found, lint.bad) == (int(named), red if named and not tagged else [])


@given(
    st.lists(
        VERSION.map("#{}".format) | st.sampled_from(["", "#main", "#vnext", "//x"]),
        max_size=3,
    ),
    NOISE,
)
def test_a_renovate_config_names_a_version(refs: list[str], noise: bytes) -> None:
    """Counted once where it names the canon; red where one has no version."""
    named = [f'"github>{CANON}{ref}"' for ref in refs]
    content = f'{{"extends": [{", ".join(named)}]}}'.encode() + noise
    lint = checked("renovate", content, set())
    assert lint.found == bool(refs)
    versioned = [ref[2:3].isdecimal() for ref in refs]
    red = ["(preset reference must carry #vX.Y.Z)"]
    assert lint.bad == ([] if all(versioned) else red)


GATE = f"{CANON}/.github/workflows/ci.yml"
REFERENCES = st.sampled_from([
    f"{CANON}/.github/actions/canon@{FULL}",
    f"{GATE}@{FULL}",
    f"{GATE}@{'b' * 40}",
    f"{CANON}/.github/actions/canon@main",
    f"{CANON}/.github/actions/canon@{FULL[1:]}",
    f"{CANON}-x/.github/actions/canon@main",
    "actions/checkout@v7",
])
STEPS = drawn.steps(
    REFERENCES,
    st.dictionaries(st.just("repository"), st.sampled_from([CANON, "o/r"])).map(
        dict[str, object]
    ),
)
DOCUMENTS = st.one_of(
    drawn.of_jobs(drawn.built(STEPS) | drawn.called(REFERENCES)), drawn.action(STEPS)
)
VERSIONS = st.sampled_from(["v1.2.3", "v1.2.3", "v1.2.3-rc.1", "v1.2", "main"])


@given(drawn.workflows(DOCUMENTS, VERSIONS))
def test_each_pin_of_a_workflow_is_one_renovate_moves(workflow: Workflow) -> None:
    """Counted, and named where its line or its version is not the one it reads."""
    lint = canon_pins.Lint(CANON)
    with workflow.planted() as path:
        lint.yaml(str(path))
        pins, lint.bad = lint.bad, []
        lint.workflow(str(path))
    named = [each for each in workflow.uses if each.reference.startswith(f"{CANON}/")]
    want = []
    for each in named:
        reference = re.escape(each.reference)
        line = rf"\s+(-\s+)?uses\s*:\s*({reference}|'{reference}'|\"{reference}\").*"
        if not re.fullmatch(line, each.written):
            want.append("(canon pin Renovate will never bump: it reads 'uses: <pin>'")
        elif each.pin not in {FULL, "b" * 40} or each.comment.count(".") < 2:
            want.append("(canon pin without '@<full-sha> # vX.Y.Z')")
    assert lint.found == len(named)
    assert [
        each.removeprefix(str(path)).removesuffix(" on one line)") for each in pins
    ] == want
    assert lint.gates == {e.pin for e in named if e.reference.startswith(f"{GATE}@")}
    checkouts = sum(
        inner(each.holder, "with").get("repository") == CANON for each in workflow.uses
    )
    said = f"{path}({checkouts} canon checkout(s) — use $/.github/actions/canon)"
    assert lint.bad == ([said] if checkouts else [])


@given(DOCUMENTS.flatmap(broken))
def test_any_shape_is_judged_or_refused(shape: object) -> None:
    """Never a traceback, and a refusal names the file."""
    with trees.standing({".github/workflows/a.yml": json.dumps(shape)}):
        said = ended("lint:canon-pins", lambda: canon_pins.main([]))
    assert said.status == 0 or ".github/workflows/a.yml" in said.err


class Entry(NamedTuple):
    """An entry of a mise config, what ends its line, and whose it is."""

    text: str
    tail: str
    path: str
    ref: str
    remote: bool


def draw_entry(draw: st.DrawFn, commits: list[str], path: str) -> Entry:
    """Write one entry, a path of the canon's or another tree's.

    Returns:
        The entry.

    """
    canon = f"git::https://github.com/{CANON}.git//{path}"
    ref = draw(st.sampled_from(commits))
    kind = draw(st.sampled_from(["canon", "canon", "canon", "bare", "other", "local"]))
    tail = draw(VERSION.map("# {}".format) | st.sampled_from(["", "# main", "# v1"]))
    if kind == "canon":
        return Entry(f"{canon}?ref={ref}", tail, path, ref, remote=True)
    if kind == "bare":
        return Entry(canon, tail, path, "", remote=True)
    if kind == "local":
        return Entry(path, tail, "", "", remote=False)
    other = draw(
        st.sampled_from([
            f"git::https://github.com/o/r.git//{path}?ref={ref}",
            f"zip::https://x/{path}",
            f"{{{{ env.X }}}}/{path}",
            f"{canon}?ref={{{{ env.X }}}}",
        ])
    )
    return Entry(other, tail, "", "", remote=True)


def draw_config(draw: st.DrawFn) -> tuple[bytes, list[Entry], set[str]]:
    """Write a mise config, an entry a line.

    Returns:
        Its bytes, its entries in order, and the commits the gates pin.

    """
    commits = draw(st.lists(SHA, min_size=1, max_size=2, unique=True))
    gates = set(draw(st.sampled_from([commits[:1], commits[:1], commits, []])))
    include, tasks = (
        [draw_entry(draw, commits, path) for path in sorted(draw(st.sets(paths)))]
        for paths in (
            st.sampled_from(["mise/include/base.toml", "mise/include/rust.toml"]),
            st.sampled_from(["mise/tasks", "mise-tasks"]),
        )
    )
    lists = [
        "".join(f"  {prop_toml.string(each.text)}, {each.tail}\n" for each in entries)
        for entries in (include, tasks)
    ]
    text = f"include = [\n{lists[0]}]\n[task_config]\nincludes = [\n{lists[1]}]\n"
    return text.encode(), [*include, *tasks], gates


@given(st.composite(draw_config)())
def test_each_entry_of_a_mise_config_is_judged(
    drawn: tuple[bytes, list[Entry], set[str]],
) -> None:
    """Counted where it is the canon's, and each thing it lacks named."""
    content, entries, gates = drawn
    lint = checked("mise", content, gates)
    bad: list[str] = []
    for each in entries:
        if not each.remote:
            continue
        if not each.path:
            bad.append(f"({each.text} is a remote include, and not the canon's)")
            continue
        if gates != {each.ref}:
            pinned = each.ref or "no commit"
            bad.append(f"({each.path} at {pinned}, not the gate stub's)")
        if not each.ref or each.tail.count(".") != 2:
            bad.append(f"({each.path} without '# vX.Y.Z')")
    assert lint.bad == bad
    assert lint.found == sum(bool(each.path) for each in entries)


# R: a finding or a refusal, never a traceback.
@given(st.sampled_from(SURFACES), st.binary(max_size=60))
@example("mise", b"include = 1")
@example("mise", b"\xff")
def test_any_bytes_are_read_or_refused(surface: str, content: bytes) -> None:
    """Nothing in them names the canon, so nothing is counted."""
    with contextlib.suppress(findings.RefusedError):
        assert not checked(surface, content, set()).found


@given(st.sampled_from(["include", "task_config"]), prop_toml.SCALAR)
def test_a_mise_config_of_another_shape_is_refused(key: str, value: object) -> None:
    """By its name, ending 2, as a file that cannot be read is."""
    written = prop_toml.inline(value)
    with pytest.raises(findings.RefusedError) as refused:
        checked("mise", f"{key} = {written}\n".encode(), set())
    assert refused.value.subject
    assert refused.value.status == 2


@given(st.sampled_from(SURFACES))
def test_a_file_that_is_not_there_is_refused(surface: str) -> None:
    """By its name, ending 2."""
    lint = canon_pins.Lint(CANON)
    with tempfile.TemporaryDirectory() as scratch:
        path = f"{scratch}/none"
        checks = {"lefthook": lint.lefthook, "renovate": lint.renovate}
        with pytest.raises(findings.RefusedError) as refused:
            checks.get(surface, lint.mise)(path)
    assert (refused.value.subject, refused.value.status) == (path, 2)


@given(
    st.sampled_from([FULL, "b" * 40]),
    VERSION,
    st.sets(st.sampled_from(["lefthook.yml", "renovate.json", "mise.toml"])),
)
def test_a_tree_of_versioned_references_is_counted(
    commit: str, version: str, others: set[str]
) -> None:
    """A gate stub, and any other surface that follows it: none is an offender."""
    entry = f"git::https://github.com/{CANON}.git//mise/tasks?ref={commit}"
    written_as = {
        "lefthook.yml": f"- git_url: https://github.com/{CANON}\n  ref: {version}\n",
        "renovate.json": f'["github>{CANON}#{version}"]\n',
        "mise.toml": f'[task_config]\nincludes = [\n  "{entry}", # {version}\n]\n',
    }
    stub = f"jobs:\n  ci:\n    uses: {GATE}@{commit} # {version}\n"
    files = {name: written_as[name] for name in others}
    with trees.standing({".github/workflows/ci.yml": stub, **files}):
        said = ended("lint:canon-pins", lambda: canon_pins.main([]))
    count = f"{len(others) + 1} canon references, all versioned"
    assert said == (0, f"lint:canon-pins: {count}\n", "")
