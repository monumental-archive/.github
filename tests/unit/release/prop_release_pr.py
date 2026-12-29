"""release_pr.py, on any plan and any answer of the forge.

The properties of `test_release_pr.py`'s fixed rows (#3649):

- V: the release commit adds the plan's files and the extra ones that
  are there, each once with its bytes, and deletes the plan's deletions
  and the files that are gone; a path that is no file is refused.
- V: one Release PR is kept: opened where there is none, updated where
  there is one, and every forge call refused ends the run by name, the
  staging ref deleted all the same. A queued one is dequeued first.
- V: closing closes every open one, and none where the branch moved or
  the listing could not be read.
- R: any plan and any answer end in a status and the belt's words, never
  with another exception.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from __future__ import annotations

import base64
import contextlib
import json
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings
from belt.release import release_pr
from tests.support import answering, prop_gh
from tests.support.ended import Ended, ended
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

TASK = "release-pr"
REPO = "org/repo"
SHA = "a" * 40
MOVED = "b" * 40
OID = "c" * 40
TITLE = "chore: release v1.0.1"
HEADERS = "HTTP/2.0 200 OK\r\n\r\n"
QUEUED = (
    "HTTP/2.0 422 Unprocessable Entity\r\n\r\n"
    '{"message":"Branches that are queued for merging cannot be updated."}\n'
)
# A word a program can be started with.
WORDS = st.text(st.characters(codec="utf-8", exclude_characters="\0"), max_size=12)
PATH = st.sampled_from(["CHANGELOG.md", "Cargo.toml", "sql/a.sql", "gone.md", "sql"])
PATHS = st.lists(PATH, max_size=4, unique=True)
# What the tree holds; `sql` is a directory, and `gone.md` is not there.
FILES = {"CHANGELOG.md": b"# Log\n", "Cargo.toml": b"\xff\0", "sql/a.sql": b""}
PLAN: dict[str, object] = {
    "version": "1.0.1",
    "tag": "v1.0.1",
    "base": "1.0.0",
    "branch": {"name": "release/next", "staging": "release/staging"},
    "commit": {"subject": TITLE, "additions": ["CHANGELOG.md"]},
}


@contextlib.contextmanager
def planted(patched: pytest.MonkeyPatch) -> Generator[Path]:
    """Stand the process in a tree that holds FILES.

    Yields:
        Its root.

    """
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        for path, text in FILES.items():
            (root / path).parent.mkdir(exist_ok=True)
            (root / path).write_bytes(text)
        patched.chdir(root)
        yield root


# V: an absent or null field is empty; one of another kind is named.
@given(JSON, st.sampled_from(["present", "absent"]))
def test_a_field_is_read_or_named(value: object, there: str) -> None:
    """A string, an object and a list of paths, each by its own rule."""
    document = {"key": value} if there == "present" else {}
    given_ = document.get("key")
    listed = decoded.is_strings(given_)
    for read, fits, empty in (
        (lambda: release_pr.text(document, "key", "it"), isinstance(given_, str), ""),
        (lambda: release_pr.part(document, "key"), decoded.is_object(given_), {}),
        (lambda: release_pr.paths(document, "key"), listed, []),
    ):
        if given_ is None or fits:
            assert read() == (empty if given_ is None else given_)
            continue
        with pytest.raises(decoded.UndecodableError, match="key"):
            read()


# V: the commit carries what the tree has, and drops what it has not.
@given(PATHS, PATHS, PATHS)
@example(["sql"], [], [])
def test_the_commit_is_the_plans_and_the_extra_files(
    additions: list[str], deletions: list[str], extra: list[str]
) -> None:
    """Each file once; a directory is refused by its name."""
    plan: dict[str, object] = {
        "commit": {"additions": additions, "deletions": deletions}
    }
    added = [*additions, *(path for path in extra if path not in additions)]
    with pytest.MonkeyPatch.context() as patched, planted(patched):
        if "sql" in added:
            with pytest.raises(findings.RefusedError, match="cannot carry sql: "):
                release_pr.changes(plan, " ".join(extra))
            return
        changes = release_pr.changes(plan, "\n".join(extra))
    assert changes == {
        "additions": [
            {"path": path, "contents": base64.b64encode(FILES[path]).decode()}
            for path in added
            if path in FILES
        ],
        "deletions": [
            {"path": path}
            for path in [*deletions, *(path for path in added if path not in FILES)]
        ],
    }


# A call that came, and said nothing.
CAME = answering.Answer(0, HEADERS.encode())

# Each call the legs make, by how its words begin, and what a row calls it.
ASKED = (
    (r"gh api graphql -f query=\{ repository", "head"),
    (r"gh api graphql -f query=mutation", "dequeue"),
    (r"gh api graphql ", "commit"),
    (r"gh api \S+/release/staging --method DELETE$", "clean-up"),
    (r"gh api \S+/matching-refs/heads/release/(\w+)", r"read \1"),
    (r"gh api \S+/git/refs/heads/release/(\w+)", r"move \1"),
    (r"gh api users/", "bot"),
    (r"gh api \S+/commits/", "verify"),
    (r"gh api \S+/compare/", "compare"),
    (r"gh pr (\w+)", r"pr \1"),
)


# The same, for a plan that may name any branch.
ANYWHERE = ((rf"gh api repos/{REPO}/git/", "read a branch"), *ASKED)


def named(call: answering.Call, asked: tuple[tuple[str, str], ...]) -> str | None:
    """Name the call a command's words make.

    Returns:
        Its name; None for one the legs have no reason to make.

    """
    words = " ".join(call.argv)
    found = ((re.match(pattern, words), name) for pattern, name in asked)
    return next((hit.expand(name) for hit, name in found if hit), None)


@dataclass
class Forge:
    """The forge for one run: its answers, and what it was asked."""

    # The commit its default branch is at, and the open Release PR's number.
    head: str = SHA
    existing: str = ""
    # The one call it refuses, by its name.
    refuses: str = ""
    # The pull request of a branch in the merge queue; None: not queued.
    queued: answering.Answer | None = None
    dequeue: answering.Answer = CAME
    knows: tuple[tuple[str, str], ...] = ASKED
    asked: list[str] = field(default_factory=list[str])

    def body(self, name: str) -> str:
        """Say what the forge prints for a call that comes through.

        Returns:
            The body; empty where the leg reads none.

        """
        bodies = {
            "head": self.head,
            "commit": OID,
            "bot": "42",
            "verify": "true",
            "compare": "2",
            "pr list": self.existing,
        }
        return SHA if name.startswith("read ") else bodies.get(name, "")

    def answer(self, call: answering.Call) -> answering.Answer | None:
        """Answer one call.

        Returns:
            The answer; None for a call the leg has no reason to make.

        """
        name = named(call, self.knows)
        if name is None:
            return None
        self.asked.append(name)
        if name == self.refuses:
            return answering.Answer(1, b"HTTP/2.0 502 Bad Gateway\r\n\r\n")
        if name == "pr view" and self.queued is not None:
            return self.queued
        if name == "dequeue":
            return self.dequeue
        waits = self.queued is not None and "dequeue" not in self.asked
        if name == "move next" and waits:
            return answering.Answer(1, QUEUED.encode())
        headers = HEADERS if "--include" in call.argv else ""
        return answering.Answer(0, f"{headers}{self.body(name)}\n".encode())


def body_of(call: answering.Call) -> str:
    """Read the body a call was given on its standard input.

    Returns:
        The text.

    """
    assert call.after("--body-file") == "-"
    assert isinstance(call.stdin, bytes)
    return call.stdin.decode()


def opened(
    plan: bytes, forge: Forge, extra: str = "", sha: str = SHA
) -> tuple[Ended, list[answering.Call]]:
    """Run the open leg.

    Returns:
        How it ended, and each call it made.

    """
    with (
        pytest.MonkeyPatch.context() as patched,
        planted(patched) as root,
        answering.answering(forge.answer) as tools,
    ):
        (root / "plan.json").write_bytes(plan)
        for name, value in {
            "PLAN": str(root / "plan.json"),
            "GH_TOKEN": "x",
            "GITHUB_REPOSITORY": REPO,
            "GITHUB_SHA": sha,
            "APP_SLUG": "app",
            "EXTRA_FILES": extra,
        }.items():
            patched.setenv(name, value)
        return ended(TASK, lambda: release_pr.main(["open"])), tools.calls


CALLS = [
    "head",
    "read staging",
    "move staging",
    "bot",
    "commit",
    "verify",
    "read next",
    "move next",
    "pr list",
]


# V: one pull request is kept, and a refused call is the run's ending.
@given(
    existing=st.sampled_from(["", "17"]),
    refuses=st.sampled_from(["", *CALLS, "pr edit", "pr create"]),
    burned=st.booleans(),
    extra=PATHS.filter(lambda paths: "sql" not in paths),
)
def test_one_release_pr_is_kept(
    *, existing: str, refuses: str, burned: bool, extra: list[str]
) -> None:
    """Opened or updated last, after every write before it came through."""
    last = "pr edit" if existing else "pr create"
    plan = {**PLAN, "bump": {"unpublished_base": burned}}
    forge = Forge(existing=existing, refuses=refuses)
    said, calls = opened(json.dumps(plan).encode(), forge, " ".join(extra))
    steps = [*CALLS, last]
    if refuses in steps:
        assert said.status == 1
        assert said.err
        done = steps[: steps.index(refuses) + 1]
        # The staging ref is cleaned up once the run has made it.
        made = steps.index(refuses) > steps.index("move staging")
        assert forge.asked == [*done, *(["clean-up"] if made else [])]
        return
    assert (said.status, said.err) == (0, "")
    assert forge.asked == [*steps, "clean-up"]
    write = next(call for call in calls if call.argv[1:3] == last.split())
    body = body_of(write)
    assert write.after("--title") == TITLE
    assert body.endswith(f"\nPlanned-At: {SHA}")
    assert ("burned and never published" in body) == burned


# V: a branch that moved leaves everything to the run of its new head.
@given(st.sampled_from([SHA, MOVED]), st.sampled_from(["open", "close"]))
def test_a_stale_run_writes_nothing(head: str, leg: str) -> None:
    """One read, and no other call."""
    forge = Forge(head=MOVED)
    if leg == "open":
        said, _ = opened(json.dumps(PLAN).encode(), forge, sha=head)
    else:
        said, _ = closed(forge.answer, sha=head)
    assert said.status == 0
    assert (forge.asked == ["head"]) == (head != MOVED)


class Pull(NamedTuple):
    """The queued pull request, as `gh pr view` prints it."""

    number: object
    id: object
    body: object

    def printed(self) -> answering.Answer:
        """Print it.

        Returns:
            gh's answer.

        """
        return answering.Answer(0, json.dumps(self._asdict()).encode())


PLANNED = st.builds("{}\nPlanned-At: {}\n{}".format, WORDS, st.just(MOVED), WORDS)
REFUSALS = {
    "status": answering.Answer(1, b'HTTP/2.0 403 Forbidden\r\n\r\n{"message":"no"}'),
    "graphql": answering.Answer(
        1, b'HTTP/2.0 200 OK\r\n\r\n{"errors":[{"type": "FORBIDDEN"}]}'
    ),
    "message": answering.Answer(
        1, HEADERS.encode() + b"Resource not accessible by integration"
    ),
}


# V: a queued pull request comes out, or the run leaves it where it is.
@given(
    st.integers(1, 999),
    WORDS,
    PLANNED | WORDS,
    st.sampled_from(["accepted", "failed", *REFUSALS]),
)
def test_a_queued_pull_request_is_taken_out(
    number: int, node: str, body: str, ending: str
) -> None:
    """Regenerated and told; refused for a permission, green; else red."""
    failed = answering.Answer(1, b"HTTP/2.0 502 Bad Gateway\r\n\r\n")
    dequeue = {"accepted": CAME, "failed": failed, **REFUSALS}[ending]
    forge = Forge(
        existing=str(number),
        queued=Pull(number, node, body).printed(),
        dequeue=dequeue,
    )
    said, calls = opened(json.dumps(PLAN).encode(), forge)
    planned = f"Planned-At: {MOVED}" in decoded.lines(body)
    assert ("compare" in forge.asked) == planned
    assert forge.asked[-1] == "clean-up"
    if ending == "failed":
        assert said.status == 1
        assert f"could not take #{number} out of the merge queue" in said.err
        return
    assert said.status == 0
    if ending != "accepted":
        assert "the next push to the default branch regenerates it" in said.out
        assert forge.asked.count("move next") == 1
        return
    assert forge.asked.count("move next") == len(["refused", "moved"])
    told = calls[-2]
    assert told.argv[:4] == ["gh", "pr", "comment", str(number)]
    landed = "2 commits landed" if planned else "commits landed"
    assert f"queue: {landed} after this release" in body_of(told)


# R: any pull request, or none that can be read, for a queued branch.
@given(
    prop_gh.answers(
        prop_gh.single(
            st.builds(Pull, st.integers() | JSON, WORDS | JSON, WORDS | JSON).map(
                Pull._asdict
            )
            | JSON
        )
    )
)
def test_any_queued_pull_request_ends_by_name(answer: prop_gh.Answer) -> None:
    """Dequeued, or the refusal that says what could not be read."""
    said, _ = opened(
        json.dumps(PLAN).encode(),
        Forge(queued=answering.Answer(answer.status, answer.out, answer.err)),
    )
    assert said.status in {0, 1}
    assert (f"{TASK}: " in said.err) == bool(said.status)
    if answer.status:
        assert "could not read the queued pull request for release/next" in said.err


BRANCH: st.SearchStrategy[object] = st.fixed_dictionaries(
    {},
    optional={
        "name": st.just("release/next") | JSON,
        "staging": st.just("release/staging") | JSON,
    },
)
COMMIT: st.SearchStrategy[object] = st.fixed_dictionaries(
    {"subject": st.just(TITLE) | JSON},
    optional={"additions": PATHS | JSON, "deletions": PATHS | JSON},
)
DOCUMENT: st.SearchStrategy[object] = st.fixed_dictionaries(
    {},
    optional={
        "version": st.just("1.0.1") | JSON,
        "branch": BRANCH | JSON,
        "commit": COMMIT | JSON,
        "bump": st.fixed_dictionaries({"unpublished_base": st.booleans() | JSON}),
        "base": st.just("1.0.0") | JSON,
        "tag": st.just("v1.0.1") | JSON,
    },
)


def startable(plan: object) -> bool:
    """Say whether a plan's branches can be named to a program.

    Returns:
        False where one holds a NUL.

    """
    branch = plan.get("branch") if decoded.is_object(plan) else None
    return "\\u0000" not in json.dumps(branch)


# R: any plan is executed, or refused before the forge is asked.
@given((DOCUMENT | JSON).filter(startable))
@example({**PLAN, "version": "1\0", "commit": {"subject": "a\0b"}})
def test_any_plan_ends_by_name(plan: object) -> None:
    """The refusal names the field that is missing or of another kind."""
    forge = Forge(knows=ANYWHERE)
    said, calls = opened(json.dumps(plan).encode(), forge)
    assert said.status in {0, 1}
    assert bool(said.err) == bool(said.status)
    if said.status == 0:
        write = next(call for call in calls if call.argv[1:3] == ["pr", "create"])
        document = decoded.as_object(plan, "the plan")
        title = release_pr.text(release_pr.part(document, "commit"), "subject", "it")
        assert write.after("--title") == title.replace("\0", "\ufffd")
        assert "\0" not in body_of(write)


def closed(
    answer: Callable[[answering.Call], answering.Answer | None], sha: str = SHA
) -> tuple[Ended, list[answering.Call]]:
    """Run the close leg.

    Returns:
        How it ended, and each call it made.

    """
    with (
        pytest.MonkeyPatch.context() as patched,
        answering.answering(answer) as tools,
    ):
        for name, value in {
            "RELEASE_BRANCH": "release/next",
            "GH_TOKEN": "x",
            "GITHUB_REPOSITORY": REPO,
            "GITHUB_SHA": sha,
        }.items():
            patched.setenv(name, value)
        return ended(TASK, lambda: release_pr.main(["close"])), tools.calls


# V: every open one is closed; a listing that cannot be read is no "none".
@given(
    st.lists(st.integers(1, 999).map(str), max_size=3, unique=True),
    st.sampled_from([0, 0, 1]),
    st.sampled_from([0, 0, 4]),
)
def test_every_open_release_pr_is_closed(
    numbers: list[str], listed: int, closes: int
) -> None:
    """Each by its number; the first refusal ends the run."""

    def answer(call: answering.Call) -> answering.Answer:
        match call.argv:
            case ["gh", "api", *_]:
                return answering.Answer(0, f"{SHA}\n".encode())
            case ["gh", "pr", "list", *_]:
                return answering.Answer(listed, "\n".join([*numbers, ""]).encode())
            case _:
                return answering.Answer(closes)

    said, calls = closed(answer)
    asked = [call.argv[3] for call in calls if call.argv[1:3] == ["pr", "close"]]
    if listed:
        assert (said.status, asked) == (1, [])
    elif numbers and closes:
        assert (said.status, asked) == (1, numbers[:1])
    else:
        assert (said.status, asked) == (0, numbers)
        assert ("nothing to close" in said.out) == (not numbers)


def numbers(listing: prop_gh.Answer) -> bool:
    """Say whether what a listing names can be handed back to `gh`.

    Returns:
        False where it holds a NUL.

    """
    return b"\0" not in listing.out


# R: a listing of any bytes.
@given(prop_gh.answers(st.binary()).filter(numbers))
@example(prop_gh.Answer(0, b"\xff", b""))
def test_any_listing_of_pulls_ends_by_name(listing: prop_gh.Answer) -> None:
    """Closed or refused; bytes that are no text among them."""

    def answer(call: answering.Call) -> answering.Answer:
        if call.argv[1] == "api":
            return answering.Answer(0, f"{SHA}\n".encode())
        if call.argv[2] == "list":
            return answering.Answer(listing.status, listing.out, listing.err)
        return answering.Answer()

    said, _ = closed(answer)
    assert said.status in {0, 1}
    if said.status:
        assert "could not list the open pull requests on release/next" in said.err
