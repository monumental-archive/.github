"""gate_table.py's reading of a repository's platforms, on any file (#3663).

- Judgment (J): the file is platforms the gate has, each once, or refused.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import tempfile
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, gate_table
from tests.support import prop_toml
from tests.support.outcome import words

IMAGES = {"linux-x64": "an-x64-image", "linux-arm64": "an-arm-image"}


@given(
    st.text(max_size=8) | prop_toml.document("platforms", "test").map(prop_toml.written)
)
@example('platforms = ["linux-x64"]')
def test_any_platforms_file_is_platforms_or_refused(text: str) -> None:
    """Typed by hand: platforms the gate has, each once, or a refusal."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        (root / gate_table.FILE).write_text(text)
        files = [gate_table.FILE]
        red = words(lambda: gate_table.read_platforms(files, root, IMAGES))
        if red:
            return
        got = gate_table.read_platforms(files, root, IMAGES)
    assert decoded.load_toml(text.encode()).get("platforms", []) == got
    assert len(set(got) & IMAGES.keys()) == len(got)
