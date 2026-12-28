"""Table tests for the delivered typos config (#1249, #2079, #3224, #3612).

Three rulings live in `mise/typos.toml` and are driven here: the
commit-SHA skip (#1249), the fuzz-corpus exclusion, cargo-fuzz's
directory (#2079) and Go's (#3224), and the exclusion of the notices the
canon holds of other works (#3612).

The v1.67.1 release PR went red on its own generated changelog: typos
read the letters inside the abbreviated SHA `3ede177` as a word.
The belt's `mise/typos.toml` now skips a standalone lowercase hex token
of seven or more characters that contains a digit. The rows here run the
PINNED typos against the DELIVERED file, with `--isolated` so no
implicit config can stand in for it.

Every green row has a control: the same input under typos' defaults is
red, so a row cannot pass because the input was never a finding. Red
rows assert the exact message, not just the exit status (#650). The
misspellings are assembled at runtime — written out here, they would
red this repository's own `lint:typos`.
"""

import subprocess
import tempfile
from pathlib import Path

import pytest

from belt import tree

# typos' exit status when it found a typo.
TYPOS_FOUND = 2

CONFIG = tree.MISE / "typos.toml"
TESTDATA = Path(__file__).resolve().parents[1] / "testdata" / "typos"
CHANGELOG_LINE = TESTDATA / "changelog-v1.67.1.txt"

# Where the SHA rows plant their line: a path no exclusion names.
PROSE_FILE = "input.md"

# The run typos found inside the SHA, and what it asked for.
RUN = "e" + "de"
RUN_MESSAGE = f"`{RUN}` should be `edge`"

# A real misspelling with no hex in it.
PROSE = "t" + "eh"
PROSE_MESSAGE = f"`{PROSE}` should be `the`"

# Seven letters, all a-f, no digit, and a misspelling typos knows: found
# by running the pinned typos over every seven-letter a-f string.
HEX_WORD = "ebe" + "dded"
HEX_WORD_MESSAGE = f"`{HEX_WORD}` should be `embedded`"

# The first digit at every position the config enumerates, each with
# the run beside it: positions 0 to 6 have an entry each, 7 rides on
# the open-ended last one.
BY_POSITION = [
    f"1{RUN}111",
    f"e1{RUN}11",
    f"ed1{RUN}1",
    f"{RUN}1{RUN}",
    f"c{RUN}1{RUN}",
    f"cc{RUN}1{RUN}",
    f"ccc{RUN}1{RUN}",
    f"cccc{RUN}1{RUN}",
]


# The kept input that reddened edtf's corpus PR (#2079), byte for byte,
# with the misspelling typos found in it.
CORPUS_RUN = "i" + "z"
CORPUS_INPUT = f"Y6776E----{CORPUS_RUN}-x-&---z"
CORPUS_MESSAGE = f"`{CORPUS_RUN}` should be `is`"
CORPUS_FILE = "fuzz/corpus/normalize/07eca93f432491730957db8dd770ce35073a27ad"

# A kept input of stele's FuzzLoad, the file that reddened its corpus PR
# (#3224): the fixture is the whole file, byte for byte, at the path Go
# wrote it to, and the message is one of the three typos found in it.
GO_CORPUS_FILE = "testdata/fuzz/FuzzLoad/74d30d6d2efb2112"
GO_CORPUS_RUN = "Reposi" + "tor"
GO_CORPUS_MESSAGE = f"`{GO_CORPUS_RUN}` should be `Repository`"

# musl's own notice, as its release holds it (#3612), and the misspelling
# in it.
NOTICE_FILE = "mise/toolchain-notices/musl/1.2.5/COPYRIGHT"
NOTICE_RUN = "con" + "tibutors"
NOTICE_MESSAGE = f"`{NOTICE_RUN}` should be `contributors`"


def typos_at(
    path: str, text: str, *, belt: bool = True
) -> subprocess.CompletedProcess[str]:
    """Run the pinned typos as `lint:typos` does, over one planted path.

    The task hands typos each tracked path, relative to the tree's root,
    with `--force-exclude` so the config's `extend-exclude` still holds
    for a path named explicitly. This plants `text` at `path` in a fresh
    tree and names it the same way.

    Returns:
        The completed process, stdout and stderr captured.

    """
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n")
        args = ["typos", "--isolated", "--force-exclude"]
        if belt:
            args += ["-c", str(CONFIG)]
        return subprocess.run(
            [*args, path],
            capture_output=True,
            text=True,
            cwd=tmp,
        )


# A short SHA is skipped; words around and like it are not.
def assert_green(text: str) -> None:
    """Red under typos' defaults, green under the belt config."""
    control = typos_at(PROSE_FILE, text, belt=False)
    assert control.returncode == TYPOS_FOUND, control.stdout
    result = typos_at(PROSE_FILE, text)
    assert result.returncode == 0, result.stdout


