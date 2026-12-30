"""queue_head.py's checks, on events and histories nobody wrote (#3653).

Each example is a real repository that is its own `origin`, so every answer is
git's own:

- V: a merge group passes exactly when its tree is the pull request's current
  head landed on the group's base, however many layers of its stack the base
  has landed and whatever else landed between them; a group built from another
  head, one that lost a file and one whose merge conflicts are each refused.
- V: the base of a change is the commit the event names, or where HEAD left the
  branch it names; the head is the merge's second parent on a pull request.
- V: the pull request's number is read from a queue's ref and from no other.
- V: the heads read are those of the pull requests asked for that origin has,
  and of no other ref, one that ends as theirs do among them.
- R: an event file that is not named or cannot be read, is not JSON or spells
  a field as anything but a name git can be handed, a base the checkout lacks,
  a head that is no commit or of another history, an `origin` that cannot
  answer, in any encoding, and a git that will not run are refusals.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, queue_head
from tests.support import histories
from tests.support import shared as support
from tests.support.ended import ended
from tests.support.prop_json import JSON

TASK = "queue-head"
NUMBER = "7"
ABSENT = "0" * 40


# How the squash of a pull request that is no layer below is titled.
OTHER = st.sampled_from([
    "fix: other (#{})",
    "fix: names (#10) and lands (#{})",
    "fix: names (#10) alone",
    "fix: not a number (#0{})",
])


class Queued(NamedTuple):
    """A stack, how much of it landed, what else did, and the group built.

    `others` are pull requests that landed too, each by the number of layers
    that landed before it. `line` is who wrote the stack's one line on the base
    last, and `branches` says whether a branch has the name of a pull request's
    head ref.
    """

    layers: int
    landed: int
    others: list[tuple[int, str]]
    group: str = "current"
    line: str = "stack"
    branches: str = "plain"


QUEUED = st.integers(0, 2).flatmap(
    lambda layers: st.builds(
        Queued,
        st.just(layers),
        st.integers(0, layers),
        st.lists(st.tuples(st.integers(0, 2), OTHER), max_size=2),
        st.sampled_from(["current", "current", "older", "dropped"]),
        st.sampled_from(["stack", "stack", "theirs"]),
        st.sampled_from(["plain", "decoy"]),
    )
)
STACK = Queued(1, 1, [(0, "fix: other (#{})")])


class Step(NamedTuple):
    """What the step is given beside the event."""

    token: str | None = None
    settings: str | None = None
    origin: str = "."
    branch: str = "main"
    head: str = "own"


STEP = st.builds(
    Step,
    st.sampled_from([None, "", support.FAKE_CREDENTIAL]),
    # git's count of the settings an environment holds, as git reads one.
    st.sampled_from([None, "", "0", " 0", "1", "x", "1_0"]),
    st.sampled_from([".", ".", ".", "\udce9t\udce9"]),
    st.sampled_from(["main", "release/1.x"]),
    # What the pull request's ref names: its head, a commit of another
    # history, or a file's content, which is no commit.
    st.sampled_from(["own", "own", "own", "unrelated", "blob"]),
)


def stacked(history: histories.History, layers: int) -> list[str]:
    """Publish a stack: each layer rewrites the one line, and the head does last.

    Returns:
        The root, each layer's head, and the pull request's own.

    """
    below = [
        histories.Commit(files={"line": f"layer {at}"}, parents=(at,))
        for at in range(layers)
    ]
    own = histories.Commit(files={"line": "own", "own": "x"}, parents=(layers,))
    root = histories.Commit(files={"line": "root"})
    stack = history.commit(root, *below, own)
    history.refs({
        f"refs/pull/{10 + at}/head": layer for at, layer in enumerate(stack[1:-1])
    })
    history.refs({f"refs/pull/{NUMBER}/head": stack[-1]})
    return stack


def based(drawn: Queued) -> list[tuple[bytes, dict[str, str]]]:
    """List what landed on the base, in order: each squash's title and files.

    Returns:
        The squashes; the last holds the base's tree.

    """
    landed: list[tuple[bytes, dict[str, str]]] = []
    for place in range(drawn.landed + 1):
        landed += [
            (title.format(20 + at).encode(), {f"other {at}": "x"})
            for at, (before, title) in enumerate(drawn.others)
            if min(before, drawn.landed) == place
        ]
        if place < drawn.landed:
            title = b"feat: a layer (#%d)" % (10 + place)
            landed.append((title, {"line": f"layer {place}"}))
    if drawn.line == "theirs":
        landed.append((b"fix: theirs", {"line": "theirs"}))
    return landed


class Made(NamedTuple):
    """The repository's commits the check names."""

    head: str
    base: str
    group: str
    tree: str


