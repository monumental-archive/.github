"""bestpractices_drift.py, on READMEs, answers and entries nobody wrote (#3668).

The README and `.bestpractices.json` are a repository's own, the entry
and its status the site's. Each is drawn.

- V: the entry is the one the live shields name; two are refused, and a
  shield in a comment names none.
- V: a published entry that differs from the file is red by each
  criterion that differs and by no other, a Baseline one under the site's
  name for it; the same answers are green.
- R: whatever bytes the file and the site hold, whatever status came,
  the command ends 0 or 1 with a finding, never a traceback.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import bestpractices_drift as drift
from belt import decoded, findings, launcher, workflow_command
from tests.support import answering, git_lists
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

TASK = "audit:bestpractices"
REPO = "example-owner/example"
IDENT = st.from_regex(r"[1-9][0-9]{0,5}", fullmatch=True)
HOST = st.sampled_from(["https://www.bestpractices.dev", "https://bestpractices.dev"])


def shield(host: str, ident: str, kind: str) -> str:
    """Write a shield on an entry.

    Returns:
        Its Markdown.

    """
    return f"[![b]({host}/projects/{ident}/{kind})]({host}/projects/{ident})\n"


def shields(idents: st.SearchStrategy[str]) -> st.SearchStrategy[str]:
    """Draw a live shield on one of these entries.

    Returns:
        Its Markdown.

    """
    return st.builds(shield, HOST, idents, st.sampled_from(["badge", "baseline"]))


def commented(text: str) -> str:
    """Put text in an HTML comment.

    Returns:
        The comment.

    """
    return f"<!-- {text} -->\n"


# What a README holds that names no entry: a shield in a comment, a link to
# the entry's page or to its data, prose.
OTHER = st.one_of(
    shields(IDENT).map(commented),
    st.builds(shield, HOST, IDENT, st.sampled_from(["badges", "", "silver"])),
    st.sampled_from(["# example\n", "\n", "<!-- badges:end -->\n"]),
)


@given(st.lists(IDENT, max_size=3), st.data())
@example(["9" * 4301, "8"], None)
def test_the_live_shields_name_the_entry(
    idents: list[str], data: st.DataObject | None
) -> None:
    """The one they name, None for none, and two or more refused in order."""
    if data is None:
        readme = "".join(
            shield("https://bestpractices.dev", i, "badge") for i in idents
        )
    else:
        lines = [data.draw(shields(st.just(ident))) for ident in idents]
        lines += data.draw(st.lists(OTHER, max_size=3))
        readme = "".join(data.draw(st.permutations(lines)))
    named = sorted(sorted({*idents}), key=len)
    if len(named) < 2:
        assert drift.project(readme, REPO) == (named[0] if named else None)
        return
    with pytest.raises(findings.RefusedError) as refused:
        drift.project(readme, REPO)
    assert refused.value.detail == (
        f"README shields name more than one entry: {', '.join(named)}",
    )


# A criterion: its name in the file, and the site's.
class Criterion(NamedTuple):
    """A criterion's name in the file, and what the site writes for it."""

    name: str
    site: str


def baseline(family: str, control: int, item: int) -> Criterion:
    """Name a Baseline criterion, as the file has it and as the site has.

    Returns:
        The criterion.

    """
    return Criterion(
        f"osps_{family}_{control:02}_{item:02}",
        f"OSPS-{family.upper()}-{control:02}.{item:02}",
    )


def plain(name: str) -> Criterion:
    """Name a criterion both write alike.

    Returns:
        The criterion.

    """
    return Criterion(name, name)


CRITERION = st.one_of(
    st.from_regex(r"[a-z]{1,4}(_[a-z]{1,4})?", fullmatch=True).map(plain),
    st.builds(
        baseline,
        st.from_regex(r"[a-z]{2}", fullmatch=True),
        st.integers(0, 99),
        st.integers(0, 99),
    ),
)


def name_of(criterion: Criterion) -> str:
    """Key a criterion by its name in the file.

    Returns:
        The name.

    """
    return criterion.name


TEXT: st.SearchStrategy[str | None] = st.none() | st.text(max_size=4)
STATUS: st.SearchStrategy[str | None] = st.sampled_from(["Met", "Unmet", "N/A"]) | TEXT


class Answered(NamedTuple):
    """A criterion's answers: the file's, the site's, and what must be said."""

    file: dict[str, object]
    site: dict[str, object]
    red: list[str]


def shown(value: str | None) -> str:
    """Write a status as a finding does.

    Returns:
        It in quotes, or `absent`.

    """
    return "absent" if value is None else json.dumps(value)


@st.composite
def answered(draw: st.DrawFn, criterion: Criterion) -> Answered:
    """Draw one criterion's answers on the two sides.

    Returns:
        Them, and the finding they owe.

    """
    file: dict[str, object] = {}
    site: dict[str, object] = {}
    why: list[str] = []
    for field, values in draw(
        st.permutations([("status", STATUS), ("justification", TEXT)])
    )[: draw(st.integers(1, 2))]:
        want = draw(values)
        have = draw(st.just(want) | values)
        file[f"{criterion.name}_{field}"] = want
        if have is not None or draw(st.booleans()):
            site[f"{criterion.site}_{field}"] = have
        if field == "status" and have != want:
            why.append(f"status {shown(have)} on the site, {shown(want)} in the file")
        if field == "justification" and (have or "") != (want or ""):
            why.append("justification differs")
    red = [f"{criterion.name}: {'; '.join(why)}"] if why else []
    return Answered(file, site, red)


