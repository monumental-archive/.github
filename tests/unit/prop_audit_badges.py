"""audit_badges.py's walk, on READMEs and answers nobody wrote down.

The properties of `test_audit_badges.py`'s fixed rows (#3667). What comes
from outside is a README, what `gh` gives, and what an issuer sends to
curl: its status, its headers and its body. No process is started.

- A header block's cache age is the last block's, or a named refusal of a
  number too long to read; a number is read to its end and no further.
- A README's shields are its live images, in order, whatever comments and
  text stand around them, and a static shield's link is the live one's.
- Each leg passes its shield exactly where the issuer's current word is
  that the fact holds, says a question went unanswered exactly where the
  answer is not that word, and gives any other answer one finding.
- The command is green exactly where every repository's shields hold.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import base64
import datetime as dt
import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import audit_badges as ab
from belt import clock, decoded
from tests.support import git_lists, prop_gh
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.outcome import outcome
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Callable

OWNER = "acme"
REPO = "alpha"
WEARER = f"https://github.com/{OWNER}/{REPO}"
NAME = st.from_regex(r"[a-z][a-z0-9]{0,6}", fullmatch=True)
WORD = st.from_regex(r"[A-Za-z][A-Za-z ]{0,8}", fullmatch=True)

# --- What a header states.

# More digits than Python reads as a number.
LONG = st.integers(4301, 5000).map("9".__mul__)
DIGITS = st.integers(0, 3 * ab.AUDIT_WEEK).map(str) | LONG
MAYBE = st.none() | DIGITS


@dataclass(frozen=True)
class Block:
    """One header block: what it states of its cache, and how it is cased."""

    age: str | None
    shared: str | None
    plain: str | None
    upper: bool

    def lines(self) -> str:
        """Write the block as curl's `-D` does.

        Returns:
            Its lines, the status line first.

        """
        life = [
            *([f"max-age={self.plain}"] if self.plain is not None else []),
            *([f"s-maxage={self.shared}"] if self.shared is not None else []),
        ]
        lines = [
            "HTTP/2 200",
            *([f"cache-control: {', '.join(['public', *life])}"]),
            *([f"age: {self.age}"] if self.age is not None else []),
            "",
        ]
        text = "".join(f"{line}\r\n" for line in lines)
        return text.upper() if self.upper else text

    @property
    def read(self) -> tuple[str | None, str | None]:
        """The two numbers the block is judged on: its age and its lifetime."""
        return self.age, self.shared if self.shared is not None else self.plain


BLOCK = st.builds(Block, MAYBE, MAYBE, MAYBE, st.booleans())


@given(st.lists(BLOCK, max_size=3))
@example([Block("9" * 5000, None, None, upper=False)])
def test_the_last_block_s_cache_age_is_read(blocks: list[Block]) -> None:
    """The last block's numbers, or the refusal of one too long to read."""
    headers = "".join(block.lines() for block in blocks)
    stated = [number for block in blocks for number in block.read if number is not None]
    if any(len(number) > 4300 for number in stated):
        with pytest.raises(decoded.UndecodableError, match="header states a number"):
            ab.cache_age(headers)
        return
    age, life = blocks[-1].read if blocks else (None, None)
    past = int(age) - int(life) if age is not None and life is not None else 0
    assert ab.cache_age(headers) == (
        past if past > 0 else None,
        int(age) if age is not None else None,
    )


# --- Values the walk reads.


@given(
    st.sampled_from(["", " ", "\t\n"]),
    st.floats(allow_nan=False, allow_infinity=False),
    st.sampled_from(["", "%", " 5", "x", "\0"]),
)
def test_a_number_is_its_leading_part(before: str, value: float, after: str) -> None:
    """The spaces before it and what follows it are no part of it."""
    assert ab.number(f"{before}{value!r}{after}") == value


@given(st.text(max_size=12) | st.from_regex(r"[-+]?[0-9]{1,3}e[0-9]{3}"))
# A separator Python calls a space and awk does not.
@example("\x1f0")
def test_any_text_is_a_number(text: str) -> None:
    """A text that starts with none is 0; none ends in an exception."""
    if re.match(r"\s*[-+]?\.?\d", text, re.ASCII) is None:
        assert ab.number(text) == 0
    else:
        assert isinstance(ab.number(text), float)


