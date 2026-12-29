"""commits.py, over commits, scope lists and answers nobody wrote (#3653).

committed is stood in for, so what is held is which commits it is handed, on
which config, and what the lint makes of its status; the commits are a real
history's, as git answers for them:

- V: in the merge queue every subject a person authored is judged, each alone
  and byte for byte, the queue entry's own and no other's; a bot's is counted
  and not judged; and the lint is red exactly when committed refuses one.
- V: anywhere else committed is handed the branch's range, up to the merge's
  second parent on a pull request's run, and its status is the lint's.
- R: a base the checkout lacks, a message file that is not named or is not
  there, and a scope that is not one are each refused; no `origin/main` skips.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
import tempfile
from pathlib import Path
from typing import NamedTuple

from hypothesis import example, given
from hypothesis import strategies as st

from belt import commit_scopes, commits, decoded
from tests.support import histories
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended

TASK = "lint:commits"
BOT = b"[bot]@users.noreply.github.com"
# A subject as a commit holds one: any bytes on one line, no blank at an end.
SUBJECT = st.binary(max_size=12).map(
    lambda raw: raw.translate(None, b"\0\n").strip(b" \t\n\v\f\r")
)
PERSON = st.sampled_from([
    b"a@example.invalid",
    b"",
    b"1+a@users.noreply.github.com",
    b"[bot]@users.noreply.github.com.example",
    b"\xff@example.invalid",
])
ROBOT = st.sampled_from([b"29+renovate" + BOT, BOT])
# What committed ends with: it holds, it refuses, or a signal ended it.
STATUS = st.sampled_from([0, 0, 1, 2, -9])
EVENT = st.sampled_from([None, "pull_request", "merge_group", "push"])


def status_read(code: int) -> int:
    """Read a status as the shell does.

    Returns:
        The code, or 128 and the signal's number.

    """
    return code if code >= 0 else 128 - code


class Judged(NamedTuple):
    """Commits, what committed says of each, and the run they are judged on."""

    commits: list[tuple[bytes, bytes, int]]
    event: str | None
    base: str
    main: str

    @property
    def answers(self) -> dict[bytes, int]:
        """What committed ends with for each subject."""
        return {subject: status for subject, _, status in self.commits}

    @property
    def ranged(self) -> int:
        """What committed ends with for a range."""
        return next(iter(self.answers.values()), 0)

    @property
    def environ(self) -> dict[str, str]:
        """The event's name, where there is one."""
        return {} if self.event is None else {"GITHUB_EVENT_NAME": self.event}


JUDGED = st.builds(
    Judged,
    st.lists(st.tuples(SUBJECT, st.one_of(PERSON, ROBOT), STATUS), max_size=4),
    EVENT,
    st.sampled_from(["held", "held", "held", "absent"]),
    st.sampled_from(["held", "held", "held", "absent"]),
)


def planted(history: histories.History, drawn: Judged) -> str:
    """Make the queue entry's commits, on one queued ahead of it, and its event.

    Returns:
        The base the event names.

    """
    ahead = histories.Commit(b"queued ahead", parents=(0,))
    made = [
        # With no subject git takes the body's first line for one.
        histories.Commit(
            subject + b"\n\nA body.\n" if subject else b"", parents=(at,), email=email
        )
        for at, (subject, email, _) in enumerate(drawn.commits, start=1)
    ]
    root, *ids = history.commit(histories.Commit(), ahead, *made)
    history.refs({"HEAD": ids[-1]})
    if drawn.main == "held":
        history.refs({"refs/remotes/origin/main": root})
    named = ids[0] if drawn.base == "held" else "0" * 40
    group: dict[str, dict[str, str]] = {
        "merge_group": {"base_sha": named, "head_sha": "", "head_ref": ""}
    }
    (history.root / "event.json").write_text(json.dumps(group))
    return named


