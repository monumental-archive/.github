"""vex_decisions.py's list for stele, over pushes nobody wrote (#3653).

Each example is a real history the command stands in as the plan step does:

- V: after a push the one argument is the one decision it changed, spelled as
  the file is, whatever its name holds; a dispatch, or a before-sha that names
  no commit here, lists every tracked decision, for the store named.
- R: a push of more than one is refused in the lint's own sentence. That, and
  nothing to sign, leave the file empty, whatever it held.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import os
import tempfile
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import vex_decisions, vex_one_per_merge
from tests.support import histories
from tests.support.ended import ended
from tests.support.prop_decisions import FOLDER, SUFFIX, Change, change

TASK = "vex-decisions"
ONE = Change({}, {f"{FOLDER}a b{SUFFIX}": "one\n"})
# What the event names before a push: a commit, a branch just made, nothing on
# a dispatch, or a commit a force-push left behind.
BEFORE = st.one_of(
    st.just("held"),
    st.sampled_from(["", "0" * 40]),
    st.from_regex(r"[0-9a-f]{40}", fullmatch=True),
)
STORE = st.from_regex(r"[a-z][a-z0-9.-]{0,5}/[a-z.][a-z0-9.-]{0,5}", fullmatch=True)


@given(change(), BEFORE, STORE)
@example(ONE, "held", "o/r")
@example(ONE, "", "o/r")
def test_what_is_signed_is_what_the_push_changed(
    drawn: Change, before: str, store: str
) -> None:
    """One decision of a range, or every one of a state."""
    with tempfile.TemporaryDirectory() as scratch:
        history = histories.History(Path(scratch))
        base, head = history.commit(
            histories.Commit(files=drawn.base),
            histories.Commit(files=drawn.head, parents=(0,)),
        )
        history.refs({"HEAD": head})
        history.track(head)
        out = Path(scratch) / "arguments"
        out.write_text("stale\0")
        pushed = before == "held"
        argv = ["--before", base if pushed else before, "--store", store, str(out)]
        with histories.standing(history.root, {}):
            got = ended(TASK, lambda: vex_decisions.main(argv))
        written = out.read_bytes()
    names = drawn.changed if pushed else drawn.decisions
    if not names:
        none = vex_decisions.NO_RANGE if pushed else vex_decisions.NO_STATE
        assert (got, written) == ((0, f"::notice::{none}\n", ""), b"")
    elif pushed and len(names) > 1:
        said = f"::error::{TASK}: {vex_one_per_merge.SENTENCE}\n"
        assert (got, written) == ((1, "", said), b"")
    else:
        mode = [] if pushed else ["--unsigned-only", "--store", store]
        words = [*mode, *(f"--decision={name}" for name in names)]
        assert got == (0, "", "")
        assert written == b"".join(os.fsencode(word) + b"\0" for word in words)