@given(st.lists(st.text(max_size=3), max_size=3), JSON, JSON, st.text(max_size=3))
def test_a_path_leads_to_its_value(
    keys: list[str], value: object, beside: object, other: str
) -> None:
    """Followed to its end; None where a key or an object is missing."""
    document: object = value
    for key in reversed(keys):
        document = {**({other: beside} if other != key else {}), key: document}
    if not decoded.is_object(document):
        document = {"": document}
        keys = [""]
    assert ab.path_of(document, *keys) == value
    if not decoded.is_object(value) or other not in value:
        assert ab.path_of(document, *keys, other) is None


@given(prop_gh.answers(prop_gh.single(JSON)))
def test_a_body_is_an_object_or_refused(answer: Answer) -> None:
    """The object it holds, or the loader's refusal."""
    whole = outcome(lambda: decoded.load_json(answer.out))
    held = ab.Answer(code="200", body=answer.out)
    if decoded.is_object(whole):
        assert held.json() == whole
    else:
        assert isinstance(outcome(held.json), decoded.UndecodableError)


# --- What a README shows.

URL = st.from_regex(r"https://[a-z]{1,5}/[a-z0-9%?=&;.\-]{0,10}", fullmatch=True)
TEXT = st.sampled_from([
    "words\n",
    "\n",
    "<b>bold</b>\n",
    "<img src='x'/>",
    "a &amp; b &lt",
    "a &copy=1 &#38; &#x26",
    "[a link](x) ",
    "<!doctype html>\n",
    "<?php ?>",
    "<![CDATA[ x ]]>\n",
    "</p >",
])


@dataclass(frozen=True)
class Image:
    """One shield in a README, and whether a comment hides it."""

    url: str
    title: str
    target: str | None
    hidden: tuple[str, str] | None

    def written(self) -> str:
        """Write the image, inside its link where it has one.

        Returns:
            The markdown, in its comment where it is hidden.

        """
        image = f"![a]({self.url}{self.title})"
        if self.target is not None:
            image = f"[{image}]({self.target})"
        return image if self.hidden is None else image.join(self.hidden)


COMMENT = st.sampled_from([("<!-- ", " -->"), ("<!--\n", "\n--!>"), ("<!--", "-->")])
IMAGE = st.builds(
    Image,
    URL,
    st.sampled_from(["", ' "a title"']),
    st.none() | st.sampled_from(["LICENSE", "./docs/a.md", "docs/a.md#part"]),
    st.none() | COMMENT,
)


@given(parts=st.lists(IMAGE | TEXT, max_size=6), cut=st.booleans())
@example(parts=[Image("https://x/b?a=1&b=2", "", "LICENSE", None)], cut=False)
@example(
    parts=[
        Image("https://x/b", "", "old.md", ("<!-- ", " -->")),
        Image("https://x/b", "", "LICENSE", None),
    ],
    cut=False,
)
def test_the_live_shields_are_listed(*, parts: list[Image | str], cut: bool) -> None:
    """Every image no comment hides, by its URL, in order."""
    body = "".join(
        f"{part.written()}\n" if isinstance(part, Image) else part for part in parts
    )
    live = [part for part in parts if isinstance(part, Image) and part.hidden is None]
    # A comment that never ends hides what follows it.
    body = f"{body}<!-- {live[0].written()}" if cut and live else body
    assert ab.shields(body) == [image.url for image in live]
    for image in live:
        linked = [one.target for one in live if one.url == image.url and one.target]
        target = linked[0].partition("#")[0].removeprefix("./") if linked else ""
        assert ab.link_target(body, image.url) == target


# --- What an issuer answers, and what GitHub does.

PASSED, WRONG, UNANSWERED = "passed", "wrong", "unanswered"
CODE = st.sampled_from(["200", "200", "200", "404", "403", "429", "503", "302", "000"])
HEADERS = st.sampled_from([
    ("", "current"),
    ("Age: 100\r\nCache-Control: max-age=600\r\n", "current"),
    ("Age: 700\r\nCache-Control: max-age=600\r\n", "stale"),
    (f"Age: {ab.AUDIT_WEEK + 1}\r\n", "old"),
    (f"Age: {'9' * 5000}\r\n", "old"),
])