@given(JUDGED)
@example(Judged([(b"fix: x", b"a@example.invalid", 1)], "merge_group", "held", "held"))
@example(Judged([], "merge_group", "absent", "held"))
@example(Judged([(b"", b"a@example.invalid", 0)], "merge_group", "held", "held"))
@example(Judged([(b"x", b"29+renovate" + BOT, 1)], "merge_group", "held", "held"))
def test_committed_is_handed_what_the_lint_judges(drawn: Judged) -> None:
    """The queue's own subjects, or the branch's range; and their verdict."""

    def answer(call: Call) -> Answer:
        if isinstance(call.stdin, bytes):
            return Answer(drawn.answers[call.stdin])
        return Answer(drawn.ranged)

    with tempfile.TemporaryDirectory() as scratch:
        history = histories.History(Path(scratch))
        named = planted(history, drawn)
        event = {"GITHUB_EVENT_PATH": str(history.root / "event.json")}
        with (
            histories.standing(history.root, event | drawn.environ),
            answering(answer, real=["git"]) as tools,
        ):
            got = ended(TASK, lambda: commits.main([]))
    started = [call for call in tools.calls if call.program == "committed"]
    handed = [call.stdin for call in started]
    people = [subject for subject, by, _ in drawn.commits if not by.endswith(BOT)]
    if drawn.main == "absent":
        assert (got, handed) == ((0, f"{TASK}: no origin/main, skipped\n", ""), [])
    elif drawn.event != "merge_group":
        head = "HEAD^2" if drawn.event == "pull_request" else "HEAD"
        [call] = started
        assert call.argv[3:] == [f"origin/main..{head}"]
        assert got == (status_read(drawn.ranged), "", "")
    elif drawn.base == "absent":
        said = f"the merge group's base commit {named!r} is not in the checkout,"
        assert (got.status, got.out, handed) == (1, "", [])
        assert got.err == f"{TASK}: {said} so the group is unverified\n"
    elif any(drawn.answers[subject] for subject in people):
        assert (got, handed) == ((1, "", ""), people[::-1])
    else:
        said = f"{len(people)} queued squash subject(s) hold the canon,"
        bots = f"{len(drawn.commits) - len(people)} bot-authored not judged"
        assert (got, handed) == ((0, f"{TASK}: {said} {bots}\n", ""), people[::-1])


# A list as a repository writes one, right or wrong.
TOKEN = st.one_of(
    st.from_regex(r"[a-z0-9][a-z0-9-]{0,5}", fullmatch=True),
    st.sampled_from(["deps", "canon", "", " "]),
    st.text(st.characters(blacklist_characters="\0,", codec="utf-8"), max_size=4),
)


@given(
    st.lists(TOKEN, max_size=4),
    STATUS,
    st.sampled_from(["file", "folder", "absent", "empty", "unset"]),
)
@example(["core", "deps"], 0, "file")
@example(['a"]'], 0, "file")
def test_a_message_is_judged_on_its_repository_s_scopes(
    tokens: list[str], status: int, named: str
) -> None:
    """The file named, on a config allowing the canon's scopes and its own."""
    allowed: list[object] = []

    def answer(call: Call) -> Answer:
        config = decoded.toml_file(Path(call.after("--config")))
        allowed.append(config.get("allowed_scopes"))
        return Answer(status)

    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        (root / "file").write_text("fix: x\n")
        (root / "folder").mkdir()
        path = "" if named == "empty" else str(root / named)
        environ = {commit_scopes.NAME: ",".join(tokens)}
        if named != "unset":
            environ["ORG_COMMIT_MSG_FILE"] = path
        with histories.standing(root, environ), answering(answer) as tools:
            got = ended(TASK, lambda: commits.main(["message"]))
    if named != "file":
        said = "set ORG_COMMIT_MSG_FILE to a commit-message file"
        assert (got, allowed) == ((1, "", f"{TASK}: {said}\n"), [])
        return
    scopes = [token.strip() for token in tokens if token.strip()]
    if not all(commit_scopes.SCOPE.fullmatch(scope) for scope in scopes):
        assert (got.status, got.out, allowed) == (1, "", [])
        assert "which is not a scope" in got.err
        return
    own = [scope for scope in scopes if scope not in {"deps", "canon"}]
    assert allowed == [["deps", "canon", *own] if scopes else None]
    assert tools.calls[0].argv[3:] == ["--commit-file", path]
    assert got == (status_read(status), "", "")
