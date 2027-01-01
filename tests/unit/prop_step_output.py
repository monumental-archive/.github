"""step_output.py on what any program prints (#3735).

- O: each named line's value is that output, whole, in the program's
  order; every other line is printed, and a name given twice is refused.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, step_output, workflow_command
from tests.support.ended import captured

NAMES = ("facts", "epoch")
# Lines that lean on the named ones: whole, cut short, and beside others.
LINES = st.lists(
    st.builds(
        "{}{}{}".format,
        st.sampled_from([*NAMES, "other", ""]),
        st.sampled_from(["=", ""]),
        st.text(st.characters(exclude_characters="\n"), max_size=5),
    )
)


@given(LINES)
@example(["facts=a", "facts=b"])
@example([""])
@example(["\ud800"])
def test_each_named_line_is_one_output(lines: list[str]) -> None:
    """Read against a reading of each line by itself."""
    text = "".join(f"{line}\n" for line in lines)
    # A carriage return right before the newline is part of the line's end.
    lines = [line.removesuffix("\r") for line in lines]
    taken = [
        (name, line.removeprefix(f"{name}="))
        for line in lines
        for name in NAMES
        if line.startswith(f"{name}=")
    ]
    if len(dict(taken)) != len(taken):
        with pytest.raises(findings.RefusedError, match="twice"):
            step_output.named(text, NAMES)
        return
    got = captured(lambda: step_output.named(text, NAMES))
    rest = [line for line in lines if not line.startswith(("facts=", "epoch="))]
    assert got.out == "".join(f"{workflow_command.encodable(x)}\n" for x in rest)
    assert [*got.returned.items()] == taken