@dataclass(frozen=True)
class Reply:
    """What an issuer sends to one question, and how current it is."""

    code: str
    headers: str
    age: str

    def judged(self, *, fact: bool | None) -> str:
        """Judge a leg that reads a document: `fact` is None where it says nothing.

        Returns:
            What the leg makes of it.

        """
        absent = self.code == "404" or (self.code == "200" and fact is None)
        if self.age == "old" or (absent and self.age == "stale"):
            return UNANSWERED
        if absent:
            return WRONG
        if self.code != "200":
            return UNANSWERED
        return PASSED if fact else WRONG


CURRENT = Reply("200", "", "current")
REPLY = st.just(CURRENT) | st.builds(
    lambda code, headers: Reply(code, *headers), CODE, HEADERS
)


@dataclass
class World:
    """What GitHub and the issuers hold, for one README's walk."""

    # Each path GitHub answers, with what gh prints for it.
    github: dict[str, bytes]
    reply: Reply
    body: bytes = b""
    floors: str = ""

    def __call__(self, call: Call) -> Answer:
        """Answer one command as the world stands.

        Returns:
            What gh or curl gives.

        """
        if call.program == "curl":
            Path(call.after("-D")).write_text(
                f"HTTP/2 {self.reply.code}\r\n{self.reply.headers}\r\n", newline=""
            )
            return Answer(0, self.body + f"\n{self.reply.code}".encode())
        assert call.program == "gh"
        printed = self.github.get(call.argv[2])
        return Answer(1) if printed is None else Answer(0, printed)

    def readme(self, repo: str, *shields: str) -> None:
        """Give a repository a README that shows these shields."""
        text = "\n".join([ab.MARKER, *shields])
        self.github[f"repos/{OWNER}/{repo}/readme"] = base64.b64encode(text.encode())


def walked(world: World) -> tuple[ab.Walk, str]:
    """Walk one repository of a world.

    Returns:
        The walk, and what it printed.

    """
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        floors = Path(scratch) / "floors.txt"
        floors.write_text(world.floors)
        patched.setattr(ab, "FLOORS", str(floors))
        walk = ab.Walk(
            owner=OWNER,
            floors=ab.floors(),
            scorecard="https://score.example/projects",
            actions=f"https://github.com/{OWNER}",
            ghcr="https://img.shields.io/badge/ghcr.io-acme%2F",
            codecov=f"https://codecov.io/gh/{OWNER}",
            codecov_api="https://api.codecov.example/repos",
            agent="a walk",
            fresh="fresh=1",
        )
        with answering(world, MISE_TASK_NAME="t") as tools:
            walk.repo(REPO)
        return walk, tools.out


def verdict(world: World, shield: str) -> str:
    """Walk a README that shows one shield.

    Returns:
        What the walk makes of it.

    """
    world.readme(REPO, shield)
    walk, said = walked(world)
    assert walk.checked == 1
    if not walk.failed:
        assert said.startswith(f"t: {REPO}: ")
        return PASSED
    assert not said
    [failed] = walk.failed
    assert failed.startswith(f"{REPO}(")
    return UNANSWERED if "a question unanswered, not an absence" in failed else WRONG


def encoded(document: object) -> bytes:
    """Write a document as an issuer sends it.

    Returns:
        Its bytes.

    """
    return json.dumps(document).encode()


# A document of another shape: what a leg reads is absent from it.
UNSHAPED: st.SearchStrategy[object] = st.sampled_from([{}, {"message": "x"}])
SCORE = st.decimals(0, 10, places=1).map(float)


@given(
    reply=REPLY,
    score=st.none() | SCORE,
    floor=st.none() | SCORE,
    beside=st.booleans(),
)
def test_a_score_is_held_to_its_floor(
    *, reply: Reply, score: float | None, floor: float | None, beside: bool
) -> None:
    """At or over the floor written for this repository, and no other."""
    floors = [
        "# a comment",
        *([f"other {score}"] if beside else []),
        "",
        *([f"{REPO} {floor} and why", f"{REPO} 0"] if floor is not None else []),
        REPO,
    ]
    world = World({}, reply, encoded({"score": score}), "\n".join(floors))
    held = floor is not None and score is not None and score >= floor
    expected = reply.judged(fact=None if score is None else held)
    shield = f"![s](https://score.example/projects/{REPO}/badge)"
    assert verdict(world, shield) == expected


