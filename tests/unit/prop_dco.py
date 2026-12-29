"""dco.py's sign-off, on commits nobody wrote down (#3653).

Each example is a real history, so what is judged is what git answers for it:

- V: a commit is signed off exactly when a line of its message that begins
  `Signed-off-by:`, in any case, holds its author's address between angle
  brackets, whatever bytes the address and the other lines are made of. A
  line indented, one of another key and one naming someone else are none.
- V: the command names every commit ahead of its base that is not, newest
  first, and no other: ahead of `--base` where one is given, `origin/main`
  otherwise; and on a pull request's run the merge GitHub made is not judged.
- R: a `--base` that names no commit is refused, and no `origin/main` is the
  skip only where no `--base` is given.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path
from typing import NamedTuple

from hypothesis import example, given
from hypothesis import strategies as st

from belt import dco
from tests.support import histories
from tests.support.ended import ended

TASK = "lint:dco"
# Any byte an address holds as git stores one: `<`, `>`, a line's end and NUL
# are what a commit cannot say it with.
ADDRESS = st.binary(max_size=12).map(lambda raw: raw.translate(None, b"\0\n<>"))
WORDS = st.binary(max_size=12).map(lambda raw: raw.translate(None, b"\0\n"))
KEY = st.sampled_from([b"Signed-off-by:", b"signed-off-by:", b"SIGNED-OFF-BY:"])
# What may stand between the key and the address, and after it.
ASIDE = st.sampled_from([b" ", b"", b" A Name ", b" <", b"\t[x] "])
DECOY = st.sampled_from([
    b"  Signed-off-by: x <%s>",
    b"Co-authored-by: x <%s>",
    b"Signed-off-by: x %s",
    b"Signed-off-by: x < %s>",
    b"Signed-off-by: x <%s.other>",
    b"> Signed-off-by: x <%s>",
])


# A commit, and whether its author signed it off.
type Signed = tuple[histories.Commit, bool]


def draw_commit(draw: st.DrawFn) -> Signed:
    """Write a message of sign-offs, lines that only look like one, and others.

    Returns:
        The commit, with no parent yet, and whether a line signs it off.

    """
    address = draw(ADDRESS)
    lines: list[bytes] = []
    signed = False
    for kind in draw(st.lists(st.sampled_from(["other", "decoy", "own"]), max_size=4)):
        if kind == "own":
            lines.append(draw(KEY) + draw(ASIDE) + b"<" + address + b">" + draw(WORDS))
            signed = True
        elif kind == "decoy":
            lines.append(draw(DECOY) % address)
        else:
            lines.append(draw(WORDS))
    return histories.Commit(b"\n".join(lines), email=address), signed


signed_commit = st.composite(draw_commit)


class Change(NamedTuple):
    """A change's commits, the run they are judged on, and what from."""

    commits: list[Signed]
    event: str | None
    base: str
    main: str


CHANGE = st.builds(
    Change,
    st.lists(signed_commit(), max_size=4),
    st.sampled_from([None, "pull_request", "push"]),
    st.sampled_from(["none", "held", "absent", "text"]),
    st.sampled_from(["held", "absent"]),
)
# A base as an argument spells one that is no revision: never an option of
# the command's own, and no letters a ref of the history has.
NO_REVISION = st.text("~^:.{}/ 0123456789", max_size=8).map("zz{}".format)


def planted(history: histories.History, drawn: Change) -> list[str]:
    """Make the change's history: a root, its commits, and GitHub's merge.

    Returns:
        The root's id, then each commit's.

    """
    made = [
        commit._replace(parents=(place,))
        for place, (commit, _) in enumerate(drawn.commits)
    ]
    # The merge is GitHub's, and nobody signs it off.
    merge = histories.Commit(b"Merge", parents=(0, len(made)))
    *ids, merged = history.commit(histories.Commit(), *made, merge)
    history.refs({"HEAD": merged if drawn.event == "pull_request" else ids[-1]})
    if drawn.main == "held":
        history.refs({"refs/remotes/origin/main": ids[0]})
    return ids


@given(CHANGE, NO_REVISION)
@example(Change([], None, "none", "absent"), "zz")
@example(Change([], None, "absent", "absent"), "zz")
def test_every_unsigned_commit_ahead_is_named(drawn: Change, text: str) -> None:
    """Each commit without its author's sign-off, newest first, and no other."""
    with tempfile.TemporaryDirectory() as scratch:
        history = histories.History(Path(scratch))
        root, *ids = planted(history, drawn)
        named = {"held": root, "absent": "0" * 40, "text": text}.get(drawn.base)
        argv = [] if named is None else [f"--base={named}"]
        environ = {} if drawn.event is None else {"GITHUB_EVENT_NAME": drawn.event}
        with histories.standing(history.root, environ):
            got = ended(TASK, lambda: dco.main(argv))
    unsigned = [
        sha[:8] for sha, (_, held) in zip(ids, drawn.commits, strict=True) if not held
    ]
    if drawn.base in {"absent", "text"}:
        said = f"the base {named!r} is not in the checkout, so no commit was judged"
        assert got == (1, "", f"{TASK}: {said}\n")
    elif drawn.base == "none" and drawn.main == "absent":
        assert got == (0, f"{TASK}: no origin/main, skipped\n", "")
    elif unsigned:
        missing = " ".join(reversed(unsigned))
        said = f"commits missing a sign-off matching their author: {missing}"
        first, *_ = got.err.splitlines()
        assert (got.status, got.out, first) == (1, "", f"{TASK}: {said}")
    else:
        assert got == (0, f"{TASK}: {len(ids)} commits signed off\n", "")