def planted(history: histories.History, drawn: Queued) -> Made:
    """Make the stack, the base it landed on and the group the queue built.

    Returns:
        The commits.

    """
    root, *_, head = stacked(history, drawn.layers)
    files, base = {"line": "root"}, root
    for title, changed in based(drawn):
        files |= changed
        [base] = history.commit(histories.Commit(title, files, (base,)))
    if drawn.branches == "decoy":
        # git lists this branch for what lands as pull request 20.
        history.refs({"refs/heads/refs/pull/20/head": head})
    built = (
        files
        | {
            "current": {"line": "own", "own": "x"},
            "older": {"line": "older", "own": "x"},
            "dropped": {"line": "own"},
        }[drawn.group]
    )
    [group] = history.commit(histories.Commit(b"group", built, (base,)))
    tree = history.git("rev-parse", f"{group}^{{tree}}").decode().strip()
    return Made(head, base, group, tree)


def moved(history: histories.History, made: Made, head: str) -> Made:
    """Point the pull request's ref at what its step draws.

    Returns:
        The commits, the head the one the ref names now.

    """
    if head == "own":
        return made
    if head == "blob":
        named = history.git("rev-parse", f"{made.head}:line").decode().strip()
    else:
        [named] = history.commit(histories.Commit(b"unrelated", {"line": "own"}))
    history.refs({f"refs/pull/{NUMBER}/head": named})
    return made._replace(head=named)


def stated(history: histories.History, made: Made, step: Step) -> dict[str, str]:
    """Write the event's file, and state what the step does.

    Returns:
        The environment's names.

    """
    ref = f"refs/heads/gh-readonly-queue/{step.branch}/pr-{NUMBER}-{made.base}"
    fields: dict[str, dict[str, str]] = {
        "merge_group": {
            "base_sha": made.base,
            "head_sha": made.group,
            "head_ref": ref,
        }
    }
    event = history.root / "event.json"
    event.write_text(json.dumps(fields))
    environ = {
        "GITHUB_EVENT_PATH": str(event),
        "GIT_CONFIG_KEY_0": "x.y",
        "GIT_CONFIG_VALUE_0": "z",
    }
    optional = {"ORG_QUEUE_TOKEN": step.token, "GIT_CONFIG_COUNT": step.settings}
    return environ | {k: v for k, v in optional.items() if v is not None}


def refusal(drawn: Queued, step: Step, made: Made) -> str | None:
    """Say why the check refuses, by the definition.

    Returns:
        Words of its refusal; None where the group is the head on its base.

    """
    reasons = [
        (step.settings in {"x", "1_0"}, "bogus count in GIT_CONFIG_COUNT"),
        (step.origin != ".", "from origin failed, so the group is unverified:"),
        (step.head == "blob", "from origin left no commit, so the group is"),
        (step.head == "unrelated", "fatal: refusing to merge unrelated histories"),
        (drawn.line == "theirs", f"current head {made.head} conflicts with the"),
        (drawn.group != "current", f"the group's tree is {made.tree},"),
    ]
    return next((words for holds, words in reasons if holds), None)


