"""call_names.py's spelling of a call, on imports nobody wrote down.

The property of `test_call_names.py`'s fixed rows (#3658):

- Invariance (V): whatever imports a file holds, and wherever they sit, a
  call through a name is spelled by the last absolute import that bound
  it, as its module's own dotted name; a relative import binds nothing,
  and a name nothing bound is spelled as written.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import ast

from hypothesis import example, given
from hypothesis import strategies as st

from belt import call_names

WORD = st.sampled_from(["a", "b", "sp", "os", "run"])
DOTTED = st.lists(WORD, min_size=1, max_size=3).map(".".join)
# What it binds, and the statement.
Import = tuple[dict[str, str], str]


def imported(module: str, renamed: str | None) -> Import:
    """Write `import module`, renamed or not.

    Returns:
        The name it binds and what that means, and the statement.

    """
    if renamed is None:
        top = module.split(".", maxsplit=1)[0]
        return {top: top}, f"import {module}"
    return {renamed: module}, f"import {module} as {renamed}"


def taken(module: str, name: str, renamed: str | None, dots: str) -> Import:
    """Write `from module import name`, renamed or not, relative by `dots`.

    Returns:
        The name it binds and what that means, and the statement.

    """
    said = f"from {dots}{module} import {name}"
    bound = {} if dots else {renamed or name: f"{module}.{name}"}
    return bound, f"{said} as {renamed}" if renamed else said


# What binds no module's name.
UNBOUND: list[Import] = [({}, "from . import a"), ({}, "a = 'import b as a'")]
STATEMENT = st.one_of(
    st.builds(imported, DOTTED, st.none() | WORD),
    st.builds(taken, DOTTED, WORD, st.none() | WORD, st.sampled_from(["", ".", ".."])),
    st.sampled_from(UNBOUND),
)


@given(
    statements=st.lists(STATEMENT, max_size=5),
    nested=st.booleans(),
    name=WORD,
    attributes=st.lists(WORD, max_size=2),
)
@example(
    statements=[({"sp": "subprocess"}, "import subprocess as sp")],
    nested=False,
    name="sp",
    attributes=["run"],
)
def test_a_call_is_spelled_by_the_import_that_bound_it(
    *, statements: list[Import], nested: bool, name: str, attributes: list[str]
) -> None:
    """The last one wins, at the top or in a function."""
    lead = "    " if nested else ""
    head = ["def f():", "    pass"] if nested else []
    tree = ast.parse("\n".join([*head, *(lead + said for _, said in statements)]))
    bound: dict[str, str] = {}
    for each, _ in statements:
        bound |= each
    assert call_names.aliases(tree) == bound
    target = ast.parse(".".join([name, *attributes]), mode="eval").body
    spelled = ".".join([bound.get(name, name), *attributes])
    qualify = call_names.qualifier(tree)
    assert qualify(target) == spelled
    assert qualify(ast.Attribute(ast.Call(target), "run")) is None