def assert_red(text: str, message: str) -> str:
    """Red under the belt config with exactly `message`.

    Returns:
        typos' stdout, for further assertions.

    """
    result = typos_at(PROSE_FILE, text)
    assert result.returncode == TYPOS_FOUND, result.stdout
    assert message in result.stdout
    return result.stdout


def test_the_release_sha_passes() -> None:
    """`3ede177`, the token that reddened the v1.67.1 release PR."""
    assert_green(f"3{RUN}177")


def test_the_release_changelog_line_passes() -> None:
    """The release PR's CHANGELOG line, verbatim from the fixture."""
    assert_green(CHANGELOG_LINE.read_text().rstrip("\n"))


@pytest.mark.parametrize("token", BY_POSITION)
def test_every_digit_position_passes(token: str) -> None:
    """Each enumerated entry, by where the first digit sits."""
    assert_green(token)


def test_a_misspelling_beside_the_sha_still_reds() -> None:
    """The skip covers the SHA, not the line it is on."""
    out = assert_red(f"3{RUN}177 {PROSE}", PROSE_MESSAGE)
    assert RUN_MESSAGE not in out


def test_an_all_letter_hex_misspelling_is_still_checked() -> None:
    """No digit, no skip: a-f-only words stay words."""
    assert_red(HEX_WORD, HEX_WORD_MESSAGE)


def test_a_short_hex_token_is_still_checked() -> None:
    """Below seven characters the token is not taken for a SHA."""
    assert_red(f"{RUN}12", RUN_MESSAGE)


# A corpus directory is data; the same bytes elsewhere are not.
def assert_green_at(path: str, text: str, message: str) -> None:
    """Red with `message` under typos' defaults at `path`, green under the belt."""
    control = typos_at(path, text, belt=False)
    assert control.returncode == TYPOS_FOUND, control.stdout
    assert message in control.stdout
    result = typos_at(path, text)
    assert result.returncode == 0, result.stdout


def assert_red_at(path: str, text: str, message: str) -> None:
    """Red under the belt config at `path`, with the exact message."""
    result = typos_at(path, text)
    assert result.returncode == TYPOS_FOUND, result.stdout
    assert message in result.stdout
    assert path in result.stdout


@pytest.fixture
def go_corpus_input() -> str:
    """Stele's kept input, less the final newline `typos_at` writes."""
    return (TESTDATA / GO_CORPUS_FILE).read_text().removesuffix("\n")


def test_a_corpus_input_passes() -> None:
    """The edtf input, at its own path: green, and red without the belt."""
    assert_green_at(CORPUS_FILE, CORPUS_INPUT, CORPUS_MESSAGE)


def test_the_same_bytes_outside_the_corpus_still_red() -> None:
    """The exclusion is the path, not the content."""
    assert_red_at("fuzz/normalize.txt", CORPUS_INPUT, CORPUS_MESSAGE)


def test_a_nested_corpus_is_still_checked() -> None:
    """Anchored at the root: cargo-fuzz writes nowhere deeper."""
    assert_red_at("vendor/fuzz/corpus/normalize/input", CORPUS_INPUT, CORPUS_MESSAGE)


@pytest.mark.parametrize("path", [GO_CORPUS_FILE, f"internal/policy/{GO_CORPUS_FILE}"])
def test_a_go_corpus_input_passes(path: str, go_corpus_input: str) -> None:
    """Go writes the directory beside each package: green at any depth."""
    assert_green_at(path, go_corpus_input, GO_CORPUS_MESSAGE)


@pytest.mark.parametrize(
    "path", ["internal/policy/testdata/FuzzLoad/input", "internal/policy/fuzz/input"]
)
def test_go_corpus_bytes_outside_the_corpus_still_red(
    path: str, go_corpus_input: str
) -> None:
    """Neither `testdata/` nor `fuzz/` alone is the corpus."""
    assert_red_at(path, go_corpus_input, GO_CORPUS_MESSAGE)


@pytest.fixture
def notice() -> str:
    """Read the canon's copy, less the final newline `typos_at` writes."""
    return (tree.ROOT / NOTICE_FILE).read_text().removesuffix("\n")


def test_a_notice_of_another_work_passes(notice: str) -> None:
    """musl's, at its own path: green, and red without the belt."""
    assert_green_at(NOTICE_FILE, notice, NOTICE_MESSAGE)


@pytest.mark.parametrize("path", ["mise/COPYRIGHT", f"vendor/{NOTICE_FILE}"])
def test_a_notice_outside_the_directory_still_reds(path: str, notice: str) -> None:
    """The exclusion is that one directory, at the tree's root."""
    assert_red_at(path, notice, NOTICE_MESSAGE)
