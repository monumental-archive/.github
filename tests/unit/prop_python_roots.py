"""python_roots.py's import roots, on trees nobody wrote down.

The properties of `test_python_roots.py`'s fixed rows (.github#3659), over
generated lists of tracked files:

- Invariance (V): each file's root is the nearest directory above it that
  is no package; the roots are those, but the tree's top, each once in
  first-seen order.
- Invariance (V): a module is a clash exactly where files of two names,
  their suffix aside, would be it, and the line names each of them.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import example, given
from hypothesis import strategies as st

from belt.python_roots import roots

DIRECTORY = st.sampled_from(["a", "b", "src"])
NAME = st.sampled_from([
    "__init__.py",
    "__init__.pyi",
    "a.py",
    "a.pyi",
    "b.py",
    "b.c.py",
])
FILES = st.lists(
    st.tuples(st.lists(DIRECTORY, max_size=3), NAME).map(
        lambda drawn: "/".join([*drawn[0], drawn[1]])
    ),
    max_size=8,
    unique=True,
)


def imported(path: str, files: list[str]) -> tuple[str, str]:
    """Find a file's root and its module, apart from the module.

    Returns:
        The root, "" for the tree's top, and the dotted name under it.

    """
    parts = path.removesuffix("i").removesuffix(".py").split("/")
    at = len(parts) - 1
    while at and "/".join([*parts[:at], "__init__.py"]) in files:
        at -= 1
    named = parts[at:]
    if len(named) > 1 and named[-1] == "__init__":
        named.pop()
    return "/".join(parts[:at]), ".".join(named)


@given(FILES)
@example(["__init__.py", "a.py"])
@example(["a/__init__.py", "a/b.py", "src/a.py", "a.pyi"])
def test_roots_and_clashes_follow_from_the_paths(files: list[str]) -> None:
    """Every root once, and every module two files would share."""
    found, clashes = roots(files)
    placed = {name: imported(name, files) for name in files}
    assert found == list(dict.fromkeys(root for root, _ in placed.values() if root))
    owners: dict[str, list[str]] = {}
    for name, (_, module) in placed.items():
        stem = name.removesuffix("i").removesuffix(".py")
        owners.setdefault(module, [])
        if stem not in owners[module]:
            owners[module].append(stem)
    assert clashes == [
        f"{module}: {', '.join(stems)}"
        for module, stems in sorted(owners.items())
        if len(stems) > 1
    ]
