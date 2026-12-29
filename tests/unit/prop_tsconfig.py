"""tsconfig.py's one ask of tsc, on whatever tsc answers.

The property of `test_tsconfig.py`'s fixed rows (#3665), over generated
output and any status:

- Refusal (R): a config is resolved, or listed, to the bytes tsc printed
  exactly when tsc exits 0; else it is refused by the config's own name,
  every line tsc wrote on either stream shown but the blank ones,
  whatever bytes they are.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import errno
import json
from pathlib import Path
from typing import TYPE_CHECKING

from hypothesis import given
from hypothesis import strategies as st

from belt import findings, tsconfig
from tests.support.answering import Answer, Call, answering

if TYPE_CHECKING:
    from collections.abc import Callable

CONFIG = "app/tsconfig.json"
# A line as tsc writes one, and as a finding shows it.
WORDS = st.text(
    st.characters(codec="utf-8", exclude_characters="\r\n"), max_size=20
).map(lambda text: (text.encode(), text))
LINE = WORDS | WORDS.map(lambda line: (line[0] + b"\xff", line[1] + "\\xff"))
OUTPUT = st.lists(LINE)


@given(
    st.sampled_from([tsconfig.resolve, tsconfig.listing]),
    st.one_of(
        st.just(0),
        st.integers(min_value=-15, max_value=255),
        st.sampled_from([FileNotFoundError, NotADirectoryError]),
    ),
    OUTPUT,
    OUTPUT,
)
def test_a_config_is_shown_exactly_when_tsc_passes(
    ask: Callable[[str], bytes],
    status: int | type[OSError],
    out: list[tuple[bytes, str]],
    err: list[tuple[bytes, str]],
) -> None:
    """Asked once, of the project itself or of a stand-in with no files."""
    printed, words = (
        b"".join(line + b"\n" for line, _ in lines) for lines in (out, err)
    )
    stand_in = {"extends": str(Path.cwd() / CONFIG), "files": [], "include": []}

    def answer(call: Call) -> Answer:
        config = call.after("-p")
        if ask is tsconfig.listing:
            assert config == CONFIG
        else:
            assert json.loads(Path(config).read_bytes()) == stand_in
        if not isinstance(status, int):
            raise status(errno.ENOENT, "gone")
        return Answer(status, printed, words)

    refused = shown = None
    with answering(answer) as tools:
        try:
            shown = ask(CONFIG)
        except findings.RefusedError as refusal:
            refused = str(refusal), refusal.detail
    assert tools.programs() == ["tsc"]
    if not isinstance(status, int):
        assert (shown, refused) == (None, ("gone", ()))
    elif status:
        said = tuple(text for _, text in [*out, *err] if text)
        assert (shown, refused) == (None, (f"{CONFIG} does not resolve", said))
    else:
        assert (shown, refused) == (printed, None)
