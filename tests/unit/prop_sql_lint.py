"""sql_lint.py's run of sqlfluff, on trees nobody wrote down (.github#3659).

The properties of `test_sql_lint.py`'s fixed rows, over generated lists of
tracked SQL, values of ORG_SQL_KEYWORD_COLUMNS and statuses of sqlfluff,
which is stood in for:

- Refusal (R): any value of the variable is its words, trimmed and in
  order, or a refusal naming the first token that is no word.
- Invariance (V): sqlfluff is handed every tracked file but the snapshots,
  in order, under a config that ends in the columns where there are any and
  the delivered one where there are none; `lint` ends with sqlfluff's
  status, and `fix` with every status but 1, which is its 0.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import shutil
import string
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, sql_lint, tool_run
from belt.tree import MISE
from tests.support import trees
from tests.support.ended import ended
from tests.support.outcome import outcome

LETTERS = frozenset(string.ascii_letters + "_")
WORD = st.from_regex(r"[A-Za-z_][A-Za-z0-9_]{0,6}", fullmatch=True)
# What the environment can hold: no NUL, and a byte that is no text as the
# surrogate Python reads it as.
HELD = st.text(
    st.characters(exclude_characters="\0", exclude_categories=["Cs"])
    | st.characters(min_codepoint=0xDC80, max_codepoint=0xDCFF, categories=["Cs"]),
    max_size=4,
)
TOKENS = st.lists(st.sampled_from(["", " ", "year", " zone ", "1a"]) | WORD | HELD)
DIRECTORY = st.sampled_from(["", "a/", "a/b/"])
FILE = st.tuples(
    DIRECTORY, st.sampled_from(["schema.snapshot.sql", "x.sql", "my.snapshot.sql"])
).map("".join)
TASK = "lint:sql"
DELIVERED = MISE / "sqlfluff.cfg"


def is_word(token: str) -> bool:
    """Say whether a token is a bare word, apart from the module.

    Returns:
        True when it is.

    """
    return token[0] in LETTERS and set(token) <= LETTERS | set(string.digits)


class Sqlfluff:
    """A sqlfluff that notes what it is handed, and the config it reads."""

    def __init__(self, status: int) -> None:
        """Exit with this status."""
        self.status = status
        self.asked: list[tuple[list[str], str, list[str]]] = []

    def __call__(self, argv: list[str], files: list[str]) -> int:
        """Take the place of `tool_run.over`.

        Returns:
            The status.

        """
        at = argv.index("--config") + 1
        config = Path(argv[at])
        read = "" if config == DELIVERED else config.read_text()
        self.asked.append(([*argv[:at], *argv[at + 1 :]], read, files))
        return self.status


@given(TOKENS)
@example([])
@example(["a\n"])
def test_the_columns_are_words_or_the_first_that_is_none(tokens: list[str]) -> None:
    """Trimmed, in order, a blank token dropped."""
    listed = ",".join(tokens)
    stated = [token.strip() for token in listed.split(",") if token.strip()]
    wrong = next((token for token in stated if not is_word(token)), None)
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv(sql_lint.INPUT, listed)
        found = outcome(sql_lint.keyword_columns)
    if isinstance(found, findings.RefusedError):
        assert str(found) == f'{sql_lint.INPUT} holds "{wrong}", which is not a word'
    else:
        assert wrong is None
        assert found == stated


class Drawn(NamedTuple):
    """What one run is given."""

    mode: str
    files: list[str]
    columns: list[str]
    status: int
    found: bool


RUN = st.builds(
    Drawn,
    st.sampled_from(["fix", "lint"]),
    st.lists(FILE, unique=True, max_size=5),
    st.lists(WORD, max_size=3),
    st.sampled_from([0, 1, 2, 137]) | st.integers(0, 255),
    st.sampled_from([True, True, True, False]),
)


@given(RUN)
def test_sqlfluff_judges_every_file_but_the_snapshots(drawn: Drawn) -> None:
    """What it is started with, and what its status ends the run with."""
    sqlfluff = Sqlfluff(drawn.status)
    tool = "/bin/sqlfluff" if drawn.found else None
    with (
        trees.standing(dict.fromkeys(drawn.files, "")),
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setenv(sql_lint.INPUT, ",".join(drawn.columns))
        patched.setattr(shutil, "which", lambda _name: tool)
        patched.setattr(tool_run, "over", sqlfluff)
        done = ended(TASK, lambda: sql_lint.main([drawn.mode]))
    ours = [
        name for name in sorted(drawn.files) if not name.endswith("schema.snapshot.sql")
    ]
    if not ours:
        why = "only belt-owned SQL tracked" if drawn.files else "no SQL tracked"
        assert (done.status, sqlfluff.asked) == (0, [])
        assert done.out.startswith(f"{TASK}: {why}")
        return
    if not drawn.found:
        assert (done.status, sqlfluff.asked) == (1, [])
        assert "sqlfluff is not on PATH" in done.err
        return
    [(argv, config, files)] = sqlfluff.asked
    assert files == ours
    assert argv == ["sqlfluff", drawn.mode, "--config", "--ignore-local-config"]
    last = f"\nignore_words = {','.join(drawn.columns)}\n"
    assert config == "" if not drawn.columns else config.endswith(last)
    if drawn.mode == "fix":
        assert done.status == (0 if drawn.status == 1 else drawn.status)
    else:
        assert done.status == drawn.status
        assert (done.err == "") == (drawn.status == 0)