PERCENTAGE = st.none() | st.integers(0, 300) | st.just("100") | st.floats(0, 300)
STAMPS = st.dictionaries(
    st.sampled_from([
        f"{sort}_baseline_{level}_at"
        for sort in ("achieved", "lost")
        for level in (1, 2, 3)
    ]),
    st.none() | st.just("2026-01-01"),
)


@given(
    st.sampled_from(["badge", "baseline"]),
    REPLY,
    PERCENTAGE,
    STAMPS,
    st.sampled_from([WEARER, f"{WEARER.upper()}.git/", "https://github.com/x/y", None]),
)
def test_a_best_practices_entry_is_the_wearers_and_holds(
    shield: str,
    reply: Reply,
    percentage: float | str | None,
    stamps: dict[str, str | None],
    owner: str | None,
) -> None:
    """The entry is this repository's, and says what the shield says."""
    entry: dict[str, object] = {
        "id": 7,
        "repo_url": owner,
        "badge_percentage_0": percentage,
        **stamps,
    }
    achieved = any(at and name.startswith("achieved") for name, at in stamps.items())
    lost = any(at and name.startswith("lost") for name, at in stamps.items())
    earned = (
        not isinstance(percentage, str) and (percentage or 0) >= 100
        if shield == "badge"
        else achieved
    )
    mine = owner is not None and owner.lower().startswith(WEARER)
    world = World({}, reply, encoded(entry))
    image = f"![b](https://www.bestpractices.dev/projects/7/{shield})"
    assert verdict(world, image) == reply.judged(fact=mine and earned and not lost)


@given(REPLY, st.sampled_from(["compliant", "non-compliant", None, True, 1]) | WORD)
def test_a_reuse_status_is_compliant(reply: Reply, status: str | int | None) -> None:
    """The one word passes; a document that says none is no compliance."""
    world = World({}, reply, encoded({"status": status}))
    image = f"![r](https://api.reuse.software/badge/github.com/{OWNER}/{REPO})"
    assert verdict(world, image) == reply.judged(fact=status == "compliant")


@given(REPLY, st.sampled_from([1, 2, "1", None]), JSON, JSON)
def test_a_level_document_is_an_endpoint_s(
    reply: Reply, version: object, label: object, message: object
) -> None:
    """Version 1, a label and a message, as shields.io reads one."""
    document = {"schemaVersion": version, "label": label, "message": message}
    held = version == 1 and all(
        said is not None and said is not False for said in (label, message)
    )
    world = World({}, reply, encoded(document))
    image = "![l](https://img.shields.io/endpoint?url=https%3A%2F%2Fx%2Fl.json)"
    assert verdict(world, image) == reply.judged(fact=held)


@given(
    REPLY,
    st.sampled_from([
        "https://zenodo.org/badge/DOI/10.5281/zenodo.1.svg",
        "https://img.shields.io/crates/v/edtf.svg",
        "https://img.shields.io/docsrs/edtf",
        "https://img.shields.io/npm/v/%40acme%2Fedtf",
    ]),
)
def test_a_registry_knows_the_name(reply: Reply, url: str) -> None:
    """The status alone answers; doi.org's yes is a redirect too."""
    expected = reply.judged(fact=True)
    if "zenodo" in url and reply.code == "302" and reply.age != "old":
        expected = PASSED
    assert verdict(World({}, reply), f"![n]({url})") == expected


COMMIT = st.sampled_from(["a" * 7, "b" * 7])
AGO = st.integers(-2 * ab.IN_FLIGHT, 2 * ab.IN_FLIGHT)
# The moment the belt's clock is stopped at: only an age from it is judged.
NOW = dt.datetime(2026, 12, 5, 12, tzinfo=dt.UTC)


@dataclass(frozen=True)
class Head:
    """What GitHub says of a branch: the default's name, its head and its age."""

    default: str | None
    commit: str | None
    # Seconds since the head was committed; None is a time no number holds.
    ago: int | None


