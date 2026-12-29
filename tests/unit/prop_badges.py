"""badges.py's readers and its two halves, on trees nobody wrote down.

The properties of `test_badges.py`'s fixed rows (.github#3659), over
generated `.badge-states`, workflows, policies, CITATION.cff and README.md
files, and which of them git tracks:

- Invariance (V): each state line is its key and the rest, a key alone is
  refused by name, and the lines around either are read.
- Invariance (V): each shield follows from what the tree states: the
  tracks of the first call of level.yml, the images of the publish calls
  and of the continuous stub the policy names, the concept DOI or its
  pending step, each static claim whose file is tracked.
- Round trip (T): parting README.md at its markers and putting its own
  block back is the same file; any
  layout but one begin line before one end line is refused.
- Idempotence (I): a second `fix` writes the bytes the first wrote, and
  `lint` agrees with a rendered block. What `fix` leaves, `lint` reds or
  skips, and neither half ends in anything but the belt's own refusals.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import badges, findings, stele_findings
from belt.project_licence import UnderivedError
from tests.support import prop_json, trees
from tests.support.ended import ended
from tests.support.outcome import outcome

TASK = "fix:badges"
README = badges.README
NAME = st.from_regex(r"[a-z][a-z0-9-]{0,8}", fullmatch=True)
WORD = st.text(
    st.characters(exclude_categories=["Cs", "Z", "Cc"]), min_size=1, max_size=6
)
BLANK = st.text(" \t", max_size=2)
# One line of text: any character but the two the belt reads as a line's end,
# a carriage return by its file reader (.github#3566).
LINE = st.text(
    st.characters(exclude_characters="\r\n", exclude_categories=["Cs"]), max_size=8
)


def tree(
    *,
    states: tuple[tuple[str, str], ...] = (),
    workflows: dict[str, list[badges.Call]] | None = None,
    published: list[dict[str, object]] | None = None,
    org_path: str = "o/Name",
) -> badges.Tree:
    """Build what the render reads, empty but for what is named.

    Returns:
        The Tree.

    """
    return badges.Tree(
        org_path, badges.States(states), workflows or {}, published or []
    )


# What `.badge-states` states.
KEY = WORD.filter(lambda word: not word.startswith("#"))
STATED = st.tuples(BLANK, KEY, st.lists(WORD, min_size=1, max_size=3))
SILENT = st.tuples(BLANK, st.just("") | WORD.map(lambda word: f"#{word} x")).map(
    "".join
)
ENTRY = STATED | KEY | st.tuples(SILENT)


@given(
    st.lists(ENTRY, max_size=6),
    st.sampled_from(["tracked", "untracked", "deleted"]),
)
def test_each_state_line_is_its_key_and_the_rest(
    entries: list[tuple[str, str, list[str]] | str | tuple[str]], how: str
) -> None:
    """Every key's values in order, and one refusal for each key alone."""
    text = ""
    stated: list[tuple[str, list[str]]] = []
    alone: list[str] = []
    for entry in entries:
        match entry:
            case str():
                text += f"{entry}\n"
                alone.append(entry)
            case (indent, key, words):
                text += f"{indent}{key} {' '.join(words)}\n"
                stated.append((key, words))
            case (silent,):
                text += f"{silent}\n"
    files: dict[str, str | bytes | None] = (
        {} if how == "untracked" else {badges.STATES: text}
    )
    if how == "deleted":
        files = {badges.STATES: None}
    beside = {badges.STATES: text} if how == "untracked" else {}
    refused: list[UnderivedError] = []
    with trees.standing(files, untracked=beside):
        states = badges.States.load(refused)
    if how != "tracked":
        stated, alone = [], []
    assert [str(each).split("'")[1::2][:1] for each in refused] == [
        key.split("'")[:1] for key in alone
    ]
    for key in {key for key, _ in stated} | {"never stated"}:
        values = [words for named, words in stated if named == key]
        assert states.rest(key) == [" ".join(words) for words in values]
        assert states.all(key) == [words[0] for words in values]
        assert states.get(key) == (values[0][0] if values else "")


# What a call hands a reusable workflow: any value YAML can hold.
LEVEL = st.sampled_from([
    "monumental-archive/.github/.github/workflows/level.yml@v1",
    "$/.github/workflows/level.yml",
    "./.github/workflows/level.yml",
    "o/r/.github/workflows/other.yml@workflows/level.yml",
    "o/r/.github/workflows/ci.yml@v1",
])
TRACKS = st.lists(NAME, max_size=3)


