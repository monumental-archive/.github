"""tsconfig.py's resolver, on whatever tsc answers.

The properties of `test_tsconfig.py`'s fixed rows (#3665), over
generated output and both of its runs' statuses:

- Invariance (V): a refusal shows tsc's diagnostics and nothing else, or
  every line that is not blank where it printed no diagnostic.
- Refusal (R): a config is resolved to the bytes `--showConfig` printed
  exactly when both runs exit 0; else it is refused by name, in the words
  of the first run that failed, whatever bytes they are.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from pathlib import Path
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, findings, tsconfig
from tests.support.answering import Answer, Call, answering

if TYPE_CHECKING:
    import random

LINE = st.text(st.characters(codec="utf-8", exclude_characters="\n"), max_size=20)
DIAGNOSTIC = st.builds(
    "{}error TS{}: {}".format, LINE, st.integers(min_value=0, max_value=99999), LINE
)
STATUS = st.integers(min_value=-15, max_value=255)
# What tsc prints: text, a diagnostic in it or not, or any bytes at all.
OUTPUT = st.one_of(
    st.lists(LINE | DIAGNOSTIC).map(lambda lines: "\n".join(lines).encode()),
    st.binary(),
)


@given(st.lists(DIAGNOSTIC, min_size=1), st.lists(LINE), st.randoms())
def test_only_the_diagnostics_are_shown(
    errors: list[str], listed: list[str], shuffle: random.Random
) -> None:
    """Wherever they stand among the files tsc lists."""
    marked = [(line, True) for line in errors]
    marked += [(line, False) for line in listed if not tsconfig.DIAGNOSTIC.search(line)]
    shuffle.shuffle(marked)
    text = "\n".join(line for line, _ in marked)
    assert tsconfig.said(text) == [line for line, error in marked if error]


@given(st.lists(LINE))
def test_every_line_is_shown_where_none_is_a_diagnostic(lines: list[str]) -> None:
    """Blank ones apart."""
    plain = [line for line in lines if not tsconfig.DIAGNOSTIC.search(line)]
    assert tsconfig.said("\n".join(plain)) == [line for line in plain if line]


@given(STATUS, OUTPUT, OUTPUT, STATUS, OUTPUT)
def test_a_config_resolves_exactly_when_both_runs_pass(
    shown: int, out: bytes, err: bytes, parsed: int, listed: bytes
) -> None:
    """The document as printed, or the failing run's own words."""
    extended: list[object] = []

    def answer(call: Call) -> Answer:
        if "--showConfig" in call.argv:
            return Answer(shown, out, err)
        extended.append(json.loads(Path(call.after("-p")).read_bytes())["extends"])
        return Answer(parsed, listed)

    refused = None
    resolved = None
    with answering(answer):
        try:
            resolved = tsconfig.resolve("app/tsconfig.json")
        except findings.RefusedError as refusal:
            refused = str(refusal), refusal.detail
    assert extended == ([] if shown else [str(Path.cwd() / "app/tsconfig.json")])
    if shown or parsed:
        words = out + err if shown else listed
        said = tuple(tsconfig.said(decoded.shown_text(words)))
        assert refused == ("app/tsconfig.json does not resolve", said)
    else:
        assert (resolved, refused) == (out, None)