HEAD = st.builds(
    Head,
    st.sampled_from([None, "", "main"]),
    st.none() | COMMIT,
    st.none() | AGO,
)


@given(
    REPLY,
    st.none() | st.floats(0, 100),
    COMMIT,
    HEAD,
    st.sampled_from(["", "/branch/trunk"]),
)
@example(CURRENT, 90.0, "a" * 7, Head("main", "b" * 7, None), "")
@example(CURRENT, 90.0, "a" * 7, Head("main", "b" * 7, ab.IN_FLIGHT - 1), "")
@example(CURRENT, 90.0, "a" * 7, Head("main", "b" * 7, ab.IN_FLIGHT), "")
@example(CURRENT, 90.0, "a" * 7, Head("main", "b" * 7, ab.IN_FLIGHT + 1), "")
def test_coverage_is_the_head_s(
    reply: Reply, covered: float | None, heard: str, head: Head, where: str
) -> None:
    """Codecov holds a figure for GitHub's head, or an upload is in flight."""
    branch = "trunk" if where else head.default
    world = World({}, reply)
    if head.default is not None:
        world.github[f"repos/{OWNER}/{REPO}"] = f"{head.default}\n".encode()
    if head.commit is not None:
        path = f"repos/{OWNER}/{REPO}/commits/{branch}"
        at = "1e999" if head.ago is None else str(int(NOW.timestamp()) - head.ago)
        world.github[path] = f"{head.commit}\t{at}\n".encode()
    totals = {"coverage": covered}
    world.body = encoded({"head_commit": {"totals": totals, "commitid": heard}})
    late = head.ago is not None and head.ago > ab.IN_FLIGHT
    held = head.commit is not None and (heard == head.commit or not late)
    figure = None if covered is None else held
    expected = reply.judged(fact=figure) if branch else WRONG
    image = f"![c](https://codecov.io/gh/{OWNER}/{REPO}{where}/graph/badge.svg)"
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(clock, "now", lambda: NOW)
        assert verdict(world, image) == expected


EXAMPLES = st.sampled_from([
    f"![s](https://score.example/projects/{REPO}/badge)",
    "![b](https://bestpractices.dev/projects/7/badge)",
    "![b](https://bestpractices.dev/projects/7/baseline)",
    "![r](https://api.reuse.software/badge/x)",
    "![l](https://img.shields.io/endpoint?url=https://x/l.json)",
    f"![c](https://codecov.io/gh/{OWNER}/{REPO}/branch/main/graph/badge.svg)",
])


@given(REPLY, EXAMPLES, st.binary(max_size=20) | prop_gh.single(JSON))
def test_any_body_is_judged(reply: Reply, image: str, body: bytes) -> None:
    """An answer of no shape any leg reads is one finding, and never a pass."""
    world = World({}, reply, body)
    assert verdict(world, image) != PASSED


# --- The legs that ask GitHub alone.


@given(
    st.sampled_from([None, "", "main"]),
    st.sampled_from([None, "", "success", "failure", "cancelled"]),
)
def test_a_workflow_is_green_on_its_default_branch(
    branch: str | None, conclusion: str | None
) -> None:
    """The last completed run there succeeded."""
    world = World({}, Reply("200", "", "current"))
    if branch is not None:
        world.github[f"repos/{OWNER}/{REPO}"] = f"{branch}\n".encode()
    if conclusion is not None:
        runs = (
            f"repos/{OWNER}/{REPO}/actions/workflows/ci.yml/runs"
            f"?per_page=1&status=completed&branch={branch}"
        )
        world.github[runs] = f"{conclusion}\n".encode()
    image = (
        f"![w](https://github.com/{OWNER}/{REPO}/actions/workflows/ci.yml/badge.svg)"
    )
    green = branch == "main" and conclusion == "success"
    assert verdict(world, image) == (PASSED if green else WRONG)


