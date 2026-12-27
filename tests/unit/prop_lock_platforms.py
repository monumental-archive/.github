"""lock_platforms.py's readers, on targets and configs nobody wrote down.

The properties of `test_lock_platforms.py`'s fixed rows (#1548), over
generated target lists and tool configs:

- Invariance (V): a list of targets reads as the same targets in every
  form YAML writes a string in (#3431).
- Refusal (R): `fields` reads any string as the build does, or refuses
  it by name.
- Invariance (V): an `os` restriction excludes exactly the platforms
  it does not name.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import findings, publish_stub
from belt import lock_platforms as lp
from belt.release import matrix

VALUE = st.from_regex(r"[a-z0-9][a-z0-9_.,-]{0,20}", fullmatch=True)
PUBLISH = "monumental-archive/.github/.github/workflows/publish.yml@0123abcd # v1.0.0"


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
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "release.yml"
        path.write_text(text)
        ((value,),) = [call.values() for call in publish_stub.publish_calls(path)]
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
