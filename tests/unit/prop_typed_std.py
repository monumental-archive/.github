"""typed_std.py's standard input, whatever it holds.

The property of `test_typed_std.py`'s fixed rows (#3651):

- T: `stdin_bytes` gives back the bytes of a descriptor and the text of a
  text stream, and refuses a process that has neither.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import io
import sys
import tempfile

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import findings, typed_std


# T: standard input as it was given.
@given(st.binary(), st.text())
def test_standard_input_reads_back(raw: bytes, text: str) -> None:
    """A descriptor's bytes untouched, a text stream's encoded, none refused."""
    with (
        tempfile.TemporaryFile() as held,
        pytest.MonkeyPatch.context() as patched,
    ):
        held.write(raw)
        held.seek(0)
        with io.TextIOWrapper(held) as stream:
            patched.setattr(sys, "stdin", stream)
            assert typed_std.stdin_bytes() == raw
        patched.setattr(sys, "stdin", io.StringIO(text, newline=""))
        assert typed_std.stdin_bytes() == text.encode()
        patched.setattr(sys, "stdin", None)
        with pytest.raises(findings.RefusedError, match=typed_std.NO_STDIN):
            typed_std.stdin_bytes()
