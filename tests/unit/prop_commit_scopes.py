"""commit_scopes.py's list of scopes, on any text (.github#3659).

The properties of `test_commit_scopes.py`'s fixed rows, over generated
values of ORG_COMMIT_SCOPES:

- Round trip (T): scopes joined by commas, with any blanks around each and
  any blank token between them, read back in order.
- Refusal (R): any text at all is a list whose every entry is a bare
  lowercase name, or a refusal naming the first token that is none.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import string

from hypothesis import example, given
from hypothesis import strategies as st

from belt import commit_scopes, findings
from tests.support.outcome import outcome

FIRST = frozenset(string.ascii_lowercase + string.digits)
SCOPE = st.from_regex(r"[a-z0-9][a-z0-9-]{0,8}", fullmatch=True)
BLANK = st.text(" \t\n", max_size=3)
# A token near a scope's shape, beside any text.
TOKEN = st.text("aZ9-_. é", max_size=4) | st.text(max_size=4) | SCOPE


def is_scope(token: str) -> bool:
    """Say whether a token is a bare lowercase name, apart from the module.

    Returns:
        True when it is.

    """
    return token[0] in FIRST and set(token) <= FIRST | {"-"}


@given(st.lists(st.tuples(BLANK, SCOPE | st.just(""), BLANK), max_size=6))
def test_scopes_read_back(tokens: list[tuple[str, str, str]]) -> None:
    """Each scope, trimmed, in order; a blank token is none."""
    listed = ",".join("".join(token) for token in tokens)
    assert commit_scopes.declared(listed) == [name for _, name, _ in tokens if name]


@given(st.lists(TOKEN, max_size=6))
@example(["ok", "Bad", "also bad"])
@example(["a\n"])
def test_a_list_or_a_refusal_by_name(tokens: list[str]) -> None:
    """The first token that is no scope is the one refused."""
    listed = ",".join(tokens)
    stated = [token.strip() for token in listed.split(",") if token.strip()]
    wrong = next((token for token in stated if not is_scope(token)), None)
    found = outcome(lambda: commit_scopes.declared(listed))
    if isinstance(found, findings.RefusedError):
        said = f'{commit_scopes.NAME} holds "{wrong}", which is not a scope'
        assert str(found) == said
    else:
        assert wrong is None
        assert found == stated
