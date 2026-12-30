"""Table tests for belt/offline.py: what a fixer's tool is told offline (#3753).

Each word is mise's: a row asks the real one what it reads `MISE_OFFLINE`
as, so a word mise takes and the belt does not is a red row.
"""

import subprocess

import pytest

from belt import offline
from tests.support import shared as support

WORDS = [
    ("1", True),
    ("true", True),
    ("TRUE", True),
    ("yes", True),
    ("0", False),
    ("false", False),
    ("no", False),
    ("", False),
]


@pytest.mark.parametrize(("word", "on"), WORDS)
def test_the_switch_is_read_as_mise_reads_it(
    word: str, monkeypatch: pytest.MonkeyPatch, *, on: bool
) -> None:
    """On or off, the belt and mise agree on the word."""
    monkeypatch.setenv("MISE_OFFLINE", word)
    asked = [support.tool("mise"), "settings", "get", "offline"]
    said = subprocess.run(asked, capture_output=True, text=True, check=True).stdout
    assert (offline.asked(), said) == (on, f"{str(on).lower()}\n")


def test_no_switch_is_not_offline() -> None:
    """A clone, where nothing sets it: a tool is given nothing."""
    assert not offline.asked()
    assert offline.given(offline.GO) == {}


def test_offline_a_tool_is_given_its_own_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """That of cargo and that of go, by the names each reads."""
    monkeypatch.setenv("MISE_OFFLINE", "1")
    assert offline.given(offline.CARGO) == {"CARGO_NET_OFFLINE": "true"}
    assert offline.given(offline.GO) == {
        "GOPROXY": "off",
        "GONOPROXY": "none",
        "GOSUMDB": "sum.golang.org file:///dev/null",
    }
