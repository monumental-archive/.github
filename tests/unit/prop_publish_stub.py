"""publish_stub.py's reader, on workflows nobody wrote down.

The properties of `test_publish_stub.py`'s fixed rows (#1548), over
generated publish stubs:

- Round trip (T): a publish call's `with:` inputs read back as written,
  whatever comments, blank lines and other jobs surround them, and
  only from jobs whose `uses:` is publish.yml.
- Refusal (R): `publish_calls` reads any text, or refuses it by name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import tempfile
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, publish_stub

KEY = st.from_regex(r"[a-z][a-z-]{0,10}", fullmatch=True)
VALUE = st.from_regex(r"[a-z0-9][a-z0-9_.,-]{0,20}", fullmatch=True)
JOB = st.from_regex(r"[a-z][a-z0-9_]{0,8}", fullmatch=True)
NOISE = st.sampled_from(["", "    # a comment", "  "])
PUBLISH = "monumental-archive/.github/.github/workflows/publish.yml@0123abcd # v1.0.0"


def draw_workflow(draw: st.DrawFn) -> tuple[str, list[dict[str, str]]]:
    """Write a workflow with some jobs calling publish.yml.

    Returns:
        The text and the inputs of each publish call, in job order.

    """
    lines = ["name: release", "on:", "  push:", "jobs:"]
    calls = []
    for job in draw(st.lists(JOB, unique=True, min_size=1, max_size=4)):
        publish = draw(st.booleans())
        lines += [f'  "{job}":', draw(NOISE)]
        lines.append(
            f"    uses: {PUBLISH if publish else 'org/x/.github/workflows/other.yml@1'}"
        )
        inputs = draw(st.dictionaries(KEY, VALUE, max_size=4))
        if inputs:
            lines.append("    with:")
            for key, value in inputs.items():
                lines += [draw(NOISE), f'      "{key}": "{value}"']
        lines.append("    secrets: inherit")
        if publish:
            calls.append(inputs)
    return "\n".join(lines) + "\n", calls


workflow = st.composite(draw_workflow)


def read(text: str) -> list[dict[str, object]]:
    """Read a workflow's publish calls from a file.

    Returns:
        The calls.

    """
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "release.yml"
        path.write_text(text)
        return publish_stub.publish_calls(path)


# The publish calls' inputs, as written.
@given(workflow())
def test_inputs_read_back(drawn: tuple[str, list[dict[str, str]]]) -> None:
    """Each publish job's `with:` block, and only those."""
    text, calls = drawn
    assert read(text) == calls


@given(st.text(max_size=200))
def test_any_text_is_read_or_refused(text: str) -> None:
    """A list of calls or the parser's refusal, never a traceback."""
    with contextlib.suppress(decoded.UndecodableError):
        assert isinstance(read(text), list)