@given(st.tuples(*[st.booleans()] * 3), st.tuples(*[st.booleans()] * 3))
def test_the_fair_dots_are_the_evidence_s(
    shown: tuple[bool, bool, bool], real: tuple[bool, bool, bool]
) -> None:
    """Dots three to five: a registry shield, a citation, a checklist."""
    registry, citation, checklist = real
    dots = "%20".join(
        ab.FULL_DOT if full else ab.EMPTY_DOT for full in (True, True, *shown)
    )
    world = World({}, Reply("404", "", "current"))
    if citation:
        world.github[f"repos/{OWNER}/{REPO}/contents/CITATION.cff"] = b"{}"
    world.readme(
        REPO,
        f"![f](https://img.shields.io/badge/fair--software.eu-{dots}-green)",
        *(["![n](https://img.shields.io/npm/v/x)"] if registry else []),
        *(["![b](https://bestpractices.dev/projects/7/badge)"] if checklist else []),
    )
    walk, _ = walked(world)
    failed = [line for line in walk.failed if "fair-software" in line]
    assert bool(failed) == (shown != real)


IDENTIFIER = st.sampled_from(["MIT", "0BSD", "AGPL-3.0-only", "GPL-2.0+"])


@given(
    st.lists(IDENTIFIER, max_size=3),
    st.sampled_from([" OR ", " AND ", " WITH "]),
    st.sets(IDENTIFIER),
    st.sampled_from([("%28", "%29"), ("(", "%29"), ("", "")]),
    st.sampled_from(["licence", "license"]),
)
def test_a_licence_shield_names_texts_the_tree_has(
    named: list[str],
    joined: str,
    texts: set[str],
    around: tuple[str, str],
    spelling: str,
) -> None:
    """Every identifier of the expression has its text."""
    expression = joined.join(named).replace("-", "--").replace(" ", "%20")
    message = expression.join(around)
    world = World({}, Reply("404", "", "current"))
    for text in texts:
        world.github[f"repos/{OWNER}/{REPO}/contents/LICENSES/{text}.txt"] = b"{}"
    image = f"![l](https://img.shields.io/badge/{spelling}-{message}-blue)"
    held = bool(named) and set(named) <= texts
    assert verdict(world, image) == (PASSED if held else WRONG)


@given(
    case=st.sampled_from([
        (f"![v](https://img.shields.io/github/v/release/{OWNER}/{REPO}?x=1)", "own"),
        (f"![v](https://img.shields.io/github/v/release/{OWNER}/other)", None),
        ("![p](https://img.shields.io/badge/ghcr.io-acme%2Fa--b-blue)", "image"),
        ("[![t](https://img.shields.io/badge/a-b-blue)](./docs/a.md#x)", "file"),
        ("[![t](https://img.shields.io/badge/a-b-blue)](https://x/docs/a.md)", None),
        ("![t](https://img.shields.io/badge/a-b-blue)", None),
        ("[![t](https://img.shields.io/badge/a-b-blue)](a\0b)", None),
        ("![t](https://elsewhere.example/a)", None),
        ("![t](https://img.shields.io/badge/a\0b-blue)", None),
        ("![n](https://img.shields.io/crates/v/a\0b)", None),
    ]),
    there=st.booleans(),
)
def test_a_shield_stands_on_what_github_has(
    *, case: tuple[str, str | None], there: bool
) -> None:
    """The release, the image or the file the shield names is there."""
    shield, stands_on = case
    paths = {
        "own": f"repos/{OWNER}/{REPO}/releases/latest",
        "image": f"orgs/{OWNER}/packages/container/a-b",
        "file": f"repos/{OWNER}/{REPO}/contents/docs/a.md",
    }
    world = World(
        dict.fromkeys(paths.values(), b"{}") if there else {},
        Reply("200", "", "current"),
    )
    passed = there and stands_on is not None
    assert (verdict(world, shield) == PASSED) == passed


STATE = st.sampled_from([
    ("# a comment", ""),
    ("", ""),
    ("doi pending", "doi pending a human step (declared)"),
    ("reuse exemplary", "reuse exemplary, no data by construction (declared)"),
    ("static docs/a.md a=b", ""),
    ("doi unknown", ""),
])


@given(st.lists(STATE), st.none() | st.sampled_from([b"", b"not base64!"]))
def test_each_declared_state_is_said(
    states: list[tuple[str, str]], other: bytes | None
) -> None:
    """In order, and no line that declares none; a file that is none says none."""
    world = World({}, Reply("404", "", "current"))
    world.readme(REPO)
    path = f"repos/{OWNER}/{REPO}/contents/.badge-states"
    text = "\n".join(line for line, _ in states)
    world.github[path] = base64.b64encode(text.encode()) if other is None else other
    walk, said = walked(world)
    expected = [f"t: {REPO}: {word}" for _, word in states if word] if not other else []
    assert decoded.lines(said) == ([] if other is not None else expected)
    assert len(walk.failed) == 1
    assert walk.checked == 0


