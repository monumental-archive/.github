"""inputs.py's `repository`, on any text a step or a person can state (#3723).

- V: a text is taken apart exactly when it is two halves around one
  slash, neither empty, and the halves are the text's own; every other
  is the reader's refusal, which holds the text.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, inputs
from tests.support.outcome import outcome


@given(st.text(st.sampled_from("/") | st.characters(), max_size=8))
@example("o/n")
@example("o/n/x")
def test_a_text_is_two_halves_or_is_refused(text: str) -> None:
    """Against the text split at every slash it holds."""
    halves = text.split("/")
    got = outcome(lambda: inputs.repository(text))
    if [bool(half) for half in halves] == [True, True]:
        assert got == tuple(halves)
    else:
        assert isinstance(got, findings.RefusedError)
        assert str(got) == f"{text!r} is not a repository's owner/name"
