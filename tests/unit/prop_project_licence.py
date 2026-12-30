"""project_licence.py's choice, on sources nobody wrote down (.github#3659).

The properties of `test_project_licence.py`'s fixed rows, over generated
REUSE.toml annotations and `.badge-states` files:

- Invariance (V): `declared` is what follows the first `licence` word,
  whatever other lines, comments and blanks surround it.
- Invariance (V): the licence is the declaration where REUSE.toml names it,
  else the one expression REUSE.toml names, "" for none; every other pair
  is an `UnderivedError`. A `.badge-states` git does not track
  declares nothing, and one gone from the working tree is refused.
- Refusal (R): any REUSE.toml, and one that is gone, is an answer
  or the belt's own refusal.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, project_licence
from tests.support import prop_toml, trees
from tests.support.outcome import outcome

STATES = ".badge-states"
REUSE = "REUSE.toml"
EXPRESSION = st.sampled_from(["0BSD", "MIT", "MIT OR Apache-2.0", "Apache-2.0"])
OTHER = st.sampled_from([
    "",
    "# licence 0BSD",
    "licences MIT",
    "reuse registered",
    "static licence a=b",
])
BLANK = st.text(" \t", max_size=2)
ANNOTATION: st.SearchStrategy[list[str]] = st.lists(EXPRESSION, max_size=2)


@given(st.lists(OTHER), BLANK, EXPRESSION | st.just(""), BLANK, st.lists(OTHER))
def test_the_first_licence_line_is_the_declaration(
    before: list[str], indent: str, expression: str, trail: str, after: list[str]
) -> None:
    """Trimmed at both ends; a line that only mentions it is none."""
    line = f"{indent}licence {expression}{trail}"
    lines = [*before, line, *after, "licence Later"]
    assert project_licence.declared("\n".join(lines)) == expression
    assert project_licence.declared("\n".join([*before, *after])) == ""


@given(
    st.lists(st.tuples(ANNOTATION, st.booleans()), max_size=3),
    st.none() | EXPRESSION,
    st.sampled_from(["tracked", "untracked", "gone"]),
)
def test_the_licence_is_the_one_both_files_leave(
    annotations: list[tuple[list[str], bool]], declaration: str | None, how: str
) -> None:
    """The declaration counts where it is tracked, and is refused where gone."""
    config: dict[str, object] = {
        "annotations": [
            {"SPDX-License-Identifier": named[0] if bare and len(named) == 1 else named}
            for named, bare in annotations
        ]
    }
    names = {name for named, _ in annotations for name in named}
    text = "" if declaration is None else f"licence {declaration}\n"
    held = text if how == "tracked" else None
    files: dict[str, str | bytes | None] = {} if how == "untracked" else {STATES: held}
    stated = (declaration or "") if how == "tracked" else ""
    with trees.standing(files, untracked={STATES: text} if how == "untracked" else {}):
        found = outcome(lambda: project_licence.licence(config))
    if how == "gone":
        assert isinstance(found, decoded.AbsentError)
        assert found.subject == STATES
    elif isinstance(found, findings.RefusedError):
        assert isinstance(found, project_licence.UnderivedError)
        assert stated not in names if stated else len(names) > 1
        assert [d for d in found.detail if d in names] == sorted(names)
    else:
        assert found == (stated or "".join(names))
        assert found in names | {""}


@given(
    st.none()
    | st.binary()
    | st.dictionaries(
        st.sampled_from(["annotations", "SPDX-License-Identifier"]),
        prop_toml.VALUE
        | st.lists(
            st.dictionaries(st.just("SPDX-License-Identifier"), prop_toml.VALUE),
            max_size=3,
        ),
    ).map(lambda document: prop_toml.written(document).encode())
)
@example(None)
def test_any_reuse_is_answered_or_refused(content: bytes | None) -> None:
    """An expression, or a refusal; the file is named where it did not read."""
    with trees.standing({REUSE: content}):
        found = outcome(lambda: project_licence.licence(project_licence.reuse()))
    if isinstance(found, project_licence.UnderivedError):
        assert str(found) == "REUSE.toml names several licence expressions:"
    elif isinstance(found, findings.RefusedError):
        assert found.subject == REUSE
    else:
        assert content is not None
