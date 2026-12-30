"""python_populations.py's split by interpreter, on trees nobody wrote down.

The properties of `test_python_populations.py`'s fixed rows
(.github#3659), over generated lists of tracked files:

- Invariance (V): every file is on exactly one interpreter, each list in
  the order given.
- Invariance (V): a `.py` is the test environment's exactly where its name
  is a test's, a property's or a conftest's, or a directory above it tracks
  a `conftest.py`, or is a package named `testing`; a `.pyi` never is.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

from hypothesis import example, given
from hypothesis import strategies as st

from belt.python_populations import populations

DIRECTORY = st.sampled_from(["testing", "tests", "a", "test_b", "conftest.py"])
NAME = st.one_of(
    st.sampled_from([
        "conftest.py",
        "__init__.py",
        "test_a.py",
        "prop_a.py",
        "test_a.pyi",
        "conftest.pyi",
        "a.py",
        "a_test.py",
        "a",
    ]),
    st.from_regex(r"[a-z_.]{1,8}\.pyi?", fullmatch=True),
)
FILES = st.lists(
    st.tuples(st.lists(DIRECTORY, max_size=3), NAME).map(
        lambda drawn: "/".join([*drawn[0], drawn[1]])
    ),
    max_size=8,
    unique=True,
)


def above(path: str) -> list[str]:
    """Spell each directory a file is under, the tree's top as "".

    Returns:
        Each with its `/`, so a name can follow it.

    """
    parts = path.split("/")[:-1]
    return ["".join(f"{part}/" for part in parts[:n]) for n in range(len(parts) + 1)]


def on_environment(path: str, files: list[str]) -> bool:
    """Say whether a file is the test environment's, apart from the module.

    Returns:
        True when it is.

    """
    name = path.rpartition("/")[2]
    return path.endswith(".py") and (
        name == "conftest.py"
        or name.startswith(("test_", "prop_"))
        or any(f"{directory}conftest.py" in files for directory in above(path))
        or any(
            f"/{directory}".endswith("/testing/") and f"{directory}__init__.py" in files
            for directory in above(path)
        )
    )


@given(FILES)
@example(["conftest.py", "a.py", "a/b.py", "a/b.pyi"])
@example(["conftest.py", "..py"])
@example(["testing/__init__.py", "testing/a/b.py", "a/testing/c.py"])
def test_each_file_is_on_the_interpreter_its_path_names(files: list[str]) -> None:
    """Both lists, in order, and between them every file once."""
    split = populations(files)
    assert split.venv == [name for name in files if on_environment(name, files)]
    assert split.python3 == [name for name in files if not on_environment(name, files)]