@given(
    made=st.lists(st.tuples(LEVEL, st.none() | TRACKS), max_size=4),
    split=st.booleans(),
)
def test_the_first_level_call_says_the_tracks(
    *, made: list[tuple[str, list[str] | None]], split: bool
) -> None:
    """One shield a track, in its order; the ref names no workflow."""
    calls = [
        badges.Call(used, {} if tracks is None else {"tracks": " ".join(tracks)}, {})
        for used, tracks in made
    ]
    workflows = (
        {str(n): [call] for n, call in enumerate(calls)} if split else {"a": calls}
    )
    shields = badges.levels(tree(workflows=workflows))
    want = next(
        (
            tracks or []
            for used, tracks in made
            if used.split("@")[0].endswith("level.yml")
        ),
        [],
    )
    assert [shield.split("]")[0] for shield in shields] == [
        f"[![SLSA {track}" for track in want
    ]
    for shield, track in zip(shields, want, strict=True):
        assert shield.endswith(f"/o/Name/levels/Name/{track}.report.json)")


@given(
    st.none() | st.from_regex(r"10\.[0-9]{4}/zenodo\.[0-9]{1,6}", fullmatch=True),
    st.sampled_from(["tracked", "deleted", "untracked"]),
    st.lists(st.sampled_from([True, False, "true", None]), max_size=3),
    st.lists(LINE.filter(lambda line: "value:" not in line), max_size=3),
)
def test_the_doi_is_the_files_or_a_pending_step(
    concept: str | None, how: str, mints: list[object], noise: list[str]
) -> None:
    """A concept DOI wins; else a call that mints says it is to come."""
    held = [] if concept is None else ["identifiers:", f"    value: {concept}"]
    text = "\n".join([*noise, *held, ""])
    files = {"CITATION.cff": None if how == "deleted" else text}
    calls = [badges.Call("x", {"mint-doi": mint}, {}) for mint in mints]
    cited = how != "untracked"
    with trees.standing(files):
        shields = badges.doi(tree(workflows={"a": calls}), cited=cited)
    if concept is not None and how == "tracked":
        [shield] = shields
        assert shield.endswith(f"(https://doi.org/{concept})")
    elif any(mint is True for mint in mints):
        [shield] = shields
        assert shield.startswith("<!-- pending (first mint)")
    else:
        assert shields == []


STUB = ".github/workflows/continuous.yml"
CONTINUOUS = st.fixed_dictionaries(
    {},
    optional={
        "stubPath": st.just(STUB) | prop_json.JSON,
        "stubUses": st.just("o/canon/") | prop_json.JSON,
    },
)
POLICY = (
    CONTINUOUS.map(lambda block: {"evidence": {"continuous": block}})
    | prop_json.JSON.map(lambda value: {"evidence": value})
    | prop_json.JSON
)