@given(QUEUED, STEP)
@example(STACK, Step())
@example(STACK._replace(branches="decoy"), Step())
@example(STACK, Step(support.FAKE_CREDENTIAL, ""))
@example(STACK, Step(origin="\udce9t\udce9"))
@example(STACK._replace(line="theirs"), Step())
@example(STACK._replace(group="older"), Step())
@example(Queued(0, 0, []), Step())
@example(Queued(0, 0, [(0, "fix: other (#{})")]), Step())
@example(STACK, Step(head="blob"))
@example(STACK, Step(head="unrelated"))
def test_a_group_is_its_pull_requests_head_on_its_base(
    drawn: Queued, step: Step
) -> None:
    """Green for the current head's tree on the base, and for no other."""
    with tempfile.TemporaryDirectory() as scratch:
        history = histories.History(Path(scratch))
        made = moved(history, planted(history, drawn), step.head)
        history.origin(step.origin)
        environ = stated(history, made, step)
        with histories.standing(history.root, environ):
            got = ended(TASK, lambda: queue_head.main([]))
    why = refusal(drawn, step, made)
    if why is None:
        said = f"merge group {made.group} is pull request #{NUMBER}'s current"
        landed = f"head {made.head} merged onto {made.base} (tree {made.tree})"
        assert got == (0, f"{TASK}: {said} {landed}\n", "")
    else:
        assert (got.status, got.out) == (1, "")
        assert why in got.err


# Branches git lists for `refs/pull/<n>/head`, since it matches a ref by its end.
ENDING = st.sampled_from(["refs/heads/", "refs/heads/a\u00a0b/", "refs/x/"])


@given(
    st.sets(st.integers(1, 6)),
    st.lists(st.integers(1, 6), min_size=1, max_size=4),
    st.lists(st.tuples(ENDING, st.integers(1, 6)), max_size=2),
    st.sampled_from([".", ".", ".", "\udce9t\udce9"]),
)
@example({1, 2}, [1], [("refs/heads/a\u00a0b/", 1)], ".")
@example({1}, [1], [], "\udce9t\udce9")
def test_the_heads_are_of_the_pull_requests_asked_for(
    held: set[int], numbers: list[int], branches: list[tuple[str, int]], origin: str
) -> None:
    """The head of each one origin has, of no other ref; or origin's words."""
    heads: list[str] = []

    def read() -> None:
        heads.extend(queue_head.current_heads([str(n) for n in numbers], None))

    with tempfile.TemporaryDirectory() as scratch:
        history = histories.History(Path(scratch))
        other, *made = history.commit(
            histories.Commit(b"a branch"),
            *(histories.Commit(b"%d" % number) for number in range(1, 7)),
        )
        history.refs({f"{at}refs/pull/{number}/head": other for at, number in branches})
        history.refs({f"refs/pull/{number}/head": made[number - 1] for number in held})
        history.origin(origin)
        with histories.standing(history.root, {}):
            got = ended(TASK, read)
    if origin == ".":
        wanted = [made[number - 1] for number in held & set(numbers)]
        assert (got, sorted(heads)) == ((0, "", ""), sorted(wanted))
    else:
        assert (got.status, got.out, heads) == (1, "", [])
        assert "the base landed failed, so the group is unverified:" in got.err


# What an event's field holds: a commit or a branch of the history, or what a
# writer of JSON can put there, a NUL and half a surrogate pair included.
FIELD: st.SearchStrategy[object] = st.one_of(
    st.sampled_from(["left", "left", "side", "apart", "absent", "a\0b", "\ud800"]),
    JSON,
)
PLACES = {
    "pull_request": ("pull_request", "base", "ref"),
    "merge_group": ("merge_group", "base_sha"),
    "push": ("before",),
}
WHERE = st.sampled_from([
    *("file", "file", "file"),
    *("folder", "missing", "empty", "unset"),
])


def nested(path: tuple[str, ...], value: object, depth: int) -> object:
    """Write a document that holds a value at a path, or stops short of it.

    Returns:
        The document, `depth` keys of the path deep before the value.

    """
    document = value
    for key in reversed(path[:depth]):
        document = {key: document}
    return document


