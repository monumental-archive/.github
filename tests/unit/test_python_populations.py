"""A file's interpreter, read from its path (#2229).

Each row asks belt/python_populations.py in process for both
populations of a list of tracked names, as belt python-types does.
"""

import pytest

from belt import python_populations


def split(files: list[str]) -> tuple[list[str], list[str]]:
    """Ask for each population of the same files.

    Returns:
        The venv's files, then `python3`'s, each in the order given.

    """
    split = python_populations.populations(files)
    return split.venv, split.python3


@pytest.mark.parametrize(
    "name",
    ["test_a.py", "lib/test_a.py", "prop_a.py", "lib/prop_a.py", "lib/conftest.py"],
)
def test_a_test_a_property_and_a_conftest_are_the_venvs(name: str) -> None:
    """The first form: the file's own name."""
    assert split(["tool.py", name]) == ([name], ["tool.py"])


def test_a_file_in_or_under_a_conftest_directory_is_the_venvs() -> None:
    """The second form: a tracked `conftest.py` claims its directory's tree."""
    files = [
        "tests/conftest.py",
        "tests/support.py",
        "tests/data/build.py",
        "tool.py",
        "other/helper.py",
    ]
    assert split(files) == (
        ["tests/conftest.py", "tests/support.py", "tests/data/build.py"],
        ["tool.py", "other/helper.py"],
    )


@pytest.mark.parametrize("name", [".py", "..py"])
def test_a_name_that_is_all_suffix_is_a_py(name: str) -> None:
    """`Path.suffix` is empty for these on Python 3.15; git's `*.py` lists both."""
    assert split(["conftest.py", name]) == (["conftest.py", name], [])


def test_a_file_under_a_testing_package_is_the_venvs() -> None:
    """The third form: a package named `testing`, at any depth."""
    files = [
        "belt/__init__.py",
        "belt/launcher.py",
        "belt/testing/__init__.py",
        "belt/testing/property_runner.py",
        "belt/testing/deeper/runner.py",
    ]
    assert split(files) == (
        [
            "belt/testing/__init__.py",
            "belt/testing/property_runner.py",
            "belt/testing/deeper/runner.py",
        ],
        ["belt/__init__.py", "belt/launcher.py"],
    )


@pytest.mark.parametrize(
    "files",
    [
        pytest.param(["tool.py"], id="a plain module"),
        pytest.param(["testing/tool.py"], id="a testing directory, no package"),
        pytest.param(["tests/conftest.pyi", "tests/a.py"], id="a conftest stub"),
        pytest.param(["test_a.pyi"], id="a test's stub"),
        pytest.param(["conftest.py", "a.pyi"], id="a stub beside a conftest"),
        pytest.param(["my_test.py", "testing.py"], id="near names"),
    ],
)
def test_a_file_no_form_names_is_python3s(files: list[str]) -> None:
    """A file matching none of the three forms runs on `python3`."""
    venv, python3 = split(files)
    assert python3 == [f for f in files if f != "conftest.py"]
    assert venv == [f for f in files if f == "conftest.py"]
