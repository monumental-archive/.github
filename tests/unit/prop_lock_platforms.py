"""lock_platforms.py's stub reader, on workflows nobody wrote down.

The properties of `test_lock_platforms.py`'s fixed rows (#1548), over
generated publish stubs, scalars and tool configs:

- Round trip (T): a publish call's `with:` inputs read back as written,
  whatever comments, blank lines and other jobs surround them, and
  only from jobs whose `uses:` is publish.yml.
- Invariance (V): a list of targets reads as the same targets in every
  form YAML writes a string in (#3431).
- Refusal (R): `publish_calls` reads any text, or refuses it by name;
  `fields` reads any string as the build does, or refuses it by name.
- Invariance (V): an `os` restriction excludes exactly the platforms
  it does not name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, findings, publish_stub
from belt import lock_platforms as lp
from belt.release import matrix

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


# One list, in every form YAML writes a string in.
FORMS = (
    "{0}",
    "'{0}'",
    '"{0}" # why',
    "\n        {0}",
    ">-\n        {0}",
    ">\n        {0}",
    "|\n        {0}",
    "|-\n        {0}",
)


@given(st.lists(VALUE, min_size=1, max_size=5), st.sampled_from(FORMS))
def test_a_list_reads_the_same_in_every_form(names: list[str], form: str) -> None:
    """The fields the build reads, whatever the style."""
    listed = ",".join(f"t-{name}" for name in names)
    text = (
        f"jobs:\n  publish:\n    uses: {PUBLISH}\n    with:\n"
        f"      binary-targets: {form.format(listed)}\n"
    )
    ((value,),) = [call.values() for call in read(text)]
    assert lp.fields(value, "w") == matrix.split(listed)


@given(st.text(max_size=60))
def test_any_string_is_read_as_the_build_reads_it_or_refused(value: str) -> None:
    """A refusal, ending 2, where nothing is named or an expression is."""
    if matrix.split(value) and "${{" not in value:
        assert lp.fields(value, "w") == matrix.split(value)
        return
    with pytest.raises(findings.RefusedError) as refused:
        lp.fields(value, "w")
    assert refused.value.status == 2


# An os restriction excludes what it does not name.
@given(
    st.lists(st.sampled_from(["linux", "macos", "windows"]), min_size=1, unique=True),
    st.sampled_from(["linux", "macos", "windows"]),
    st.sampled_from(["x64", "arm64"]),
)
def test_restriction(allowed: list[str], os_name: str, arch: str) -> None:
    """Installs exactly where the restriction names the OS."""
    rows: list[tuple[str | None, list[str] | None]] = [("1.0", allowed)]
    assert lp.installs_on(rows, "1.0", f"{os_name}-{arch}") == (os_name in allowed)
