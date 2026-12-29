"""squash_message.py's composition, on titles and bodies nobody wrote down.

The properties of `test_squash_message.py`'s fixed rows (#1548), over
generated pull request titles, bodies and numbers:

- Round trip (T): the composed message reads back as its parts: the
  subject is the title plus ` (#N)`, and the body, CRs removed, is
  everything after the one blank line; a body of whitespace composes
  to the subject alone. A body with a line that begins `committer` is
  refused instead (#1529's guard), and only such a body (#1727: both
  properties were written before the guard, and a random seed drew
  `committer`).
- Invariance (V): CRLF and LF bodies compose to one message, or are
  refused alike; a title
  is refused exactly when it already ends in this pull request's own
  reference, and any other reference (the issue's) is accepted.
- V (#3653): the command hands the commit canon, and then stele, the message
  byte for byte, whatever bytes the title and body are; it is green exactly
  when the canon holds and stele names no cut, and each cut is refused once,
  in stele's order. A number or a title the step does not state is refused.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import string
import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings
from belt import squash_message as sm
from tests.support import histories
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended

TITLE = st.text(st.characters(blacklist_categories=("Cc", "Cs")), max_size=60)
BODY = st.text(max_size=200)
NUMBER = st.integers(1, 99999).map(str)


def guarded(body: str) -> bool:
    """Say whether #1529's guard refuses a body, CRs already removed.

    Returns:
        True when a line of the body begins `committer`.

    """
    return any(line.startswith("committer") for line in body.split("\n"))


# The message is its parts.
@given(TITLE, BODY, NUMBER)
@example("fix: x", " \r\n\t", "12")
@example("fix: x (#12)", "", "123")
@example("", "committer", "1")
@example("feat: x", "BREAKING CHANGE: y\n\nA paragraph.", "1")
def test_reads_back_as_its_parts(title: str, body: str, number: str) -> None:
    """Subject, blank line, body; the subject alone; or the guard's refusal."""
    if title.endswith(f"(#{number})"):
        return
    clean = body.replace("\r", "")
    if guarded(clean):
        with pytest.raises(findings.RefusedError):
            sm.compose(title, body, number)
        return
    message = sm.compose(title, body, number)
    subject = f"{title} (#{number})"
    if not clean.strip(string.whitespace):
        assert message == subject + "\n"
    else:
        assert message == f"{subject}\n\n{clean}\n"


@given(TITLE, BODY, NUMBER)
@example("", "committer", "1")
def test_crlf_is_lf(title: str, body: str, number: str) -> None:
    """The API's CRLF body composes, or is refused, as the LF one."""
    if title.endswith(f"(#{number})"):
        return
    lf = body.replace("\r", "")
    if guarded(lf):
        for spelt in (lf, lf.replace("\n", "\r\n")):
            with pytest.raises(findings.RefusedError):
                sm.compose(title, spelt, number)
        return
    assert sm.compose(title, lf.replace("\n", "\r\n"), number) == sm.compose(
        title, lf, number
    )


@given(TITLE, NUMBER, NUMBER)
@example("fix: x", "12", "123")
def test_refuses_only_its_own_reference(title: str, own: str, other: str) -> None:
    """Ending in its own ref is refused; ending in another is not."""
    with pytest.raises(findings.RefusedError):
        sm.compose(f"{title} (#{own})", "", own)
    if other != own:
        sm.compose(f"{title} (#{other})", "", own)


TASK = "squash-message"
# A value as the environment holds one: any bytes but a NUL.
BYTES = st.text(st.characters(codec="utf-8", exclude_characters="\0"), max_size=20)
STATED = st.one_of(BYTES, st.just("\udce9t\udce9"), st.just("a\r\nb: c"))
# What stele prints of a message, one `key=value` a line.
SAID = st.sampled_from(["breaking=true", "type=fix", "cut=note: ", "cut=see #", "cut="])


@given(
    st.one_of(st.none(), STATED),
    st.one_of(st.none(), STATED),
    st.one_of(st.none(), st.just(""), NUMBER),
    st.sampled_from([0, 0, 0, 1, -9]),
    st.tuples(st.sampled_from([0, 0, 0, 2]), st.lists(SAID, max_size=4)),
)
@example("fix: x", "\udce9t\udce9", "12", 0, (0, []))
@example("fix: x", "a", "12", 0, (0, ["cut=note: ", "type=fix", "cut=see #"]))
def test_the_canon_and_stele_judge_the_message(
    title: str | None,
    body: str | None,
    number: str | None,
    canon: int,
    stele: tuple[int, list[str]],
) -> None:
    """Both are handed its bytes, and their answers are the verdict."""
    status, said = stele
    handed: list[bytes] = []

    def answer(call: Call) -> Answer:
        if call.program == "mise":
            handed.append(Path(call.env["ORG_COMMIT_MSG_FILE"]).read_bytes())
            return Answer(canon)
        handed.append(Path(call.after("--message-file")).read_bytes())
        return Answer(status, "".join(f"{line}\n" for line in said).encode())

    stated = {"PR_TITLE": title, "PR_BODY": body, "PR_NUMBER": number}
    environ = {name: value for name, value in stated.items() if value is not None}
    with (
        tempfile.TemporaryDirectory() as scratch,
        histories.standing(Path(scratch), environ),
        answering(answer),
    ):
        got = ended(TASK, lambda: sm.main([]))
    red = f"::error::{TASK}: "
    if not number or title is None:
        name = "PR_TITLE" if number else "PR_NUMBER"
        assert (got, handed) == ((1, "", f"{TASK}: {name} must be set\n"), [])
        return
    if title.endswith(f"(#{number})") or guarded((body or "").replace("\r", "")):
        assert (got.status, got.out, handed) == (1, "", [])
        assert got.err.startswith(red)
        return
    message = sm.compose(title, body or "", number).encode(errors="surrogateescape")
    assert handed == [message] * (1 if canon else 2)
    if canon:
        assert (got.status, got.out) == (1, "")
        assert got.err.startswith(f"{red}the PR title and body become")
    elif status:
        said_so = f"{TASK}: stele derive commit exited {status}\n"
        assert got == (status, "", said_so)
    elif cuts := [line.removeprefix("cut=") for line in said if line[:4] == "cut="]:
        lines = got.err.splitlines()
        assert (got.status, got.out, len(lines)) == (1, "", len(cuts))
        for cut, line in zip(cuts, lines, strict=True):
            assert line.startswith(f"{red}a body line that starts with '{cut}' is")
    else:
        done = f"{TASK}: title and body mint a conforming commit\n"
        assert got == (0, done, "")