@given(
    POLICY.map(lambda value: json.dumps(value).encode()) | st.none() | st.binary(),
    st.lists(
        st.sampled_from([f"o/canon/{STUB}@v1", f"o/canon/{STUB}", f"x/{STUB}@v1"])
    ),
)
@example(
    json.dumps({
        "evidence": {"continuous": {"stubPath": STUB, "stubUses": "o/canon/"}}
    }).encode(),
    [f"o/canon/{STUB}@v1"],
)
def test_the_continuous_image_is_the_one_the_policy_names(
    policy: bytes | None, used: list[str]
) -> None:
    """The repository's name where the stub calls it; else none, or a refusal."""
    calls = [badges.Call(reference, {}, {}) for reference in used]
    beside = {} if policy is None else {stele_findings.POLICY: policy}
    with (
        trees.standing({}, untracked=beside),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(badges, "ROOT", Path.cwd())
        image = outcome(lambda: badges.continuous_image(tree(workflows={STUB: calls})))
    if isinstance(image, findings.RefusedError):
        assert isinstance(image, UnderivedError)
        assert stele_findings.POLICY in f"{image.subject}{image}"
        return
    assert policy is not None
    assert image in {"", "name"}
    if f'"stubPath": "{STUB}", "stubUses": "o/canon/"'.encode() in policy:
        assert (image == "name") == (f"o/canon/{STUB}@v1" in used)


@given(
    st.lists(
        st.none() | st.tuples(st.lists(NAME, max_size=2), NAME.map(str.title)),
        max_size=4,
    )
)
def test_each_crate_directory_names_its_image(
    made: list[tuple[list[str], str] | None],
) -> None:
    """Its last segment, lowercased; a call that names none has none."""
    published: list[dict[str, object]] = [
        {}
        if crate is None
        else {"extension-crate-dir": "/".join([*crate[0], crate[1]])}
        for crate in made
    ]
    assert badges.crate_images(tree(published=published)) == [
        crate[1].lower() for crate in made if crate is not None
    ]


@given(st.lists(NAME, min_size=1, max_size=3))
def test_a_repository_is_named_by_the_last_segment(segments: list[str]) -> None:
    """Whatever precedes it, or nothing."""
    assert tree(org_path="/".join(segments)).repo == segments[-1]


CLAIM = st.tuples(WORD, st.sampled_from(["=", "", "=="]), st.just("") | LINE)
STATIC = st.tuples(st.sampled_from(["a.md", "gone.md", "x\0y"]) | NAME, CLAIM)


@given(st.lists(STATIC, max_size=5))
@example([("x\0y", ("label", "=", "message"))])
def test_a_static_claim_needs_its_tracked_file(
    drawn: list[tuple[str, tuple[str, str, str]]],
) -> None:
    """One shield a well-formed line whose file is tracked; else a refusal."""
    lines = [f"{path} {''.join(claim)}" for path, claim in drawn]
    refused: list[UnderivedError] = []
    shields: list[str] = []
    want: list[str] = []
    for line in lines:
        path, _, claim = line.partition(" ")
        label, _, message = claim.strip().partition("=")
        if not (label and message):
            want.append("malformed")
        elif path in {"a.md", "gone.md"}:
            want.append(path)
        else:
            want.append("untracked")
    with trees.standing({"a.md": "", "gone.md": None}):
        states = tuple(("static", line) for line in lines)
        shields = badges.statics(tree(states=states), refused)
    kept = [each for each in want if each.endswith(".md")]
    assert [shield.rpartition("](")[2] for shield in shields] == [
        f"{path})" for path in kept
    ]
    assert ["malformed" in str(each) for each in refused] == [
        each == "malformed" for each in want if not each.endswith(".md")
    ]


# README.md, its markers in any layout.
STRAY = st.sampled_from([
    "![x](https://img.shields.io/badge/a-b-blue)",
    "text ![x](https://codecov.io/gh/o/r/graph/badge.svg)",
])
PROSE = LINE | st.just("[x](https://img.shields.io)")
BODY = st.lists(PROSE, max_size=3)
MARKER = st.tuples(LINE, st.sampled_from([badges.BEGIN, badges.END]), LINE).map("".join)
LAYOUT = st.one_of(
    st.tuples(BODY, BODY, BODY).map(
        lambda parts: [*parts[0], badges.BEGIN, *parts[1], badges.END, *parts[2]]
    ),
    st.lists(PROSE | MARKER, max_size=6),
)


@given(LAYOUT)
@example(["\f", badges.BEGIN, "a\x85b", badges.END, "a\u2028b"])
def test_readme_is_parted_and_put_back(lines: list[str]) -> None:
    """The same bytes with its own block; the outside lines keep their numbers."""
    begins = [n for n, line in enumerate(lines, 1) if badges.BEGIN in line]
    ends = [n for n, line in enumerate(lines, 1) if badges.END in line]
    text = "".join(f"{line}\n" for line in lines)
    held = len(begins) == len(ends) == 1 and begins < ends
    readme = outcome(lambda: badges.marked(text))
    if isinstance(readme, findings.RefusedError):
        assert not held
        said = [", ".join(map(str, at)) or "none" for at in (begins, ends)]
        assert [line.partition(": ")[2] for line in readme.detail] == said
        return
    assert held
    assert badges.spliced(readme, readme.block) == text
    block, outside = badges.regions(readme)
    assert block == lines[begins[0] : ends[0] - 1]
    assert outside == [
        (n, line) for n, line in enumerate(lines, 1) if not begins[0] <= n <= ends[0]
    ]


# A whole tree. Each workflow is one the render reads something of.
CLASSES = st.lists(
    st.sampled_from(["rust-crate", "oci-image", "pgrx-extension", "wasm-npm"]),
    max_size=3,
).map(",".join)


def workflow(used: str, given_: dict[str, str]) -> str:
    """Write a workflow of one job that calls another, as YAML's JSON.

    Returns:
        The text.

    """
    job = {"uses": f"monumental-archive/.github/{used}@v1", "with": given_}
    return json.dumps({"on": {"push": {}}, "jobs": {"a": job}})


# No workflow: yq refuses it.
BROKEN = "a: ["
WORKFLOWS = st.dictionaries(
    st.sampled_from([
        ".github/workflows/ci.yml",
        ".github/workflows/publish.yml",
        ".github/workflows/release.yml",
        ".github/workflows/continuous.yml",
    ]),
    CLASSES.map(
        lambda classes: workflow(".github/workflows/publish.yml", {"classes": classes})
    )
    | st.just(workflow(STUB, {}))
    | st.just(workflow(".github/workflows/level.yml", {"tracks": "build source"}))
    | st.sampled_from([None, '{"on": "workflow_call", "jobs": {}}', BROKEN]),
    max_size=2,
)
REUSE_TEXT = (
    'SPDX-PackageDownloadLocation = "https://github.com/o/Name"\n'
    'annotations = [{SPDX-License-Identifier = "0BSD"}]\n'
)
UNPARSED = "x ="
SOURCE = st.one_of(
    st.just(REUSE_TEXT),
    st.just(REUSE_TEXT),
    st.sampled_from([None, "annotations = 1", UNPARSED, "version = 1"]),
)
# Lines nothing refuses, whatever the workflows are.
SOUND = st.lists(
    st.sampled_from([
        "bestpractices 7",
        "reuse registered",
        "licence 0BSD",
        "static README.md held=yes",
    ]),
    unique=True,
).map(lambda lines: ["crates demo", "npm demo", *lines])
STATE_LINES = st.lists(
    st.sampled_from([
        "bestpractices 7",
        "bestpractices pending",
        "reuse registered",
        "release pending",
        "crates demo",
        "npm demo",
        "ghcr other",
        "licence 0BSD",
        "licence MIT",
        "static README.md held=yes",
        "static gone x=y",
        "alone",
    ]),
    max_size=4,
    unique=True,
)


class Drawn(NamedTuple):
    """A repository: what each file the render reads holds."""

    readme: list[str]
    reuse: str | None
    states: list[str] | None
    cited: bool
    floor: bool
    workflows: dict[str, str | None]

    def files(self) -> dict[str, str | bytes | None]:
        """Lay the tree out.

        Returns:
            Each tracked file's text.

        """
        return {
            README: "".join(f"{line}\n" for line in self.readme),
            badges.REUSE: self.reuse,
            badges.STATES: None if self.states is None else "\n".join(self.states),
            **({"CITATION.cff": "title: x\n"} if self.cited else {}),
            **({".coverage-floor": ""} if self.floor else {}),
            **self.workflows,
        }

    def unread(self) -> bool:
        """Say whether a file the render reads cannot be read.

        A workflow that is sound is not among them, so a yq that did not run
        fails the property; nor is one gone from disk, which calls nothing.

        Returns:
            True where one cannot, and nothing is refused before it.

        """
        return (
            self.reuse in {None, UNPARSED}
            or BROKEN in self.workflows.values()
            or (self.states is None and self.reuse == REUSE_TEXT)
        )


REPOSITORY = st.builds(
    Drawn,
    LAYOUT
    | st.tuples(BODY, STRAY).map(lambda d: [*d[0], badges.BEGIN, badges.END, d[1]]),
    SOURCE,
    st.one_of(SOUND, SOUND, STATE_LINES, STATE_LINES, st.none()),
    st.booleans(),
    st.sampled_from([False, False, True]),
    WORKFLOWS,
)


BLOCK = [badges.BEGIN, "stale", badges.END]


@given(REPOSITORY)
@example(
    Drawn(
        BLOCK, REUSE_TEXT, ["reuse registered"], cited=False, floor=False, workflows={}
    )
)
@example(
    Drawn(
        [*BLOCK, "![x](https://img.shields.io/badge/a-b-blue)"],
        REUSE_TEXT,
        ["reuse registered"],
        cited=False,
        floor=False,
        workflows={},
    )
)
def test_what_fix_writes_lint_agrees_with(drawn: Drawn) -> None:
    """A render stands; what is left is red or a skip, and not a byte moved."""
    files = drawn.files()
    with trees.standing(files):
        gone = [path for path, text in drawn.workflows.items() if text is None]
        assert [badges.calls(path) for path in gone] == [[]] * len(gone)
        found = ended(TASK, lambda: badges.main(["lint"]))
        fixed = ended(TASK, lambda: badges.main(["fix"]))
        left = Path(README).read_bytes()
        judged = ended(TASK, lambda: badges.main(["lint"]))
        again = ended(TASK, lambda: badges.main(["fix"]))
        assert (again, Path(README).read_bytes()) == (fixed, left)
    was = str(files[README])
    if f"{TASK}: no badges:begin marker" in fixed.out:
        assert badges.BEGIN not in was
        assert (fixed.status, left.decode()) == (0, was)
        assert judged == fixed
        return
    if f"{badges.FIX}: rendered " not in fixed.out:
        assert left.decode() == was
        held = "the badge block needs" not in fixed.out
        assert fixed.status == int(held and drawn.unread())
        assert (fixed.out == "") == (fixed.status == 1)
        assert (judged.status, judged.err == "") == (1, False)
        return
    before, _, after = left.decode().partition(badges.BEGIN)
    assert was.startswith(before + badges.BEGIN)
    assert was.endswith(after.partition(badges.END)[2])
    assert not drawn.unread()
    outside = [*before.split("\n"), *after.partition(badges.END)[2].split("\n")]
    stray = any(badges.STRAY.search(line) for line in outside)
    assert fixed.status == 0
    assert judged.status == int(stray)
    assert ("outside the rendered block" in judged.err) == stray
    drifted = was != left.decode()
    assert found.status == int(drifted or stray)
    assert ("drifted from the tree's facts" in found.err) == drifted