@given(
    st.sampled_from([*PLACES, "schedule", None]),
    FIELD,
    st.integers(0, 3),
    st.one_of(st.none(), st.binary(max_size=8)),
    WHERE,
)
@example("push", "a\0b", 3, None, "file")
@example("merge_group", "\ud800", 3, None, "file")
@example("pull_request", "a\0b", 3, None, "file")
@example("pull_request", "side", 3, None, "file")
@example("pull_request", "apart", 3, None, "file")
@example("push", "absent", 3, None, "file")
@example("merge_group", "left", 3, None, "file")
@example("merge_group", "left", 1, None, "file")
@example("merge_group", 7, 3, None, "file")
@example("schedule", "left", 3, None, "file")
@example("push", "left", 3, None, "folder")
def test_the_base_is_the_events(
    name: str | None, field: object, depth: int, raw: bytes | None, where: str
) -> None:
    """A commit the checkout holds, or a refusal; never a traceback."""
    bases: list[str] = []

    def read() -> None:
        bases.append(queue_head.base())

    with tempfile.TemporaryDirectory() as scratch:
        history = histories.History(Path(scratch))
        root, left, moved_on, head, apart = history.commit(
            histories.Commit(),
            histories.Commit(b"left", parents=(0,)),
            histories.Commit(b"moved", parents=(1,)),
            histories.Commit(b"head", parents=(1,)),
            histories.Commit(b"apart"),
        )
        history.refs({
            "HEAD": head,
            "refs/remotes/origin/main": moved_on,
            "refs/remotes/origin/left": moved_on,
            "refs/remotes/origin/side": root,
            "refs/remotes/origin/apart": apart,
        })
        (Path(scratch) / "folder").mkdir()
        path = PLACES.get(name or "", ())
        value = field
        if name in {"merge_group", "push"}:
            held: dict[object, str] = {"left": left, "side": root, "absent": ABSENT}
            value = held.get(field, field) if isinstance(field, str) else field
        document = nested(path, value, depth)
        if name == "merge_group" and depth > 1:
            document = {
                "merge_group": {"base_sha": value, "head_sha": "", "head_ref": ""}
            }
        event = Path(scratch) / "file"
        event.write_bytes(json.dumps(document).encode() if raw is None else raw)
        environ = {} if name is None else {"GITHUB_EVENT_NAME": name}
        if where != "unset":
            environ["GITHUB_EVENT_PATH"] = (
                "" if where == "empty" else str(Path(scratch) / where)
            )
        with histories.standing(history.root, environ):
            got = ended(TASK, read)
            assert queue_head.head() == ("HEAD^2" if name == "pull_request" else "HEAD")
    unheld = NO_BASE.get((name, field)) if isinstance(field, str) else None
    if not path:
        assert (got, bases) == ((0, "", ""), [left])
    elif where == "file" and raw is None and depth >= len(path) and field in PLACED:
        assert (got, bases) == ((0, "", ""), [{"left": left, "side": root}[str(field)]])
    elif where != "file" or raw is not None or not isinstance(field, str):
        assert (got.status, got.out, bases) == (1, "", [])
    elif unheld is not None and depth >= len(path):
        assert (got.status, bases) == (1, [])
        assert unheld in got.err
    else:
        # Any other text: a revision git knows by chance, or a refusal.
        assert (got.status, len(bases)) in {(0, 1), (1, 0)}


PLACED = ("left", "side")
# A name git holds nothing to measure from for, and what is said of it.
NO_BASE: dict[tuple[str | None, str], str] = {
    ("pull_request", "apart"): "HEAD has no merge base with origin/apart",
    ("push", "absent"): f"base {ABSENT} is not in the checkout",
    ("merge_group", "absent"): f"base {ABSENT} is not in the checkout",
}


@given(
    st.sampled_from(["refs/heads/gh-readonly-queue/", "refs/heads/", "x"]),
    st.sampled_from(["main", "a/b", "a/pr-3-b", ""]),
    st.one_of(st.integers(0, 10**12).map(str), st.sampled_from(["", "07", "٣"])),
    st.sampled_from([ABSENT, "a" * 64, "a" * 39, "A" * 40, ""]),
    st.sampled_from(["", "", "\n", "/x"]),
)
@example("refs/heads/gh-readonly-queue/", "main", "7", ABSENT, "\n")
def test_the_number_is_a_queue_refs(
    prefix: str, branch: str, number: str, sha: str, end: str
) -> None:
    """The number as written, from a ref of the queue's form and no other."""
    ref = f"{prefix}{branch}/pr-{number}-{sha}{end}"
    formed = (
        prefix == "refs/heads/gh-readonly-queue/"
        and branch
        and number not in {"", "0", "07", "٣"}
        and sha in {ABSENT, "a" * 64}
        and not end
    )
    if formed:
        assert queue_head.number_of(ref) == number
    else:
        with pytest.raises(findings.RefusedError):
            queue_head.number_of(ref)