@given(st.integers(0, 40), st.binary(max_size=4))
def test_an_answer_that_is_no_text_is_a_defect(at: int, inside: bytes) -> None:
    """One finding naming the question, wherever the bytes that are none stand."""
    world = World({}, Reply("404", "", "current"))
    world.readme(REPO)
    path = f"repos/{OWNER}/{REPO}/readme"
    whole = world.github[path]
    torn = whole[:at] + b"\xff" + inside + whole[at:]
    world.github[path] = torn
    walk, _ = walked(world)
    [failed] = walk.failed
    assert failed.startswith(f"{REPO}(gh api {path}: not UTF-8: byte ")


# --- The command.

TREE = st.sampled_from([0, 0, 0, 0, 1, 128])


@dataclass(frozen=True)
class Started:
    """What the command finds where it starts."""

    canon: int
    floors: int
    gh: bool
    owner: bool


STARTED = st.builds(Started, TREE, TREE, st.booleans(), st.booleans()) | st.just(
    Started(0, 0, gh=True, owner=True)
)
# A repository's README: none, one that is not the render, one with no
# shield, and one whose static shield does or does not stand.
KIND = st.sampled_from(["none", "bare", "empty", "holds", "holds", "fails"])


def answered(world: World, start: Started, listing: Answer) -> Callable[[Call], Answer]:
    """Answer the command's own questions, and the world's.

    Returns:
        The answers.

    """

    def answer(call: Call) -> Answer:
        if call.program == "git":
            asked = start.floors if call.argv[-1] == ab.FLOORS else start.canon
            return git_lists.holds(call, tracked={0: True, 1: False}.get(asked))
        if call.argv[2] == f"orgs/{OWNER}/repos":
            return listing
        return world(call)

    return answer


@given(STARTED, st.dictionaries(NAME, KIND, max_size=3), st.data())
def test_the_command_is_green_where_every_shield_holds(
    start: Started, repos: dict[str, str], data: st.DataObject
) -> None:
    """Red for a missing input, a listing that failed, a defect or no shield."""
    world = World({}, Reply("404", "", "current"))
    for repo, kind in repos.items():
        shield = "[![t](https://img.shields.io/badge/a-b-blue)](LICENSE)"
        if kind in {"holds", "fails"}:
            world.readme(repo, shield)
        elif kind == "empty":
            world.readme(repo)
        elif kind == "bare":
            path = f"repos/{OWNER}/{repo}/readme"
            world.github[path] = base64.b64encode(shield.encode())
        if kind == "holds":
            world.github[f"repos/{OWNER}/{repo}/contents/LICENSE"] = b"{}"
    printed = st.just("".join(f"{repo}\n" for repo in repos).encode())
    garbled = printed.map(lambda names: names + b"\xff")
    came = data.draw(st.sampled_from(["whole", "whole", "garbled", "failed"]))
    listing = data.draw(
        {
            "whole": prop_gh.served(printed),
            "garbled": prop_gh.served(garbled),
            "failed": prop_gh.failed(printed),
        }[came]
    )
    environ = {"GITHUB_REPOSITORY_OWNER": OWNER} if start.owner else {}
    if not start.gh:
        environ["PATH"] = ""
    with answering(answered(world, start, listing), **environ):
        status, out, err = ended("t", lambda: ab.main([]))
    kinds = set(repos.values())
    if start.canon == 1:
        assert status == 0
        assert out.endswith("not the canon, skipped\n")
        return
    ready = start.canon == start.floors == 0 and start.gh and start.owner
    clean = came == "whole" and "holds" in kinds and kinds <= {"holds", "none"}
    assert (status == 0) == (ready and clean), err
    if ready and came == "whole":
        named = {repo for repo, kind in repos.items() if kind not in {"none", "holds"}}
        assert named == set(re.findall(r"(\w+)\((?:static|badge)", err))