def site(
    body: bytes, code: bytes, tracked: Collection[str]
) -> Callable[[answering.Call], answering.Answer]:
    """Answer for git, which tracks these files, and for the site.

    Returns:
        The answer to each command.

    """

    def answer(call: answering.Call) -> answering.Answer:
        if call.program == "curl":
            return answering.Answer(out=body + b"\n" + code)
        if "--literal-pathspecs" in call.argv:
            return git_lists.listed(call, tracked)
        return git_lists.listed(call, {"README.md"} & {*tracked})

    return answer


def audited(
    file: bytes,
    readme: bytes,
    body: bytes,
    code: bytes = b"200",
    tracked: Collection[str] = (drift.FILE, "README.md"),
    **env: str,
) -> tuple[int, str]:
    """Run the command over a file, a README and what the site answers.

    Returns:
        Its status, and what it wrote to stderr.

    """
    with (
        tempfile.TemporaryDirectory() as top,
        contextlib.chdir(top),
        answering.answering(
            site(body, code, tracked),
            MISE_TASK_NAME=TASK,
            ORG_FINDINGS="",
            GITHUB_REPOSITORY=REPO,
            **env,
        ) as tools,
    ):
        Path(drift.FILE).write_bytes(file)
        Path("README.md").write_bytes(readme)
        status = launcher.ended(lambda: drift.main([]))
    return status, tools.err


README = shield("https://www.bestpractices.dev", "7", "badge").encode()


@given(
    st.lists(CRITERION, max_size=4, unique_by=name_of).flatmap(
        lambda criteria: st.tuples(*map(answered, criteria))
    )
)
# A status the runner would read a command in.
@example((
    Answered(
        {"b_status": "##["},
        {"b_status": "Met"},
        ['b: status "Met" on the site, "##[" in the file'],
    ),
))
def test_each_criterion_that_differs_is_named(each: tuple[Answered, ...]) -> None:
    """Those that differ, in the file's order, and no other."""
    file: dict[str, object] = {"name": "example"}
    entry: dict[str, object] = {"id": 7}
    for one in each:
        file |= one.file
        entry |= one.site
    status, err = audited(json.dumps(file).encode(), README, json.dumps(entry).encode())
    red = [line for one in each for line in one.red]
    if not red:
        assert (status, err) == (0, "")
        return
    assert status == 1
    head = f"{REPO} (bestpractices.dev project 7): the published entry"
    said = [f"{TASK}: {head} differs from {drift.FILE}:"]
    said += [workflow_command.plain(f"  {line}") for line in [*red, *drift.STEP]]
    assert decoded.lines(err) == said


DOCUMENTED: st.SearchStrategy[dict[str, object]] = st.dictionaries(
    st.sampled_from(["a_status", "a_justification", "osps_ac_01_01_status", "x"]),
    st.just("Met") | JSON,
    min_size=1,
    max_size=3,
)
ANSWERS: st.SearchStrategy[object] = DOCUMENTED.map(dict)
DOCUMENT = st.one_of(
    st.one_of(ANSWERS, ANSWERS, JSON).map(json.dumps).map(str.encode),
    st.binary(max_size=20),
)


@given(DOCUMENT)
def test_an_answer_is_an_object_or_a_refusal(source: bytes) -> None:
    """The object it holds, or a refusal that names what was read."""
    try:
        held = decoded.load_json(source)
    except decoded.UndecodableError as err:
        held = None
        said = f"it is not JSON: {err}"
    else:
        said = "it is not a JSON object"
    if decoded.is_object(held):
        assert drift.load(source, "it") == held
        return
    with pytest.raises(findings.RefusedError) as refused:
        drift.load(source, "it")
    assert str(refused.value) == said


# Any bytes on either side, any status, and any README.
@given(
    st.just(b"{}") | DOCUMENT,
    st.sampled_from([README, README, b"\xff"]) | st.binary(max_size=20),
    DOCUMENT,
    st.sampled_from([b"200", b"200", b"404", b"000", b""]) | st.binary(max_size=4),
)
@example(b"{}", README, b"{}", b"\xff")
def test_any_answer_is_judged_or_refused(
    file: bytes, readme: bytes, body: bytes, code: bytes
) -> None:
    """0 and nothing said, or 1 and a finding; a status not 200 is no drift."""
    status, err = audited(file, readme, body, code)
    assert (status == 0) == (not err)
    assert status in {0, 1}
    if readme == README and code != b"200":
        assert "a question unanswered, not a drift" in err


@given(tracked=st.sets(st.sampled_from([drift.FILE, "README.md"])), curl=st.booleans())
def test_what_the_audit_needs_is_asked_first(*, tracked: set[str], curl: bool) -> None:
    """No answers or no shield is a skip, and no curl a refusal."""
    path = os.environ["PATH"] if curl else ""
    status, err = audited(b"{}", README, b"{}", tracked=tracked, PATH=path)
    lost = len(tracked) == 2 and not curl
    assert (status, err) == ((1, f"{TASK}: curl missing\n") if lost else (0, ""))


@given(st.data())
def test_an_answer_is_text_or_none_on_either_side(data: st.DataObject) -> None:
    """The first of any other kind is refused by its key; no other key counts."""
    document = data.draw(DOCUMENTED)
    keys = [key for key in document if key != "x"]
    wrong = [
        key
        for key in keys
        if not (document[key] is None or isinstance(document[key], str))
    ]
    entry = {drift.site_key(key): document[key] for key in keys}
    if not wrong:
        read = drift.answers(document, "f")
        assert read == drift.published(entry, keys)
        assert drift.drift({"x": "no answer", **read}, read) == []
        return
    said = f" {wrong[0]} is not a string or null"
    with pytest.raises(decoded.UndecodableError, match=f"^f:{said}$"):
        drift.answers(document, "f")
    said = f" {drift.site_key(wrong[0])} is not a string or null"
    with pytest.raises(decoded.UndecodableError, match=said):
        drift.published(entry, keys)
