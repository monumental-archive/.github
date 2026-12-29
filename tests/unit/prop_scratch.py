"""scratch.py, on any exclude file a clone has (#3681).

- Kept (K): every byte the clone's own file holds stays, before the belt's
  line, and the line is in the file once, a line of its own.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import tempfile
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import scratch
from tests.support.answering import Answer, answering

# A line of a person's: any bytes, the belt's rule and what is near it. A
# carriage return alone is left out until the belt has one rule for the end
# of a line (.github#3566).
OWN = st.binary(max_size=8).map(
    lambda line: line.replace(b"\r", b"").replace(b"\n", b"")
)
LINE = OWN | st.sampled_from([
    scratch.RULE,
    b"!" + scratch.RULE,
    b"# " + scratch.RULE,
    scratch.RULE + b" ",
])
RULES = st.builds(
    lambda lines, end, last: b"".join(line + end for line in lines) + last,
    st.lists(LINE, max_size=4),
    st.sampled_from([b"\n", b"\r\n"]),
    LINE,
)


@given(st.none() | RULES)
@example(b"*.log")
@example(b"\xff\n")
def test_the_clones_rules_are_kept_and_the_line_is_there_once(
    held: bytes | None,
) -> None:
    """K, where there is no file too, and however often a task runs."""
    exclude = Path("info", "exclude")
    with (
        tempfile.TemporaryDirectory() as made,
        contextlib.chdir(made),
        answering(lambda _: Answer(out=f"{exclude}\n".encode())),
    ):
        if held is not None:
            exclude.parent.mkdir()
            exclude.write_bytes(held)
        scratch.ignore()
        after = exclude.read_bytes()
        scratch.ignore()
        assert exclude.read_bytes() == after
    own = held or b""
    lines = [line.removesuffix(b"\r") for line in own.split(b"\n")]
    if scratch.RULE in lines:
        assert after == own
    else:
        ended = not own or own.endswith(b"\n")
        assert after == own + (b"" if ended else b"\n") + scratch.RULE + b"\n"
